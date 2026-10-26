"""Run the TA's overlap checks (reference/block_overlap.py, used unchanged) on one of our timetables. Counts only.

The TA's file calls its own functions with laptop paths when it is imported, so it cannot be imported or run as it
stands: its functions overlap() and station_overlap() are taken out of the file with ast and run as written. Around
them this tool does what the TA's script does by hand:
  1. our table (one row per node) -> the layout his code reads: one row per station with the previous block and line,
     the station and line, the next block and line, Entry_Time, Exit_Time and Block_Exit_Time (the next station's entry);
  2. the same week expansion as his day_to_week (a copy per running day of Train_Master MAVDAYSOFSRVC with times +
     86400 * day, and a '_Week_Up' copy +604800), written without the row-by-row DataFrame append (hours -> seconds).
His checks compare each row only with the row just before it, so a long stay that contains two later short ones can slip
through; the same two checks with a running maximum are reported next to his.

Usage: python -m btp.tools.ta_validate --input solution.csv [--validator reference/block_overlap.py]
The expanded table and his full listings go to output/reports/ (data-derived: gitignored); only counts are printed.
"""
import argparse
import ast
import contextlib
import io
import os
import re
import time

import pandas as pd

from btp import config
from btp.tools import common

COLUMNS = ["Train", "Prev_Block", "Prev_Block_Line", "Station", "Station_Line", "Next_Block", "Next_Block_Line",
           "Entry_Time", "Exit_Time", "Block_Exit_Time"]


def to_ta_format(ours):
    """One row per station visit in the TA's layout (times in seconds from the trip's first day)."""
    d = ours[["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"]].drop_duplicates(["Train", "Node"]).copy()
    d["is_block"] = d["Node"].astype(str).str.contains("-")
    d = d.sort_values(["Train", "Entry_Time", "is_block"], kind="stable")
    d["k"] = d.groupby(["Train", "is_block"]).cumcount()
    stations, blocks = d[~d["is_block"]].drop(columns="is_block"), d[d["is_block"]].drop(columns="is_block")
    out = stations.rename(columns={"Node": "Station", "Line_Assigned": "Station_Line"})
    nxt = blocks.rename(columns={"Node": "Next_Block", "Line_Assigned": "Next_Block_Line", "Exit_Time": "Block_Exit_Time"})
    out = out.merge(nxt[["Train", "k", "Next_Block", "Next_Block_Line", "Block_Exit_Time"]], on=["Train", "k"], how="left")
    prev = blocks.rename(columns={"Node": "Prev_Block", "Line_Assigned": "Prev_Block_Line"}).assign(k=lambda x: x["k"] + 1)
    out = out.merge(prev[["Train", "k", "Prev_Block", "Prev_Block_Line"]], on=["Train", "k"], how="left")
    return out[COLUMNS].reset_index(drop=True)


def expand_week(table, master):
    """The TA's day_to_week, vectorised. Returns (expanded table, number of trains not found in Train_Master)."""
    flags = master.drop_duplicates("MAVTRAINNUMBER").set_index("MAVTRAINNUMBER")["MAVDAYSOFSRVC"].str.split(",")
    number = table["Train"].str.split("_").str[0]
    days = pd.DataFrame([(t, d) for t, f in flags.items() for d in range(7) if len(f) == 7 and f[d].strip() == "1"],
                        columns=["number", "day"])
    t = table.assign(number=number).merge(days, on="number", how="inner")
    pieces = []
    for up in (0, 604800):
        p = t.copy()
        shift = 86400 * p["day"] + up
        p["Train"] = p["number"] + "_" + p["day"].astype(str) + ("_Week_Up" if up else "")
        for c in ("Entry_Time", "Exit_Time", "Block_Exit_Time"):
            p[c] = p[c] + shift
        pieces.append(p[COLUMNS])
    out = pd.concat(pieces).sort_values(["Train", "Entry_Time"], ascending=[True, True]).reset_index(drop=True)
    return out, int(number[~number.isin(flags.index)].nunique())


def load_ta_functions(path):
    """sort_block / overlap / station_overlap exactly as written in the TA's file, without its top-level calls."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    wanted = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("sort_block", "overlap", "station_overlap")]
    namespace = {"pd": pd}
    exec(compile(ast.Module(body=wanted, type_ignores=[]), path, "exec"), namespace)
    return namespace


def run_captured(fn):
    """Call one of the TA's functions, capture what it prints: (text, number of conflict rows)."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        fn()
    text = buffer.getvalue()
    return text, 0 if "Empty DataFrame" in text else sum(1 for line in text.splitlines() if re.match(r"^\s*\d+\s", line))


def running_max_counts(week):
    """The same two checks, each row compared with the latest end among all earlier rows of its group."""
    b = week.dropna(subset=["Next_Block"]).copy()
    b["key"] = b["Next_Block"].map(lambda x: "-".join(sorted(str(x).split("-"))))
    b = b.sort_values(["key", "Next_Block_Line", "Exit_Time", "Block_Exit_Time"])
    b["prev_end"] = b.groupby(["key", "Next_Block_Line"])["Block_Exit_Time"].transform(lambda s: s.cummax().shift(1))
    s = week.sort_values(["Station", "Station_Line", "Entry_Time", "Exit_Time"]).copy()
    s["prev_end"] = s.groupby(["Station", "Station_Line"])["Exit_Time"].transform(lambda x: x.cummax().shift(1))
    return int((b["Exit_Time"] < b["prev_end"]).sum()), int((s["Entry_Time"] < s["prev_end"]).sum())


def validate(table, master, validator, workdir):
    """Counts of the TA's checks on `table` (a solution table); the files go to workdir."""
    ours = to_ta_format(table)
    week, skipped = expand_week(ours, master)
    os.makedirs(workdir, exist_ok=True)
    week.to_excel(os.path.join(workdir, "MIP_Output_modified.xlsx"))
    namespace = load_ta_functions(validator)
    pd.set_option("display.width", 400)
    pd.set_option("display.max_rows", None)
    pd.set_option("display.max_columns", None)
    here = os.getcwd()
    os.chdir(workdir)               # his functions read "MIP_Output_modified.xlsx" from the current folder
    try:
        text_b, n_block = run_captured(namespace["overlap"])
        text_s, n_station = run_captured(namespace["station_overlap"])
    finally:
        os.chdir(here)
    with open(os.path.join(workdir, "ta_overlap_output.txt"), "w") as fh:
        fh.write("=== overlap() (blocks) ===\n" + text_b + "\n=== station_overlap() ===\n" + text_s)
    running_block, running_station = running_max_counts(week)
    return {"station_rows": len(ours), "trains": ours["Train"].nunique(), "week_rows": len(week),
            "not_in_master": skipped, "ta_block_overlaps": n_block, "ta_station_overlaps": n_station,
            "running_max_block_overlaps": running_block, "running_max_station_overlaps": running_station}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=None, help="solution.csv (default: the newest results/directional*/...)")
    parser.add_argument("--validator", default=os.path.join(config.PROJECT_DIR, "reference", "block_overlap.py"))
    parser.add_argument("--data", default=None)
    args = parser.parse_args(argv)
    path = args.input or common.latest_solution()
    table = common.ours(path)[0]
    run_name = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(path)))) or "run"
    workdir = config.guard_not_data_dir(os.path.join(config.REPORTS_DIR, f"ta_validation_{run_name}_{time.strftime('%Y%m%d_%H%M%S')}"))
    counts = validate(table, common.master(args.data), args.validator, workdir)
    print(f"timetable: {path}")
    print(f"  station rows in the TA's layout {counts['station_rows']:,} ({counts['trains']:,} runs); week-expanded rows "
          f"{counts['week_rows']:,}; trains not in Train_Master: {counts['not_in_master']}")
    print(f"  TA block check   : {counts['ta_block_overlaps']:,} overlapping rows")
    print(f"  TA station check : {counts['ta_station_overlaps']:,} overlapping rows")
    print(f"  with a running maximum: blocks {counts['running_max_block_overlaps']:,} | stations "
          f"{counts['running_max_station_overlaps']:,}")
    print("  (rows of the week-expanded table, so one conflict can appear several times; listings are in the reports "
          "folder, not printed)")
    return counts


if __name__ == "__main__":
    main()
