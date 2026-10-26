"""M3: cut by weighted trains, the weight being the time a train occupies the station (UIC 406 idea).

Occupation of a station = sum over its trains of (d/7) * (required halt + delta) seconds, divided by
(lines * 86400): the share of an average day that its lines are occupied. A passing train weighs only delta (the
clearance time), a stopping, starting or ending train its halt plus delta. Parameters as in metric_m1, plus delta.
"""
from btp.decomposition.cuts.common import metric_cuts, segments_from_cuts

DEFAULTS = {"n_segments": 60, "budget": 0, "rule": "greedy", "slack": 1.25, "delta": 60}


def cut(ctx, params):
    series = ctx.station_metric("occupation", delta=params["delta"])
    load, cost = ctx.station_arrays(series)
    return segments_from_cuts(ctx, metric_cuts(ctx, load, cost, params))
