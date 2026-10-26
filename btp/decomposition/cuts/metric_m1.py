"""M1: cut by trains per line at the stations.

Congestion of a station = distinct trains there / lines that exist there (day_weighted: a train counts d/7).
A segment's load is the sum over its stations. Give either n_segments (the budget is chosen so the walk needs at most
that many segments) or an explicit budget in the metric's unit. rule 'greedy' balances the segment loads; rule
'valley' puts the cuts at the quietest stations while no segment exceeds slack x the balanced budget.
"""
from btp.decomposition.cuts.common import metric_cuts, segments_from_cuts

DEFAULTS = {"n_segments": 60, "budget": 0, "rule": "greedy", "slack": 1.25, "day_weighted": False}


def cut(ctx, params):
    series = ctx.station_metric("trains_per_line", day_weighted=params["day_weighted"])
    load, cost = ctx.station_arrays(series)
    return segments_from_cuts(ctx, metric_cuts(ctx, load, cost, params))
