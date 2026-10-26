"""End to end: a new approach file is discovered, run with the shared settings, scored, stored and compared."""
import importlib
import json
import os
import shutil
import sys

import pytest

import btp.approaches
from btp import compare, run
from conftest import TINY_DATA, TINY_SEGMENTS

APPROACHES = os.path.dirname(btp.approaches.__file__)

CRASH = '''
from btp.approaches import Solution
def solve(instance, params):
    if instance.name == "tiny_corridor":
        raise RuntimeError("deliberate crash")
    from btp.approaches.monolithic import solve as mono
    return mono(instance, {})
'''
NOT_A_TABLE = '''
import pandas as pd
from btp.approaches import Solution
def solve(instance, params):
    return Solution(pd.DataFrame({"Train": ["1_0"]}))
'''
ONE_LINE = '''
from btp.approaches import Solution
from btp.approaches.monolithic import solve as mono
def solve(instance, params):
    sol = mono(instance, {})
    sol.timetable["Line_Assigned"] = 1          # every train on line 1: conflicts and invalid connections
    return sol
'''


@pytest.fixture
def new_approach():
    """Write btp/approaches/<name>.py for the test and remove it afterwards."""
    written = []

    def write(name, source=None):
        path = os.path.join(APPROACHES, f"{name}.py")
        if source is None:
            shutil.copy(os.path.join(APPROACHES, "_template.py"), path)
        else:
            with open(path, "w") as fh:
                fh.write(source)
        written.append(name)
        importlib.invalidate_caches()
        return name
    yield write
    for name in written:
        os.remove(os.path.join(APPROACHES, f"{name}.py"))
        sys.modules.pop(f"btp.approaches.{name}", None)


@pytest.fixture
def cfg(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(f'''
[settings]
time_limit = 60
[instances.tiny]
data = "{TINY_DATA}"
segments = "{TINY_SEGMENTS}"
[instances.tiny_corridor]
data = "{TINY_DATA}"
route = "HWH-CSMT"
[approaches.directional_one_merge]
module = "directional"
max_merge_back = 1
[approaches.parts2_first]
module = "segmented"
cut = "equal_parts"
cut_params = {{ parts = 2 }}
scheme = "single_pass"
mode = "first_feasible"
[suites]
pair = ["directional_one_merge", "parts2_first"]
''')
    return str(path)


def records(run_dir):
    with open(os.path.join(run_dir, "summary.json")) as fh:
        return {r["instance"]: r for r in json.load(fh)}


def test_template_copy_runs_end_to_end(new_approach, cfg, tmp_path):
    name = new_approach("zz_e2e_template")
    [run_dir] = run.main(["--approach", name, "--instance", "tiny", "--instance", "tiny_corridor",
                          "--config", cfg, "--results", str(tmp_path / "res")])
    recs = records(run_dir)
    for inst in ("tiny", "tiny_corridor"):
        assert recs[inst]["status"] == "ok"
        assert recs[inst]["metrics"]["feasible"] is True
        assert recs[inst]["metrics"]["ta_block_overlaps"] == recs[inst]["metrics"]["ta_station_overlaps"] == 0
        assert os.path.exists(os.path.join(run_dir, inst, "solution.csv"))
        assert os.path.exists(os.path.join(run_dir, inst, "ta", "MIP_Output_BTP.xlsx"))      # the TA's input layout
    conf = json.load(open(os.path.join(run_dir, "config.json")))
    assert conf["settings"]["time_limit"] == 60 and "commit" in conf["git"]      # None outside a git checkout
    board = compare.main(["--results", str(tmp_path / "res")])
    assert set(board["approach"]) == {name}
    assert os.path.exists(tmp_path / "res" / "leaderboard.md")


def test_crash_on_one_instance_does_not_stop_the_run(new_approach, cfg, tmp_path):
    crash = new_approach("zz_e2e_crash", CRASH)
    dirs = run.main(["--approach", crash, "--approach", "monolithic", "--instance", "tiny", "--instance",
                     "tiny_corridor", "--config", cfg, "--results", str(tmp_path / "res")])
    crash_recs, mono_recs = records(dirs[0]), records(dirs[1])
    assert crash_recs["tiny"]["status"] == "ok"
    assert crash_recs["tiny_corridor"]["status"] == "failed" and "deliberate crash" in crash_recs["tiny_corridor"]["error"]
    assert os.path.exists(os.path.join(dirs[0], "tiny_corridor", "error.txt"))
    assert {r["status"] for r in mono_recs.values()} == {"ok"}
    board = compare.main(["--results", str(tmp_path / "res")])
    tiny = board[board["instance"] == "tiny"].set_index("approach")
    assert tiny.loc[crash, "objective"] == tiny.loc["monolithic", "objective"]
    assert tiny.loc[crash, "gap_to_best_pct"] == 0


def test_feasibility_is_checked_independently(new_approach, cfg, tmp_path):
    bad = new_approach("zz_e2e_one_line", ONE_LINE)
    junk = new_approach("zz_e2e_not_a_table", NOT_A_TABLE)
    dirs = run.main(["--approach", bad, "--approach", junk, "--instance", "tiny", "--config", cfg,
                     "--results", str(tmp_path / "res")])
    m = records(dirs[0])["tiny"]["metrics"]
    assert m["feasible"] is False and m["overlaps"] + m["connection"] > 0
    assert m["ta_block_overlaps"] + m["ta_station_overlaps"] > 0            # the TA's checks see it too
    assert records(dirs[1])["tiny"]["status"] == "failed"
    assert "missing columns" in records(dirs[1])["tiny"]["error"]


def test_decomposition_on_a_route_instance_is_not_applicable(cfg, tmp_path):
    [run_dir] = run.main(["--approach", "directional_one_merge", "--instance", "tiny_corridor", "--config", cfg,
                          "--results", str(tmp_path / "res")])
    assert records(run_dir)["tiny_corridor"]["status"] == "n/a"


def test_a_suite_runs_every_variant_in_it(cfg, tmp_path):
    dirs = run.main(["--suite", "pair", "--instance", "tiny", "--config", cfg, "--results", str(tmp_path / "res")])
    assert [os.path.basename(os.path.dirname(d)) for d in dirs] == ["directional_one_merge", "parts2_first"]
    for d in dirs:
        m = records(d)["tiny"]["metrics"]
        assert m["feasible"] and m["ta_block_overlaps"] == m["ta_station_overlaps"] == 0


def test_a_suite_with_an_unknown_variant_is_refused(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[suites]\nbad = ["no_such_variant"]\n')
    with pytest.raises(SystemExit, match="no_such_variant"):
        run.main(["--suite", "bad", "--instance", "tiny", "--config", str(path)])


def test_unknown_names_fail_early(cfg, tmp_path):
    with pytest.raises(KeyError):
        run.main(["--approach", "no_such_approach", "--instance", "tiny", "--config", cfg, "--results", str(tmp_path)])
    with pytest.raises(KeyError):
        run.main(["--approach", "monolithic", "--instance", "no_such_instance", "--config", cfg, "--results", str(tmp_path)])
    assert not os.path.exists(tmp_path / "monolithic")


def test_leaderboard_takes_the_newest_run_whole(tmp_path):
    from btp.pipeline.leaderboard import collect
    for run_name, status, err, obj in (("20260101_000000", "failed", "old crash", None), ("20260102_000000", "ok", None, 5.0)):
        d = tmp_path / "a" / run_name / "inst"
        d.mkdir(parents=True)
        rec = {"instance": "inst", "approach": "a", "run": run_name, "status": status, "error": err, "runtime_s": 1.0}
        if obj is not None:
            rec["metrics"] = {"objective": obj, "feasible": True}
        (d / "metrics.json").write_text(json.dumps(rec))
    row = collect(str(tmp_path)).iloc[0]
    assert (row["run"], row["status"], row["objective"]) == ("20260102_000000", "ok", 5.0)
    assert row["error"] is None or row["error"] != row["error"]          # empty, not the old run's error


def test_an_empty_timetable_is_scored_as_infeasible(tiny):
    import pandas as pd
    from btp.pipeline.instances import segment_instance
    from btp.pipeline.metrics import evaluate
    from btp.problem.solver import SolverSettings
    inst = segment_instance("t", tiny, SolverSettings(), TINY_SEGMENTS)
    m = evaluate(inst, pd.DataFrame(columns=["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"]))
    assert m["feasible"] is False and m["trains_missing"] == m["trains_expected"] == 10 and m["objective"] == 0


def test_incomplete_routes_are_infeasible(tiny):
    """Dropping nodes at the ends of routes must not look feasible (or better)."""
    from btp.pipeline.instances import segment_instance
    from btp.pipeline.metrics import evaluate
    from btp.problem.solver import SolverSettings
    from conftest import expected_csv
    inst, table = segment_instance("t", tiny, SolverSettings(), TINY_SEGMENTS), expected_csv("monolithic.csv")
    assert evaluate(inst, table)["feasible"] is True
    truncated = table[table.groupby("Train").cumcount(ascending=False) >= 2]     # last block + station gone
    m = evaluate(inst, truncated)
    assert m["feasible"] is False and m["missing_nodes"] == 2 * table["Train"].nunique()
    one_node = table.groupby("Train").head(1)
    m = evaluate(inst, one_node)
    assert m["feasible"] is False and m["objective"] == 0 and m["missing_nodes"] > 0


def test_tools_find_the_latest_run(tmp_path, monkeypatch):
    from btp import config
    from btp.tools import common
    monkeypatch.setattr(config, "RESULTS_DIR", str(tmp_path))
    for run_name in ("20260101_000000", "20260102_000000"):
        d = tmp_path / "directional_one_merge" / run_name / "tiny"
        d.mkdir(parents=True)
        (d / "solution.csv").write_text("x")
        os.utime(d / "solution.csv", (1, 1 if run_name.startswith("20260101") else 2))
    assert common.latest_solution().endswith(os.path.join("20260102_000000", "tiny", "solution.csv"))
    with pytest.raises(SystemExit):
        common.latest_solution(instance="nope")
