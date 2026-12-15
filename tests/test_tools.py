"""The command-line tools on the synthetic data and on the recorded timetables of tests/test_model.py."""
import glob
import os
import re

import pandas as pd
import pytest

from btp import config
from btp.problem.data import read_master
from btp.problem import ta_validate
from btp.tools import check, compare_with_railway, export_original_format, validate_data
from conftest import EXPECTED, TINY_DATA, expect

DIRECTIONAL = os.path.join(EXPECTED, "directional.csv")
MONOLITHIC = os.path.join(EXPECTED, "monolithic.csv")
# Lines that name files or times of day, which differ between runs.
SKIP = re.compile(r"OUR TIMETABLE|our timetable:|violation rows written|saved|Details:|Summary:|^\s*$")


def printed(capsys):
    return "\n".join(l for l in capsys.readouterr().out.splitlines() if not SKIP.search(l)) + "\n"


@pytest.fixture(autouse=True)
def reports(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "REPORTS_DIR", str(tmp_path / "reports"))
    return tmp_path / "reports"


def saved(reports, prefix):
    return pd.read_csv(glob.glob(str(reports / f"{prefix}_*.csv"))[0])


@pytest.mark.parametrize("label,src", [("directional", DIRECTIONAL), ("monolithic", MONOLITHIC)])
def test_check(tmp_path, capsys, label, src):
    path = tmp_path / os.path.basename(src)                 # the tool writes its row CSV beside the input
    path.write_text(open(src).read())
    s, r, ta = check.main(["--input", str(path), "--window", "--data", TINY_DATA])
    assert s["structural_problems"] == s["weekly"]["overlaps"] == r["violations"] == 0
    assert ta["ta_block_overlaps"] == ta["ta_station_overlaps"] == 0 and ta["week_rows"] > 0
    expect(f"tool_check_{label}.txt", printed(capsys))


def test_check_reports_violations(tmp_path, capsys):
    bad = pd.read_csv(MONOLITHIC)
    bad["Line_Assigned"] = 1                    # every train on line 1: trains on top of each other
    path = tmp_path / "bad.csv"
    bad.to_csv(path, index=False)
    s, _, ta = check.main(["--input", str(path), "--data", TINY_DATA])
    assert s["weekly"]["overlaps"] > 0 and ta["ta_block_overlaps"] > 0
    assert (tmp_path / "check_bad_violations.csv").exists()


def test_check_reads_the_ta_layout(tmp_path, capsys):
    """A workbook in the standard layout is read back into our table unchanged and checked; --complete compares station
    lists with the booking (the 2 booked trains the model's filter drops are missing, nothing else differs)."""
    table = pd.read_csv(DIRECTIONAL).astype({"Train": str, "Node": str})
    cols = ["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"]
    back = ta_validate.from_ta_format(ta_validate.to_ta_format(table))
    pd.testing.assert_frame_equal(back[cols].sort_values(cols[:2]).reset_index(drop=True),
                                  table[cols].sort_values(cols[:2]).reset_index(drop=True), check_dtype=False)
    path = tmp_path / "ta.xlsx"
    ta_validate.to_ta_format(table).to_excel(path, index=False)
    s, r, ta = check.main(["--input", str(path), "--complete", "--data", TINY_DATA])
    assert s["structural_problems"] == s["weekly"]["overlaps"] == r["violations"] == ta["ta_block_overlaps"] == 0
    out = capsys.readouterr().out
    assert "VERDICT: feasible" in out and re.search(r"missing_train\s+2\n", out)
    assert all(re.search(rf"{k}\s+0\n", out) for k in ("skipped_station", "extra_station", "order", "ends"))


def test_export_original_format(capsys, reports):
    export_original_format.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    expect("tool_export_original_format.txt", printed(capsys))
    expect("tool_export_original_format.csv", saved(reports, "timetable_original_format"))


def test_compare_with_railway(capsys, reports):
    compare_with_railway.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    expect("tool_compare_with_railway.txt", printed(capsys))
    expect("tool_compare_with_railway_per_train.csv", saved(reports, "comparison_vs_railway_per_train"))


def test_validate_data(capsys, reports):
    validate_data.main(["--data", TINY_DATA])
    validate_data.main(["--route", "HWH-CSMT", "--data", TINY_DATA])
    expect("tool_validate_data.txt", printed(capsys))
    for suffix in ("", "HWH-CSMT_"):
        issues = pd.read_csv(glob.glob(str(reports / f"data_validation_{suffix}2*_issues.csv"))[0])
        expect(f"tool_validate_data_{suffix}issues.csv", issues)


TA_FILE = ta_validate.TA_FILE
TA_SHA256 = "f737db78da7749b1ff148e4dde8490d35ea9604bb8aca21db9e84ad0acde6d2c"
MASTER = read_master(os.path.join(TINY_DATA, "Train_Master.csv"))


def test_ta_file_is_unchanged():
    import hashlib
    assert hashlib.sha256(open(TA_FILE, "rb").read()).hexdigest() == TA_SHA256, "reference/block_overlap.py changed"


@pytest.mark.parametrize("src", [DIRECTIONAL, MONOLITHIC])
def test_ta_validate(tmp_path, src):
    """Our timetables in the standard layout, its week expansion and its two checks: no overlap; our expansion is the
    same as its own."""
    table = pd.read_csv(src).astype({"Train": str, "Node": str})
    ours = ta_validate.validate(table, MASTER, str(tmp_path / "ours"))
    standard = ta_validate.validate(table, MASTER, str(tmp_path / "standard"), ta_week=True)
    assert ours == standard and ours["week_rows"] > 0 and ours["ta_block_overlaps"] == ours["ta_station_overlaps"] == 0
    assert list(pd.read_excel(tmp_path / "ours" / ta_validate.OURS_FILE).columns) == ta_validate.COLUMNS
    pd.testing.assert_frame_equal(pd.read_excel(tmp_path / "ours" / ta_validate.WEEK_FILE, index_col=0),
                                  pd.read_excel(tmp_path / "standard" / ta_validate.WEEK_FILE, index_col=0), check_dtype=False)


def test_ta_validate_finds_overlaps(tmp_path):
    bad = pd.read_csv(MONOLITHIC).astype({"Train": str, "Node": str})
    bad["Line_Assigned"] = 1                    # every train on line 1: trains on top of each other
    counts = ta_validate.validate(bad, MASTER, str(tmp_path))
    assert counts["ta_block_overlaps"] > 0 and counts["ta_station_overlaps"] > 0


def test_check_with_the_tas_own_week_expansion(tmp_path, capsys):
    path = tmp_path / "directional.csv"
    path.write_text(open(DIRECTIONAL).read())
    _, _, counts = check.main(["--input", str(path), "--ta-week", "--data", TINY_DATA])
    assert counts["week_rows"] > 0 and counts["ta_block_overlaps"] == counts["ta_station_overlaps"] == 0
    assert "WARNING" not in capsys.readouterr().out
    assert (tmp_path / "ta_directional" / ta_validate.OURS_FILE).exists()


def test_cut_report(capsys, tmp_path, monkeypatch):
    """Every segmented variant of the meeting suite previews on the synthetic corridor; the worked example of
    README.md section 4.1 (M3, threshold 2.5) gives its four segments."""
    from btp.tools import cut_report
    monkeypatch.setattr(config, "DECOMPOSITION_DIR", str(tmp_path))
    cut_report.main(["--instance", "tiny_corridor", "--suite", "meeting", "--cut", "metric_m3", "--param", "threshold=2.5"])
    out = capsys.readouterr().out
    assert "trains by running days a week" in out and "visits: pass" in out
    assert "metric_m3: 4 segments" in out and out.count("segments;") == 13       # 12 segmented variants + --cut
    example = pd.read_csv(tmp_path / "metric_m3__tiny_corridor.csv")
    assert example.groupby("segment_index")["station"].apply(list).tolist() == [
        ["CSMT", "F", "E"], ["E", "D"], ["D", "C"], ["C", "B", "HWH"]]
