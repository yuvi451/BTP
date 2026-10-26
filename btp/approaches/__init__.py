"""Approaches: one module per approach, discovered automatically.

The contract (see docs/ADDING_AN_APPROACH.md):

    DEFAULTS = {...}                                   # optional: parameters and their default values
    def solve(instance, params) -> Solution: ...       # required

`instance` is a btp.pipeline.instances.Instance (data, stations and trains in scope, segments, shared solver
settings); `params` is DEFAULTS updated with the config's values. Modules whose name starts with "_" are ignored.
"""
from dataclasses import dataclass, field

import pandas as pd

from btp import plugins


class NotApplicable(Exception):
    """Raise from solve() when the approach does not apply to this kind of instance (e.g. a decomposition on an
    instance without segments); the run records 'n/a' instead of a failure."""


@dataclass
class Solution:
    """What an approach returns.

    timetable  one row per (run, node): Train ('<number>_0'), Node, Entry_Time, Exit_Time, Line_Assigned
               (extra columns such as Segment / Direction are kept but not used for scoring)
    info       anything the approach wants to report (solver statuses, best_bound, merges, ...). It is stored
               but never trusted: feasibility and objective are recomputed by btp.pipeline.metrics.
               A 'best_bound' entry is used for the gap only when the approach solved the instance as one model.
    """
    timetable: pd.DataFrame
    info: dict = field(default_factory=dict)


def available():
    """Names of every approach module in this package."""
    return plugins.available(__name__)


def resolve(name, variants=None):
    """(module, params) for an approach name: a module name, or a variant from the config's [approaches.<name>]
    table ({'module': ..., other keys = parameters})."""
    spec = dict((variants or {}).get(name, {}))
    module = plugins.load(__name__, spec.pop("module", name), "solve")
    return module, plugins.with_defaults(module, spec, f"approach '{name}'")
