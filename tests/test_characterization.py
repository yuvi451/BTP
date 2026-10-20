"""The refactored code against outputs of the original code (tests/fixtures/baseline, see capture_baseline.py)."""
import json

import pandas as pd

from btp.decomposition.analysis import stations_for_route
from btp.problem.filtering import select_trains
from btp.problem.model import connection_rules
from btp.problem.preprocessing import prepare
from btp.problem.solver import SolverSettings, model_runs, read_back, solve_slice
from btp.problem.timetable import result_to_frame
from conftest import baseline_csv, baseline_json, same_solves


def corridor_slice(data):
    stations = stations_for_route(data.schedule, "HWH-CSMT")
    return data.schedule[data.schedule["MAVSTTNCODE"].isin(stations)]


def plain(o):
    """JSON round trip, as the fixture was written (numpy -> python, tuples -> lists, NaN -> None)."""
    if isinstance(o, dict):
        return {str(k): plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [plain(v) for v in o]
    if hasattr(o, "tolist") and not isinstance(o, str):
        return plain(o.tolist())
    if isinstance(o, float):
        return None if o != o else o
    return o


def test_internals_match_original(tiny):
    expected = baseline_json("internals.json")
    schedule = read_back(corridor_slice(tiny))
    sel = select_trains(schedule, tiny.master)
    assert plain(sel.runs) == expected["filtering"]["final_train_list"]
    assert plain(sel.runs_by_entry_day) == expected["filtering"]["daywise_train_list"]
    assert plain(sel.start_time) == expected["filtering"]["day_Entry_time"]

    runs = [(t, 0) for t, _ in sel.runs]
    prep = prepare(runs, schedule, sel, tiny)
    dp = expected["data_preparation"]
    assert plain(prep.trains) == dp["list_of_trains"]
    for key in ("route", "block_route", "starting_time", "stopping_time", "stopping_time_new", "block_length",
                "min_travel_time", "super_block_section", "valid", "valid_lines", "day_movement"):
        assert json.loads(json.dumps(plain(getattr(prep, key)), sort_keys=True)) == dp[key], key
    rules = connection_rules(prep, runs, schedule, tiny.connections)
    assert {f"{a}|{b}": plain(v) for (a, b), v in rules.items()} == expected["valid_connections"]


def test_valid_lines_fix_matches_original(tiny):
    expected = baseline_json("internals_fix_valid_lines.json")["data_preparation"]["valid_lines"]
    schedule = read_back(corridor_slice(tiny))
    sel = select_trains(schedule, tiny.master)
    prep = prepare([(t, 0) for t, _ in sel.runs], schedule, sel, tiny, fix_valid_lines=True)
    assert plain(prep.valid_lines) == expected


def test_original_main_whole_corridor(tiny, solves):
    """A1: the original main() = the corridor as one model, first 700 runs."""
    result, stats = solve_slice(corridor_slice(tiny), tiny, SolverSettings(train_cap=700))
    assert same_solves(solves, "original_main.solves.json")
    pd.testing.assert_frame_equal(result_to_frame(result), baseline_csv("original_main.csv"), check_dtype=False)


def test_original_main_train_cap(tiny, solves):
    result, _ = solve_slice(corridor_slice(tiny), tiny, SolverSettings(train_cap=5))
    assert same_solves(solves, "original_main_cap5.solves.json")
    pd.testing.assert_frame_equal(result_to_frame(result), baseline_csv("original_main_cap5.csv"), check_dtype=False)
