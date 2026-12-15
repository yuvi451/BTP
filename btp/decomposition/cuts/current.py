"""The cut in use: RMCP-style, a segment grows along the trunk until it touches `budget` distinct trains.

On an instance that already comes with segments (a segment file) it returns those unchanged, which is how the
251-segment cut of experiments/segments_251.csv is used; set use_instance = false to cut again at `budget`.
n_segments (> 0, with use_instance = false): instead of a budget, the smallest budget (distinct trains per segment)
for which the walk needs at most that many segments; the count actually obtained is reported by the run.
"""
import logging

from btp.decomposition.segments import build_segments

log = logging.getLogger(__name__)

DEFAULTS = {"budget": 100, "use_instance": True, "n_segments": 0}


def cut(ctx, params):
    if params["use_instance"] and ctx.instance.segments is not None:
        return [list(seg) for seg in ctx.instance.segments]

    def build(budget):
        return build_segments(ctx.trunk, ctx.spurs, ctx.train_count, ctx.junctions, budget, ctx.station_trains,
                              adjacency=ctx.adjacency)

    if int(params["n_segments"]) > 0:
        wanted = int(params["n_segments"])
        lo, hi = 1, max(2, len(set().union(*ctx.station_trains.values())))
        while lo < hi:                       # smallest budget whose walk needs at most `wanted` segments
            mid = (lo + hi) // 2
            if len(build(mid)) <= wanted:
                hi = mid
            else:
                lo = mid + 1
        segments = build(hi)
        log.info("current cut for %d segments: budget %d distinct trains gives %d segments", wanted, hi, len(segments))
    else:
        segments = build(params["budget"])
    return [seg["stations"] for seg in segments]
