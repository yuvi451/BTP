"""Schemes: how a cut is solved. One module per scheme, discovered automatically.

The contract (docs/ADDING_A_CUT_OR_SCHEME.md):

    ALL_FORWARD = False                       # True: every train is treated as running with the sweep (one pass)
    DEFAULTS = {...}                          # optional parameters
    def run(instance, params) -> Solution     # required

`instance` is a btp.pipeline.instances.Instance that already carries the cut (segments, extended, start, end) and the
train assignment built with `ALL_FORWARD`; `params` is DEFAULTS updated from the config, plus 'tag' (state folder
name or None). Modules whose name starts with "_" are ignored.
"""
from btp import plugins


def available():
    return plugins.available(__name__)


def resolve(name, overrides=None):
    """(module, params): DEFAULTS of the scheme module updated with `overrides` (unknown keys are an error)."""
    module = plugins.load(__name__, name, "run")
    return module, plugins.with_defaults(module, overrides, f"scheme '{name}'")
