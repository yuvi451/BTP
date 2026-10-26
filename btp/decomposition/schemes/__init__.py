"""Schemes: how a cut is solved. One module per scheme, discovered automatically.

The contract (docs/ADDING_A_CUT_OR_SCHEME.md):

    ALL_FORWARD = False                       # True: every train is treated as running with the sweep (one pass)
    DEFAULTS = {...}                          # optional parameters
    def run(instance, params) -> Solution     # required

`instance` is a btp.pipeline.instances.Instance that already carries the cut (segments, extended, start, end) and the
train assignment built with `ALL_FORWARD`; `params` is DEFAULTS updated from the config, plus 'tag' (state folder
name or None). Modules whose name starts with "_" are ignored.
"""
import importlib
import pkgutil


def available():
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if not m.name.startswith("_"))


def load(name):
    if name not in available():
        raise KeyError(f"no scheme module '{name}' in btp/decomposition/schemes (have: {', '.join(available())})")
    module = importlib.import_module(f"{__name__}.{name}")
    if not callable(getattr(module, "run", None)):
        raise TypeError(f"btp/decomposition/schemes/{name}.py must define run(instance, params)")
    return module


def resolve(name, overrides=None):
    """(module, params): DEFAULTS updated with `overrides` ('tag' is always allowed)."""
    module = load(name)
    params = dict(getattr(module, "DEFAULTS", {}))
    unknown = set(overrides or {}) - set(params)
    if unknown:
        raise KeyError(f"scheme '{name}': unknown parameter(s) {sorted(unknown)}; it takes {sorted(params)}")
    params.update(overrides or {})
    return module, params
