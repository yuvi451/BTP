"""Unit tests of the shared pieces (hand-built inputs with known answers)."""
import pandas as pd
import pytest

from btp.decomposition.assignment import extend_segments, merge_last_wins
from btp.decomposition.segments import build_segments
from btp.problem.checks import check_structure, find_conflicts
from btp.problem.data import FILES, ProblemData, numeric_train_numbers, read_master
from btp.problem.filtering import select_trains
from btp.problem.rules import (allowance_step, allowed_pairs, block_length_lookup, canonical, counter_states,
                               needs_fallback, required_halt, reverse, running_days)
from btp.problem.solver import NoSolution, SolverSettings, solve_slice
from btp.problem.timetable import journeys, objective, result_to_frame, subset


# ---------------------------------------------------------------- data
def test_missing_files_are_named(tmp_path):
    with pytest.raises(FileNotFoundError, match="Train_Master.csv"):
        ProblemData.load(str(tmp_path))


def test_text_train_numbers_become_integers():
    df = pd.DataFrame({"MAVTRAINNUMBER": ["12261", "A123", "12262", "7.5"], "x": [1, 2, 3, 4]})
    out = numeric_train_numbers(df)
    assert out["MAVTRAINNUMBER"].tolist() == [12261, 12262]
    assert str(out["MAVTRAINNUMBER"].dtype) == "int64"


def test_master_with_bad_bytes_and_numeric_numbers(tmp_path):
    path = tmp_path / FILES["master"]
    path.write_bytes(b"MAVTRAINNUMBER,MAVDAYSOFSRVC,MAVTRAINNAME\n12261,\"1,1,1,1,1,1,1\",DURONTO \x96 EXP\n")
    master = read_master(str(path))
    assert master["MAVTRAINNUMBER"].tolist() == ["12261"]          # text, so str(number) lookups work


# ---------------------------------------------------------------- rules
def test_allowance_counter():
    assert allowance_step(12.5, 0.0) == (60, 12.5)        # int(12.5 * 4.8) = 60 by the 4.8 s/km rule
    assert allowance_step(2.0, 0.0) == (9, 2.0)           # int(9.6)
    assert allowance_step(6.0, 20.0) == (60, 1.0)         # 26 km reaches 25: flat 60 s, counter - 25
    assert counter_states(["a", "b", "c"], {"a": 12.5, "b": 6.0, "c": 7.5}.get) == [0.0, 12.5, 18.5]


def test_required_halt():
    assert required_halt(120, "N", "N", "N") == 120
    assert required_halt(120, "Y", "N", "N") == 300
    assert required_halt(120, "Y", "Y", "Y") == 1200
    assert required_halt(900, "N", "Y", "N") == 900


def test_block_names():
    assert canonical("B-A") == canonical("A-B") == "A-B"
    assert canonical("BSL") == "BSL" and reverse("A-B") == "B-A"


def test_block_length_lookup():
    blocks = pd.DataFrame({"MAVBLCKSCTN": ["A-B", "A-B", "B-C"], "MANINTRDIST": [5.0, 9.0, None]})
    lines = pd.DataFrame({"MAVBLCKSCTN": ["C-D"], "MANLINELENGTH": [3.0]})
    length = block_length_lookup(blocks, lines)
    assert (length("A-B"), length("B-C"), length("C-D"), length("X-Y")) == (5.0, 0.0, 3.0, 0.0)


def test_allowed_pairs_and_fallback():
    pairs = {("A", "A-B"): [(1, 1), (2, 2)], ("B", "A-B"): [(3, 1)]}
    assert allowed_pairs("A", "A-B", {}, pairs, {}) == {(1, 1), (2, 2)}
    assert allowed_pairs("A-B", "B", {}, pairs, {}) == {(1, 3)}                  # flipped: block line first
    del pairs[("B", "A-B")]                                                      # no rule at the arrival station
    assert needs_fallback("A-B", "B", {}, pairs)
    assert allowed_pairs("A-B", "B", {}, pairs, {}) == {(1, 1), (2, 2)}          # physical reading (flipped)
    pairs[("A", "A-B")] = [(1, 2)]
    assert allowed_pairs("A-B", "B", {}, pairs, {}, model_fallback=True) == {(1, 2)}   # the model: un-flipped
    assert allowed_pairs("A-B", "B", {}, pairs, {}) == {(2, 1)}


def test_running_days_first_row_wins_and_bad_rows_are_skipped():
    master = pd.DataFrame({"MAVTRAINNUMBER": ["1", "1", "2", "X"],
                           "MAVDAYSOFSRVC": ["1,0,0,0,0,0,1", "0,1,0,0,0,0,0", "bad", "1,1,1,1,1,1,1"]})
    assert running_days(master) == {1: [0, 6]}


# ---------------------------------------------------------------- checks
def test_find_conflicts_overlap_point_and_week_wrap():
    assert find_conflicts([(0, 100, 0), (50, 150, 1)]) == {(0, 1): ("overlap", 50)}
    assert find_conflicts([(0, 100, 0), (100, 200, 1)]) == {}                    # touching is fine
    assert find_conflicts([(0, 100, 0), (40, 40, 1)]) == {(0, 1): ("point", 0)}
    week = 604800
    assert find_conflicts([(week - 50, week + 50, 0), (20, 30, 1)]) == {(0, 1): ("overlap", 10)}


def run(train, nodes):
    return [(train, n, e, x, line) for n, e, x, line in nodes]


def test_check_structure_counts_known_defects():
    rows = run("1_0", [("A", 0, 10, 1), ("A-B", 10, 100, 1), ("B", 100, 110, 1)])
    rows += run("2_0", [("A", 50, 60, 1), ("A-B", 61, 150, 1), ("B", 150, 160, 2)])      # gap 60->61, overlap on A-B
    rows += [("1_0", "A", 0, 11, 1)]                                                      # disagreeing duplicate
    rows += run("3_0", [("C", 0, 5, 1), ("D", 5, 9, 1)])                                  # two stations in a row
    df = pd.DataFrame(rows, columns=["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"])
    r = check_structure(df, {1: [0], 2: [0], 3: [0]})
    assert (r["disagreeing_duplicates"], r["continuity_breaks"], r["pattern_breaks"]) == (1, 1, 1)
    assert r["weekly"]["overlaps"] == 1               # A-B line 1: 10-100 against 61-150
    r2 = check_structure(df, {1: [0], 2: [1], 3: [0]})
    assert r2["weekly"]["overlaps"] == 0              # train 2 runs on another weekday: no conflict


# ---------------------------------------------------------------- timetable
def test_objective_and_round_trip():
    result = {"Entry_Timings": {"1_0": {"A": 0, "A-B": 10, "B": 100}, "2_0": {"B": 5, "B-A": 7, "A": 50}},
              "Exit_Timings": {"1_0": {"A": 10, "A-B": 100, "B": 110}, "2_0": {"B": 7, "B-A": 50, "A": 60}},
              "Line_Assigned": {"1_0": {"A": 1, "A-B": 2, "B": 1}, "2_0": {"B": 1, "B-A": 1, "A": 1}}}
    df = result_to_frame(result)
    assert journeys(df) == {"1_0": 100.0, "2_0": 45.0} and objective(df) == 145.0
    assert list(subset(result, lambda n: n == 2)["Entry_Timings"]) == ["2_0"]


# ---------------------------------------------------------------- decomposition
def test_extend_and_merge():
    assert extend_segments([["A", "B"], ["B", "C", "D"], ["D", "E"]]) == [["A", "B", "C"], ["B", "C", "D", "E"], ["D", "E"]]
    s1 = {"Entry_Timings": {"t": {"A": 1, "B": 2}}, "Exit_Timings": {"t": {"A": 1, "B": 2}}, "Line_Assigned": {"t": {"A": 1, "B": 1}}}
    s2 = {"Entry_Timings": {"t": {"B": 5}}, "Exit_Timings": {"t": {"B": 6}}, "Line_Assigned": {"t": {"B": 2}}}
    merged, owner = merge_last_wins([(0, s1), (1, s2)])
    assert merged["Entry_Timings"]["t"] == {"A": 1, "B": 5} and owner["t"] == {"A": 0, "B": 1}


def test_windows_close_gaps_of_a_loop():
    """Trunk A-B-C-D with a loop B-L-C, L hung off C in the last segment: window 0 holds B and C but not L, so a
    train running A-B-L-C-D would jump from B to C there. L is added; the pin stations stay first."""
    segments = [["A", "B"], ["B", "C"], ["C", "D", "L"]]
    sched = pd.DataFrame({"MAVTRAINNUMBER": [1] * 5 + [2] * 4, "MAVSTTNCODE": ["A", "B", "L", "C", "D", "A", "B", "C", "D"]})
    assert extend_segments(segments) == [["A", "B", "C"], ["B", "C", "D"], ["C", "D", "L"]]
    assert extend_segments(segments, sched) == [["A", "B", "C", "L"], ["B", "C", "D", "L"], ["C", "D", "L"]]


def test_build_segments_shares_boundary_stations():
    trunk = ["A", "B", "C", "D", "E"]
    segs = build_segments(trunk, {}, {}, set(), target=2, station_trains={s: {i} for i, s in enumerate(trunk)})
    assert [s["stations"] for s in segs] == [["A", "B"], ["B", "C"], ["C", "D"], ["D", "E"]]


# ---------------------------------------------------------------- filtering and solver edge cases
def test_select_trains_rules():
    sched = pd.DataFrame({"MAVTRAINNUMBER": [12001, 12001, 31002, 31002, 12003, 12003, 123456, 123456],
                          "MAVSTTNCODE": ["A", "B"] * 4, "MANWTTARVL": [0, 100, 0, 50, 0, 400, 0, 10]})
    master = pd.DataFrame({"MAVTRAINNUMBER": ["12001", "31002", "123456"], "MAVDAYSOFSRVC": ["1,1,0,0,0,0,0"] * 3})
    sel = select_trains(sched, master)
    assert sel.runs == [(12001, 0), (12001, 1)]       # 3...: filtered; 12003: not in master; > 99999: filtered


def test_empty_slice_returns_an_empty_result(tiny):
    result, stats = solve_slice(tiny.schedule.iloc[0:0], tiny, SolverSettings())
    assert result["Entry_Timings"] == {} and stats["status"] == "EMPTY"


def test_no_solution_reports_status():
    assert "UNKNOWN" in str(NoSolution("UNKNOWN")) and NoSolution("INFEASIBLE").status == "INFEASIBLE"


# ---------------------------------------------------------------- edge cases of real data
from dataclasses import replace

from btp.decomposition.analysis import stations_for_route


def corridor(data):
    return data.schedule[data.schedule["MAVSTTNCODE"].isin(stations_for_route(data.schedule, "HWH-CSMT"))]


def test_blank_run_time_no_longer_crashes(tiny):
    """A blank MANRUNTIME in a last row makes the column float; the model must still get whole seconds."""
    sched = tiny.schedule.copy()
    sched["MANRUNTIME"] = sched["MANRUNTIME"].astype(float)
    sched.loc[sched["MAVBLCKSCTN"].isna(), "MANRUNTIME"] = float("nan")
    result, _ = solve_slice(corridor(replace(tiny, schedule=sched)), tiny, SolverSettings())
    reference, _ = solve_slice(corridor(tiny), tiny, SolverSettings())        # the same model: the same answer here
    pd.testing.assert_frame_equal(result_to_frame(result), result_to_frame(reference), check_dtype=False)


def test_fractional_minimum_time_is_a_clear_error(tiny):
    sched = tiny.schedule.copy()
    sched["MANRUNTIME"] = sched["MANRUNTIME"].astype(float) + 0.5
    with pytest.raises(ValueError, match="MANRUNTIME"):
        solve_slice(corridor(replace(tiny, schedule=sched)), tiny, SolverSettings())


def test_revisiting_train_is_left_out_instead_of_crashing(tiny):
    extra = tiny.schedule[tiny.schedule["MAVTRAINNUMBER"] == 12261].head(2).copy()
    back = extra.iloc[[0]].copy()
    extra["MAVTRAINNUMBER"] = back["MAVTRAINNUMBER"] = 12610
    extra["MAVBLCKSCTN"] = extra["MAVCOABLCKSCTN"] = ["HWH-B", "B-HWH"]
    back["MAVBLCKSCTN"] = back["MAVCOABLCKSCTN"] = float("nan")
    sched = pd.concat([tiny.schedule, extra, back], ignore_index=True)
    master = pd.concat([tiny.master, pd.DataFrame({"MAVTRAINNUMBER": ["12610"], "MAVDAYSOFSRVC": ["1,1,1,1,1,1,1"]})])
    data = replace(tiny, schedule=sched, master=master)
    assert 12610 not in {t for t, _ in select_trains(corridor(data), master).runs}
    result, _ = solve_slice(corridor(data), data, SolverSettings())
    reference, _ = solve_slice(corridor(tiny), tiny, SolverSettings())        # as if the revisiting train were absent
    pd.testing.assert_frame_equal(result_to_frame(result), result_to_frame(reference), check_dtype=False)


def test_direction_uses_corridor_stations_only():
    """A train whose route starts and ends outside the corridor runs against the chain inside it: pass B."""
    from btp.decomposition.assignment import build_assignment
    segments = [["A", "B"], ["B", "C"]]
    sched = pd.DataFrame({"MAVTRAINNUMBER": [1] * 5 + [2] * 3,
                          "MAVSTTNCODE": ["Y", "C", "B", "A", "Z", "A", "B", "C"]})
    a = build_assignment(sched, segments, extend_segments(segments), 0, 1)
    assert (a.n_forward, a.n_backward) == (1, 1)
    assert 1 in a.include_b[0] + a.include_b[1] and 2 in a.include_a[0]


# ---------------------------------------------------------------- trains running on some weekdays only
@pytest.mark.parametrize("clone_days,feasible", [("0,1,0,1,0,1,0", True), ("1,0,0,0,0,0,0", False)])
def test_running_days_decide_conflicts(tiny, clone_days, feasible):
    """A copy of a Mon/Wed/Fri train, held on exactly the same times and the same single line: the model accepts it
    on other weekdays (Tue/Thu/Sat) and refuses it when the two share a day (Mon)."""
    single_line = tiny.connections[(tiny.connections["MANSTTNLINENUMB"] == 1) & (tiny.connections["MANBSLINENUMB"] == 1)]
    part = int(tiny.master.loc[tiny.master["MAVDAYSOFSRVC"] == "1,0,1,0,1,0,0", "MAVTRAINNUMBER"].iloc[0])
    rows = corridor(tiny)
    rows = rows[rows["MAVTRAINNUMBER"] == part]
    alone, _ = solve_slice(rows, replace(tiny, connections=single_line), SolverSettings())
    fixed = {k: {**v, "19999_0": v[f"{part}_0"]} for k, v in alone.items()}             # the copy on the same times
    master = pd.concat([tiny.master, pd.DataFrame({"MAVTRAINNUMBER": ["19999"], "MAVDAYSOFSRVC": [clone_days]})])
    data = replace(tiny, connections=single_line, master=master)
    both = pd.concat([rows, rows.assign(MAVTRAINNUMBER=19999)])
    if feasible:
        result, _ = solve_slice(both, data, SolverSettings(), fixed=fixed)
        assert check_structure(result_to_frame(result), running_days(master))["weekly"]["overlaps"] == 0
    else:
        with pytest.raises(NoSolution):
            solve_slice(both, data, SolverSettings(), fixed=fixed)


def test_a_timed_solve_that_finds_nothing_goes_on_to_its_first_solution(tiny):
    """A segment with no solution within the time limit no longer fails a whole timed run: the solve goes on to its
    first feasible solution (FEASIBLE_AFTER_TIMEOUT); with timeout_fallback = 0 it fails as before."""
    rows = corridor(tiny)
    with pytest.raises(NoSolution, match="UNKNOWN"):
        solve_slice(rows, tiny, SolverSettings(time_limit=0.0, timeout_fallback=0))
    result, stats = solve_slice(rows, tiny, SolverSettings(time_limit=0.0))
    assert stats["status"] == "FEASIBLE_AFTER_TIMEOUT" and len(result["Entry_Timings"]) == 10
    table = result_to_frame(result)
    assert check_structure(table, running_days(tiny.master))["weekly"]["overlaps"] == 0


def test_counterflow_windows_follow_the_model_minimum_times():
    """A train running C -> B -> A against the sweep A, B, C: booked 600 s per block, but the model needs 700 s
    (600 run + 2 x 50 allowance at 10.5 km). Its window at A is not booked +/- flex but where it can arrive from C."""
    from btp.decomposition.assignment import counterflow_windows
    sched = pd.DataFrame({"MAVTRAINNUMBER": [7] * 3 + [8] * 3, "MAVSTTNCODE": ["C", "B", "A", "A", "B", "C"],
                          "MAVBLCKSCTN": ["C-B", "B-A", None, "A-B", "B-C", None],
                          "MANWTTARVL": [1000, 1600, 2200, 1000, 1600, 2200], "MANRUNTIME": [600, 600, 0, 600, 600, 0],
                          "MANCSTPGTIME": [0, 0, 0, 0, 0, 0], "MACRVSLSTTN": "N", "MACCREWCHNG": "N", "MACLOCOCHANGE": "N"})
    length = {"C-B": 10.5, "B-A": 10.5, "A-B": 10.5, "B-C": 10.5}.get
    counters = {7: (["C-B", "B-A"], counter_states(["C-B", "B-A"], length))}
    w = counterflow_windows(sched, {"A", "B", "C"}, {"A": 0, "B": 1, "C": 2}, counters, length, 600)
    assert set(w) == {7}                                   # train 8 runs with the sweep: no window of its own
    assert allowance_step(10.5, 0.0) == (50, 10.5)
    assert w[7]["C"] == (400, 1600)                        # its origin: booked 1000 +/- 600
    assert w[7]["B"] == (1100, 2300)                       # 1000 - 600 + 700, 1000 + 700 + 600
    assert w[7]["A"] == (1800, 3000)                       # booked 2200 lies inside; the window follows the model
