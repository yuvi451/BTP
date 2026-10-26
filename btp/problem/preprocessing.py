"""Per-train dictionaries and allowed line pairs the CP-SAT model is built from.

Where a table has several rows for one key, the first row wins. The no-overlap rule covers every line a
connection pair names at a node, not only lines 1..N of its line count (widen_valid_lines).
"""
import logging
from dataclasses import dataclass, field

import pandas as pd

from btp.problem.rules import required_halt

log = logging.getLogger(__name__)


@dataclass
class Prepared:
    trains: list = field(default_factory=list)            # train numbers, in the order the model was given
    route: dict = field(default_factory=dict)             # number -> stations in route order
    block_route: dict = field(default_factory=dict)       # number -> blocks (unique, last dropped)
    starting_time: dict = field(default_factory=dict)     # number -> first MANWTTARVL
    min_halt: dict = field(default_factory=dict)          # number -> {station: required halt}
    min_run: dict = field(default_factory=dict)           # number -> {block: MANRUNTIME}
    block_length: dict = field(default_factory=dict)      # block -> length (km)
    super_block_section: dict = field(default_factory=dict)  # block -> super block (first train to name it wins)
    valid: dict = field(default_factory=dict)             # station -> {block: [(line, line)]}
    valid_lines: dict = field(default_factory=dict)       # node -> lines the no-overlap rule covers
    day_movement: dict = field(default_factory=dict)      # number -> [7 x 0/1]


def prepare(runs: list, schedule: pd.DataFrame, selection, data) -> Prepared:
    """Build the model's dictionaries for `runs` [(number, day)] from a schedule slice.

    runs        the model's runs, in model order; trains the filter did not keep are left out
    schedule    the slice: schedule rows at the stations being solved
    selection   select_trains() of the same slice
    data        ProblemData (master, station lines, connections, blocks, block lines)
    """
    p = Prepared()
    kept = {number for number, _ in selection.runs}
    p.trains = [number for number, _ in runs if number in kept]

    by_train = {t: g for t, g in schedule.groupby("MAVTRAINNUMBER", sort=False)}
    first_days = data.master.drop_duplicates("MAVTRAINNUMBER").set_index("MAVTRAINNUMBER")["MAVDAYSOFSRVC"]
    blocks = data.blocks.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")
    section_length = blocks["MANINTRDIST"].to_dict()
    line_count = blocks["MANNUMBLINES"].to_dict()
    line_length = data.block_lines.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANLINELENGTH"].to_dict()
    groups = dict(tuple(data.connections.groupby(["MAVSTTNCODE", "MAVBLCKSCTN"], sort=False)))
    lines_at = lambda key: groups.get(key, data.connections.iloc[0:0])     # rows of one (station, block), file order
    station_line_count = data.station_lines.groupby("MAVSTTNCODE")["MAVLINENUMB"].nunique()

    for train in p.trains:
        _per_train(p, train, by_train[train], first_days, section_length, line_length, selection)
    for train in p.trains:
        _lines_and_connections(p, train, line_count, station_line_count, lines_at)
    widen_valid_lines(p)
    return p


def whole_seconds(value, what: str, train) -> int:
    """A time as an int (CP-SAT takes integers only): integral floats are converted, anything else is an error."""
    if pd.isna(value) or float(value) != int(float(value)):
        raise ValueError(f"{what} of train {train} is blank or not a whole number of seconds")
    return int(value)


def _per_train(p, train, rows, first_days, section_length, line_length, selection):
    days = first_days[str(train)].split(",")
    p.day_movement[train] = [1 if int(days[i]) == 1 else 0 for i in range(7)]
    p.route[train] = rows["MAVSTTNCODE"].to_list()
    p.block_route[train] = rows["MAVBLCKSCTN"].unique()[:-1]
    p.starting_time[train] = whole_seconds(selection.start_time[train], "MANWTTARVL", train)
    halts = {i: whole_seconds(j, "MANCSTPGTIME", train) for i, j in zip(p.route[train], rows["MANCSTPGTIME"].values)}
    for station, rev, crew, loco in zip(list(halts), rows["MACRVSLSTTN"].to_list(), rows["MACCREWCHNG"].to_list(),
                                        rows["MACLOCOCHANGE"].to_list()):
        halts[station] = required_halt(halts[station], rev, crew, loco)
    p.min_halt[train] = halts

    first_row = rows.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")
    runtime, coa = first_row["MANRUNTIME"].to_dict(), first_row["MAVCOABLCKSCTN"].to_dict()
    p.min_run[train] = {}
    for block in p.block_route[train]:
        p.block_length[block] = _length(block, section_length, line_length)
        p.min_run[train][block] = whole_seconds(runtime[block], "MANRUNTIME", train)
    for block in p.block_route[train]:
        if not pd.isna(block) and block not in p.super_block_section:
            p.super_block_section[block] = coa[block]


def _length(block, section_length, line_length):
    """Blocksctn MANINTRDIST, else Blocksctn_Line MANLINELENGTH, else 0; a blank length counts as 0."""
    value = section_length[block] if block in section_length else line_length.get(block, 0)
    return 0 if pd.isna(value) else value


def _lines_and_connections(p, train, line_count, station_line_count, lines_at):
    for block in p.block_route[train]:
        if pd.isna(block) or block in p.valid_lines:
            continue
        sup = p.super_block_section[block]
        if pd.isna(line_count.get(sup)):
            raise ValueError(f"no usable line count (Blocksctn MANNUMBLINES) for super block {sup} of block {block}")
        p.valid_lines[block] = [line + 1 for line in range(int(line_count[sup]))]
    for station in p.route[train]:
        if station not in p.valid_lines:
            p.valid_lines[station] = [line + 1 for line in range(int(station_line_count.get(station, 0)))]

    route = list(zip(p.route[train][:-1], p.block_route[train]))
    valid = p.valid
    prev_block = None
    for station, block in route:
        valid.setdefault(station, {})
        sup = p.super_block_section[block]
        first = sup.split("-")[0]
        if block not in valid[station]:
            if sup == block or station == first:
                valid[station][block] = _pairs(lines_at((first, sup)))
            else:                                                # station inside a combined section
                valid[station][block] = _same_line(lines_at((first, sup)))
        if prev_block is not None and prev_block not in valid[station]:
            psup = p.super_block_section[prev_block]
            if psup == prev_block:
                rows = lines_at((psup.split("-")[1], psup))
                valid[station][prev_block] = list(zip(rows["MANSTTNLINENUMB"], rows["MANBSLINENUMB"]))
            elif station == psup.split("-")[1]:
                valid[station][prev_block] = _pairs(lines_at((station, psup)))
            else:
                valid[station][prev_block] = _same_line(lines_at((psup.split("-")[0], psup)))
        prev_block = block
    if route:
        #The last station keeps the pairs of the last block's FIRST station, un-flipped (the model's fallback).
        last_station, last_block = p.route[train][-1], route[-1][1]
        sup = p.super_block_section[last_block]
        valid.setdefault(last_station, {})[last_block] = _pairs(lines_at((sup.split("-")[0], sup)))


def _pairs(rows):
    return [(int(a), int(b)) for a, b in zip(rows["MANSTTNLINENUMB"], rows["MANBSLINENUMB"])]


def _same_line(rows):
    return [(int(x), int(x)) for x in rows["MANBSLINENUMB"].unique()]


def widen_valid_lines(p: Prepared) -> None:
    """valid_lines[node] starts as 1..N (N = the node's line count), but lines are numbered above N at some nodes
    and the solver may choose any line a connection pair names; add those lines so the no-overlap rule covers
    every line a run can be on."""
    extra = {}
    for station, blocks_of in p.valid.items():
        for block, pairs in blocks_of.items():
            for pair in pairs:
                try:
                    station_line, block_line = int(pair[0]), int(pair[1])
                except (TypeError, ValueError):
                    continue
                extra.setdefault(station, set()).add(station_line)
                extra.setdefault(block, set()).add(block_line)
    widened = 0
    for node, lines in extra.items():
        if node in p.valid_lines:
            merged = sorted(set(p.valid_lines[node]) | lines)
            if merged != list(p.valid_lines[node]):
                widened += 1
                p.valid_lines[node] = merged
    log.info("no-overlap lines widened at %d nodes", widened)


def connection_rules(prep, runs, schedule, connections):
    """Allowed line pairs per consecutive node pair, keyed (station, block) or (block, station).

    Starts from the station-side pairs of prepare() and then re-reads Line_Connections directly for every pair on
    the runs' routes, including the super-block rules and the un-flipped last-station fallback where no direct
    rule exists."""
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
