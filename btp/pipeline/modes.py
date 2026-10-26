"""Solving modes, a setting of the engine and not of any decomposition, so that every cut is compared under the same rule.

    timed           optimise each solve, stop at the time limit (or earlier, within the relative gap): time-bound optimality
    first_feasible  stop each solve at its first feasible solution; the time limit is only a safety cap
"""
import dataclasses

MODES = ("timed", "first_feasible")


def apply_mode(settings, mode, time_limit=None):
    """Copy of the shared SolverSettings for `mode`, with the time limit replaced if one is given."""
    if mode not in MODES:
        raise ValueError(f"unknown mode '{mode}' (use one of {MODES})")
    changes = {"first_feasible": mode == "first_feasible"}
    if time_limit is not None:
        changes["time_limit"] = float(time_limit)
    return dataclasses.replace(settings, **changes)
