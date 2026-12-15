"""segmented(reverse_order = true): the same cut listed from the CSMT end; the first pass then solves the CSMT -> HWH trains."""
import pytest

from btp.approaches import segmented
from btp.decomposition import cuts
from btp.decomposition.cuts import common
from btp.decomposition.cuts.context import CutContext
from btp.pipeline.instances import route_instance
from btp.pipeline.metrics import evaluate
from btp.problem.solver import SolverSettings


@pytest.fixture(scope="module")
def corridor(tiny):
    return route_instance("tiny_corridor", tiny, SolverSettings(time_limit=60), "HWH-CSMT")


def test_mirrored_cut_keeps_the_boundaries_and_every_station(corridor):
    ctx = CutContext.from_instance(corridor)
    module, params = cuts.resolve("metric_m1", {"n_segments": 3})
    segments = module.cut(ctx, params)
    mirrored = common.mirror_segments(ctx, segments)
    assert len(mirrored) == len(segments)
    cuts.validate_segments(mirrored, {s for seg in segments for s in seg})            # shared boundaries, no station lost
    boundaries = [seg[0] for seg in segments[1:]]
    assert sorted(seg[0] for seg in mirrored[1:]) == sorted(boundaries)               # the same boundary stations
    assert mirrored[0][0] == ctx.trunk[-1]                                            # the first piece starts at the CSMT end


def test_reverse_order_run_is_valid_and_solves_the_other_direction_first(corridor):
    params = {**segmented.DEFAULTS, "cut": "metric_m1", "cut_params": {"n_segments": 3}, "scheme": "two_pass",
              "scheme_params": {"max_merge_back": 3}, "mode": "first_feasible", "reverse_order": True}
    forward = segmented.solve(corridor, {**params, "reverse_order": False})
    reverse = segmented.solve(corridor, params)
    assert reverse.info["reverse_order"] is True and forward.info["reverse_order"] is False
    assert evaluate(corridor, reverse.timetable, reverse.info)["feasible"]
    # pass A of the reverse run is pass B of the forward run (the trains against the trunk order), and vice versa
    assert reverse.info["pass_a_runs"] == forward.info["pass_b_runs"]
    assert reverse.info["pass_b_runs"] == forward.info["pass_a_runs"]
