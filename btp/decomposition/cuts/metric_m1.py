"""M1: congestion on stations, trains per line.

Congestion of a station = distinct trains there / lines that exist there (day_weighted: a train running d days a week
counts d/7). A segment's load is the sum over its stations; a segment is closed when its load would exceed threshold x
the median station load (or give n_segments). rule 'valley' moves the boundaries to the quietest stations. See
metric_cuts in common.py and docs/DECOMPOSITION_STRATEGIES.md.
"""
from btp.decomposition.cuts.common import metric_cuts, segments_from_cuts

DEFAULTS = {"threshold": 7.0, "n_segments": 0, "rule": "greedy", "slack": 1.25, "day_weighted": False}


def cut(ctx, params):
    series = ctx.station_metric("trains_per_line", day_weighted=params["day_weighted"])
    load, cost = ctx.station_arrays(series)
    return segments_from_cuts(ctx, metric_cuts(ctx, load, cost, params))
