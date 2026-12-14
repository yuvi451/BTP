"""The repair approach: it starts from a timetable, frees a few trains at a time and never makes the total worse."""
import pytest

from btp.approaches import NotApplicable, repair, segmented
from btp.pipeline.instances import route_instance
from btp.pipeline.metrics import evaluate
from btp.problem.rules import block_length_lookup
from btp.problem.solver import SolverSettings
from btp.problem.timetable import objective

FAST = {**repair.DEFAULTS, "step_limit": 10, "budget": 60}


@pytest.fixture(scope="module")
def corridor(tiny):
    return route_instance("tiny_corridor", tiny, SolverSettings(time_limit=60), "HWH-CSMT")


def test_repair_improves_a_rough_timetable_and_keeps_it_valid(corridor, tmp_path):
    rough = segmented.solve(corridor, {**segmented.DEFAULTS, "mode": "first_feasible"}).timetable
    path = tmp_path / "run" / "tiny_corridor" / "solution.csv"
    path.parent.mkdir(parents=True)
    rough.to_csv(path, index=False)
    solution = repair.solve(corridor, {**FAST, "start": str(path)})
    metrics = evaluate(corridor, solution.timetable, solution.info)
    assert metrics["feasible"], {k: v for k, v in metrics.items() if isinstance(v, int) and v}
    info = solution.info
    assert info["start_objective"] == objective(rough) and info["repaired_objective"] == metrics["objective"]
    assert metrics["objective"] < objective(rough) and info["improving_steps"] >= 1
    assert 0 <= info["over_minimum_pct"] < info["over_minimum_pct_start"]


def test_repair_runs_the_two_pass_decomposition_when_given_no_start(corridor):
    base = segmented.solve(corridor, dict(segmented.DEFAULTS)).timetable
    solution = repair.solve(corridor, dict(FAST))
    metrics = evaluate(corridor, solution.timetable, solution.info)
    assert metrics["feasible"] and metrics["objective"] <= objective(base)


def test_minimum_journeys_bound_every_train(corridor):
    table = segmented.solve(corridor, dict(segmented.DEFAULTS)).timetable
    result = repair.to_result(table)
    minimum = repair.minimum_journeys(corridor.schedule_rows(), block_length_lookup(corridor.data.blocks, corridor.data.block_lines))
    for name in result["Entry_Timings"]:
        number = int(name.split("_")[0])
        assert repair.journey(result, number) >= minimum[number] > 0


def test_a_named_start_without_a_result_is_not_applicable(corridor):
    with pytest.raises(NotApplicable, match="run it first"):
        repair.solve(corridor, {**FAST, "start": "no_such_variant"})


def test_a_named_start_is_found_in_the_start_results_folder(corridor, tmp_path, monkeypatch):
    """On the cluster the finished runs are outside the job's results folder: BTP_START_RESULTS_DIR points there.
    Only a run whose metrics.json says feasible is used."""
    import json
    rough = segmented.solve(corridor, {**segmented.DEFAULTS, "mode": "first_feasible"}).timetable
    for run, feasible in (("20260101_000000", True), ("20260102_000000", False)):
        out = tmp_path / "some_variant" / run / "tiny_corridor"
        out.mkdir(parents=True)
        rough.to_csv(out / "solution.csv", index=False)
        (out / "metrics.json").write_text(json.dumps({"metrics": {"feasible": feasible}}))
    monkeypatch.setenv("BTP_START_RESULTS_DIR", str(tmp_path))
    solution = repair.solve(corridor, {**FAST, "start": "some_variant", "max_steps": 1})
    assert solution.info["start"] == "some_variant/20260101_000000"
    direction = solution.info["direction"]
    for label in ("before", "after"):
        assert direction[label]["forward"]["trains"] + direction[label]["backward"]["trains"] > 0
