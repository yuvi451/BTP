"""Solve one schedule slice with the CP-SAT model.

What one call does:
  1. select the trains of the slice (btp.problem.filtering) and take one run per train, labelled day 0 (the model
     repeats it on every weekday the train runs);
  2. build the model (btp.problem.model), restrict lines (lookahead), pin values handed over by earlier
     segments, hold earlier-pass runs fixed, minimise total journey time, solve;
  3. return the solved values as a result dict, plus solver statistics (NoSolution if there is no timetable).
Nothing is written to disk here.
"""
import dataclasses
import logging
import time
from dataclasses import dataclass

import pandas as pd
from ortools.sat.python import cp_model

from btp.problem.filtering import select_trains
from btp.problem.model import TimetableModel
from btp.problem.preprocessing import connection_rules, prepare
from btp.problem.timetable import empty_result

log = logging.getLogger(__name__)


@dataclass
class SolverSettings:
    """Shared by every solve of a run, so approaches are compared under the same conditions."""
    time_limit: float = 9000.0      # s per solve
    workers: int = 1
    relative_gap: float = 0.03
    seed: int = 1                   # CP-SAT random_seed (1 is CP-SAT's default)
    flex_window: int = 600          # +/- s around a run's booked start
    log_search: bool = False        # CP-SAT search log on stdout
    first_feasible: bool = False    # stop every solve at its first feasible solution (time_limit is then only a cap)
    timeout_fallback: float = 3600.0  # s: a timed solve that finds nothing within time_limit goes on to its first
                                      # feasible solution, up to this long (status FEASIBLE_AFTER_TIMEOUT); 0 = off
    lean_lines: bool = False        # line literals only where a line pair allows them (exact; btp/problem/model.py)
    diagnose_limit: float = 0.0     # s: after an INFEASIBLE solve, search this long for WHICH hand-over constraints
                                    # (pins, held trains, start windows, line restrictions) are in the conflict; it
                                    # only reports, it never changes the model or retries; 0 = off


MODES = ("timed", "first_feasible")


def apply_mode(settings, mode, time_limit=None, **solver):
    """Copy of the shared settings for a solving mode: 'timed' optimises each solve until the time limit or the gap,
    'first_feasible' stops each solve at its first solution (the time limit is then only a cap). The mode is a setting
    of the solver, not of a decomposition, so every cut is compared under the same rule. Any other SolverSettings field
    (lean_lines, workers, timeout_fallback, ...) can be set for one variant through `solver`."""
    if mode not in MODES:
        raise ValueError(f"unknown mode '{mode}' (use one of {MODES})")
    changes = {"first_feasible": mode == "first_feasible"}
    if time_limit is not None:
        changes["time_limit"] = float(time_limit)
    changes.update(solver)
    return dataclasses.replace(settings, **changes)


class NoSolution(RuntimeError):
    """The solver found no timetable. status is the CP-SAT status name (INFEASIBLE, UNKNOWN = time limit hit).
    details: what is known about the failed solve (model size, hand-overs, times, diagnosis); callers add where in the
    decomposition it happened (btp.pipeline.failure.describe turns it into a sentence)."""

    def __init__(self, status, message=None, details=None):
        self.status = status
        self.details = dict(details or {})
        super().__init__(message or f"No solution (solver status {status}; UNKNOWN means none was found within the "
                                    "time limit, which is not a proof of infeasibility)")


def model_runs(selection) -> list:
    """One run (number, 0) per selected train, in the model's order."""
    return list(set((run[0], 0) for d in range(7) for run in selection.runs_by_entry_day[d]))


def solve_slice(slice_df: pd.DataFrame, data, settings: SolverSettings, *, pinned: dict | None = None,
                pin_station: str | None = None, fixed: dict | None = None,
                distance_offset: dict | None = None, line_domain: dict | None = None,
                true_origins: dict | None = None, start_bounds: dict | None = None,
                hint: dict | None = None) -> tuple[dict, dict]:
    """Schedule every train of `slice_df` (rows of the schedule at the stations to solve).

    pinned          result dict of earlier segments of the same pass, or None
    pin_station     the boundary station where those runs' entry and line are pinned (the exit is decided here)
    fixed           result dict of runs held completely fixed (an earlier pass), or None
    distance_offset number -> allowance counter at the run's first block here
    line_domain     number -> {node: (allowed lines, previous node, next node)} (lookahead), or None
    true_origins    number -> first station of the whole route; keeps the start window there even when pinned
    start_bounds    number -> {station: (earliest, latest)}: replaces booked +/- flex_window where the run starts here
    hint            result dict the search starts from (a suggestion, not a constraint), or None
    Returns (result dict, stats dict). Raises NoSolution if CP-SAT finds no timetable (its .details say why).
    """
    t0 = time.time()
    schedule = slice_df
    selection = select_trains(schedule, data.master)
    runs = model_runs(selection)
    stats = {"runs": len(runs), "status": "EMPTY", "objective": 0.0, "bound": 0.0}
    if not runs:
        return empty_result(), stats

    prep = prepare(runs, schedule, selection, data)
    kw = dict(pinned=pinned, pin_station=pin_station, fixed=fixed, distance_offset=distance_offset,
              line_domain=line_domain, true_origins=true_origins, start_bounds=start_bounds, hint=hint)
    tm = _build(runs, prep, schedule, data, settings, **kw)
    t_build = time.time() - t0
    proto = tm.model.Proto()
    shape = {"trains": len(runs), "stations": int(schedule["MAVSTTNCODE"].nunique()),
             "pinned_trains": tm.n_pinned, "held_fixed_trains": tm.n_held,
             "model_variables": len(proto.variables), "model_constraints": len(proto.constraints),
             "workers": settings.workers, "ortools": ortools_version(), "lean_lines": settings.lean_lines}
    stats.update(shape)

    solver, status = _run(tm.model, settings)
    stats.update(status=solver.StatusName(status), build_s=round(t_build, 3), solve_s=round(solver.WallTime(), 3))
    if status == cp_model.UNKNOWN and not settings.first_feasible and settings.timeout_fallback > 0:
        log.info("no solution within %.0f s; going on to the first feasible one (at most %.0f s)",
                 settings.time_limit, settings.timeout_fallback)
        waited = solver.WallTime()
        solver, status = _run(tm.model, dataclasses.replace(settings, first_feasible=True,
                                                            time_limit=settings.timeout_fallback))
        stats.update(solve_s=round(waited + solver.WallTime(), 3))
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            stats["status"] = "FEASIBLE_AFTER_TIMEOUT"
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        details = {**shape, "status": solver.StatusName(status), "build_s": round(t_build, 1),
                   "solve_s": stats["solve_s"], "time_limit_s": settings.time_limit,
                   "mode": "first_feasible" if settings.first_feasible else "timed",
                   "timeout_fallback_s": settings.timeout_fallback,
                   "conflicts": solver.NumConflicts(), "branches": solver.NumBranches()}
        if status == cp_model.INFEASIBLE and settings.diagnose_limit > 0:
            details["diagnosis"] = _diagnose(runs, prep, schedule, data, settings, kw)
        raise NoSolution(solver.StatusName(status), details=details)
    stats.update(objective=solver.ObjectiveValue(), bound=solver.BestObjectiveBound(),
                 conflicts=solver.NumConflicts(), branches=solver.NumBranches())
    log.info("solve: %d runs, %s, objective %.0f, bound %.0f, %.1f s build + %.1f s solve", len(runs),
             stats["status"], stats["objective"], stats["bound"], t_build, solver.WallTime())
    return extract(tm, solver), stats


def _build(runs, prep, schedule, data, settings, *, pinned, pin_station, fixed, distance_offset, line_domain,
           true_origins, start_bounds, hint, diagnose=False):
    """The CP-SAT model of one slice with its hand-overs. diagnose=True makes every hand-over constraint conditional
    on an assumption literal (see TimetableModel), so a failed solve can be asked which of them conflict."""
    tm = TimetableModel(runs, prep, connection_rules(prep, runs, schedule, data.connections),
                        flex_window=settings.flex_window, pinned=pinned,
                        fixed_runs=set(fixed["Entry_Timings"]) if fixed else (), distance_offset=distance_offset,
                        true_origins=true_origins, start_bounds=start_bounds, lean_lines=settings.lean_lines,
                        diagnose=diagnose)
    if line_domain:
        tm.restrict_lines(line_domain)
    if pinned is not None:
        tm.pin_boundary(pinned, pin_station)
    if fixed is not None:
        tm.hold_fixed(fixed)
    if hint is not None:
        tm.add_hint(hint)
    tm.minimise_journey_time()
    if diagnose:
        tm.finish_diagnosis()
    return tm


def ortools_version():
    try:
        import ortools
        return str(ortools.__version__)
    except (ImportError, AttributeError):
        return "unknown"


def _diagnose(runs, prep, schedule, data, settings, kw):
    """WHERE an INFEASIBLE slice is infeasible, reported and never repaired. The slice is built again with each
    hand-over constraint (pin, held train, start window, line restriction) conditional on an assumption literal, and
    CP-SAT is asked for a sufficient set of assumptions that cannot hold together. Trains and station codes only."""
    t0 = time.time()
    out = {"limit_s": settings.diagnose_limit}
    try:
        tm = _build(runs, prep, schedule, data, settings, diagnose=True, **kw)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = float(settings.diagnose_limit)
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = settings.seed
        status = solver.Solve(tm.model)
        out["status"] = solver.StatusName(status)
        if status == cp_model.INFEASIBLE:
            out.update(tm.describe_core(solver.SufficientAssumptionsForInfeasibility()))
    except Exception as err:            # a diagnosis must never hide the original failure
        out["status"] = f"DIAGNOSIS_ERROR {type(err).__name__}: {err}"
    out["seconds"] = round(time.time() - t0, 1)
    return out


def _run(model, settings):
    """(solver, status) of one CP-SAT run of `model` under `settings`."""
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(settings.time_limit)
    solver.parameters.num_search_workers = settings.workers
    solver.parameters.relative_gap_limit = settings.relative_gap
    solver.parameters.random_seed = settings.seed
    solver.parameters.log_search_progress = settings.log_search
    solver.parameters.stop_after_first_solution = bool(settings.first_feasible)
    return solver, solver.Solve(model)


def extract(tm, solver) -> dict:
    """Solved values of every run as a result dict."""
    result = empty_result()
    for key, variables in (("Entry_Timings", tm.entry), ("Exit_Timings", tm.exit), ("Line_Assigned", tm.line)):
        for name, by_node in variables.items():
            result[key][name] = {n: solver.Value(v) for n, v in by_node.items()}
    return result
