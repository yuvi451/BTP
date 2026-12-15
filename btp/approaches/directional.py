"""Two-pass directional decomposition: the BTP method.

Segments overlap by one block; every train has one home segment (btp.decomposition.assignment). Pass A solves the
trains running with the trunk order, segments start..end; pass B the others, segments end..start, with every
pass-A train held fixed as an obstacle. A segment pins each train's entry time and line at its pin station to the
merged answer of the segments solved before it in the same pass; a train the segment dropped as block-less but
that an earlier segment already decided is held there as a fixed obstacle; the
allowance counter is carried in; line choices are restricted by the lookahead; an INFEASIBLE segment is re-solved
together with up to three neighbours (a timeout is not: merging only makes a model bigger). Later segments
overwrite earlier ones for the same (run, node) when the answers are stitched.

Parameters
    max_merge_back   how many neighbours an INFEASIBLE segment may be merged with
    relax_window_to  last resort for a segment still INFEASIBLE after merging: solve it again with the start windows
                     widened step by step (2, 4, 8 x flex_window, ...) up to this many seconds, at each step alone and
                     then merged with up to max_merge_back neighbours (merging frees pins that clash); 0 = fail instead.
                     Each widening is listed in the run's info ('relaxed'); the scoring still checks every start
                     against the normal window, so a widened start counts as a window violation
    tag              keep per-segment states in output/state/directional_<tag>/ so a stopped run resumes by
                     running it again (a new tag starts fresh); none = keep them in memory

Directional(..., single_pass=True) is the single-pass scheme of btp/approaches/segmented.py: pass A only,
with an assignment that treats every train as running with the sweep, and each train's start window kept at its true
origin even when it is pinned.
"""
import dataclasses
import logging
import os
import pickle
import time
from collections import Counter

import pandas as pd

from btp import config
from btp.approaches import NotApplicable, Solution
from btp.decomposition.assignment import chunk_counters, counterflow_windows, merge_last_wins, segment_offsets
from btp.decomposition.lookahead import build_line_domains
from btp.problem.checks import origins
from btp.problem.rules import block_length_lookup, train_number
from btp.problem.solver import NoSolution, solve_slice
from btp.problem.timetable import empty_result, subset

log = logging.getLogger(__name__)

DEFAULTS = {"max_merge_back": 3, "relax_window_to": 7200, "tag": None}


def solve(instance, params):
    if instance.segments is None:
        raise NotApplicable("directional needs a segments instance")
    return Directional(instance, params).run()


class StateStore:
    """Per-segment answers of each pass: in memory, or as pickles in a folder (then a rerun resumes)."""

    def __init__(self, folder=None):
        self.folder, self.memory = folder, {}
        if folder:
            os.makedirs(config.guard_not_data_dir(folder), exist_ok=True)

    def path(self, pass_name, k):
        return os.path.join(self.folder, f"{pass_name}_seg{k:03d}.pkl")

    def load(self, pass_name, k):
        if not self.folder:
            return self.memory.get((pass_name, k))
        if os.path.exists(self.path(pass_name, k)):
            with open(self.path(pass_name, k), "rb") as fh:
                return pickle.load(fh)
        return None

    def save(self, pass_name, k, obj):
        if not self.folder:
            self.memory[(pass_name, k)] = obj
            return
        with open(self.path(pass_name, k), "wb") as fh:
            pickle.dump(obj, fh)

    def replace_after_merge(self, pass_name, ks, obj, note):
        """The merged answer replaces every segment of the window; old files are kept as .pre_merge."""
        for k in ks:
            if self.folder and os.path.exists(self.path(pass_name, k)):
                os.replace(self.path(pass_name, k), self.path(pass_name, k) + ".pre_merge")
            self.save(pass_name, k, obj)
        if self.folder:
            with open(os.path.join(self.folder, "merges.txt"), "a") as fh:
                fh.write(note + "\n")


class Directional:
    def __init__(self, instance, params, single_pass=False):
        self.inst, self.p = instance, params
        self.passes = ("A",) if single_pass else ("A", "B")
        self.true_origins = ({int(t): s for t, s in origins(instance.data.schedule)["MAVSTTNCODE"].items()}
                             if single_pass else None)
        self.seg, self.start, self.end = instance.extended, instance.start, instance.end
        self.asg = instance.assignment
        tag = params["tag"]
        self.store = StateStore(os.path.join(config.STATE_DIR, f"directional_{tag}") if tag else None)
        self.merges, self.statuses, self.relaxed = [], [], []
        self.flex = None                # a widened start window (s) while a segment is relaxed, else None
        self.trace = []             # one entry per CP-SAT solve, in order (kept for the run's metrics and a failure report)
        self.where = {}             # what the next solve is: pass, window, stations (added to a failure's details)
        range_stations = {s for k in range(self.start, self.end + 1) for s in self.seg[k]}
        length = block_length_lookup(instance.data.blocks, instance.data.block_lines)
        self.counters = chunk_counters(instance.data.schedule, range_stations, length)
        self.line_domain, stats = build_line_domains(instance.data.schedule, range_stations, instance.data.connections)
        log.info("lookahead: %s", stats)
        self.single_pass, self.range_stations, self.length = single_pass, range_stations, length
        self.start_bounds = self._bounds(instance.settings.flex_window)
        if single_pass:
            log.info("counter-flow trains with start windows from their origin: %d", len(self.start_bounds))

    def _bounds(self, flex):
        """Single pass: the counter-flow trains' start windows for this flex (assignment.counterflow_windows)."""
        if not self.single_pass:
            return None
        position = {}
        for stations in self.inst.segments:
            for s in stations:
                position.setdefault(s, len(position))
        return counterflow_windows(self.inst.data.schedule, self.range_stations, position, self.counters, self.length,
                                   flex)

    # ------------------------------------------------------------------ one solve
    def _solve(self, rows, pin_station, pinned, fixed):
        settings, bounds = self.inst.settings, self.start_bounds
        if self.flex is not None:
            settings, bounds = dataclasses.replace(settings, flex_window=self.flex), self._bounds(self.flex)
        where = {**self.where, **({"widened_window_s": self.flex} if self.flex is not None else {})}
        try:
            result, stats = solve_slice(rows, self.inst.data, settings, pinned=pinned, pin_station=pin_station,
                                        fixed=fixed, distance_offset=segment_offsets(rows, self.counters),
                                        line_domain=self.line_domain, true_origins=self.true_origins,
                                        start_bounds=bounds)
        except NoSolution as err:
            err.details.update(where)
            self.trace.append({**where, **_compact(err.details), "status": err.status})
            self.statuses.append(err.status)
            raise
        self.trace.append({**where, **_compact(stats)})
        self.statuses.append(stats["status"])
        return result

    def _rows(self, stations, trains):
        sched = self.inst.data.schedule
        return sched[sched["MAVSTTNCODE"].isin(stations) & sched["MAVTRAINNUMBER"].isin(trains)]

    def _window_stations(self, ks):
        stations = []
        for k in ks:
            stations += [s for s in self.seg[k] if s not in stations]
        return stations

    def _merged_so_far(self, pass_name, ks):
        """Merged answer of the already-solved segments ks of this pass (later in ks wins), or None."""
        states = [(k, self.store.load(pass_name, k)) for k in ks]
        states = [(k, s) for k, s in states if s is not None]
        return merge_last_wins(states)[0] if states else None

    def _blockless_obstacles(self, label, ks, stations, decided, scheduled):
        """Block-less trains of these segments whose values at the window's stations are all already decided.
        Returns (their values, their numbers)."""
        if decided is None:
            return empty_result(), set()
        dropped = set().union(*(self.asg.blockless[label].get(k, set()) for k in ks)) - set(scheduled)
        if not dropped:
            return empty_result(), set()
        needs = self._rows(stations, dropped).groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].apply(set)
        names = {n for n, nodes in decided["Entry_Timings"].items()
                 if train_number(n) in needs.index and needs[train_number(n)] <= set(nodes)}
        return ({key: {n: v for n, v in decided[key].items() if n in names} for key in decided},
                {train_number(n) for n in names})

    @staticmethod
    def _without(decided, obstacles):
        return {key: {n: v for n, v in decided[key].items() if n not in obstacles[key]} for key in decided}

    # ------------------------------------------------------------------ the two passes
    def solve_a(self, first, last):
        """Pass A on segments first..last as one model, pinned to the merged answer of start..first-1."""
        stations = self._window_stations(range(first, last + 1))
        trains = set().union(*(self.asg.include_a[k] for k in range(first, last + 1)))
        rows = self._rows(stations, trains)
        self.where = {"pass": "A", "first_segment": first, "last_segment": last, "first_station": stations[0],
                      "last_station": stations[-1], "window_stations": len(stations)}
        log.info("pass A %s: %d stations, %d trains", _window(first, last), len(stations), rows["MAVTRAINNUMBER"].nunique())
        if rows.empty:
            return empty_result()
        before = self._merged_so_far("A", range(self.start, first))
        if before is None:
            return self._solve(rows, None, None, None)
        obstacles, numbers = self._blockless_obstacles("A", range(first, last + 1), stations, before, trains)
        if numbers:
            rows = self._rows(stations, trains | numbers)
            before = self._without(before, obstacles)
            log.info("block-less trains held as fixed obstacles: %d", len(numbers))
        return self._solve(rows, self.seg[first][0], before, obstacles if numbers else None)

    def solve_b(self, first, last, a_final):
        """Pass B on segments first..last as one model, pinned to the merged answer of end..last+1, with the
        pass-A trains touching them held fixed."""
        stations = self._window_stations(range(last, first - 1, -1))
        to_schedule = set().union(*(self.asg.include_b[k] for k in range(first, last + 1)))
        fixed_numbers = set().union(*(self.asg.fixed_a[k] for k in range(first, last + 1)))
        rows = self._rows(stations, to_schedule | fixed_numbers)
        fixed = subset(a_final, lambda t: t in fixed_numbers)
        self.where = {"pass": "B", "first_segment": first, "last_segment": last, "first_station": stations[0],
                      "last_station": stations[-1], "window_stations": len(stations)}
        log.info("pass B %s: %d stations, %d trains to schedule, %d held fixed", _window(first, last), len(stations),
                 len(to_schedule), len(fixed["Entry_Timings"]))
        if not to_schedule:
            return empty_result()
        above = self._merged_so_far("B", range(self.end, last, -1))
        obstacles, numbers = self._blockless_obstacles("B", range(first, last + 1), stations, above, to_schedule)
        if numbers:
            for key in fixed:
                fixed[key].update(obstacles[key])
            rows = self._rows(stations, to_schedule | fixed_numbers | numbers)
            above = self._without(above, obstacles)
            log.info("block-less trains held as fixed obstacles: %d", len(numbers))
        fixed_arg = fixed if fixed["Entry_Timings"] else None
        pin = None if above is None else self.seg[last + 1][1]
        full = self._solve(rows, pin, above, fixed_arg)
        return subset(full, lambda t: t in to_schedule)

    def _segment(self, pass_name, k, solve_window):
        """Solve segment k of a pass (unless its state exists); on INFEASIBLE merge it with up to max_merge_back
        neighbours (earlier ones in pass A, later ones in pass B)."""
        if self.store.load(pass_name, k) is not None:
            return
        t0 = time.time()
        try:
            obj = solve_window(k, k)
        except NoSolution as err:
            err.details["segment"] = k
            if err.status == "UNKNOWN":
                raise NoSolution(err.status, f"pass {pass_name} segment {k} timed out (UNKNOWN) rather than being "
                                 "infeasible; merging would only enlarge the model, so rerun with a larger solver "
                                 "time limit", err.details) from err
            obj, window, attempts = None, None, []
            for back in range(1, self.p["max_merge_back"] + 1):
                window = (k - back, k) if pass_name == "A" else (k, k + back)
                if window[0] < self.start or window[1] > self.end:
                    break
                log.info("segment %d of pass %s infeasible; merging %d..%d", k, pass_name, *window)
                try:
                    obj = solve_window(*window)
                    break
                except NoSolution as again:     # keep what each attempt found: a timeout is not an infeasibility
                    attempts.append({"window": list(window), "status": again.status,
                                     "trains": again.details.get("trains"), "solve_s": again.details.get("solve_s")})
                    continue
            if obj is None:
                err.details["merge_attempts"] = attempts
                err.details["max_merge_back"] = self.p["max_merge_back"]
                obj = self._relaxed(pass_name, k, solve_window, err)
            else:
                note = f"pass {pass_name}: segments {window[0]}..{window[1]} merged after segment {k} was infeasible alone"
                self.store.replace_after_merge(pass_name, range(window[0], window[1] + 1), obj, note)
                self.merges.append(note)
        self.store.save(pass_name, k, obj)
        log.info("pass %s segment %d done in %.0f s", pass_name, k, time.time() - t0)

    def _relaxed(self, pass_name, k, solve_window, first_error):
        """Segment k with its start windows widened (2, 4, 8, ... x flex_window, at most relax_window_to s), at each step
        alone and then merged with up to max_merge_back neighbours, after merging alone could not make it feasible.
        Returns the answer for segment k (a merged answer also replaces its neighbours'); raises the last NoSolution if
        nothing helps (or relaxing is off); its details are those of the first failure, plus every widening tried."""
        flex, limit = self.inst.settings.flex_window, self.p.get("relax_window_to", 0)
        error = NoSolution("INFEASIBLE", f"pass {pass_name} segment {k} is infeasible even merged with "
                                         f"{self.p['max_merge_back']} neighbours", first_error.details)
        error.details["relax_window_to"] = limit
        tried = error.details["relax_attempts"] = []
        while limit and flex < limit:
            flex = min(2 * flex, limit)
            for back in range(0, self.p["max_merge_back"] + 1):
                window = (k - back, k) if pass_name == "A" else (k, k + back)
                if window[0] < self.start or window[1] > self.end:
                    break
                self.flex = flex
                log.info("segment %d of pass %s still infeasible; start windows widened to +/- %d s, segments %d..%d",
                         k, pass_name, flex, *window)
                try:
                    obj = solve_window(*window)
                except NoSolution as again:
                    tried.append({"window": list(window), "window_s": flex, "status": again.status,
                                  "trains": again.details.get("trains"), "solve_s": again.details.get("solve_s")})
                    continue
                finally:
                    self.flex = None
                note = (f"pass {pass_name}: segment {k} solved with start windows widened to +/- {flex} s"
                        + (f", merged with segments {window[0]}..{window[1]}" if back else ""))
                self.relaxed.append(note)
                if back:
                    self.store.replace_after_merge(pass_name, range(window[0], window[1] + 1), obj, note)
                elif self.store.folder:
                    with open(os.path.join(self.store.folder, "merges.txt"), "a") as fh:
                        fh.write(note + "\n")
                return obj
        raise error

    def run(self):
        try:
            return self._run()
        except NoSolution as err:
            err.details.update(scheme="single_pass" if len(self.passes) == 1 else "two_pass",
                               segments_total=self.end - self.start + 1, pass_name=err.details.get("pass"),
                               steps_completed=[t for t in self.trace if t["status"] in OK_STATUSES],
                               max_merge_back=self.p["max_merge_back"])
            raise

    def _run(self):
        asg = self.asg
        sizes_a = [len(asg.include_a[k]) for k in range(self.start, self.end + 1)]
        sizes_b = [len(asg.include_b[k]) for k in range(self.start, self.end + 1)]
        log.info("trains touching the range: %d with the chain (pass A), %d against it (pass B); "
                 "per segment A max %d, B max %d", asg.n_forward, asg.n_backward, max(sizes_a), max(sizes_b))
        for k in range(self.start, self.end + 1):
            self._segment("A", k, self.solve_a)
        a_states = [(k, self.store.load("A", k)) for k in range(self.start, self.end + 1)]
        a_final, a_owner = merge_last_wins(a_states)
        passes = [("A", a_final, a_owner)]
        if "B" in self.passes:
            for k in range(self.end, self.start - 1, -1):
                self._segment("B", k, lambda first, last: self.solve_b(first, last, a_final))
            b_states = [(k, self.store.load("B", k)) for k in range(self.end, self.start - 1, -1)]
            passes.append(("B", *merge_last_wins(b_states)))
        table = _combined_table(passes)
        handoffs = self.handoff_consistency()
        log.info("handoffs: %s; combined table %d rows", handoffs, len(table))
        return Solution(table, info={"solves": len(self.statuses), "statuses": dict(Counter(self.statuses)),
                                     "merges": self.merges, "relaxed": self.relaxed, "handoffs": handoffs,
                                     "trace": self.trace,
                                     **{f"pass_{name.lower()}_runs": len(final["Entry_Timings"])
                                        for name, final, _ in passes}})

    def handoff_consistency(self):
        """At each handoff station: do neighbouring segments agree on entry and line (exit may change by design)?"""
        compared, mismatch = 0, {"entry": 0, "line": 0, "exit": 0}
        for k in range(self.start, self.end):
            for pass_name, early, late, station in (("A", k, k + 1, self.seg[k + 1][0]),
                                                    ("B", k + 1, k, self.seg[k + 1][1])):
                if pass_name not in self.passes:
                    continue
                left, right = self.store.load(pass_name, early), self.store.load(pass_name, late)
                for train, nodes in left["Entry_Timings"].items():
                    if station in nodes and station in right["Entry_Timings"].get(train, {}):
                        compared += 1
                        for key, name in (("Entry_Timings", "entry"), ("Line_Assigned", "line"),
                                          ("Exit_Timings", "exit")):
                            mismatch[name] += left[key][train][station] != right[key][train][station]
        return {"compared": compared, "entry_mismatches": mismatch["entry"], "line_mismatches": mismatch["line"],
                "exit_changed_later": mismatch["exit"]}


def _combined_table(passes):
    rows = []
    for direction, final, owner in passes:
        for train, nodes in final["Entry_Timings"].items():
            for node, entry in nodes.items():
                rows.append((owner[train][node], direction, train, node, entry, final["Exit_Timings"][train].get(node),
                             final["Line_Assigned"][train].get(node)))
    return pd.DataFrame(rows, columns=["Segment", "Direction", "Train", "Node", "Entry_Time", "Exit_Time",
                                       "Line_Assigned"])


def _window(first, last):
    return f"segment {first}" if first == last else f"MERGED segments {first}..{last}"


OK_STATUSES = ("OPTIMAL", "FEASIBLE", "FEASIBLE_AFTER_TIMEOUT")
_KEEP = ("runs", "trains", "pinned_trains", "held_fixed_trains", "model_variables", "model_constraints", "build_s",
         "solve_s", "status", "objective", "bound", "conflicts", "branches")


def _compact(d):
    """The numbers of a solve worth keeping per step (no long texts)."""
    return {k: d[k] for k in _KEEP if k in d}
