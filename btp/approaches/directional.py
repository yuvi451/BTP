"""Two-pass directional decomposition (was run_directional_pipeline.py): the main BTP method.

Segments overlap by one block; every train has one home segment (btp.decomposition.assignment). Pass A solves the
trains running with the trunk order, segments start..end; pass B the others, segments end..start, with every
pass-A train held fixed as an obstacle. A segment pins each train's entry time and line at its pin station to the
merged answer of the segments solved before it in the same pass; the allowance counter is carried in; line
choices are restricted by the lookahead; an INFEASIBLE segment is re-solved together with up to three
neighbours (a timeout is not: merging only makes a model bigger). Later segments overwrite earlier ones for the
same (run, node) when the answers are stitched.

Parameters
    lookahead        forbid line choices that dead-end later on a train's route (default on)
    obstacles        BTP_OBSTACLES of the 20 Oct drop: hold block-less trains already decided elsewhere as fixed
                     obstacles in a segment (default off = the 15 Oct behaviour)
    fix_valid_lines  BTP_FIX_VALID_LINES: protect every line named in a connection pair (default off)
    pin_mode, pin_filter   what is pinned at a handoff (entry_line) and for which trains (all; diagnostic)
    max_merge_back   how many neighbours an INFEASIBLE segment may be merged with
    tag              keep per-segment states in output/state/directional_<tag>/ so a stopped run resumes by
                     running it again (a new tag starts fresh); none = keep them in memory
"""
import logging
import os
import pickle
import time

import pandas as pd

from btp import config
from btp.approaches import NotApplicable, Solution
from btp.decomposition.assignment import chunk_counters, merge_last_wins, segment_offsets
from btp.decomposition.lookahead import build_line_domains
from btp.problem.rules import block_length_lookup, train_number
from btp.problem.solver import NO_PIN_STATION, NoSolution, solve_slice
from btp.problem.timetable import empty_result, subset

log = logging.getLogger(__name__)

DEFAULTS = {"lookahead": True, "obstacles": False, "fix_valid_lines": False, "pin_mode": "entry_line",
            "pin_filter": "all", "max_merge_back": 3, "tag": None}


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
    def __init__(self, instance, params):
        self.inst, self.p = instance, params
        self.seg, self.start, self.end = instance.extended, instance.start, instance.end
        self.asg = instance.assignment
        tag = params["tag"]
        self.store = StateStore(os.path.join(config.STATE_DIR, f"directional_{tag}") if tag else None)
        self.merges, self.statuses = [], []
        range_stations = {s for k in range(self.start, self.end + 1) for s in self.seg[k]}
        length = block_length_lookup(instance.data.blocks, instance.data.block_lines)
        self.counters = chunk_counters(instance.data.schedule, range_stations, length)
        self.line_domain = None
        if params["lookahead"]:
            self.line_domain, stats = build_line_domains(instance.data.schedule, range_stations,
                                                         instance.data.connections)
            log.info("lookahead: %s", stats)

    # ------------------------------------------------------------------ one solve
    def _solve(self, rows, pin_station, pinned, fixed):
        result, stats = solve_slice(rows, self.inst.data, self.inst.settings, pin_station=pin_station, pinned=pinned,
                                    fixed=fixed, distance_offset=segment_offsets(rows, self.counters),
                                    line_domain=self.line_domain, pin_mode=self.p["pin_mode"],
                                    pin_filter=self.p["pin_filter"], fix_valid_lines=self.p["fix_valid_lines"])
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
        """Block-less trains of these segments whose values at the window's stations are all already decided
        (obstacles parameter). Returns (their values, their numbers)."""
        if not self.p["obstacles"] or decided is None:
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
        log.info("pass A %s: %d stations, %d trains", _window(first, last), len(stations), rows["MAVTRAINNUMBER"].nunique())
        if rows.empty:
            return empty_result()
        before = self._merged_so_far("A", range(self.start, first))
        if before is None:
            return self._solve(rows, NO_PIN_STATION, None, None)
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
        pin = NO_PIN_STATION if above is None else self.seg[last + 1][1]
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
            if err.status == "UNKNOWN":
                raise NoSolution(err.status, f"pass {pass_name} segment {k} timed out (UNKNOWN) rather than being "
                                 "infeasible; merging would only enlarge the model, so rerun with a larger solver "
                                 "time limit") from err
            obj, window = None, None
            for back in range(1, self.p["max_merge_back"] + 1):
                window = (k - back, k) if pass_name == "A" else (k, k + back)
                if window[0] < self.start or window[1] > self.end:
                    break
                log.info("segment %d of pass %s infeasible; merging %d..%d", k, pass_name, *window)
                try:
                    obj = solve_window(*window)
                    break
                except NoSolution:
                    continue
            if obj is None:
                raise
            note = f"pass {pass_name}: segments {window[0]}..{window[1]} merged after segment {k} was infeasible alone"
            self.store.replace_after_merge(pass_name, range(window[0], window[1] + 1), obj, note)
            self.merges.append(note)
        self.store.save(pass_name, k, obj)
        log.info("pass %s segment %d done in %.0f s", pass_name, k, time.time() - t0)

    def run(self):
        asg = self.asg
        sizes_a = [len(asg.include_a[k]) for k in range(self.start, self.end + 1)]
        sizes_b = [len(asg.include_b[k]) for k in range(self.start, self.end + 1)]
        log.info("trains touching the range: %d with the chain (pass A), %d against it (pass B); "
                 "per segment A max %d, B max %d", asg.n_forward, asg.n_backward, max(sizes_a), max(sizes_b))
        for k in range(self.start, self.end + 1):
            self._segment("A", k, self.solve_a)
        a_states = [(k, self.store.load("A", k)) for k in range(self.start, self.end + 1)]
        a_final, a_owner = merge_last_wins(a_states)
        for k in range(self.end, self.start - 1, -1):
            self._segment("B", k, lambda first, last: self.solve_b(first, last, a_final))
        b_states = [(k, self.store.load("B", k)) for k in range(self.end, self.start - 1, -1)]
        b_final, b_owner = merge_last_wins(b_states)
        table = _combined_table([("A", a_final, a_owner), ("B", b_final, b_owner)])
        handoffs = self.handoff_consistency()
        log.info("handoffs: %s; combined table %d rows", handoffs, len(table))
        return Solution(table, info={"solves": len(self.statuses), "statuses": _count(self.statuses),
                                     "merges": self.merges, "handoffs": handoffs,
                                     "pass_a_runs": len(a_final["Entry_Timings"]),
                                     "pass_b_runs": len(b_final["Entry_Timings"])})

    def handoff_consistency(self):
        """At each handoff station: do neighbouring segments agree on entry and line (exit may change by design)?"""
        compared, mismatch = 0, {"entry": 0, "line": 0, "exit": 0}
        for k in range(self.start, self.end):
            for pass_name, early, late, station in (("A", k, k + 1, self.seg[k + 1][0]),
                                                    ("B", k + 1, k, self.seg[k + 1][1])):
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


def _count(values):
    out = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out

