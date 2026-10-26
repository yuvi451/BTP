"""Template for a new cut: copy this file to btp/decomposition/cuts/<name>.py and change cut().

Use it from the config (experiments/config.toml), for example
    [approaches.single_mycut_timed]
    module = "segmented"
    cut = "<name>"
    cut_params = { example_parameter = 5 }
    scheme = "single_pass"
    mode = "timed"
See docs/ADDING_A_CUT_OR_SCHEME.md.
"""
from btp.decomposition.cuts.common import clean, segments_from_cuts

DEFAULTS = {"example_parameter": 5}      # every parameter the config may set, with its default


def cut(ctx, params):
    """Return the segments: a list of station lists in trunk order (see btp/decomposition/cuts/__init__.py).

    What ctx offers: ctx.trunk (stations in order), ctx.spurs, ctx.junctions, ctx.station_trains (station -> trains),
    ctx.station_metric(...) / ctx.block_metric(...) congestion tables, ctx.station_arrays(...) / ctx.block_arrays(...)
    to put them along the trunk, ctx.trains_at(i), ctx.instance, ctx.data.
    Easiest: decide cut positions p (trunk indices, 1..n-2; the station at p is shared by two segments) and call
    segments_from_cuts(ctx, positions)."""
    n = len(ctx.trunk)
    step = max(2, n // params["example_parameter"])
    return segments_from_cuts(ctx, clean(range(step, n - 1, step), n))     # example: equal-length segments
