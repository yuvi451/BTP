"""The CP-SAT timetabling model.

Per run (train number, day 0) and node of its route (station, block, station, ..., station):
    entry, exit, duration   integer seconds, exit = entry + duration
    line                    the line used at the node
    choice                  per consecutive node pair, one boolean per allowed (line, line) pair
Constraints (README.md section 3):
    1. line chain      exactly one allowed pair per consecutive node pair, agreeing on the node they share
    2. minimum times   exit of a node = entry of the next; stay >= required halt; block time >= running time + 2 x
                       allowance
    3. start window    first entry within +/- flex_window of the booked start (not for pinned or held runs, except a
                       pinned run starting here at its true origin: true_origins); start_bounds can replace the
                       window at a given first node (the single pass's counter-flow trains)
    4. no overlap      per physical node (A-B = B-A) and line: no two runs at once, every run repeated on each
                       weekday it runs and once more a week later (the timetable repeats weekly)
Objective: total journey time. Hand-overs between segments add: pin_boundary, hold_fixed, restrict_lines;
add_hint starts the search from a given timetable (the repair approach).

One option gives a leaner model (off by default, set in SolverSettings):
    lean_lines   a run gets an on-this-line literal only for the lines it can really take at a node (those of its
                 allowed line pairs); the literal is tied to the chosen pair by one linear equation instead of two
                 reifications, and "exactly one pair" is the native AddExactlyOne. Exact: the same set of timetables,
                 fewer variables and constraints.
"""
import logging

from ortools.sat.python import cp_model

from btp.problem.rules import DAY, WEEK, allowance_step, canonical

log = logging.getLogger(__name__)

HORIZON = 21 * DAY            # entry / exit domain
MAX_NODE_TIME = 14400         # a station or block visit lasts at most 4 h
MAX_LINE = 100


class TimetableModel:
    """The model for `runs` [(number, day)] built from Prepared data and the allowed line pairs.

    pinned           result dict of earlier segments: a run with any node in it skips the start window
    fixed_runs       run names exempt from the start window (held fixed from an earlier pass)
    flex_window      +/- seconds around the booked start
    distance_offset  number -> allowance counter value at the first block (decomposition carry-over)
    true_origins     number -> the first station of the train's whole route; a run whose first node here is
                     that station keeps its start window even if it is pinned (single-pass decomposition: the
                     segment holding the origin is solved after the segments downstream of it)
    start_bounds     number -> {station: (earliest, latest)} for day 0: where a run's first node here is listed, its
                     entry there is held in these bounds instead of booked +/- flex_window
    lean_lines       fewer line literals (see the top of this file)
    diagnose         True: every hand-over constraint (start window, pin, held run, line restriction) only applies
                     when its assumption literal is true, one literal per (kind, train); finish_diagnosis() then
                     adds them as assumptions so CP-SAT can name a conflicting subset (btp.problem.solver._diagnose)
    """

    def __init__(self, runs, prep, pairs, flex_window=600, pinned=None, fixed_runs=(), distance_offset=None,
                 true_origins=None, start_bounds=None, lean_lines=False, diagnose=False):
        self.diagnose = diagnose
        self.groups, self.group_nodes = {}, {}      # (kind, train) -> assumption literal / the stations it touches
        self.n_pinned = self.n_held = 0
        self.lean = bool(lean_lines)
        self.runs = [(int(n), int(d)) for n, d in runs]
        self.names = [f"{n}_{d}" for n, d in self.runs]
        self.prep = prep
        self.flex_window = flex_window
        self.pinned = pinned
        self.fixed_runs = set(fixed_runs)
        self.distance_offset = dict(distance_offset or {})
        self.true_origins = true_origins or {}
        self.start_bounds = start_bounds or {}
        self.model = cp_model.CpModel()
        self.pairs = {}                       # (node, next node) -> [(line, line)] allowed
        self.entry, self.exit, self.duration, self.line, self.choice = {}, {}, {}, {}, {}
        self.present = {}                   # (run, node, line) -> on-this-line boolean of the no-overlap rule
        for (train, _), name in zip(self.runs, self.names):
            self._variables(train, name, pairs)
        self._line_chain()
        self._minimum_times()
        self._start_window()
        self._no_overlap()

    def nodes(self, name):
        return list(self.entry[name])

    # ------------------------------------------------------------------ variables
    def _variables(self, train, name, pairs):
        m = self.model
        stations, blocks = self.prep.route[train], self.prep.block_route[train]
        route = [x for s, b in zip(stations[:-1], blocks) for x in (s, b)] + [stations[-1]]
        entry, exit_, dur, line = (self.entry.setdefault(name, {}), self.exit.setdefault(name, {}),
                                   self.duration.setdefault(name, {}), self.line.setdefault(name, {}))
        for node in route:
            entry[node] = m.NewIntVar(0, HORIZON, f"entry_{name}_{node}")
            exit_[node] = m.NewIntVar(0, HORIZON, f"exit_{name}_{node}")
            dur[node] = m.NewIntVar(0, MAX_NODE_TIME, f"duration_{name}_{node}")
            line[node] = m.NewIntVar(1, MAX_LINE, f"line_{name}_{node}")
        choice = self.choice[name] = {}
        for key in zip(route[:-1], route[1:]):
            if key not in self.pairs:
                self.pairs[key] = [(int(a), int(b)) for a, b in pairs[key]]
            choice[key] = [m.NewBoolVar(f"choice_{train}_{key[0]}_{key[1]}_{i}") for i in range(len(self.pairs[key]))]

    def _pair_line(self, name, key, position):
        """Line at `position` (0 = first node, 1 = second) of the chosen pair for node pair `key`."""
        return sum(pair[position] * b for pair, b in zip(self.pairs[key], self.choice[name][key]))

    # ------------------------------------------------------------------ constraints
    def _line_chain(self):
        """1. Exactly one allowed pair per node pair; its lines are the lines of the two nodes."""
        m = self.model
        for name in self.names:
            keys, line = list(self.choice[name]), self.line[name]
            for key in keys:
                if self.lean:
                    m.AddExactlyOne(self.choice[name][key])
                else:
                    m.Add(sum(self.choice[name][key]) == 1)
                m.Add(line[key[0]] == self._pair_line(name, key, 0))
                m.Add(line[key[1]] == self._pair_line(name, key, 1))

    def _minimum_times(self):
        """2. Exit = next entry; stays last at least the required halt; blocks take the minimum running time plus
        engineering and traffic allowance."""
        m = self.model
        for (train, _), name in zip(self.runs, self.names):
            counter = self.distance_offset.get(train, 0)
            entry, exit_, dur = self.entry[name], self.exit[name], self.duration[name]
            nodes = list(entry)
            for i, node in enumerate(nodes):
                if i + 1 < len(nodes):
                    m.Add(exit_[node] == entry[nodes[i + 1]])
                if i % 2 == 0:
                    halt = self.prep.min_halt[train][node]
                    if i + 1 < len(nodes):
                        m.Add(entry[nodes[i + 1]] >= entry[node] + halt)
                    m.Add(exit_[node] >= entry[node] + halt)
                else:
                    allowance, counter = allowance_step(self.prep.block_length[node], counter)
                    m.Add(entry[nodes[i + 1]] >= entry[node] + self.prep.min_run[train][node] + 2 * allowance)
                m.Add(exit_[node] == entry[node] + dur[node])

    def _start_window(self):
        """3. A run starts within +/- flex_window of its booked start, unless an earlier segment decided one of its
        nodes here (then its pinned time is mid-route; not if its first node here is its true origin) or it is held fixed
        from an earlier pass."""
        m = self.model
        for (train, day), name in zip(self.runs, self.names):
            at_origin = self.true_origins.get(train) == self.nodes(name)[0]
            if (not at_origin and self.pinned is not None
                    and any(n in self.pinned["Entry_Timings"].get(name, {}) for n in self.entry[name])):
                continue
            if name in self.fixed_runs:
                continue
            node = self.nodes(name)[0]
            bounds = self.start_bounds.get(train, {}).get(node)
            if bounds is None:
                booked = self.prep.starting_time[train]
                bounds = (booked - self.flex_window, booked + self.flex_window)
            lit = self._lit("start_window", name, node)
            self._enforce(m.Add(self.entry[name][node] >= int(bounds[0]) + DAY * day), lit)
            self._enforce(m.Add(self.entry[name][node] <= int(bounds[1]) + DAY * day), lit)

    def _no_overlap(self):
        """4. No two runs on one line of one physical station / block at once, on the repeating week."""
        m = self.model
        per_resource = {}
        for (train, _), name in zip(self.runs, self.names):
            days = [d for d in range(7) if self.prep.day_movement[train][d] == 1]
            if not days:
                continue
            entry, exit_, dur = self.entry[name], self.exit[name], self.duration[name]
            nodes = list(entry)
            for i, node in enumerate(nodes):
                takes = self._lines_taken(name, nodes, i) if self.lean else None
                for line in self.prep.valid_lines[node]:
                    if takes is not None and line not in takes:
                        continue                    # no allowed line pair gives this run this line here: never present
                    present = self.present[name, node, line] = m.NewBoolVar(f"present_{name}_{node}_{line}")
                    if takes is None:
                        m.Add(self.line[name][node] == line).OnlyEnforceIf(present)
                        m.Add(self.line[name][node] != line).OnlyEnforceIf(present.Not())
                    else:
                        m.Add(sum(takes[line]) == present)      # present <=> the chosen pair gives this line here
                    group = per_resource.setdefault((canonical(node), line), [])
                    for d in days:
                        for shift in (d * DAY, d * DAY + WEEK):
                            group.append(m.NewOptionalIntervalVar(entry[node] + shift, dur[node], exit_[node] + shift,
                                                                  present, f"interval_{name}_{node}_{line}_{shift}"))
        for intervals in per_resource.values():
            if len(intervals) > 1:
                m.AddNoOverlap(intervals)

    def _lines_taken(self, name, nodes, i):
        """line -> the choice booleans whose pair gives the run that line at node i; only lines that the pairs on both
        sides allow (the line chain forces them to agree, so no other line is possible)."""
        after = before = None
        if i + 1 < len(nodes):
            key = (nodes[i], nodes[i + 1])
            after = {}
            for pair, b in zip(self.pairs[key], self.choice[name][key]):
                after.setdefault(pair[0], []).append(b)
        if i > 0:
            key = (nodes[i - 1], nodes[i])
            before = {}
            for pair, b in zip(self.pairs[key], self.choice[name][key]):
                before.setdefault(pair[1], []).append(b)
        if after is None:
            return before
        return {line: bs for line, bs in after.items() if before is None or line in before}

    # ------------------------------------------------------------------ objective and hand-overs
    def minimise_journey_time(self):
        """Objective: sum over runs of (entry at the last node - entry at the first node)."""
        self.model.Minimize(sum(e[list(e)[-1]] - e[list(e)[0]] for e in self.entry.values()))

    def restrict_lines(self, line_domain):
        """Lookahead: keep a run's line at a node within the lines that can still complete its route, wherever the
        node has the same neighbours here as on the route the sets were computed on."""
        restricted = 0
        for name, line_vars in self.line.items():
            domains = line_domain.get(int(name.split("_")[0]))
            if not domains:
                continue
            nodes = list(line_vars)
            for pos, node in enumerate(nodes):
                if node not in domains:
                    continue
                allowed, prev_node, next_node = domains[node]
                here_prev = nodes[pos - 1] if pos > 0 else None
                here_next = nodes[pos + 1] if pos < len(nodes) - 1 else None
                if (here_prev is not None and here_prev != prev_node) or (here_next is not None and here_next != next_node):
                    continue
                self._enforce(self.model.AddLinearExpressionInDomain(line_vars[node],
                                                                     cp_model.Domain.FromValues(sorted(allowed))),
                              self._lit("lookahead_line_restriction", name, node))
                restricted += 1
        log.info("lookahead line restrictions: %d", restricted)

    def pin_boundary(self, pinned, pin_station):
        """Hand-over from earlier segments of the same pass.

        For each run also in `pinned`: pin entry and line (not exit: this segment decides it) at the pin station (or, for a run
        that never passes it, at its first node here that an earlier segment decided); pin completely every
        earlier-decided node before that station; and pin completely its last node here if an earlier segment
        decided it (the run leaves into territory an already-solved segment owns)."""
        common = [name for name in pinned["Entry_Timings"] if name in self.entry]
        n_fallback = n_before = n_full = 0
        for name in common:
            decided = pinned["Entry_Timings"][name]
            nodes = self.nodes(name)
            station = pin_station
            if station not in decided:
                station = next((node for node in nodes if node in decided), None)
                if station is None:
                    continue
                n_fallback += 1
            lit = self._lit("pinned_from_earlier_segment", name, station)
            self._enforce(self.model.Add(self.entry[name][station] == decided[station]), lit)
            self._enforce(self.model.Add(self.line[name][station] == int(pinned["Line_Assigned"][name][station])), lit)
            if station in nodes:
                for node in nodes[:nodes.index(station)]:
                    if node in decided:
                        self._hold(name, node, pinned, "pinned_from_earlier_segment")
                        n_before += 1
        for name in common:
            last = self.nodes(name)[-1]
            if last in pinned["Entry_Timings"][name]:
                self._hold(name, last, pinned, "pinned_from_earlier_segment")
                n_full += 1
        self.n_pinned = len(common)
        log.info("pins: per-train pin station %d, nodes before the pin %d, exit nodes pinned fully %d",
                 n_fallback, n_before, n_full)

    def hold_fixed(self, fixed):
        """Hold every node of the runs in `fixed` at its values (obstacles from an earlier pass)."""
        held = [name for name in fixed["Entry_Timings"] if name in self.entry]
        for name in held:
            for node in fixed["Entry_Timings"][name]:
                if node in self.entry[name]:
                    self._hold(name, node, fixed, "held_fixed_obstacle")
        self.n_held = len(held)
        log.info("runs held fixed: %d", len(held))

    def add_hint(self, hint):
        """Start the search from the values of `hint` (a result dict) for its runs that are in the model: entry,
        exit, duration, line, the line pair chosen at every step and the on-this-line booleans: every variable of those
        runs, so CP-SAT can take the hinted timetable as it is. A hint is a suggestion, not a constraint."""
        for name in hint["Entry_Timings"]:
            if name not in self.entry:
                continue
            lines = hint["Line_Assigned"][name]
            for node in self.entry[name]:
                if node in hint["Entry_Timings"][name]:
                    self.model.AddHint(self.entry[name][node], int(hint["Entry_Timings"][name][node]))
                    self.model.AddHint(self.exit[name][node], int(hint["Exit_Timings"][name][node]))
                    self.model.AddHint(self.line[name][node], int(lines[node]))
                    self.model.AddHint(self.duration[name][node],
                                       int(hint["Exit_Timings"][name][node]) - int(hint["Entry_Timings"][name][node]))
                    for line in self.prep.valid_lines[node]:
                        if (name, node, line) in self.present:
                            self.model.AddHint(self.present[name, node, line], int(int(lines[node]) == line))
            for key, choice in self.choice[name].items():
                if key[0] in lines and key[1] in lines:
                    chosen = (int(lines[key[0]]), int(lines[key[1]]))
                    first = self.pairs[key].index(chosen) if chosen in self.pairs[key] else -1
                    for i, b in enumerate(choice):
                        self.model.AddHint(b, int(i == first))

    def _hold(self, name, node, values, kind="held_fixed_obstacle"):
        lit = self._lit(kind, name, node)
        self._enforce(self.model.Add(self.entry[name][node] == int(values["Entry_Timings"][name][node])), lit)
        self._enforce(self.model.Add(self.exit[name][node] == int(values["Exit_Timings"][name][node])), lit)
        self._enforce(self.model.Add(self.line[name][node] == int(values["Line_Assigned"][name][node])), lit)

    # ------------------------------------------------------------------ diagnosis (reporting only)
    def _lit(self, kind, name, node):
        """Assumption literal of (kind, train) when diagnosing, else None. Remembers the station nodes it touches."""
        if not self.diagnose:
            return None
        key = (kind, int(name.split("_")[0]))
        if key not in self.groups:
            self.groups[key] = self.model.NewBoolVar(f"assume_{kind}_{key[1]}")
            self.group_nodes[key] = set()
        if "-" not in str(node):                    # station codes only (a block is 'A-B')
            self.group_nodes[key].add(str(node))
        return self.groups[key]

    @staticmethod
    def _enforce(constraint, lit):
        if lit is not None:
            constraint.OnlyEnforceIf(lit)

    def finish_diagnosis(self):
        self.model.AddAssumptions(list(self.groups.values()))

    def describe_core(self, indices):
        """The conflicting subset CP-SAT returned (variable indices of assumption literals) as
        {kind: [train numbers]} plus the stations those hand-overs sit at. A sufficient set, not a minimal one."""
        by_index = {lit.Index(): key for key, lit in self.groups.items()}
        core = [by_index[i] for i in indices if i in by_index]
        kinds = {}
        for kind, train in core:
            kinds.setdefault(kind, []).append(train)
        stations = sorted({n for key in core for n in self.group_nodes[key]})
        return {"core_size": len(core), "core_trains_by_kind": {k: sorted(v) for k, v in sorted(kinds.items())},
                "core_stations": stations[:40], "core_stations_total": len(stations),
                "hand_over_groups_total": len(self.groups)}
