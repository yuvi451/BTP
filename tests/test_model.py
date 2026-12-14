"""The model: its inputs, its optimum on every synthetic slice, and the approaches built on it."""
import pytest
from ortools.sat.python import cp_model

from btp.approaches import resolve
from btp.decomposition.analysis import stations_for_route
from btp.decomposition.assignment import extend_segments
from btp.decomposition.segments import read_segments
from btp.pipeline.instances import route_instance, segment_instance
from btp.pipeline.metrics import evaluate
from btp.problem.filtering import select_trains
from btp.problem.model import TimetableModel
from btp.problem.preprocessing import connection_rules, prepare
from btp.problem.solver import SolverSettings, model_runs
from conftest import TINY_SEGMENTS, SolveRecorder, expect, expect_solves, expect_timetable

PREPARED = ("trains", "route", "block_route", "starting_time", "min_halt", "min_run", "block_length",
            "super_block_section", "valid", "valid_lines", "day_movement")


def corridor_rows(data):
    return data.schedule[data.schedule["MAVSTTNCODE"].isin(stations_for_route(data.schedule, "HWH-CSMT"))]


def test_model_inputs(tiny):
    """Train selection, the per-train dictionaries and the allowed line pairs on the corridor."""
    rows = corridor_rows(tiny)
    sel = select_trains(rows, tiny.master)
    runs = [(t, 0) for t, _ in sel.runs]
    prep = prepare(runs, rows, sel, tiny)
    expect("model_inputs.json", {
        "selection": {"runs": sel.runs, "runs_by_entry_day": sel.runs_by_entry_day, "start_time": sel.start_time},
        "prepared": {field: getattr(prep, field) for field in PREPARED},
        "pairs": {f"{a}|{b}": v for (a, b), v in connection_rules(prep, runs, rows, tiny.connections).items()}})


def test_model_optima(tiny):
    """The proven optimum (gap 0) of the corridor, of each segment and of all segments together. These values
    equal those of the professor's formulation with the line fix, so a change here means the model changed."""
    at = lambda stations: tiny.schedule[tiny.schedule["MAVSTTNCODE"].isin(stations)]
    extended = extend_segments(read_segments(TINY_SEGMENTS))
    slices = {"corridor": corridor_rows(tiny), **{f"seg{k}": at(st) for k, st in enumerate(extended)},
              "all_segments": at({s for st in extended for s in st})}
    optima = {}
    for name, rows in slices.items():
        sel = select_trains(rows, tiny.master)
        runs = model_runs(sel)
        prep = prepare(runs, rows, sel, tiny)
        tm = TimetableModel(runs, prep, connection_rules(prep, runs, rows, tiny.connections))
        tm.minimise_journey_time()
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.relative_gap_limit = 0.0
        assert solver.Solve(tm.model) == cp_model.OPTIMAL, name
        optima[name] = solver.ObjectiveValue()
    expect("model_optima.json", optima)



def test_hint_sets_every_variable(tiny):
    """A timetable hinted back into the model gives a value to every variable, and CP-SAT accepts it as it is (repair
    starts each step from the current timetable; a partial hint left most real-corridor steps with nothing in 120 s)."""
    rows = corridor_rows(tiny)
    sel = select_trains(rows, tiny.master)
    runs = model_runs(sel)
    build = lambda: TimetableModel(runs, (prep := prepare(runs, rows, sel, tiny)), connection_rules(prep, runs, rows, tiny.connections))
    tm = build()
    tm.minimise_journey_time()
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    assert solver.Solve(tm.model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    value = lambda d: {n: {k: solver.Value(v) for k, v in nodes.items()} for n, nodes in d.items()}
    result = {"Entry_Timings": value(tm.entry), "Exit_Timings": value(tm.exit), "Line_Assigned": value(tm.line)}
    again = build()
    again.add_hint(result)
    proto = again.model.Proto()
    assert len(set(proto.solution_hint.vars)) == len(proto.variables)
    again.minimise_journey_time()
    check = cp_model.CpSolver()
    check.parameters.num_search_workers = 1
    check.parameters.fix_variables_to_their_hinted_value = True
    assert check.Solve(again.model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    assert check.ObjectiveValue() == solver.ObjectiveValue()

@pytest.mark.parametrize("name", ["corridor", "monolithic", "directional"])
def test_approach(tiny, name):
    """Every solve builds the recorded model and gets the recorded status and objective (within the gap); the timetable
    has the recorded (train, node) pairs and passes the independent checks."""
    settings = SolverSettings()
    if name == "corridor":
        instance, module = route_instance(name, tiny, settings, "HWH-CSMT"), "monolithic"
    else:
        instance, module = segment_instance(name, tiny, settings, TINY_SEGMENTS), name
    approach, params = resolve(module)
    with SolveRecorder() as rec:
        solution = approach.solve(instance, params)
    expect_solves(f"{name}.solves.json", rec.solves, settings.relative_gap)
    expect_timetable(f"{name}.csv", solution.timetable)
    if "handoffs" in solution.info:
        expect(f"{name}.handoffs.json", solution.info["handoffs"])
    metrics = evaluate(instance, solution.timetable)
    assert metrics["feasible"], {k: v for k, v in metrics.items() if isinstance(v, int) and v}
