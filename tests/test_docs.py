"""The worked example of docs/ADDING_AN_APPROACH.md, run exactly as written."""
import json
import os
import re

from btp import run
from conftest import BASELINE, TINY_DATA
from test_pipeline import new_approach  # noqa: F401  (fixture)

DOC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "ADDING_AN_APPROACH.md")


def test_worked_example_runs_and_is_feasible(new_approach, tmp_path):
    text = open(DOC).read()
    code = re.search(r"## Worked example.*?```python\n(.*?)```", text, re.S).group(1)
    new_approach("time_split", code)
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'[instances.tiny]\ndata = "{TINY_DATA}"\nsegments = "{os.path.join(BASELINE, "segments.csv")}"\n'
                   '[approaches.time_split_4]\nmodule = "time_split"\ngroups = 4\n'
                   '[approaches.time_split_4_nofix]\nmodule = "time_split"\ngroups = 4\nfix_valid_lines = false\n')
    dirs = run.main(["--approach", "time_split", "--approach", "time_split_4", "--approach", "time_split_4_nofix",
                     "--instance", "tiny", "--config", str(cfg), "--results", str(tmp_path / "res")])
    m = [json.load(open(os.path.join(d, "tiny", "metrics.json")))["metrics"] for d in dirs]
    assert m[0]["feasible"] and m[1]["feasible"]
    assert not m[2]["feasible"] and m[2]["overlaps"] == 1        # the line-numbering gap, caught independently
