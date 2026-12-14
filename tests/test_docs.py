"""The worked example of README.md section 8, run exactly as written, and every path and command it names."""
import json
import os

from btp import run
from conftest import TINY_DATA, TINY_SEGMENTS, doc_code
from test_pipeline import new_approach  # noqa: F401  (fixture)


def test_worked_example_runs_and_is_feasible(new_approach, tmp_path):
    new_approach("time_split", doc_code("### Worked example"))
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'[instances.tiny]\ndata = "{TINY_DATA}"\nsegments = "{TINY_SEGMENTS}"\n'
                   '[approaches.time_split_4]\nmodule = "time_split"\ngroups = 4\n')
    dirs = run.main(["--approach", "time_split", "--approach", "time_split_4", "--approach", "monolithic",
                     "--instance", "tiny", "--config", str(cfg), "--results", str(tmp_path / "res")])
    m = [json.load(open(os.path.join(d, "tiny", "metrics.json")))["metrics"] for d in dirs]
    assert m[0]["feasible"] and m[1]["feasible"]
    assert abs(m[0]["objective"] / m[2]["objective"] - 1) < 0.05 and abs(m[1]["objective"] / m[2]["objective"] - 1) < 0.05


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = {"btp/approaches/time_split.py", "btp/decomposition/cuts/every_n.py"}     # files README.md tells you to create


def test_doc_paths_and_commands_exist():
    """Every repository path quoted in README.md exists and every `python -m btp...` module can be found
    (data/, output/, results/ and reports/ are not in the repository, so they are not checked)."""
    import importlib.util
    import re
    missing = []
    text = open(os.path.join(ROOT, "README.md")).read()
    for path in re.findall(r"`((?:btp|tests|scripts|experiments|reference)/[^`\s<>*]*)", text):
        path = path.split("::")[0].rstrip(".,")
        if path not in EXAMPLES and not os.path.exists(os.path.join(ROOT, path)):
            missing.append(path)
    for module in re.findall(r"python3? -m (btp(?:\.\w+)*)", text):
        if importlib.util.find_spec(module) is None:
            missing.append(f"python -m {module}")
    assert not missing, missing
