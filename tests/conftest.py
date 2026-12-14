"""Shared test helpers.

Expected outputs are in tests/fixtures/expected/. After a deliberate change to the model, an approach or a tool,
rewrite them from the current code with
    BTP_RECORD=1 .venv/bin/python -m pytest -q
and review the diff before committing (test_model_optima is the check that the model is still right).
"""
import hashlib
import io
import json
import os
import re

import pandas as pd
import pytest
from ortools.sat.python import cp_model

from btp.problem.data import ProblemData

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
TINY_DATA = os.path.join(FIXTURES, "tiny_data")                 # synthetic data (make_tiny_data.py)
TINY_SEGMENTS = os.path.join(TINY_DATA, "segments.csv")         # its 5 segments, cut with a budget of 6 distinct trains
EXPECTED = os.path.join(FIXTURES, "expected")
RECORD = os.environ.get("BTP_RECORD") == "1"
README = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md")


def doc_code(heading):
    """The first ```python block after `heading` in README.md, so its examples are run as written."""
    with open(README) as fh:
        return re.search(rf"{re.escape(heading)}.*?```python\n(.*?)```", fh.read(), re.S).group(1)


@pytest.fixture(scope="session")
def tiny():
    """The synthetic data set, loaded once."""
    return ProblemData.load(TINY_DATA)


def plain(o):
    """JSON-ready copy: numpy -> python, tuples -> lists, dict keys -> text, NaN -> None."""
    if isinstance(o, dict):
        return {str(k): plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [plain(v) for v in (sorted(o) if isinstance(o, set) else o)]
    if hasattr(o, "tolist") and not isinstance(o, str):
        return plain(o.tolist())
    if isinstance(o, float):
        return None if o != o else o
    return o


def expected_csv(name):
    return pd.read_csv(os.path.join(EXPECTED, name))


def expect(name, actual):
    """Assert that `actual` (DataFrame -> .csv, JSON-able -> .json, text -> .txt) equals the expected file;
    with BTP_RECORD=1 write it instead."""
    path = os.path.join(EXPECTED, name)
    if RECORD:
        os.makedirs(EXPECTED, exist_ok=True)
    if name.endswith(".csv"):
        if RECORD:
            actual.to_csv(path, index=False)
        got = pd.read_csv(io.StringIO(actual.to_csv(index=False)))
        pd.testing.assert_frame_equal(got, pd.read_csv(path), check_dtype=False, obj=name)
    elif name.endswith(".json"):
        got = plain(actual)
        if RECORD:
            with open(path, "w") as fh:
                json.dump(got, fh, indent=1, sort_keys=True)
        with open(path) as fh:
            assert got == json.load(fh), name
    else:
        if RECORD:
            with open(path, "w") as fh:
                fh.write(actual)
        with open(path) as fh:
            assert actual == fh.read(), name


def expect_solves(name, solves, relative_gap):
    """The recorded solves, as far as they are the same on every machine: the same models (SHA-256) and statuses, and
    objectives within the solver's relative gap. CP-SAT can return another equally good timetable on another CPU
    architecture (recorded on Apple ARM; the lab cluster is Intel x86)."""
    if RECORD:
        return expect(name, solves)
    with open(os.path.join(EXPECTED, name)) as fh:
        recorded = json.load(fh)
    assert [(s["model_sha256"], s["status"]) for s in plain(solves)] == [(s["model_sha256"], s["status"]) for s in recorded], name
    for got, want in zip(solves, recorded):
        if want["objective"] is not None:
            assert abs(got["objective"] - want["objective"]) <= relative_gap * max(abs(want["objective"]), 1), name


def expect_timetable(name, table):
    """The recorded timetable's (train, node) pairs; with BTP_RECORD=1 the whole table is written (the tool tests read
    it as an input). The times themselves can differ between machines (see expect_solves)."""
    if RECORD:
        return expect(name, table)
    recorded = pd.read_csv(os.path.join(EXPECTED, name))
    pairs = lambda df: set(zip(df["Train"].astype(str), df["Node"].astype(str)))
    assert pairs(table) == pairs(recorded), name


class SolveRecorder:
    """While active, records SHA-256 of the model proto, status and objective of every CP-SAT solve."""

    def __init__(self):
        self.solves, self._original = [], cp_model.CpSolver.Solve

    def __enter__(self):
        recorder, original = self, self._original

        def solve(solver, model, *args, **kwargs):
            digest = hashlib.sha256(str(model.Proto()).encode()).hexdigest()
            status = original(solver, model, *args, **kwargs)
            ok = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
            recorder.solves.append({"model_sha256": digest, "status": solver.StatusName(status),
                                    "objective": solver.ObjectiveValue() if ok else None})
            return status
        cp_model.CpSolver.Solve = solve
        return self

    def __exit__(self, *exc):
        cp_model.CpSolver.Solve = self._original
