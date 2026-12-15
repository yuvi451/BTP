"""M3: train weights on stations by the kind of visit: passing, stopping, or starting / ending there.

Load of a station = sum over its trains of the weight of the visit (weights = [pass, stop, terminal], default 1, 2, 3;
'terminal' = the first or last station of the train's whole route, 'stop' = a required halt > 0), divided by the lines
that exist there (day_weighted: each weight times d/7). weighting = 'occupation' uses instead the time a visit holds a
line, (required halt + delta) s, weighted d/7 and divided by lines x 86400 (the UIC 406 idea); frequency = false
counts every train once instead of d/7. Threshold, n_segments,
rule and slack as in metric_m1.
"""
from btp.decomposition.cuts.common import metric_cuts, segments_from_cuts

DEFAULTS = {"threshold": 7.0, "n_segments": 0, "rule": "greedy", "slack": 1.25, "day_weighted": False,
            "weighting": "type", "weights": [1, 2, 3], "delta": 60, "frequency": True}


def cut(ctx, params):
    if params["weighting"] == "type":
        series = ctx.station_metric("type_weights", day_weighted=params["day_weighted"], weights=params["weights"])
    elif params["weighting"] == "occupation":
        series = ctx.station_metric("occupation", delta=params["delta"], frequency=params["frequency"])
    else:
        raise ValueError(f"metric_m3: unknown weighting '{params['weighting']}' (type, occupation)")
    load, cost = ctx.station_arrays(series)
    return segments_from_cuts(ctx, metric_cuts(ctx, load, cost, params))
