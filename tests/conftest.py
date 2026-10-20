import hashlib
import json
import os

import pandas as pd
import pytest
from ortools.sat.python import cp_model

from btp.problem.data import ProblemData

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
TINY_DATA = os.path.join(FIXTURES, "tiny_data")
BASELINE = os.path.join(FIXTURES, "baseline")


def baseline_csv(name):
    return pd.read_csv(os.path.join(BASELINE, name))


def baseline_json(name):
    with open(os.path.join(BASELINE, name)) as fh:
        return json.load(fh)


def baseline_text(name):
    with open(os.path.join(BASELINE, name)) as fh:
        return fh.read()


@pytest.fixture(scope="session")
def tiny():
    """The synthetic data set, loaded once."""
    return ProblemData.load(TINY_DATA)


@pytest.fixture
def solves(monkeypatch):
    """Records, for every CP-SAT solve, the SHA-256 of the model proto, the status and the objective (as the
    baseline capture did), so a test can prove the refactored code builds the identical model."""
    record = []
    original = cp_model.CpSolver.Solve

    def solve(self, model, *args, **kwargs):
        digest = hashlib.sha256(str(model.Proto()).encode()).hexdigest()
        status = original(self, model, *args, **kwargs)
        ok = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        record.append({"model_sha256": digest, "status": self.StatusName(status),
                       "objective": self.ObjectiveValue() if ok else None})
        return status

    monkeypatch.setattr(cp_model.CpSolver, "Solve", solve)
    return record


def same_solves(recorded, fixture_name):
    expected = baseline_json(fixture_name)
    return ([(s["model_sha256"], s["status"], s["objective"]) for s in recorded] ==
            [(s["model_sha256"], s["status"], s["objective"]) for s in expected])
