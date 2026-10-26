"""The command-line tools on the synthetic data and on the recorded timetables of tests/test_model.py."""
import glob
import os
import re

import pandas as pd
import pytest

from btp import config
from btp.tools import check, compare_with_railway, export_original_format, validate_data
from conftest import EXPECTED, TINY_DATA, expect

DIRECTIONAL = os.path.join(EXPECTED, "directional.csv")
MONOLITHIC = os.path.join(EXPECTED, "monolithic.csv")
#Lines that name files or times of day, which differ between runs.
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
    s, r = check.main(["--input", str(path), "--window", "--data", TINY_DATA])
    assert s["structural_problems"] == s["weekly"]["overlaps"] == r["violations"] == 0
    expect(f"tool_check_{label}.txt", printed(capsys))


def test_check_reports_violations(tmp_path, capsys):
    bad = pd.read_csv(MONOLITHIC)
    bad["Line_Assigned"] = 1                    # every train on line 1: trains on top of each other
    path = tmp_path / "bad.csv"
    bad.to_csv(path, index=False)
    s, _ = check.main(["--input", str(path), "--data", TINY_DATA])
    assert s["weekly"]["overlaps"] > 0
    assert (tmp_path / "check_bad_violations.csv").exists()


def test_compare_with_railway(capsys, reports):
    compare_with_railway.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    expect("tool_compare_with_railway.txt", printed(capsys))
    expect("tool_compare_with_railway_per_train.csv", saved(reports, "comparison_vs_railway_per_train"))


def test_export_original_format(capsys, reports):
    export_original_format.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    expect("tool_export_original_format.txt", printed(capsys))
    expect("tool_export_original_format.csv", saved(reports, "timetable_original_format"))


def test_validate_data(capsys, reports):
    validate_data.main(["--data", TINY_DATA])
    validate_data.main(["--route", "HWH-CSMT", "--data", TINY_DATA])
    expect("tool_validate_data.txt", printed(capsys))
    for suffix in ("", "HWH-CSMT_"):
        issues = pd.read_csv(glob.glob(str(reports / f"data_validation_{suffix}2*_issues.csv"))[0])
        expect(f"tool_validate_data_{suffix}issues.csv", issues)
