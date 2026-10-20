"""The CP-SAT timetabling model (was incremental_heuristic_decomposition_CP_SAT_latest.MIP_Heuristic).

The model is built with exactly the original variables, names, constraints and order (the baseline fixtures check
the SHA-256 of the model proto), because CP-SAT may return a different optimal timetable for a model that is only
reordered. This includes three structures that do not change the feasible set (halt indicators, one presence
literal per running day, the pairwise LineVars block); see docs/CHANGELOG.md, "needs a decision".

Variables per run and node: entry, exit, duration, line; per consecutive node pair a one-hot choice among the
allowed line pairs; per (node, line, running day) an optional interval and its copy one week later.
"""
import logging

from ortools.sat.python import cp_model

from btp.problem.rules import allowance_step, canonical

log = logging.getLogger(__name__)

HORIZON = 86400 * 21          # entry / exit domain
MAX_NODE_TIME = 14400         # a station or block visit lasts at most 4 h
MAX_LINE = 100
HALT_LB, HALT_UB = 1, 20000   # bounds of the (redundant) halt indicators


class TimetableModel:
    """Build the model for `runs` [(number, day)] from Prepared data.

    pinned        result dict of earlier segments (obj_1): a run with any node in it skips its start window
    pin_station   the segment's boundary station (only used in messages, as in the original)
    flex_window   +/- seconds around the booked start
    fixed_runs    run names exempt from the start window (held fixed from an earlier pass)
    distance_offset  number -> allowance counter value at the first block (decomposition carry-over)
    """

    def __init__(self, runs, prep, valid_connections, flex_window=600, pinned=None, pin_station="98765",
                 fixed_runs=(), distance_offset=None):
        self.trains = [(int(n), int(d)) for n, d in runs]
        self.stations = prep.route
        self.blocks = prep.block_route
        self.halt_time = prep.stopping_time
        self.halt_time_new = prep.stopping_time_new
        self.travel_time = prep.min_travel_time
        self.start_time = prep.starting_time
        self.block_length = prep.block_length
        self.valid_lines = prep.valid_lines
        self.day_movement = prep.day_movement
        self.valid_connections = valid_connections
        self.flex_window = flex_window
        self.obj_1 = pinned
        self.border_station = pin_station
        self.fixed_runs = set(fixed_runs)
        self.distance_offset = dict(distance_offset or {})
        self.model = cp_model.CpModel()
        self.add_decision_variables()
        self.add_constraints()

    # ------------------------------------------------------------------ variables
    def add_decision_variables(self):
        m = self.model
        self.Choice_Connection = {}
        for train, day in self.trains:
            name = f"{train}_{day}"
            choice = self.Choice_Connection[name] = {}
            prev_block = None
            for station, block in zip(self.stations[train][:-1], self.blocks[train]):
                if prev_block is not None:
                    choice[(prev_block, station)] = self._choices(train, prev_block, station)
                prev_block = block
                choice[(station, block)] = self._choices(train, station, block)
            if prev_block is not None:
                last = self.stations[train][-1]
                choice[(prev_block, last)] = self._choices(train, prev_block, last)

        self.Entry_Timings, self.Exit_Timings, self.Line_Assigned = {}, {}, {}
        self.Interval, self.Duration = {}, {}
        for train, day in self.trains:
            name = f"{train}_{day}"
            entry = self.Entry_Timings[name] = {}
            exit_ = self.Exit_Timings[name] = {}
            line = self.Line_Assigned[name] = {}
            dur = self.Duration[name] = {}
            interval = self.Interval[name] = {}
            prev_block = None
            for station, block in zip(self.stations[train][:-1], self.blocks[train]):
                entry[station] = m.NewIntVar(0, HORIZON, f"Entry_Time_{name}_{station}")
                if prev_block is not None:
                    m.Add(exit_[prev_block] == entry[station])
                entry[block] = m.NewIntVar(0, HORIZON, f"Entry_Time_{name}_{block}")
                exit_[block] = m.NewIntVar(0, HORIZON, f"Exit_Time_{name}_{block}")
                exit_[station] = m.NewIntVar(0, HORIZON, f"Exit_Time_{name}_{station}")
                m.Add(exit_[station] == entry[block])
                prev_block = block
                line[station] = m.NewIntVar(1, MAX_LINE, f"Line_{name}_{station}")
                line[block] = m.NewIntVar(1, MAX_LINE, f"Line_{name}_{block}")
                dur[station] = m.NewIntVar(0, MAX_NODE_TIME, f"Duration_{name}_{station}")
                dur[block] = m.NewIntVar(0, MAX_NODE_TIME, f"Duration_{name}_{block}")
                interval[station] = m.NewIntervalVar(entry[station], dur[station], exit_[station], f"Interval_{name}_{station}")
                interval[block] = m.NewIntervalVar(entry[block], dur[block], exit_[block], f"Interval_{name}_{block}")
            last = self.stations[train][-1]
            entry[last] = m.NewIntVar(0, HORIZON, f"Entry_Time_{name}_{last}")
            exit_[last] = m.NewIntVar(0, HORIZON, f"Exit_Time_{name}_{last}")
            if prev_block is not None:
                m.Add(exit_[prev_block] == entry[last])
            line[last] = m.NewIntVar(1, MAX_LINE, f"Line_{name}_{last}")
            dur[last] = m.NewIntVar(0, MAX_NODE_TIME, f"Duration_{name}_{last}")
            interval[last] = m.NewIntervalVar(entry[last], dur[last], exit_[last], f"Interval_{name}_{last}")

    def _choices(self, train, a, b):
        return {i: self.model.NewBoolVar(f"Choice_{train}_{a}_{b}_{i}") for i in range(len(self.valid_connections[(a, b)]))}

    # ------------------------------------------------------------------ constraints
    def add_constraints(self):
        self._line_chain()
        self._minimum_times()
        self._start_window()
        self._no_overlap()
        self._pairwise_line_vars()

    def _pair_line(self, name, key, position):
        """Line at `position` (0 = first node, 1 = second) of the chosen pair for node pair `key`."""
        choice = self.Choice_Connection[name][key]
        pairs = self.valid_connections[key]
        return sum(pairs[j][position] * choice[j] for j in range(len(choice)))

    def _line_chain(self):
        """1. Exactly one allowed line pair per consecutive node pair, chained along the route."""
        m = self.model
        for train, day in self.trains:
            name = f"{train}_{day}"
            keys = list(self.Choice_Connection[name])
            nodes = list(self.Line_Assigned[name])
            for key in keys:
                self.valid_connections[key] = [(int(a), int(b)) for (a, b) in self.valid_connections[key]]
            for i, key in enumerate(keys):
                line_1 = m.NewIntVar(1, MAX_LINE, f"First_Line_Chosen_{name}_{i}")
                line_2 = m.NewIntVar(1, MAX_LINE, f"Second_Line_Chosen_{name}_{i}")
                line_3 = m.NewIntVar(1, MAX_LINE, f"Following_Line_Chosen_{name}_{i}")
                m.Add(sum(self.Choice_Connection[name][key].values()) == 1)
                m.Add(line_1 == self._pair_line(name, key, 0))
                m.Add(self.Line_Assigned[name][nodes[i]] == line_1)
                m.Add(line_2 == self._pair_line(name, key, 1))
                if i == len(keys) - 1:
                    m.Add(self.Line_Assigned[name][nodes[i + 1]] == line_2)
                else:
                    m.Add(line_3 == self._pair_line(name, keys[i + 1], 0))
                    m.Add(line_2 == line_3)

    def _minimum_times(self):
        """2. Stops last at least the required halt; blocks take the minimum running time plus allowances."""
        m = self.model
        for train, day in self.trains:
            name = f"{train}_{day}"
            counter = self.distance_offset.get(train, 0)
            entry, exit_, dur = self.Entry_Timings[name], self.Exit_Timings[name], self.Duration[name]
            nodes = list(entry)
            for i, node in enumerate(nodes):
                if i % 2 == 0:
                    halt = self.halt_time_new[train][node]
                    if i < len(nodes) - 1:
                        m.Add(entry[nodes[i + 1]] >= entry[node] + halt)
                    m.Add(exit_[node] >= entry[node] + halt)
                else:
                    allowance, counter = allowance_step(self.block_length[node], counter)
                    #Halt indicators: they only bound the booked dwell (<= HALT_UB) and enter the running-time
                    #constraint with coefficient 0, exactly as in the original model.
                    z_halt = m.NewBoolVar(f"Halt_Indicator_{name}_{nodes[i - 1]}")
                    z_halt_next = m.NewBoolVar(f"Halt_Indicator_{name}_{nodes[i + 1]}")
                    before, after = self.halt_time[train][nodes[i - 1]], self.halt_time[train][nodes[i + 1]]
                    if before >= HALT_UB:
                        log.warning("booked dwell of %s s is above the model's %s s halt bound", before, HALT_UB)
                    m.Add(before >= HALT_LB * z_halt)
                    m.Add(before <= HALT_UB * z_halt)
                    m.Add(after >= HALT_LB * z_halt_next)
                    m.Add(after <= HALT_UB * z_halt_next)
                    m.Add(entry[nodes[i + 1]] >= entry[node] + self.travel_time[train][node] + 0 * z_halt
                          + 0 * z_halt_next + 0 + allowance + allowance)
                m.Add(exit_[node] == entry[node] + dur[node])

    def _start_window(self):
        """3. A run starts within +/- flex_window of its booked start, unless an earlier segment decided one of its
        nodes here (then its pinned time is mid-route) or it is held fixed from an earlier pass."""
        m = self.model
        for train, day in self.trains:
            name = f"{train}_{day}"
            if self.obj_1 is not None and name in self.obj_1["Entry_Timings"]:
                decided = self.obj_1["Entry_Timings"][name]
                if any(node in decided for node in self.Entry_Timings[name]):
                    log.debug("start window not applied to %s (pinned near %s)", name, self.border_station)
                    continue
            if name in self.fixed_runs:
                continue
            origin = list(self.Entry_Timings[name])[0]
            booked = self.start_time[train] + 86400 * day
            m.Add(self.Entry_Timings[name][origin] >= booked - self.flex_window)
            m.Add(self.Entry_Timings[name][origin] <= booked + self.flex_window)

    def _no_overlap(self):
        """4. No two runs on one line of one station / block (A-B = B-A) at once, on the repeating week."""
        m = self.model
        self.Line_Present, self.Optional_Intervals = {}, {}
        for train, day in self.trains:
            name = f"{train}_{day}"
            self.Line_Present[name], self.Optional_Intervals[name] = {}, {}
            entry, exit_, dur = self.Entry_Timings[name], self.Exit_Timings[name], self.Duration[name]
            for node in entry:
                intervals = self.Optional_Intervals[name][node] = {}
                self.Line_Present[name][node] = {}
                for ind in range(7):
                    if self.day_movement[train][ind] != 1:
                        continue
                    for line in self.valid_lines[node]:
                        intervals.setdefault(line, [])
                        p = m.NewBoolVar(f"Present_{name}_{node}_{line}")
                        self.Line_Present[name][node][line] = p
                        m.Add(self.Line_Assigned[name][node] == line).OnlyEnforceIf(p)
                        m.Add(self.Line_Assigned[name][node] != line).OnlyEnforceIf(p.Not())
                        intervals[line].append(m.NewOptionalIntervalVar(
                            entry[node] + ind * 86400, dur[node], exit_[node] + ind * 86400, p,
                            f"Interval_{name}_{node}_{line}_{ind}"))
                        intervals[line].append(m.NewOptionalIntervalVar(
                            entry[node] + ind * 86400 + 604800, dur[node], exit_[node] + 604800 + ind * 86400, p,
                            f"Interval_Week_Up_{name}_{node}_{line}_{ind}"))
        per_resource = {}
        for name, nodes in self.Optional_Intervals.items():
            for node, by_line in nodes.items():
                for line, intervals in by_line.items():
                    per_resource.setdefault((canonical(node), line), []).extend(intervals)
        for intervals in per_resource.values():
            if len(intervals) > 1:
                m.AddNoOverlap(intervals)

    def _pairwise_line_vars(self):
        """5. Auxiliary line variables for every pair of runs at shared stations and blocks (original constraint 5;
        they repeat information already in the model)."""
        m = self.model
        self.LineVars = {}
        for train1, day1 in self.trains:
            name_1 = f"{train1}_{day1}"
            for train2, day2 in self.trains:
                name_2 = f"{train2}_{day2}"
                if name_1 <= name_2:
                    continue
                route1 = list(self.Choice_Connection[name_1])
                route2 = list(self.Choice_Connection[name_2])
                if not route1 or not route2:
                    continue
                station_1 = {route1[i][0]: route1[i] for i in range(len(route1)) if i % 2 == 0}
                station_1[route1[-1][1]] = route1[-1]
                blocks_1 = {route1[i][1]: route1[i] for i in range(len(route1)) if i % 2 == 0}
                station_2 = {route2[i][0]: route2[i] for i in range(len(route2)) if i % 2 == 0}
                station_2[route2[-1][1]] = route2[-1]
                blocks_2 = {route2[i][1]: route2[i] for i in range(len(route2)) if i % 2 == 0}
                common_stations = [s for s in station_1 if s in station_2]
                common_blocks = [b for b in blocks_1 if b in blocks_2 or "-".join(b.split("-")[::-1]) in blocks_2]
                last_1, last_2 = list(station_1)[-1], list(station_2)[-1]
                for station in common_stations:
                    line_1 = m.NewIntVar(1, MAX_LINE, f"line_{name_1}_{station}")
                    line_2 = m.NewIntVar(1, MAX_LINE, f"line_{name_1}_{station}")
                    self.LineVars[(name_1, station)] = line_1
                    self.LineVars[(name_2, station)] = line_2
                    m.Add(line_1 == self._pair_line(name_1, station_1[station], 1 if station == last_1 else 0))
                    m.Add(line_2 == self._pair_line(name_2, station_2[station], 1 if station == last_2 else 0))
                for block in common_blocks:
                    if not common_stations:
                        continue
                    block1 = block2 = block
                    s1 = list(station_2).index(common_stations[0])
                    s2 = list(station_2).index(common_stations[-1])
                    if s1 > s2:
                        block2 = "-".join(block.split("-")[::-1])
                    if s1 == s2 and block2 not in blocks_2:
                        block2 = "-".join(block.split("-")[::-1])
                    line_1 = m.NewIntVar(1, MAX_LINE, f"line_{name_1}_{block1}")
                    line_2 = m.NewIntVar(1, MAX_LINE, f"line_{name_1}_{block2}")
                    m.Add(line_1 == self._pair_line(name_1, blocks_1[block1], 1))
                    m.Add(line_2 == self._pair_line(name_2, blocks_2[block2], 1))
                    self.LineVars[(name_1, block1)] = line_1
                    self.LineVars[(name_2, block2)] = line_2


def connection_rules(prep, runs, schedule, connections):
    """Allowed line pairs per consecutive node pair, keyed (station, block) or (block, station).

    Starts from the station-side pairs of the preprocessing (DataLoader.modify_data_mip of the original) and then
    re-reads Line_Connections directly for every pair on the runs' routes (the original MIP_Heuristic re-check),
    including its super-block rules and the un-flipped last-station fallback where no direct rule exists."""
    rules = {}
    for station, by_block in prep.valid.items():
        for block, pairs in by_block.items():
            rules[(station, block) if station == block.split("-")[0] else (block, station)] = pairs

    super_first = schedule.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MAVCOABLCKSCTN"].to_dict()
    rows = {k: g for k, g in connections.groupby(["MAVSTTNCODE", "MAVBLCKSCTN"], sort=False)}
    block_lines = {b: g["MANBSLINENUMB"].unique().tolist() for b, g in connections.groupby("MAVBLCKSCTN", sort=False)}
    none = connections.iloc[0:0]

    def at(station, block):
        return rows.get((station, block), none)

    for train, _ in runs:
        stations, blocks = prep.route[train], prep.block_route[train]
        route = []
        for i in range(len(stations) - 1):
            route += [stations[i], blocks[i]]
        route.append(stations[-1])
        for i in range(len(route) - 1):
            if i % 2 == 0:
                station, block = route[i], route[i + 1]
                sup = super_first[block]
                if block == sup:
                    r = at(station, block)
                    lis = list(zip(r["MANSTTNLINENUMB"].to_list(), r["MANBSLINENUMB"].to_list()))
                    if lis:
                        rules[(station, block)] = lis
                else:
                    if station == sup.split("-")[0]:
                        r = at(station, sup)
                        lis = list(zip(r["MANSTTNLINENUMB"].to_list(), r["MANBSLINENUMB"].to_list()))
                    else:
                        lis = [(x, x) for x in block_lines.get(sup, [])]
                    rules[(station, block)] = lis
            else:
                block, station = route[i], route[i + 1]
                sup = super_first[block]
                if block == sup:
                    r = at(station, block)
                    lis = list(zip(r["MANBSLINENUMB"].to_list(), r["MANSTTNLINENUMB"].to_list()))
                    if lis:
                        rules[(block, station)] = lis
                else:
                    if station == sup.split("-")[1]:
                        r = at(station, sup)
                        lis = [(y, x) for (x, y) in zip(r["MANSTTNLINENUMB"].to_list(), r["MANBSLINENUMB"].to_list())]
                    else:
                        lis = [(x, x) for x in block_lines.get(sup, [])]
                    rules[(block, station)] = lis
    return rules
