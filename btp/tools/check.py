"""Independent feasibility check of a timetable file (counts only; violation rows go to a CSV beside the input).

Structure: duplicate (train, node) rows agree, routes alternate station / block, exit = next entry, no negative
durations, no two runs on one line of one station or block (A-B = B-A) at once on the repeating week, and with
--window each run whose first row is its true origin starts within +/- --flex s of its booked time.
Rules: stay >= required halt, block time >= running time + allowances, every (line, line) step an allowed
connection. Rules are re-derived from the raw CSVs, not from the model (btp/problem/checks.py).
TA: the TA's block and station overlap checks (reference/block_overlap.py, unchanged; btp/tools/ta_validate.py), his
files in ta_<input name>/ beside the input.

Usage: python -m btp.tools.check --input TIMETABLE [--window] [--flex 600] [--data DIR]
"""
import argparse
import os

import pandas as pd

from btp.problem.checks import RuleTables, check_rules, check_structure, origins
from btp.problem.rules import running_days, train_number
from btp.problem.timetable import read_table
from btp.tools import common, ta_validate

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
    lines.append(f"[9] TA's checks (reference/block_overlap.py): {ta['week_rows']} week rows, {ta['not_in_master']} "
                 f"runs not in Train_Master; block OVERLAPS: {ta['ta_block_overlaps']}; station OVERLAPS: "
                 f"{ta['ta_station_overlaps']}")
    problems = (s["structural_problems"] + c["overlaps"] + c["point_conflicts"] + r["violations"] +
                ta["ta_block_overlaps"] + ta["ta_station_overlaps"] + ta["not_in_master"])
    lines.append("\nVERDICT: " + ("feasible" if problems == 0 else f"{problems} problem(s)"))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True)
    parser.add_argument("--window", action="store_true")
    parser.add_argument("--flex", type=int, default=600)
    parser.add_argument("--data", default=None, help="data folder (default: BTP_DATA_DIR / data/)")
    args = parser.parse_args(argv)
    df = read_table(args.input)
    origin = origins(common.schedule_columns(["MAVSTTNCODE", "MANWTTARVL"], args.data)) if args.window else None
    s = check_structure(df, running_days(common.master(args.data)), origin, args.flex)
    trains = {train_number(t) for t in df.dropna(subset=["Line_Assigned"])["Train"].unique()}
    tables = RuleTables(common.schedule_columns(RULE_COLUMNS, args.data), common.table("connections", args.data),
                        common.table("blocks", args.data), common.table("block_lines", args.data), trains)
    r = check_rules(df, tables)
    here, stem = os.path.dirname(os.path.abspath(args.input)), os.path.splitext(os.path.basename(args.input))[0]
    ta = ta_validate.validate(df, common.master(args.data), os.path.join(here, f"ta_{stem}"))
    print("\n".join(report(s, r, ta, args.window, args.flex)))
    rows = s["violation_rows"] + r["violation_rows"]
    if rows:
        out = os.path.join(here, f"check_{stem}_violations.csv")
        pd.DataFrame(rows).to_csv(out, index=False)
        print(f"violation rows written beside the input ({os.path.basename(out)})")
    return s, r, ta


if __name__ == "__main__":
    main()
