"""
Independent checker for a (stitched or undecomposed) timetable.

It does NOT trust the solver: it re-tests rules on the final table of
(Train, Node, Entry_Time, Exit_Time, Line_Assigned) rows, where Train is "<number>_<day>" and a node is a
station code or a block "A-B". Input is a results .xlsx written by export_results.py or by
run_directional_pipeline.py (extra columns such as Segment/Direction are ignored).

Checks
  1. Duplicate rows (a node written by two segments) must agree on entry, exit and line; they are then merged.
  2. Route structure: per train, nodes ordered by (entry, exit) must alternate station, block, station...
  3. Continuity: each node's exit equals the next node's entry; no negative durations.
  4. Resource conflicts: no two occupancies of the same line of the same station or block (A-B and B-A are
     one physical block) may overlap in time on a repeating week (604800 s). A zero-length stop strictly inside
     another occupancy is counted separately. Every train in these tables is ONE run labelled "_0": a weekly
     pattern that repeats at the same time on each weekday the train runs (Train_Master, MAVDAYSOFSRVC), which is
     also how the solver builds its intervals (Entry + weekday*86400). Calendars (--calendar):
       weekly : (default, the correct one) each run is expanded over the weekdays its train runs.
       single : diagnostic only. Each run counted once at its own time, i.e. as if every train ran only on day 0.
                That is wrong for these tables and flags trains that never share a weekday; do not use it for
                a verdict.
       both   : prints the two.
     The weekly calendar reads Train_Master through config.py (nothing is printed from it).
  5. Optional (--window): a train whose first row is its true origin starts within +/- flex seconds of its
     scheduled time (reads the schedule through config.py; counts only are printed).

Not checked here: minimum running and dwell times, and that consecutive line choices are valid
connections. Those are in check_rules.py, which re-derives the rules from the raw CSVs.

Only counts are printed. Detailed violation rows go to a CSV beside the input file.

Usage:
    python check_timetable.py --input results_file.xlsx [--calendar weekly|single|both] [--window] [--flex 600]
"""
import argparse
import os
import sys

import pandas as pd

WEEK = 604800
DAY = 86400
REQUIRED = ["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"]


def canonical(node):
    return "-".join(sorted(node.split("-"))) if "-" in node else node


def is_block(node):
    return "-" in node


def find_conflicts(runs):
    """runs: list of (start, end, run_id) for one line of one resource. Returns {(id_a, id_b): (kind, seconds)}."""
    items = []
    for s, e, rid in runs:
        duration = e - s
        s0 = s % WEEK
        for shift, original in ((-WEEK, False), (0, True), (WEEK, False)):
            items.append((s0 + shift, s0 + shift + duration, rid, original))
    items.sort(key=lambda x: (x[0], x[1]))

    found = {}
    active = []
    for start, end, rid, original in items:
        active = [a for a in active if a[1] > start]
        for a_start, a_end, a_rid, a_original in active:
            if a_rid == rid or not (original or a_original):
                continue
            key = (min(a_rid, rid), max(a_rid, rid))
            if end > start:
                if a_end > a_start:
                    found[key] = ("overlap", min(a_end, end) - start)
            else:
                if a_start < start < a_end:
                    found.setdefault(key, ("point", 0))
        active.append((start, end, rid, original))
    return found


def load(path):
    df = pd.read_excel(path)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        sys.exit(f"Input is missing columns: {missing}")
    df = df[REQUIRED].copy()
    df["Train"] = df["Train"].astype(str)
    df["Node"] = df["Node"].astype(str)
    return df


def running_days():
    """train number -> list of weekday indices (0..6) it runs, from Train_Master."""
    from config import TRAIN_MASTER_PATH
    tm = pd.read_csv(TRAIN_MASTER_PATH, low_memory=False, usecols=["MAVTRAINNUMBER", "MAVDAYSOFSRVC"])
    days = {}
    for number, flags in zip(tm["MAVTRAINNUMBER"], tm["MAVDAYSOFSRVC"]):
        try:
            days[int(number)] = [i for i, v in enumerate(str(flags).split(",")[:7]) if int(v) == 1]
        except ValueError:
            pass
    return days


def conflict_count(work, calendar, days):
    """Returns (rows, n_overlap, n_point, n_same_train, groups_checked) for one calendar."""
    rows, n_overlap, n_point, n_same_train, checked = [], 0, 0, 0, 0
    for (key, line), g in work.groupby(["key", "Line_Assigned"], sort=False):
        if len(g) < 2:
            continue
        checked += 1
        trains = g["Train"].tolist()
        runs = []
        for i, (train, s, e) in enumerate(zip(g["Train"], g["Entry_Time"], g["Exit_Time"])):
            if calendar == "single":
                shifts = [0]
            else:
                shifts = [ind * DAY for ind in days.get(int(train.split("_")[0]), [0])]
            for sh in shifts:
                runs.append((int(s) + sh, int(e) + sh, i))
        for (a, b), (kind, seconds) in find_conflicts(runs).items():
            same = trains[a].split("_")[0] == trains[b].split("_")[0]
            n_overlap += kind == "overlap"
            n_point += kind == "point"
            n_same_train += int(same)
            rows.append({"calendar": calendar, "kind": kind, "node": key, "line": line, "train_a": trains[a],
                         "train_b": trains[b], "overlap_seconds": seconds, "same_train_other_day": same})
    return rows, n_overlap, n_point, n_same_train, checked


def run_checks(df, args, out_path):
    print(f"Rows read: {len(df)}   runs (train-days): {df['Train'].nunique()}   "
          f"distinct trains: {df['Train'].str.split('_').str[0].nunique()}   nodes: {df['Node'].nunique()}")

    # 1. duplicates
    dup_groups = df.groupby(["Train", "Node"]).size()
    dup_groups = dup_groups[dup_groups > 1]
    inconsistent = 0
    if len(dup_groups):
        sub = df.merge(dup_groups.rename("n").reset_index(), on=["Train", "Node"])
        inconsistent = int((sub.groupby(["Train", "Node"])[["Entry_Time", "Exit_Time", "Line_Assigned"]]
                            .nunique(dropna=False).max(axis=1) > 1).sum())
    print(f"[1] duplicate (train,node) rows from overlapping segments: {len(dup_groups)}; "
          f"disagreeing duplicates: {inconsistent}")
    df = df.drop_duplicates(["Train", "Node"], keep="first")

    # 2/3. structure and continuity
    pattern_breaks = gaps = negative = 0
    for train, g in df.groupby("Train", sort=False):
        g = g.sort_values(["Entry_Time", "Exit_Time"], kind="stable")
        types = [is_block(n) for n in g["Node"].tolist()]
        if any(types[i] == types[i + 1] for i in range(len(types) - 1)):
            pattern_breaks += 1
        entry = g["Entry_Time"].to_numpy()
        exit_ = g["Exit_Time"].to_numpy()
        negative += int((exit_ < entry).sum())
        gaps += int((exit_[:-1] != entry[1:]).sum())
    print(f"[2] trains whose nodes do not alternate station/block (missing or extra nodes): {pattern_breaks}")
    print(f"[3] continuity breaks (exit != next entry): {gaps}; negative durations: {negative}")

    # 4. resource conflicts
    work = df.dropna(subset=["Line_Assigned"]).copy()
    skipped = len(df) - len(work)
    work["key"] = work["Node"].map(canonical)
    work["Line_Assigned"] = work["Line_Assigned"].astype(int)
    calendars = ["single", "weekly"] if args.calendar == "both" else [args.calendar]
    days = running_days() if "weekly" in calendars else None
    all_rows, hard = [], {}
    for cal in calendars:
        rows, n_overlap, n_point, n_same, checked = conflict_count(work, cal, days)
        all_rows += rows
        hard[cal] = n_overlap
        print(f"[4:{cal}] line groups checked: {checked}"
              f"{f' (rows without a line skipped: {skipped})' if skipped else ''}; "
              f"OVERLAPS: {n_overlap}; zero-length stops inside another run: {n_point}; "
              f"overlaps between two days of the same train: {n_same}")
    if all_rows:
        pd.DataFrame(all_rows).to_csv(out_path, index=False)
        print(f"    violation rows written beside the input ({os.path.basename(out_path)})")

    # 5. optional start window
    window_bad = 0
    if args.window:
        from config import TRAIN_SCHEDULE_PATH
        sched = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False,
                            usecols=["MAVTRAINNUMBER", "MAVSTTNCODE", "MANWTTARVL"])
        first = sched.groupby("MAVTRAINNUMBER").first()
        applicable = 0
        worst = 0
        for train, g in df.groupby("Train", sort=False):
            number, day = train.split("_")
            number = int(number)
            if number not in first.index:
                continue
            g = g.sort_values(["Entry_Time", "Exit_Time"], kind="stable")
            if g.iloc[0]["Node"] != first.loc[number, "MAVSTTNCODE"]:
                continue
            applicable += 1
            scheduled = first.loc[number, "MANWTTARVL"] + DAY * int(day)
            dev = ((g.iloc[0]["Entry_Time"] - scheduled + WEEK / 2) % WEEK) - WEEK / 2
            worst = max(worst, abs(dev))
            window_bad += abs(dev) > args.flex
        print(f"[5] start window +/-{args.flex}s: applies to {applicable} runs whose first row is the true origin; "
              f"outside the window: {window_bad}; largest deviation: {worst:.0f}s")
    else:
        print("[5] start window: not checked (use --window)")

    structural = inconsistent + pattern_breaks + gaps + negative + window_bad
    print("\nVERDICT:",
          f"structure {'OK' if structural == 0 else str(structural) + ' problem(s)'}; "
          + "; ".join(f"{cal}-calendar overlaps {n}" for cal, n in hard.items()))
    return structural, hard


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True, help="Results .xlsx (long format)")
    parser.add_argument("--calendar", choices=["weekly", "single", "both"], default="weekly")
    parser.add_argument("--window", action="store_true", help="Also check the +/-flex start window (reads the schedule)")
    parser.add_argument("--flex", type=int, default=600)
    args = parser.parse_args()
    stem = os.path.splitext(os.path.basename(args.input))[0]
    out = os.path.join(os.path.dirname(os.path.abspath(args.input)), f"check_{stem}_violations.csv")
    run_checks(load(args.input), args, out)
