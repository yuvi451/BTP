"""The cut in use: RMCP-style, a segment grows along the trunk until it touches `budget` distinct trains.

On an instance that already comes with segments (a segment file) it returns those unchanged, which is how the
251-segment cut of experiments/segments_251.csv is used; set use_instance = false to cut again at `budget`.
"""
from btp.decomposition.segments import build_segments

DEFAULTS = {"budget": 100, "use_instance": True}


def cut(ctx, params):
    if params["use_instance"] and ctx.instance.segments is not None:
        return [list(seg) for seg in ctx.instance.segments]
    segments = build_segments(ctx.trunk, ctx.spurs, ctx.train_count, ctx.junctions, params["budget"], ctx.station_trains,
                              adjacency=ctx.adjacency)
    return [seg["stations"] for seg in segments]
