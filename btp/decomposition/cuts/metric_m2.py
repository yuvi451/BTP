"""M2: congestion on block lines, trains per line.

Congestion of a block (both directions together) = distinct trains on it / lines that exist on it (day_weighted: a
train counts d/7). The load of a trunk station is the blocks that start there; a cut at a station is charged the
congestion of the trunk block that follows it. Parameters as in metric_m1.
"""
from btp.decomposition.cuts.common import metric_cuts, segments_from_cuts

DEFAULTS = {"threshold": 7.0, "n_segments": 0, "rule": "greedy", "slack": 1.25, "day_weighted": False}


def cut(ctx, params):
    series = ctx.block_metric(day_weighted=params["day_weighted"])
    load, cost = ctx.block_arrays(series)
    return segments_from_cuts(ctx, metric_cuts(ctx, load, cost, params))
