"""Lookahead on line choices.

A segment sees only its part of a train's route, so it may pick a line at a handoff station that dead-ends a few
blocks later in the next segment. Per train, keep at each node only the lines that lie on a complete chain of
allowed (line, line) pairs over its whole route in the range (reachable from the start AND completable to the
end); the pair rules are the model's own, including its un-flipped last-station fallback.
"""
from btp.decomposition.assignment import route_blocks
from btp.problem.rules import allowed_pairs, connection_tables, super_blocks


def build_line_domains(schedule, stations, connections):
    """Returns ({train number: {node: (allowed lines, previous node, next node)}}, stats). Only nodes where
    something is forbidden are listed; a set applies only where a segment's route has the same neighbours."""
    pairs, blines = connection_tables(connections)
    super_of = super_blocks(schedule)
    memo = {}
    rows = schedule[schedule["MAVSTTNCODE"].isin(stations)]
    domains = {}
    stats = {"trains": 0, "trains_restricted": 0, "nodes_restricted": 0, "skipped_no_rule": 0, "skipped_no_chain": 0}
    for number, g in rows.groupby("MAVTRAINNUMBER", sort=False):
        stats["trains"] += 1
        sts = g["MAVSTTNCODE"].tolist()
        bls = route_blocks(g)
        if len(bls) != len(sts) - 1:
            stats["skipped_no_rule"] += 1
            continue
        nodes = [x for i, b in enumerate(bls) for x in (sts[i], b)] + [sts[-1]]
        if len(set(nodes)) != len(nodes):
            stats["skipped_repeated_node"] = stats.get("skipped_repeated_node", 0) + 1
            continue
        steps = [allowed_pairs(nodes[i], nodes[i + 1], super_of, pairs, blines, memo, model_fallback=True)
                 for i in range(len(nodes) - 1)]
        if not steps or any(s is None for s in steps):
            stats["skipped_no_rule"] += 1
            continue
        keep = _complete_chains(steps)
        if any(not k for k in keep):
            stats["skipped_no_chain"] += 1          # no complete chain at all: leave the train unrestricted
            continue
        n = len(nodes)
        universe = [{a for a, _ in steps[i]} for i in range(n - 1)] + [{b for _, b in steps[-1]}]
        restricted = {nodes[i]: (keep[i], nodes[i - 1] if i > 0 else None, nodes[i + 1] if i < n - 1 else None)
                      for i in range(n) if keep[i] != universe[i]}
        if restricted:
            domains[int(number)] = restricted
            stats["trains_restricted"] += 1
            stats["nodes_restricted"] += len(restricted)
    return domains, stats


def _complete_chains(steps):
    """Per node, the lines reachable from the first node (forward) and completable to the last (backward)."""
    n = len(steps) + 1
    forward = [None] * n
    forward[0] = {a for a, _ in steps[0]}
    for i in range(n - 1):
        forward[i + 1] = {b for (a, b) in steps[i] if a in forward[i]}
    backward = [None] * n
    backward[n - 1] = {b for _, b in steps[-1]}
    for i in range(n - 2, -1, -1):
        backward[i] = {a for (a, b) in steps[i] if b in backward[i + 1]}
    return [forward[i] & backward[i] for i in range(n)]
