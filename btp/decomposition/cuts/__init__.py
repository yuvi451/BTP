"""Cuts: one module per way of cutting the corridor into segments, discovered automatically.

The contract (docs/ADDING_A_CUT_OR_SCHEME.md):

    DEFAULTS = {...}                          # optional: parameters and their default values
    def cut(ctx, params) -> list              # required: the segments, each a list of station codes

`ctx` is a btp.decomposition.cuts.context.CutContext (the instance's data, the corridor's trunk, the trains at every
station, congestion tables); `params` is DEFAULTS updated with the values from the config. The returned segments
follow the segment-file convention: in trunk order, the first station of segment k+1 is also in segment k (the shared
boundary station), spur stations sit in the segment of the trunk station they hang off. validate_segments() checks it
for every cut, so a new cut cannot silently break the pipeline. Modules whose name starts with "_" are ignored.
"""
from btp import plugins

HELPERS = ("context", "common")          # modules of this package that are not cuts


def available():
    """Names of every cut module in this package."""
    return plugins.available(__name__, HELPERS)


def resolve(name, overrides=None):
    """(module, params): DEFAULTS of the cut module updated with `overrides` (unknown keys are an error)."""
    module = plugins.load(__name__, name, "cut", HELPERS)
    return module, plugins.with_defaults(module, overrides, f"cut '{name}'")


def validate_segments(segments, stations):
    """Raise ValueError unless `segments` is a valid cut of `stations`: non-empty, every station covered, no unknown
    station, at least two stations per segment (a block), and each segment starting at a station of the previous one."""
    if not segments:
        raise ValueError("the cut returned no segments")
    seen = set()
    for k, seg in enumerate(segments):
        if len(seg) < 2 and len(segments) > 1:
            raise ValueError(f"segment {k} has {len(seg)} station(s); a segment needs at least one block (2 stations)")
        if len(set(seg)) != len(seg):
            raise ValueError(f"segment {k} lists a station twice")
        if k > 0 and seg[0] not in segments[k - 1]:
            raise ValueError(f"segment {k} starts at {seg[0]}, which is not in segment {k - 1} (neighbours must share "
                             "their boundary station)")
        seen |= set(seg)
    missing, unknown = set(stations) - seen, seen - set(stations)
    if missing:
        raise ValueError(f"{len(missing)} station(s) of the instance are in no segment, e.g. {sorted(missing)[:3]}")
    if unknown:
        raise ValueError(f"{len(unknown)} station(s) are not in the instance, e.g. {sorted(unknown)[:3]}")
