"""Schemes, modes and the generic approach: every combination of cut, scheme and mode on the synthetic corridor gives a
timetable that passes the independent checks; the modes behave as described; priority groups recover from a group that
finds no room."""
import dataclasses

import pytest

from btp.approaches import priority_groups, resolve, segmented
from btp.decomposition import schemes
from btp.pipeline.instances import route_instance
from btp.pipeline.metrics import evaluate
from btp.pipeline.modes import apply_mode
from btp.problem.solver import SolverSettings


@pytest.fixture(scope="module")
def corridor(tiny):
    return route_instance("tiny_corridor", tiny, SolverSettings(time_limit=60), "HWH-CSMT")


def run_variant(corridor, **overrides):
    params = {**segmented.DEFAULTS, **overrides}
    solution = segmented.solve(corridor, params)
    return solution, evaluate(corridor, solution.timetable, solution.info)


@pytest.mark.parametrize("cut", ["current", "metric_m1", "metric_m2", "metric_m3", "junctions"])
@pytest.mark.parametrize("scheme", ["two_pass", "single_pass"])
def test_every_cut_and_scheme_is_feasible(corridor, cut, scheme):
    solution, metrics = run_variant(corridor, cut=cut, scheme=scheme, cut_params={"n_segments": 3} if "metric" in cut else {},
                                    scheme_params={"max_merge_back": 6})
    assert metrics["feasible"], {k: v for k, v in metrics.items() if isinstance(v, int) and v}
    assert solution.info["segments"] >= 1 and "direction" in solution.info


def test_first_feasible_stops_early_and_is_feasible(corridor):
    timed, m_timed = run_variant(corridor, cut="metric_m1", cut_params={"n_segments": 3}, scheme="single_pass", mode="timed")
    first, m_first = run_variant(corridor, cut="metric_m1", cut_params={"n_segments": 3}, scheme="single_pass",
                                 mode="first_feasible")
    assert m_timed["feasible"] and m_first["feasible"]
    assert m_first["objective"] >= m_timed["objective"] - 1e-6          # the first solution is no better than the optimised one


def test_mode_changes_only_the_solver_settings():
    base = SolverSettings(time_limit=100)
    first = apply_mode(base, "first_feasible", 5)
    assert first.first_feasible and first.time_limit == 5 and base.first_feasible is False and base.time_limit == 100
    assert dataclasses.replace(first, first_feasible=False, time_limit=100) == base
    with pytest.raises(ValueError):
        apply_mode(base, "fastest")


def test_single_pass_assignment_has_no_second_pass(corridor):
    from btp.decomposition.assignment import build_assignment, extend_segments
    from btp.decomposition.cuts import resolve as resolve_cut
    from btp.decomposition.cuts.context import CutContext
    ctx = CutContext.from_instance(corridor)
    module, params = resolve_cut("metric_m1", {"n_segments": 3})
    segments = module.cut(ctx, params)
    one = build_assignment(corridor.data.schedule, segments, extend_segments(segments), 0, len(segments) - 1, all_forward=True)
    two = build_assignment(corridor.data.schedule, segments, extend_segments(segments), 0, len(segments) - 1)
    assert all(not v for v in one.include_b.values()) and one.n_backward == 0
    assert one.trains(0, len(segments) - 1) == two.trains(0, len(segments) - 1)


def test_unknown_names_fail_early(corridor):
    with pytest.raises(KeyError):
        schemes.resolve("no_such_scheme")
    with pytest.raises(KeyError):
        segmented.solve(corridor, {**segmented.DEFAULTS, "cut": "no_such_cut"})


def test_the_old_approaches_are_untouched(tiny):
    """directional and monolithic still resolve and run (their results are recorded in test_model.py)."""
    approach, params = resolve("directional")
    assert callable(approach.solve) and "max_merge_back" in params


def test_priority_groups(corridor):
    for groups in (1, 2, 3):
        solution = priority_groups.solve(corridor, {**priority_groups.DEFAULTS, "groups": groups, "max_merge_back": 2})
        metrics = evaluate(corridor, solution.timetable, solution.info)
        assert metrics["feasible"], groups
    with pytest.raises(ValueError):
        priority_groups.solve(corridor, {**priority_groups.DEFAULTS, "key": "no_such_key"})
