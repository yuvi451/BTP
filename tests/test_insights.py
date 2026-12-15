"""The waiting analysis (btp/pipeline/insights.py): shares, directions and waiting splits add up."""
import pytest

from btp.approaches import segmented
from btp.pipeline import insights
from btp.pipeline.instances import route_instance
from btp.problem.solver import SolverSettings


@pytest.fixture(scope="module")
def corridor(tiny):
    return route_instance("tiny_corridor", tiny, SolverSettings(time_limit=60), "HWH-CSMT")


def test_insights_are_consistent(corridor):
    solution = segmented.solve(corridor, {**segmented.DEFAULTS, "cut": "metric_m1",
                                          "cut_params": {"n_segments": 2}, "scheme": "two_pass", "mode": "timed",
                                          "time_limit": 20})
    ins = insights.for_solution(corridor, solution.timetable, solution.info)
    assert ins["trains"] == 10 and ins["total_delay_s"] >= 0
    shares = ins["delay_share_of_top_trains_pct"]
    assert shares["top_10pct"] <= shares["top_20pct"] <= shares["top_50pct"] <= 100.01
    d = ins["by_direction"]
    assert d["forward_pass_A"]["trains"] + d["backward_pass_B"]["trains"] == 10
    w = ins["waiting_split"]
    assert abs(w["station_waiting_share_pct"] + w["block_slack_share_pct"] - 100) < 0.2
    assert ins["over_lower_bound_pct"] >= 0 and set(ins["solves"]) == {"A", "B"}
    assert abs(sum(g["share_of_trains_pct"] for g in ins["by_route_length_third"].values()) - 100) < 0.5
