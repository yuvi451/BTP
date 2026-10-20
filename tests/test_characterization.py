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


# ---------------------------------------------------------------- decomposition
import io
import os

import pytest

from btp.approaches import resolve
from btp.decomposition.analysis import network_tables
from btp.decomposition.assignment import chunk_counters
from btp.decomposition.lookahead import build_line_domains
from btp.decomposition.segments import decompose, station_trains_from_table
from btp.pipeline.instances import segment_instance
from btp.problem.rules import block_length_lookup
from btp.problem.solver import NoSolution
from conftest import BASELINE, baseline_text

SEGMENTS = os.path.join(BASELINE, "segments.csv")


def roundtrip(df):
    return pd.read_csv(io.StringIO(df.to_csv(index=False)))


@pytest.mark.parametrize("suffix", ["all", "HWH-CSMT"])
def test_network_tables_match_original(tiny, suffix):
    sched, lines = tiny.schedule, tiny.station_lines
    if suffix != "all":
        stations = stations_for_route(sched, suffix)
        sched = sched[sched["MAVSTTNCODE"].isin(stations)]
        lines = lines[lines["MAVSTTNCODE"].isin(stations)]
    for name, df in network_tables(sched, lines, tiny.blocks).items():
        pd.testing.assert_frame_equal(roundtrip(df), baseline_csv(f"analysis_{name}_{suffix}.csv"), obj=name)


def test_segments_match_original():
    stats = baseline_csv("analysis_station_stats_all.csv")
    edges = baseline_csv("analysis_edges_all.csv")
    trains = station_trains_from_table(baseline_csv("analysis_station_trains_all.csv"))
    _, rows, summary = decompose(stats, edges, 6, "trains", trains)
    pd.testing.assert_frame_equal(roundtrip(rows), baseline_csv("segments.csv"))
    pd.testing.assert_frame_equal(roundtrip(summary), baseline_csv("segment_summary.csv"))


@pytest.fixture(scope="module")
def instance():
    from btp.problem.data import ProblemData
    from btp.problem.solver import SolverSettings
    from conftest import TINY_DATA
    return segment_instance("tiny", ProblemData.load(TINY_DATA), SolverSettings(), SEGMENTS)


def test_assignment_lookahead_counters_match_original(instance):
    expected = baseline_json("assignment.json")
    a = instance.assignment
    assert instance.extended == expected["extended"]
    assert {str(k): v for k, v in a.include_a.items()} == expected["include_a"]
    assert {str(k): v for k, v in a.include_b.items()} == expected["include_b"]
    assert {str(k): v for k, v in a.fixed_a.items()} == expected["fixed_a"]
    assert (a.n_forward, a.n_backward) == (expected["n_fwd"], expected["n_bwd"])
    assert {p: {str(k): sorted(v) for k, v in d.items()} for p, d in a.blockless.items()} == expected["blockless"]
    dom, stats = build_line_domains(instance.data.schedule, set(instance.stations), instance.data.connections)
    assert {str(t): {n: [sorted(v[0]), v[1], v[2]] for n, v in d.items()} for t, d in dom.items()} == expected["domains"]
    assert stats == expected["domain_stats"]
    length = block_length_lookup(instance.data.blocks, instance.data.block_lines)
    counters = chunk_counters(instance.data.schedule, set(instance.stations), length)
    assert {str(t): [b, s] for t, (b, s) in counters.items()} == expected["counters"]


# ---------------------------------------------------------------- approaches
CORE = ["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"]


def check_table(table, fixture, columns=None):
    expected = baseline_csv(fixture)
    columns = columns or list(expected.columns)
    pd.testing.assert_frame_equal(table[columns].reset_index(drop=True), expected[columns], check_dtype=False)


def test_monolithic_stretch(instance, solves):
    module, params = resolve("monolithic")
    solution = module.solve(instance, params)
    assert same_solves(solves, "monolithic.solves.json")
    check_table(solution.timetable, "monolithic.csv")


VARIANTS = {"directional": {}, "directional_no_lookahead": {"lookahead": False},
            "directional_v2": {"obstacles": True, "fix_valid_lines": True}}


@pytest.mark.parametrize("fixture", list(VARIANTS))
def test_directional(instance, solves, fixture):
    module, params = resolve("directional")
    params.update(VARIANTS[fixture])
    solution = module.solve(instance, params)
    assert same_solves(solves, f"{fixture}.solves.json")
    check_table(solution.timetable, f"{fixture}.csv")
    line = next(l for l in baseline_text(f"{fixture}.stdout.txt").splitlines() if l.startswith("Handoff"))
    h = solution.info["handoffs"]
    assert (f"{h['compared']} train handoffs compared; entry mismatches={h['entry_mismatches']} line mismatches="
            f"{h['line_mismatches']} exit changed by the later segment={h['exit_changed_later']}") in line


def test_one_way_chain_fails_like_the_original(instance, solves):
    module, params = resolve("one_way_chain")
    with pytest.raises(NoSolution) as err:
        module.solve(instance, params)
    assert err.value.status == "INFEASIBLE"
    assert same_solves(solves, "one_way_chain.solves.json")
