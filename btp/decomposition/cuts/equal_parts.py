"""Basic division: the trunk cut into `parts` stretches with (as nearly as possible) the same number of stations.

No metric and no threshold: the baseline the congestion cuts are compared against (6 to 8 parts were asked for).
"""
from btp.decomposition.cuts.common import segments_from_cuts

DEFAULTS = {"parts": 7}


def cut(ctx, params):
    n = len(ctx.trunk)
    return segments_from_cuts(ctx, [round(n * i / params["parts"]) for i in range(1, int(params["parts"]))])
