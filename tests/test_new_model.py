"""The leaner line choice (lean_lines) must give exactly the same optimum with a smaller model."""
import dataclasses

import pytest

from btp.approaches import segmented
from btp.pipeline.instances import route_instance
from btp.pipeline.metrics import evaluate
from btp.problem.solver import SolverSettings, solve_slice


@pytest.fixture(scope="module")
def corridor(tiny):
    return route_instance("tiny_corridor", tiny, SolverSettings(time_limit=120, relative_gap=0.0), "HWH-CSMT")


def one_model(corridor, **changes):
    settings = dataclasses.replace(corridor.settings, **changes)
    return solve_slice(corridor.schedule_rows(), corridor.data, settings)


def test_lean_lines_same_optimum_smaller_model(corridor):
    old, s_old = one_model(corridor)
    new, s_new = one_model(corridor, lean_lines=True)
    assert s_old["status"] == s_new["status"] == "OPTIMAL"
    assert s_new["objective"] == s_old["objective"]
    assert s_new["model_variables"] < s_old["model_variables"]
    assert s_new["model_constraints"] < s_old["model_constraints"]



def test_decomposition_on_the_new_model_is_valid(corridor):
    instance = dataclasses.replace(corridor, settings=dataclasses.replace(corridor.settings, lean_lines=True,
                                                                          relative_gap=0.03))
    params = {**segmented.DEFAULTS, "cut": "metric_m1", "cut_params": {"n_segments": 2}, "scheme": "two_pass",
              "mode": "timed", "time_limit": 30}
    solution = segmented.solve(instance, params)
    assert evaluate(instance, solution.timetable, solution.info)["feasible"]


def test_lean_variants_resolve_with_their_settings():
    import os
    from btp import approaches
    from btp.run import load_config
    cfg = load_config(os.path.join(os.path.dirname(__file__), "..", "experiments", "config.toml"))
    names = cfg["suites"]["fewer_segments"] + cfg["suites"]["pass_order"]
    assert len(names) == len(set(names)) == 12
    for name in names:
        module, params = approaches.resolve(name, cfg["approaches"])
        assert params["solver"]["lean_lines"] is True and params["scheme_params"]["relax_window_to"] == 0
        assert params["time_limit"] == (3600 if params["mode"] == "first_feasible" else 4200)
    assert approaches.resolve("m1_2p_lean_reverse_timed", cfg["approaches"])[1]["reverse_order"]
