"""
Lookahead on line (track) choices.

A segment only sees its own part of a train's route, so it can pick a line at a handoff station that dead-ends a
couple of blocks later, in the NEXT segment (the one-block overlap only guarantees the line is valid on both sides
of the handoff station). This module works out, from Line_Connections alone and per train, which lines at each node
of the train's route (within the whole range being solved) can still be completed along the rest of the route and
were reachable from its start. Forbidding every other line in every segment removes the dead ends up front.

The connection rules are the model's: for each consecutive (station, block) or (block, station) pair, the allowed
(line at first node, line at second node) pairs, including its super-block handling. A line is kept at a node if it
lies on at least one complete chain of allowed pairs from the train's first node to its last in the range.

Reads data through config.py only.
"""
import pandas as pd

from config import LINE_CONNECTIONS_PATH


def _allowed(a, b, super_of, pairs, blines):
    """Allowed (line at a, line at b) for consecutive nodes a, b; None if no rule is found."""
    station_first = "-" not in a
    station, block = (a, b) if station_first else (b, a)
    sup = super_of.get(block, block)
    got = None
    if block == sup:
        base = pairs.get((station, block))
        if base:
            got = list(base) if station_first else [(y, x) for (x, y) in base]
        else:
            #No rule for this station and block. The model then keeps the pairs it prepared from the block's FIRST
            #station, in station-then-block order, and reads them as given in either direction (no flip). That
            #is what happens at a route's last station, so it is reproduced here exactly.
            fallback = pairs.get((sup.split("-")[0], sup))
            if fallback:
                got = list(fallback)
    else:
        ends = sup.split("-")
        if station_first:
            got = pairs.get((station, sup)) if station == ends[0] else [(x, x) for x in blines.get(sup, [])]
        else:
            if len(ends) > 1 and station == ends[1]:
                got = [(y, x) for (x, y) in pairs.get((station, sup), [])]
            else:
                got = [(x, x) for x in blines.get(sup, [])]
    return set(got) if got else None


def build_line_domains(schedule, stations):
    """schedule: full schedule DataFrame; stations: stations of the range being solved.
    Returns ({train number: {node: (allowed line set, previous node, next node)}} holding only nodes where something
    is forbidden, stats). The set applies only where a segment's route has the same neighbours of the node."""
    lc = pd.read_csv(LINE_CONNECTIONS_PATH, low_memory=False,
                     usecols=["MAVSTTNCODE", "MAVBLCKSCTN", "MANSTTNLINENUMB", "MANBSLINENUMB"]).dropna()
    pairs = {}
    for (s, b), g in lc.groupby(["MAVSTTNCODE", "MAVBLCKSCTN"], sort=False):
        pairs[(s, b)] = sorted(set(zip(g["MANSTTNLINENUMB"].astype(int), g["MANBSLINENUMB"].astype(int))))
    blines = {b: sorted(set(g["MANBSLINENUMB"].astype(int))) for b, g in lc.groupby("MAVBLCKSCTN", sort=False)}
    sched_blocks = schedule.dropna(subset=["MAVBLCKSCTN"]).drop_duplicates("MAVBLCKSCTN")
    super_of = dict(zip(sched_blocks["MAVBLCKSCTN"], sched_blocks["MAVCOABLCKSCTN"]))

    rows = schedule[schedule["MAVSTTNCODE"].isin(stations)]
    domains, stats = {}, {"trains": 0, "trains_restricted": 0, "nodes_restricted": 0, "skipped_no_rule": 0,
                          "skipped_no_chain": 0}
    for number, g in rows.groupby("MAVTRAINNUMBER", sort=False):
        stats["trains"] += 1
        sts = g["MAVSTTNCODE"].tolist()
        bls = list(g["MAVBLCKSCTN"].unique()[:-1])
        if len(bls) != len(sts) - 1:
            stats["skipped_no_rule"] += 1
            continue
        nodes = []
        for i, b in enumerate(bls):
            nodes += [sts[i], b]
        nodes.append(sts[-1])
        if len(set(nodes)) != len(nodes):
            stats["skipped_repeated_node"] = stats.get("skipped_repeated_node", 0) + 1
            continue
        steps = [_allowed(nodes[i], nodes[i + 1], super_of, pairs, blines) for i in range(len(nodes) - 1)]
        if not steps or any(s is None for s in steps):
            stats["skipped_no_rule"] += 1
            continue
        n = len(nodes)
        fwd = [None] * n
        fwd[0] = {a for a, _ in steps[0]}
        for i in range(n - 1):
            fwd[i + 1] = {b for (a, b) in steps[i] if a in fwd[i]}
        bwd = [None] * n
        bwd[n - 1] = {b for _, b in steps[-1]}
        for i in range(n - 2, -1, -1):
            bwd[i] = {a for (a, b) in steps[i] if b in bwd[i + 1]}
        keep = [fwd[i] & bwd[i] for i in range(n)]
        if any(not k for k in keep):
            stats["skipped_no_chain"] += 1          # no complete chain exists at all: leave this train unrestricted
            continue
        universe = [{a for a, _ in steps[i]} for i in range(n - 1)] + [{b for _, b in steps[-1]}]
        #Each set is only valid where the node has the same neighbours as in this whole-range route; a segment
        #whose route skips stations outside it sees different neighbours, so the neighbours are stored too.
        restricted = {nodes[i]: (keep[i], nodes[i - 1] if i > 0 else None, nodes[i + 1] if i < n - 1 else None)
                      for i in range(n) if keep[i] != universe[i]}
        if restricted:
            domains[int(number)] = restricted
            stats["trains_restricted"] += 1
            stats["nodes_restricted"] += len(restricted)
    return domains, stats
