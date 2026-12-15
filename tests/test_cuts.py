"""Cuts: every cut module gives a valid cut of the synthetic corridor; a bad cut is refused; a new cut file is found."""
import importlib
import os
import sys

import pytest

import btp.decomposition.cuts as cuts
from btp.decomposition.cuts.common import clean, greedy_cuts, min_budget, segments_from_cuts, valley_cuts
from btp.decomposition.cuts.context import CutContext
from btp.pipeline.instances import route_instance
from btp.problem.solver import SolverSettings
from conftest import doc_code

CUTS = os.path.dirname(cuts.__file__)


@pytest.fixture(scope="module")
def ctx(tiny):
    return CutContext.from_instance(route_instance("corridor", tiny, SolverSettings(), "HWH-CSMT"))


@pytest.mark.parametrize("name", ["current", "equal_parts", "junctions", "metric_m1", "metric_m2", "metric_m3"])
def test_every_cut_is_valid(ctx, name):
    module, params = cuts.resolve(name)
    segments = module.cut(ctx, params)
    cuts.validate_segments(segments, set(ctx.position))
    assert all(len(seg) >= 2 for seg in segments) or len(segments) == 1


@pytest.mark.parametrize("name", ["metric_m1", "metric_m2", "metric_m3"])
@pytest.mark.parametrize("rule", ["greedy", "valley"])
def test_metric_cuts_respect_n_segments(ctx, name, rule):
    module, params = cuts.resolve(name, {"n_segments": 3, "rule": rule})
    segments = module.cut(ctx, params)
    cuts.validate_segments(segments, set(ctx.position))
    assert 1 <= len(segments) <= 3


@pytest.mark.parametrize("name", ["metric_m1", "metric_m2", "metric_m3"])
def test_segment_count_follows_the_threshold(ctx, name):
    """A lower threshold cannot give fewer segments; a threshold above the whole load gives one segment."""
    module, _ = cuts.resolve(name)
    counts = [len(module.cut(ctx, cuts.resolve(name, {"threshold": t})[1])) for t in (1.5, 3.0, 6.0, 1000.0)]
    assert counts == sorted(counts, reverse=True) and counts[-1] == 1 and counts[0] > 1


@pytest.mark.parametrize("parts", [2, 3, 4])
def test_equal_parts(ctx, parts):
    module, params = cuts.resolve("equal_parts", {"parts": parts})
    segments = module.cut(ctx, params)
    cuts.validate_segments(segments, set(ctx.position))
    on_trunk = [len([s for s in seg if s in ctx.trunk]) for seg in segments]
    assert len(segments) == parts and max(on_trunk) - min(on_trunk) <= 2


def test_validate_segments_refuses_bad_cuts(ctx):
    stations = set(ctx.position)
    trunk = ctx.trunk
    with pytest.raises(ValueError, match="no segments"):
        cuts.validate_segments([], stations)
    with pytest.raises(ValueError, match="in no segment"):
        cuts.validate_segments([trunk[:3]], stations)
    with pytest.raises(ValueError, match="share"):
        cuts.validate_segments([trunk[:3], trunk[4:6] + trunk[6:]], stations | set(trunk))
    with pytest.raises(ValueError, match="at least one block"):
        cuts.validate_segments([trunk[:3], [trunk[2]], trunk[2:]], stations)


def test_unknown_parameter_is_an_error():
    with pytest.raises(KeyError, match="unknown parameter"):
        cuts.resolve("metric_m1", {"no_such_parameter": 1})


def test_greedy_valley_and_cleaning():
    load = [1, 1, 1, 1, 1, 1, 1, 1]
    cost = [9, 9, 1, 9, 9, 1, 9, 9]
    budget = min_budget(load, 3)
    assert len(greedy_cuts(load, budget)) + 1 <= 3
    assert valley_cuts(load, cost, 3, 4.0) == [2, 5]            # the two cheap stations, segments of 3, 3, 2
    assert valley_cuts(load, cost, 3, 2.0) is None              # three segments of at most 2 cannot cover 8
    assert clean([0, 1, 1, 6, 7, 99], 8) == [1, 6]               # no cut at the ends, sorted, unique


def test_segments_from_cuts_share_the_boundary(ctx):
    n = len(ctx.trunk)
    segments = segments_from_cuts(ctx, [n // 2])
    assert len(segments) == 2 and segments[1][0] in segments[0]
    cuts.validate_segments(segments, set(ctx.position))


def test_congestion_tables(ctx):
    m1, m3 = ctx.station_metric("trains_per_line"), ctx.station_metric("occupation")
    assert (m1 > 0).all() and (m3 > 0).all()
    assert (ctx.station_metric("trains_per_line", day_weighted=True) <= m1 + 1e-9).all()    # d/7 <= 1 per train
    assert (ctx.block_metric() > 0).all()
    ones = ctx.station_metric("type_weights", weights=(1, 1, 1))
    assert ((ones - m1).abs() < 1e-9).all()                     # every weight 1 = trains per line
    typed = ctx.station_metric("type_weights")
    assert (typed >= m1 - 1e-9).all() and (typed <= 3 * m1 + 1e-9).all()


def test_visit_kinds(ctx):
    """Terminal = first or last station of the whole route; stop = a required halt; everything else passes."""
    v = ctx.visits()
    route = ctx.data.schedule.groupby("MAVTRAINNUMBER")["MAVSTTNCODE"]
    first = v["MAVSTTNCODE"].to_numpy() == route.first().reindex(v["MAVTRAINNUMBER"]).to_numpy()
    assert (v.loc[first, "kind"] == "terminal").all()
    assert (v.loc[v["kind"] == "stop", "halt"] > 0).all() and (v.loc[v["kind"] == "pass", "halt"] == 0).all()
    assert set(v["kind"]) == {"pass", "stop", "terminal"}


def test_a_new_cut_file_is_found_and_used(ctx):
    """The cut of README.md saved as a new file is found and gives a valid cut: no other file changes."""
    path = os.path.join(CUTS, "tmp_new_cut_for_test.py")
    try:
        with open(path, "w") as dst:
            dst.write(doc_code("### A new cut"))
        importlib.invalidate_caches()
        assert "tmp_new_cut_for_test" in cuts.available()
        module, params = cuts.resolve("tmp_new_cut_for_test", {"n": 2})
        segments = module.cut(ctx, params)
        cuts.validate_segments(segments, set(ctx.position))
        assert len(segments) == 3                   # 7 trunk stations, a boundary at positions 2 and 4
    finally:
        os.remove(path)
        sys.modules.pop("btp.decomposition.cuts.tmp_new_cut_for_test", None)


def test_current_cut_for_a_number_of_segments(ctx):
    module, params = cuts.resolve("current", {"n_segments": 2, "use_instance": False})
    segments = module.cut(ctx, params)
    cuts.validate_segments(segments, set(ctx.position))
    assert 1 <= len(segments) <= 3


def test_occupation_can_count_every_train_once(ctx):
    weighted = ctx.station_metric("occupation")
    once = ctx.station_metric("occupation", frequency=False)
    assert (once >= weighted - 1e-12).all() and (once > weighted).any()     # d/7 <= 1, and some trains run < 7 days
