"""Independent feasibility check of a timetable file (counts only; violation rows go to a CSV beside the input).

Input: our table (CSV, one row per node) or a workbook in the standard MIP_Output layout (.xlsx, one row per station
visit; converted with ta_validate.from_ta_format).

Structure: duplicate (train, node) rows agree, routes alternate station / block, exit = next entry, no negative
durations, no two runs on one line of one station or block (A-B = B-A) at once on the repeating week, and with
--window each run whose first row is its true origin starts within +/- --flex s of its booked time.
Rules: stay >= required halt, block time >= running time + allowances, every (line, line) step an allowed
connection. Rules are re-derived from the raw CSVs, not from the model (btp/problem/checks.py).
Standard validator: its block and station overlap checks (reference/block_overlap.py, unchanged;
btp/problem/ta_validate.py), its files in ta_<input name>/ beside the input; --ta-week expands the week with its own
day_to_week (slow: about 2 h on the
whole corridor) instead of our vectorised copy.
--complete: also compare every booked train's station list on the timetable's stations with the schedule (missing
train, skipped / extra station, order, first / last station); informational, not part of the verdict.

Usage: python -m btp.tools.check --input TIMETABLE.csv|.xlsx [--window] [--flex 600] [--complete] [--ta-week] [--data DIR]
"""
import argparse
import os

import pandas as pd

from btp.problem.checks import RuleTables, check_rules, check_structure, origins
from btp.problem.rules import running_days, train_number
from btp.problem.timetable import read_table, station_rows
from btp.problem import ta_validate
from btp.tools import common

RULE_COLUMNS = ["MAVSTTNCODE", "MAVBLCKSCTN", "MAVCOABLCKSCTN", "MANRUNTIME", "MANCSTPGTIME", "MACRVSLSTTN",
                "MACCREWCHNG", "MACLOCOCHANGE"]


def report(s, r, ta, window, flex):
    """Printable lines of a check_structure() result s, a check_rules() result r and a ta_validate result ta."""
    c = s["weekly"]
    skipped = f" (rows without a line skipped: {s['rows_without_line']})" if s["rows_without_line"] else ""
    lines = [f"Rows read: {s['rows']}   runs: {s['runs']}   distinct trains: {s['trains']}   nodes: {s['nodes']}",
             f"[1] duplicate (train, node) rows: {s['duplicate_groups']}; disagreeing: {s['disagreeing_duplicates']}",
             f"[2] trains whose nodes do not alternate station/block: {s['pattern_breaks']}",
             f"[3] continuity breaks (exit != next entry): {s['continuity_breaks']}; negative durations: "
             f"{s['negative_durations']}",
             f"[4] line groups checked: {c['line_groups']}{skipped}; OVERLAPS: {c['overlaps']}; zero-length stops "
             f"inside another run: {c['point_conflicts']}; overlaps between two days of the same train: "
             f"{c['same_train_overlaps']}"]
    if window:
        lines.append(f"[5] start window +/-{flex}s: applies to {s['window_applicable']} runs whose first row is the "
                     f"true origin; outside the window: {s['window_violations']}; largest deviation: "
                     f"{s['window_worst']:.0f}s")
    else:
        lines.append("[5] start window: not checked (use --window)")
    lines += [f"[6] dwell:       {r['station_visits']} station visits tested, {r['no_halt']} without a schedule "
              f"entry; VIOLATIONS: {r['dwell']}",
              f"[7] running:     {r['blocks']} blocks tested, {r['no_runtime']} without a run time; VIOLATIONS: "
              f"{r['running']}",
              f"[8] connections: {r['pairs']} node pairs tested, {r['no_rule']} with no rule found; VIOLATIONS: "
              f"{r['connection']}"]
    if r["connection_model_fallback"]:
        lines.append(f"    of the pairs with no direct Line_Connections rule, "
                     f"{r['connection_model_fallback'] - r['connection_fallback_still_bad']} are accepted only by the "
                     f"model's reading (first station's pairs, un-flipped) and are not counted above; "
                     f"{r['connection_fallback_still_bad']} fail both readings")
    lines.append(f"[9] standard validator (reference/block_overlap.py): {ta['week_rows']} week rows, {ta['not_in_master']} "
                 f"runs not in Train_Master; block OVERLAPS: {ta['ta_block_overlaps']}; station OVERLAPS: "
                 f"{ta['ta_station_overlaps']}")
    problems = (s["structural_problems"] + c["overlaps"] + c["point_conflicts"] + r["violations"] +
                ta["ta_block_overlaps"] + ta["ta_station_overlaps"] + ta["not_in_master"])
    lines.append("\nVERDICT: " + ("feasible" if problems == 0 else f"{problems} problem(s)"))
    return lines


def completeness(stations, sched):
    """Counts and listing rows of booked trains (>= 2 stations on the timetable's stations) whose station list differs
    from the one in `stations` (station rows with a 'number' column)."""
    corridor = set(stations["Node"])
    booked = (sched[sched["MAVSTTNCODE"].isin(corridor)].sort_values(["MAVTRAINNUMBER", "MANSEQNUMBER"], kind="stable")
              .drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"]).groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].apply(list))
    booked = booked[booked.map(len) >= 2]
    ours = stations.sort_values(["number", "Entry_Time"], kind="stable").groupby("number")["Node"].apply(list)
    c = {"booked_trains": len(booked), "timetable_trains": len(ours), "missing_train": 0, "not_booked": 0,
         "skipped_station": 0, "extra_station": 0, "order": 0, "ends": 0}
    rows = []
    for t, b in booked.items():
        if t not in ours.index:
            c["missing_train"] += 1
            rows.append((t, "missing_train", ""))
            continue
        o = ours[t]
        problems = {"skipped_station": [s for s in b if s not in o], "extra_station": [s for s in o if s not in b]}
        problems["order"] = [] if [s for s in b if s in o] == [s for s in o if s in b] else ["differs"]
        problems["ends"] = [] if (o[0], o[-1]) == (b[0], b[-1]) else [f"{o[0]}->{o[-1]} vs {b[0]}->{b[-1]}"]
        for k, v in problems.items():
            if v:
                c[k] += 1
                rows.append((t, k, " ".join(map(str, v))))
    c["not_booked"] = int((~ours.index.isin(booked.index)).sum())
    return c, rows


def read_input(path):
    """Our table from a CSV, or from a workbook in the standard MIP_Output layout (.xlsx)."""
    if path.lower().endswith(".xlsx"):
        return ta_validate.from_ta_format(pd.read_excel(path))
    return read_table(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True)
    parser.add_argument("--window", action="store_true")
    parser.add_argument("--flex", type=int, default=600)
    parser.add_argument("--complete", action="store_true", help="also compare station lists with the booked schedule")
    parser.add_argument("--ta-week", action="store_true", help="expand the week with the standard validator's own day_to_week (slow)")
    parser.add_argument("--data", default=None, help="data folder (default: BTP_DATA_DIR / data/)")
    args = parser.parse_args(argv)
    df = read_input(args.input)
    origin = origins(common.schedule_columns(["MAVSTTNCODE", "MANWTTARVL"], args.data)) if args.window else None
    s = check_structure(df, running_days(common.master(args.data)), origin, args.flex)
    trains = {train_number(t) for t in df.dropna(subset=["Line_Assigned"])["Train"].unique()}
    tables = RuleTables(common.schedule_columns(RULE_COLUMNS, args.data), common.table("connections", args.data),
                        common.table("blocks", args.data), common.table("block_lines", args.data), trains)
    r = check_rules(df, tables)
    here, stem = os.path.dirname(os.path.abspath(args.input)), os.path.splitext(os.path.basename(args.input))[0]
    ta = ta_validate.validate(df, common.master(args.data), os.path.join(here, f"ta_{stem}"), ta_week=args.ta_week)
    print("\n".join(report(s, r, ta, args.window, args.flex)))
    if ta["week_rows"] == 0 and ta["station_rows"]:
        print("WARNING: the standard validator's week table is empty, so its checks saw nothing (Train_Master's train column read as "
              "numbers by its day_to_week; see btp/problem/ta_validate.py). Run without --ta-week.")
    rows = s["violation_rows"] + r["violation_rows"]
    if rows:
        out = os.path.join(here, f"check_{stem}_violations.csv")
        pd.DataFrame(rows).to_csv(out, index=False)
        print(f"violation rows written beside the input ({os.path.basename(out)})")
    if args.complete:
        c, listing = completeness(station_rows(df), common.schedule_columns(["MAVSTTNCODE", "MANSEQNUMBER"], args.data))
        print("\nCompleteness against the booked schedule (not part of the verdict):")
        for k, v in c.items():
            print(f"  {k:16s} {v}")
        if listing:
            out = os.path.join(here, f"check_{stem}_completeness.csv")
            pd.DataFrame(listing, columns=["train", "problem", "detail"]).to_csv(out, index=False)
            print(f"listing written beside the input ({os.path.basename(out)})")
    return s, r, ta


if __name__ == "__main__":
    main()
