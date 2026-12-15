"""Failure reports: where and why a run failed, with an optional diagnosis of the conflicting hand-overs; reporting
only, nothing is repaired."""
import pytest

from btp.approaches import monolithic, segmented
from btp.pipeline import failure
from btp.pipeline.instances import route_instance
from btp.problem.solver import NoSolution, SolverSettings
from btp.run import run_one


@pytest.fixture(scope="module")
def corridor(tiny):
    return route_instance("tiny_corridor", tiny, SolverSettings(time_limit=60), "HWH-CSMT")


def single_pass_params(**solver):
    return {**segmented.DEFAULTS, "cut": "metric_m1", "cut_params": {"n_segments": 2},
            "scheme": "single_pass", "scheme_params": {"max_merge_back": 0, "relax_window_to": 0},
            "mode": "first_feasible", "time_limit": 20, "solver": {"timeout_fallback": 0, **solver}}


def test_failure_says_where_and_why_and_does_not_repair(corridor):
    with pytest.raises(NoSolution) as caught:
        segmented.solve(corridor, single_pass_params(diagnose_limit=30))
    d = caught.value.details
    assert d["status"] == "INFEASIBLE" and d["pass"] == "A" and d["scheme"] == "single_pass"
    assert d["max_merge_back"] == 0 and not d.get("merge_attempts")     # nothing was tried to resolve it
    assert d["segments_total"] >= 2 and d["first_station"] and d["last_station"]
    assert d["diagnosis"]["status"] == "INFEASIBLE" and d["diagnosis"]["core_size"] > 0
    text = failure.describe(d)
    for part in ("step:", "size:", "PROVED", "diagnosis", "switched off", "OR-Tools"):
        assert part in text


def test_diagnosis_is_optional(corridor):
    with pytest.raises(NoSolution) as caught:
        segmented.solve(corridor, single_pass_params(diagnose_limit=0))
    assert "diagnosis" not in caught.value.details
    assert "not run" in failure.describe(caught.value.details)


def test_timeout_is_reported_as_unknown_not_infeasible(corridor):
    params = {"solver": {"first_feasible": True, "time_limit": 0.0001, "timeout_fallback": 0}}
    with pytest.raises(NoSolution) as caught:
        monolithic.solve(corridor, params)
    assert caught.value.status == "UNKNOWN"
    text = failure.describe(caught.value.details)
    assert "TIMEOUT" in text and "NOT a proof" in text and "one-model" in text


def test_run_stores_failure_reason(corridor):
    record, solution = run_one(segmented, single_pass_params(), corridor)
    assert solution is None and record["status"] == "failed"
    assert record["failure"]["pass"] == "A" and "PROVED" in record["failure_reason"]
