"""import_solution: a timetable made elsewhere is scored like a run and stored as one."""
import json
import os

from btp.tools import import_solution
from conftest import EXPECTED, TINY_DATA, TINY_SEGMENTS


def test_imported_timetable_is_scored(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'[instances.tiny]\ndata = "{TINY_DATA}"\nsegments = "{TINY_SEGMENTS}"\n'.replace("\\", "/"))
    import_solution.main(["--input", os.path.join(EXPECTED, "directional.csv"), "--approach", "imported",
                          "--instance", "tiny", "--config", str(cfg), "--results", str(tmp_path / "res")])
    (path,) = list((tmp_path / "res" / "imported").glob("*/tiny/metrics.json"))
    m = json.load(open(path))["metrics"]
    assert m["feasible"] and m["violations"] == 0
