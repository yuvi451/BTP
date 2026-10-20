"""Solve one schedule slice with the CP-SAT model (was sequential_timetab_temporal_CP_SAT_latest.timetabling +
scheduling).

What one call does, in the original order:
  1. re-read the slice as the original did (it wrote the slice to CSV and read it back), select the trains;
  2. take every run as day 0, de-duplicate them (list(set(...)): the original order), cap at train_cap;
  3. build the model, restrict lines (lookahead), pin values handed over by earlier segments, hold earlier-pass
     runs fixed, minimise total journey time, solve;
  4. return the solved values as a result dict, plus solver statistics.
The original's batching / release-and-retry branch is gone: with one batch it could never run (it raised before,
and still does: NoSolution). Nothing is written to disk here.
"""
import io
import logging
import time
from dataclasses import dataclass

import pandas as pd
from ortools.sat.python import cp_model

from btp.problem.filtering import select_trains
from btp.problem.model import TimetableModel, connection_rules
from btp.problem.preprocessing import prepare
from btp.problem.timetable import empty_result

log = logging.getLogger(__name__)

NO_PIN_STATION = "98765"     # the original's placeholder for "nothing is pinned"
PIN_MODES = ("entry_exit_line", "entry_line", "entry_exit", "entry")
PIN_FILTERS = ("all", "first", "last", "none")


@dataclass
class SolverSettings:
    """Shared by every solve of a run, so approaches are compared under the same conditions."""
    time_limit: float = 9000.0      # s per solve (BTP_SOLVER_TIME)
    workers: int = 1
    relative_gap: float = 0.03
    seed: int = 1                   # CP-SAT random_seed (1 is CP-SAT's default)
    train_cap: int | None = None    # first N runs only (the original's [0:700] slice; None = all)
    flex_window: int = 600          # +/- s around a run's booked start
    log_search: bool = False        # CP-SAT search log on stdout


class NoSolution(RuntimeError):
    """The solver found no timetable. status is the CP-SAT status name (INFEASIBLE, UNKNOWN = time limit hit)."""

    def __init__(self, status, message=None):
        self.status = status
        super().__init__(message or f"No solution (solver status {status}; UNKNOWN means none was found within the "
                                    "time limit, which is not a proof of infeasibility)")


def read_back(slice_df: pd.DataFrame) -> pd.DataFrame:
    """The slice exactly as the original code saw it: written to CSV (with index) and read back, which re-infers
    every column's type from the slice alone."""
    return pd.read_csv(io.StringIO(slice_df.to_csv()), low_memory=False)


def model_runs(selection, train_cap: int | None = None) -> list:
    """Runs (number, 0) of a selection, in the original model order, capped."""
    day_zero = [(run[0], 0) for d in range(7) for run in selection.runs_by_entry_day[d]]
    runs = list(set(day_zero))
    return runs if train_cap is None else runs[:train_cap]


def solve_slice(slice_df: pd.DataFrame, data, settings: SolverSettings, *, pin_station: str = NO_PIN_STATION,
                flex_window: int | None = None, pinned: dict | None = None, fixed: dict | None = None,
                distance_offset: dict | None = None, line_domain: dict | None = None, pin_mode: str = "entry_exit_line",
                pin_filter: str = "all", fix_valid_lines: bool = False) -> tuple[dict, dict]:
    """Schedule every train of `slice_df` (rows of the schedule at the stations to solve).

    pin_station     the boundary station whose entry (and line / exit, per pin_mode) is pinned to `pinned`
    pinned          result dict of earlier segments of the same pass (obj_1), or None
    fixed           result dict of runs held completely fixed (an earlier pass), or None
    distance_offset number -> allowance counter at the run's first block here
    line_domain     number -> {node: (allowed lines, previous node, next node)} (lookahead), or None
    Returns (result dict, stats dict). Raises NoSolution if CP-SAT finds no timetable.
    """
    if pin_mode not in PIN_MODES or pin_filter not in PIN_FILTERS:
        raise ValueError(f"pin_mode must be one of {PIN_MODES}, pin_filter one of {PIN_FILTERS}")
    flex_window = settings.flex_window if flex_window is None else flex_window
    t0 = time.time()
    schedule = read_back(slice_df)
    selection = select_trains(schedule, data.master)
    runs = model_runs(selection, settings.train_cap)
    stats = {"runs": len(runs), "status": "EMPTY", "objective": 0.0, "bound": 0.0}
    if not runs:
        return empty_result(), stats

    prep = prepare(runs, schedule, selection, data, fix_valid_lines)
    rules = connection_rules(prep, runs, schedule, data.connections)
    tm = TimetableModel(runs, prep, rules, flex_window=flex_window, pinned=pinned, pin_station=pin_station,
                        fixed_runs=set(fixed["Entry_Timings"]) if fixed else (), distance_offset=distance_offset)
    if line_domain:
        restrict_lines(tm, line_domain)
    if pinned is not None:
        pin_boundary(tm, pinned, pin_station, pin_mode, pin_filter)
    if fixed is not None:
        hold_fixed(tm, fixed)
    tm.model.Minimize(total_journey_time(tm))
    t_build = time.time() - t0

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(settings.time_limit)
    solver.parameters.num_search_workers = settings.workers
    solver.parameters.relative_gap_limit = settings.relative_gap
    solver.parameters.random_seed = settings.seed
    solver.parameters.log_search_progress = settings.log_search
    status = solver.Solve(tm.model)
    stats.update(status=solver.StatusName(status), build_s=round(t_build, 3), solve_s=round(solver.WallTime(), 3))
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise NoSolution(solver.StatusName(status))
    stats.update(objective=solver.ObjectiveValue(), bound=solver.BestObjectiveBound())
    log.info("solve: %d runs, %s, objective %.0f, bound %.0f, %.1f s build + %.1f s solve", len(runs),
             stats["status"], stats["objective"], stats["bound"], t_build, solver.WallTime())
    return extract(tm, solver), stats


def total_journey_time(tm):
    """The objective: sum over runs of (entry at the last node - entry at the first node)."""
    return sum(entries[list(entries)[-1]] - entries[list(entries)[0]]
               for entries in (tm.Entry_Timings[f"{t}_{d}"] for t, d in tm.trains))


def extract(tm, solver) -> dict:
    """Solved values of every run as a result dict."""
    result = empty_result()
    for name in tm.Entry_Timings:
        result["Entry_Timings"][name] = {n: solver.Value(v) for n, v in tm.Entry_Timings[name].items()}
        result["Exit_Timings"][name] = {n: solver.Value(v) for n, v in tm.Exit_Timings[name].items()}
        result["Line_Assigned"][name] = {n: solver.Value(v) for n, v in tm.Line_Assigned[name].items()}
    return result


def restrict_lines(tm, line_domain: dict) -> None:
    """Lookahead: keep a run's line at a node within the lines that can still complete its route, wherever the
    node has the same neighbours here as on the route the sets were computed on."""
    restricted = 0
    for name, line_vars in tm.Line_Assigned.items():
        domains = line_domain.get(int(name.split("_")[0]))
        if not domains:
            continue
        nodes = list(line_vars)
        for pos, node in enumerate(nodes):
            if node not in domains:
                continue
            allowed, prev_node, next_node = domains[node]
            here_prev = nodes[pos - 1] if pos > 0 else None
            here_next = nodes[pos + 1] if pos < len(nodes) - 1 else None
            if (here_prev is not None and here_prev != prev_node) or (here_next is not None and here_next != next_node):
                continue
            tm.model.AddLinearExpressionInDomain(line_vars[node], cp_model.Domain.FromValues(sorted(allowed)))
            restricted += 1
    log.info("lookahead line restrictions: %d", restricted)


def pin_boundary(tm, pinned: dict, pin_station: str, pin_mode: str, pin_filter: str) -> None:
    """Hand-over from earlier segments of the same pass.

    For each run also in `pinned`: pin the entry (+ line / exit per pin_mode) at the pin station (or, for a run that
    never passes it, at its first node here that an earlier segment decided); pin completely every earlier-decided
    node before that station; and pin completely its last node here if an earlier segment decided it (the run
    leaves into territory an already-solved segment owns)."""
    m = tm.model
    common = [name for name in pinned["Entry_Timings"] if name in tm.Entry_Timings]
    roles, n_fallback, n_before, n_full = {"first": 0, "last": 0}, 0, 0, 0
    for name in common:
        decided = pinned["Entry_Timings"][name]
        nodes = list(tm.Entry_Timings[name])
        station = pin_station
        if station not in decided:
            station = next((node for node in nodes if node in decided), None)
            if station is not None:
                n_fallback += 1
        if station is None:
            continue
        role = "first" if nodes and nodes[0] == station else "last"
        roles[role] += 1
        if pin_filter != "all" and pin_filter != role:
            continue
        m.Add(tm.Entry_Timings[name][station] == pinned["Entry_Timings"][name][station])
        if "exit" in pin_mode:
            m.Add(tm.Exit_Timings[name][station] == pinned["Exit_Timings"][name][station])
        if "line" in pin_mode:
            m.Add(tm.Line_Assigned[name][station] == int(pinned["Line_Assigned"][name][station]))
        if station in nodes:
            for node in nodes[:nodes.index(station)]:
                if node in decided:
                    _pin_node(tm, name, node, pinned)
                    n_before += 1
    for name in common:
        nodes = list(tm.Entry_Timings[name])
        if nodes and nodes[-1] in pinned["Entry_Timings"][name]:
            _pin_node(tm, name, nodes[-1], pinned)
            n_full += 1
    log.info("pins: roles %s, per-train pin station %d, nodes before the pin %d, exit nodes pinned fully %d",
             roles, n_fallback, n_before, n_full)


def hold_fixed(tm, fixed: dict) -> None:
    """Hold every node of the runs in `fixed` at its values (obstacles from an earlier pass)."""
    n = 0
    for name, values in fixed["Entry_Timings"].items():
        if name not in tm.Entry_Timings:
            continue
        n += 1
        for node, value in values.items():
            if node in tm.Entry_Timings[name]:
                tm.model.Add(tm.Entry_Timings[name][node] == int(value))
                tm.model.Add(tm.Exit_Timings[name][node] == int(fixed["Exit_Timings"][name][node]))
                tm.model.Add(tm.Line_Assigned[name][node] == int(fixed["Line_Assigned"][name][node]))
    log.info("runs held fixed: %d", n)


def _pin_node(tm, name, node, pinned):
    tm.model.Add(tm.Entry_Timings[name][node] == int(pinned["Entry_Timings"][name][node]))
    tm.model.Add(tm.Exit_Timings[name][node] == int(pinned["Exit_Timings"][name][node]))
    tm.model.Add(tm.Line_Assigned[name][node] == int(pinned["Line_Assigned"][name][node]))
