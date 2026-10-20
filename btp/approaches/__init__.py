"""Approaches: one module per approach, discovered automatically.

The contract (see docs/ADDING_AN_APPROACH.md):

    DEFAULTS = {...}                                   # optional: parameters and their default values
    def solve(instance, params) -> Solution: ...       # required

`instance` is a btp.pipeline.instances.Instance (data, stations and trains in scope, segments, shared solver
settings); `params` is DEFAULTS updated with the config's values. Modules whose name starts with "_" are ignored.
"""
import importlib
import pkgutil
from dataclasses import dataclass, field

import pandas as pd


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
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if not m.name.startswith("_"))


def load(module_name):
    """Import an approach module and check it has solve()."""
    if module_name not in available():
        raise KeyError(f"no approach module '{module_name}' in btp/approaches (have: {', '.join(available())})")
    module = importlib.import_module(f"{__name__}.{module_name}")
    if not callable(getattr(module, "solve", None)):
        raise TypeError(f"btp/approaches/{module_name}.py must define solve(instance, params)")
    return module


def resolve(name, variants=None):
    """(module, params) for an approach name: a module name, or a variant from the config's [approaches.<name>]
    table ({'module': ..., other keys = parameters})."""
    spec = dict((variants or {}).get(name, {}))
    module = load(spec.pop("module", name))
    params = dict(getattr(module, "DEFAULTS", {}))
    unknown = set(spec) - set(params)
    if unknown and params:
        raise KeyError(f"approach '{name}': unknown parameter(s) {sorted(unknown)}; {module.__name__} takes {sorted(params)}")
    params.update(spec)
    return module, params
