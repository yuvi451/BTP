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
    """The solver found no timetable. status is the CP-SAT status name (INFEASIBLE, UNKNOWN = time limit hit)."""

    def __init__(self, status, message=None):
        self.status = status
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
    Returns (result dict, stats dict). Raises NoSolution if CP-SAT finds no timetable.
    """
    t0 = time.time()
    schedule = slice_df
    selection = select_trains(schedule, data.master)
    runs = model_runs(selection)
    stats = {"runs": len(runs), "status": "EMPTY", "objective": 0.0, "bound": 0.0}
    if not runs:
        return empty_result(), stats

    prep = prepare(runs, schedule, selection, data)
    tm = TimetableModel(runs, prep, connection_rules(prep, runs, schedule, data.connections),
                        flex_window=settings.flex_window, pinned=pinned,
                        fixed_runs=set(fixed["Entry_Timings"]) if fixed else (), distance_offset=distance_offset,
                        true_origins=true_origins, start_bounds=start_bounds, lean_lines=settings.lean_lines)
    if line_domain:
        tm.restrict_lines(line_domain)
    if pinned is not None:
        tm.pin_boundary(pinned, pin_station)
    if fixed is not None:
        tm.hold_fixed(fixed)
    if hint is not None:
        tm.add_hint(hint)
    tm.minimise_journey_time()
    t_build = time.time() - t0
    proto = tm.model.Proto()
    stats.update(model_variables=len(proto.variables), model_constraints=len(proto.constraints),
                 lean_lines=settings.lean_lines)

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
        raise NoSolution(solver.StatusName(status))
    stats.update(objective=solver.ObjectiveValue(), bound=solver.BestObjectiveBound())
    log.info("solve: %d runs, %s, objective %.0f, bound %.0f, %.1f s build + %.1f s solve", len(runs),
             stats["status"], stats["objective"], stats["bound"], t_build, solver.WallTime())
    return extract(tm, solver), stats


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
