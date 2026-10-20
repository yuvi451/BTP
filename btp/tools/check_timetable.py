"""Independent structure / conflict checker for a timetable (counts only; rows go to a CSV beside the input).

  1. duplicate rows (a node written by two segments) must agree; 2. routes alternate station / block;
  3. exit = next entry, no negative durations; 4. no two runs on one line of one station or block (A-B = B-A) at
  once on the repeating week (--calendar single is a wrong-on-purpose diagnostic: every run on day 0 only);
  5. --window: a run whose first row is its true origin starts within +/- --flex s of its booked time.

Usage: python -m btp.tools.check_timetable --input TIMETABLE [--calendar weekly|single|both] [--window] [--flex 600]
"""
import argparse
import os

import pandas as pd

from btp.problem.checks import check_structure, origins
from btp.problem.rules import running_days
from btp.problem.timetable import read_table
from btp.tools import common


def report(r, calendars, flex=None):
    """The original check_timetable.py printout of a check_structure() result."""
    lines = [f"Rows read: {r['rows']}   runs (train-days): {r['runs']}   distinct trains: {r['trains']}   nodes: {r['nodes']}",
             f"[1] duplicate (train,node) rows from overlapping segments: {r['duplicate_groups']}; "
             f"disagreeing duplicates: {r['disagreeing_duplicates']}",
             f"[2] trains whose nodes do not alternate station/block (missing or extra nodes): {r['pattern_breaks']}",
             f"[3] continuity breaks (exit != next entry): {r['continuity_breaks']}; negative durations: {r['negative_durations']}"]
    skipped = f" (rows without a line skipped: {r['rows_without_line']})" if r["rows_without_line"] else ""
    for cal in calendars:
        c = r[cal]
        lines.append(f"[4:{cal}] line groups checked: {c['line_groups']}{skipped}; OVERLAPS: {c['overlaps']}; "
                     f"zero-length stops inside another run: {c['point_conflicts']}; overlaps between two days of the "
                     f"same train: {c['same_train_overlaps']}")
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True)
    parser.add_argument("--calendar", choices=["weekly", "single", "both"], default="weekly")
    parser.add_argument("--window", action="store_true")
    parser.add_argument("--flex", type=int, default=600)
    parser.add_argument("--data", default=None, help="data folder (default: BTP_DATA_DIR / data/)")
    args = parser.parse_args(argv)
    calendars = ["single", "weekly"] if args.calendar == "both" else [args.calendar]
    days = running_days(common.master(args.data)) if "weekly" in calendars else {}
    origin = origins(common.schedule_columns(["MAVSTTNCODE", "MANWTTARVL"], args.data)) if args.window else None
    r = check_structure(read_table(args.input), days, calendars, origin, args.flex)
    print("\n".join(report(r, calendars, args.flex)))
    if r["violation_rows"]:
        stem = os.path.splitext(os.path.basename(args.input))[0]
        out = os.path.join(os.path.dirname(os.path.abspath(args.input)), f"check_{stem}_violations.csv")
        pd.DataFrame(r["violation_rows"]).to_csv(out, index=False)
        print(f"    violation rows written beside the input ({os.path.basename(out)})")
    if args.window:
        print(f"[5] start window +/-{args.flex}s: applies to {r['window_applicable']} runs whose first row is the true "
              f"origin; outside the window: {r['window_violations']}; largest deviation: {r['window_worst']:.0f}s")
    else:
        print("[5] start window: not checked (use --window)")
    print("\nVERDICT:", f"structure {'OK' if r['structural_problems'] == 0 else str(r['structural_problems']) + ' problem(s)'}; "
          + "; ".join(f"{cal}-calendar overlaps {r[cal]['overlaps']}" for cal in calendars))
    return r


if __name__ == "__main__":
    main()
