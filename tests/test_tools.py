"""The command-line tools print what the original scripts printed (fixtures captured from the original code)."""
import glob
import os
import re

import pandas as pd
import pytest

from btp import config
from btp.tools import (check_both_timetables, check_rules, check_timetable, compare_anomalies, compare_stretch,
                       compare_with_railway, diagnose_seam_pairs, export_original_format, validate_data)
from conftest import BASELINE, TINY_DATA, baseline_csv, baseline_text

DIRECTIONAL = os.path.join(BASELINE, "directional.csv")
MONOLITHIC = os.path.join(BASELINE, "monolithic.csv")
SKIP = re.compile(r"OUR TIMETABLE|our timetable:|violation rows written|saved|^\s*$|Details:|Summary:|Segment memberships")


def lines(text):
    return [l for l in text.splitlines() if not SKIP.search(l)]


@pytest.fixture(autouse=True)
def reports(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "REPORTS_DIR", str(tmp_path / "reports"))
    return tmp_path / "reports"


def copy_input(tmp_path, src):
    dst = tmp_path / os.path.basename(src)
    dst.write_text(open(src).read())
    return str(dst)


@pytest.mark.parametrize("label,src", [("directional", DIRECTIONAL), ("monolithic", MONOLITHIC)])
def test_checkers(tmp_path, capsys, label, src):
    path = copy_input(tmp_path, src)
    check_timetable.main(["--input", path, "--window", "--calendar", "both", "--data", TINY_DATA])
    check_rules.main(["--input", path, "--data", TINY_DATA])
    assert lines(capsys.readouterr().out) == lines(baseline_text(f"checks_{label}.stdout.txt"))


def test_compare_with_railway(capsys, reports):
    per = compare_with_railway.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    assert lines(capsys.readouterr().out) == lines(baseline_text("tool_compare_with_railway.stdout.txt"))
    saved = pd.read_csv(glob.glob(str(reports / "comparison_vs_railway_per_train_*.csv"))[0])
    pd.testing.assert_frame_equal(saved, baseline_csv("tool_comparison_vs_railway_per_train.csv"))


def test_compare_anomalies(capsys, reports):
    compare_anomalies.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    assert lines(capsys.readouterr().out) == lines(baseline_text("tool_compare_anomalies.stdout.txt"))
    saved = pd.read_csv(glob.glob(str(reports / "comparison_anomalies_per_train_*.csv"))[0])
    pd.testing.assert_frame_equal(saved, baseline_csv("tool_comparison_anomalies_per_train.csv"))


def test_check_both_timetables(capsys):
    """The original crashed in section 3 when no block qualified (fixed); everything it printed before matches."""
    check_both_timetables.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    got, expected = lines(capsys.readouterr().out), lines(baseline_text("tool_check_both_timetables.stdout.txt"))
    upto = expected.index(next(l for l in expected if l.startswith("=== 3"))) + 2
    assert got[:upto] == expected[:upto]
    assert any(l.startswith("=== 6") for l in got)


def test_export_original_format(capsys, reports):
    export_original_format.main(["--input", DIRECTIONAL, "--data", TINY_DATA])
    assert lines(capsys.readouterr().out) == lines(baseline_text("tool_export_original_format.stdout.txt"))
    saved = pd.read_csv(glob.glob(str(reports / "timetable_original_format_*.csv"))[0])
    pd.testing.assert_frame_equal(saved, baseline_csv("tool_timetable_original_format.csv"))


def test_compare_stretch(capsys):
    """Identical except the closing note, reworded to take the solver's gap into account (CHANGELOG)."""
    compare_stretch.main(["--decomposed", DIRECTIONAL, "--monolithic", MONOLITHIC])
    note = lambda ls: [l for l in ls if not l.startswith("Note:")]
    assert note(lines(capsys.readouterr().out)) == note(lines(baseline_text("tool_compare_stretch.stdout.txt")))


def test_diagnose_seam_pairs(capsys):
    diagnose_seam_pairs.main(["--segments", os.path.join(BASELINE, "segments.csv"), "--pair", "12261:0,12262:4",
                              "--data", TINY_DATA])
    assert lines(capsys.readouterr().out) == lines(baseline_text("tool_diagnose_seam_pairs.stdout.txt"))


def test_validate_data(capsys, reports):
    validate_data.main(["--data", TINY_DATA])
    validate_data.main(["--route", "HWH-CSMT", "--data", TINY_DATA])
    assert lines(capsys.readouterr().out) == lines(baseline_text("tool_validate_data.stdout.txt"))
    for suffix in ("", "HWH-CSMT_"):
        saved = pd.read_csv(glob.glob(str(reports / f"data_validation_{suffix}2*_issues.csv"))[0])
        pd.testing.assert_frame_equal(saved, baseline_csv(f"tool_data_validation_{suffix}issues.csv"))
