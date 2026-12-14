"""Junctions: cut at the junctions of the trunk (stations with more than two physical blocks).

On this corridor there are few junctions, so the stretches between them are far too big to solve; max_trains > 0
therefore splits every stretch that touches more than that many distinct trains (a greedy walk in trunk order).
"""
from btp.decomposition.cuts.common import clean, segments_from_cuts, split_by_distinct_trains

DEFAULTS = {"max_trains": 0}


def cut(ctx, params):
    cuts = clean(ctx.junction_positions(), len(ctx.trunk))
    if params["max_trains"]:
        cuts = split_by_distinct_trains(ctx, cuts, int(params["max_trains"]))
    return segments_from_cuts(ctx, cuts)
