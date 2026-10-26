"""Run the TA's overlap checks (reference/block_overlap.py, used unchanged) on one of our timetables. Counts only.

The TA's file calls its own functions with laptop paths when it is imported, so it cannot be imported or run as it
stands: its functions are taken out of the file with ast and run as written. Around them this tool does what the TA's
script does by hand:
  1. our table (one row per node) -> MIP_Output_BTP.xlsx, the layout his day_to_week reads: one row per station visit
     with exactly his ten columns (Train, Prev_Block, Prev_Block_Line, Station, Station_Line, Next_Block,
     Next_Block_Line, Entry_Time, Exit_Time, Block_Exit_Time = the next station's entry), his script's input;
  2. the week expansion -> MIP_Output_modified.xlsx: a copy per running day of Train_Master MAVDAYSOFSRVC with times
     + 86400 * day, and a '_Week_Up' copy + 604800. By default a vectorised copy of his day_to_week (identical output,
     tests/test_tools.py checks it against his); --ta-week runs his own, which appends row by row (hours on the corridor);
  3. his overlap() (blocks) and station_overlap(), whose printed conflict rows are counted.
His checks compare each row only with the row just before it; btp.tools.check does the complete overlap check.

Usage: python -m btp.tools.ta_validate --input solution.csv [--ta-week] [--validator reference/block_overlap.py]
The two workbooks and his listings go to output/reports/ (data-derived: gitignored); only counts are printed.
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
OURS_FILE, WEEK_FILE = "MIP_Output_BTP.xlsx", "MIP_Output_modified.xlsx"     # his overlap() reads WEEK_FILE
TA_FILE = os.path.join(config.PROJECT_DIR, "reference", "block_overlap.py")
WIDE = ("display.width", 400, "display.max_rows", None, "display.max_columns", None)   # his listings printed whole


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
    """His day_to_week, vectorised. Returns (expanded table, number of trains not found in Train_Master)."""
    flags = master.drop_duplicates("MAVTRAINNUMBER").set_index("MAVTRAINNUMBER")["MAVDAYSOFSRVC"].str.split(",")
    number = table["Train"].str.split("_").str[0]
    days = pd.DataFrame([(t, d) for t, f in flags.items() for d in range(7) if len(f) >= 7 and f[d] == "1"],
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
    """Every function of the TA's file exactly as written, without its top-level calls."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    namespace = {"pd": pd}
    exec(compile(ast.Module(body=functions, type_ignores=[]), path, "exec"), namespace)
    return namespace


def run_captured(fn, *args):
    """Call one of the TA's functions, capture what it prints: (text, number of conflict rows)."""
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        fn(*args)
    text = buffer.getvalue()
    return text, 0 if "Empty DataFrame" in text else sum(1 for line in text.splitlines() if re.match(r"^\s*\d+\s", line))


def validate(table, master, workdir, validator=TA_FILE, ta_week=False):
    """Counts of the TA's checks on `table` (a solution table; master = Train_Master as btp reads it, train numbers as
    text). Our workbook, the week workbook and his listings go to workdir."""
    ours = to_ta_format(table.astype({"Train": str, "Node": str}))
    workdir = os.path.abspath(workdir)
    os.makedirs(workdir, exist_ok=True)
    ours.to_excel(os.path.join(workdir, OURS_FILE), index=False)
    ta = load_ta_functions(validator)
    here = os.getcwd()
    os.chdir(workdir)               # his functions read and write their workbooks in the current folder
    try:
        with pd.option_context(*WIDE):
            if ta_week:             # a UTF-8 copy: his plain read_csv fails on undecodable bytes
                master.to_csv("Train_Master_utf8.csv", index=False)
                text_w, _ = run_captured(ta["day_to_week"], "Train_Master_utf8.csv", OURS_FILE)
                week = pd.read_excel(WEEK_FILE, index_col=0)
                skipped = len({line.split()[1] for line in text_w.splitlines() if line.startswith("Skipping ")})
            else:
                week, skipped = expand_week(ours, master)
                week.to_excel(WEEK_FILE)
            text_b, n_block = run_captured(ta["overlap"])
            text_s, n_station = run_captured(ta["station_overlap"])
    finally:
        os.chdir(here)
    with open(os.path.join(workdir, "ta_overlap_output.txt"), "w") as fh:
        fh.write("=== overlap() (blocks) ===\n" + text_b + "\n=== station_overlap() ===\n" + text_s)
    return {"station_rows": len(ours), "trains": ours["Train"].nunique(), "week_rows": len(week),
            "not_in_master": skipped, "ta_block_overlaps": n_block, "ta_station_overlaps": n_station}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=None, help="solution.csv (default: the newest results/directional*/...)")
    parser.add_argument("--validator", default=TA_FILE)
    parser.add_argument("--ta-week", action="store_true", help="expand the week with the TA's own day_to_week (slow)")
    parser.add_argument("--data", default=None)
    args = parser.parse_args(argv)
    path = args.input or common.latest_solution()
    table = common.ours(path)[0]
    run_name = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(path)))) or "run"
    workdir = config.guard_not_data_dir(os.path.join(config.REPORTS_DIR, f"ta_validation_{run_name}_{time.strftime('%Y%m%d_%H%M%S')}"))
    counts = validate(table, common.master(args.data), workdir, args.validator, args.ta_week)
    print(f"timetable: {path}")
    print(f"  station rows in the TA's layout {counts['station_rows']:,} ({counts['trains']:,} runs); week-expanded rows "
          f"{counts['week_rows']:,}; trains not in Train_Master: {counts['not_in_master']}")
    print(f"  TA block check   : {counts['ta_block_overlaps']:,} overlapping rows")
    print(f"  TA station check : {counts['ta_station_overlaps']:,} overlapping rows")
    print(f"  (rows of the week-expanded table, so one conflict can appear several times; {OURS_FILE}, the week "
          "table and his listings are in the reports folder, not printed)")
    if counts["week_rows"] == 0 and counts["station_rows"]:
        print("  WARNING: the week table is empty, so the checks above saw nothing. His day_to_week matches a train by "
              "comparing Train_Master's train column with text; when every number in that column is numeric, pandas "
              "reads it as numbers and no train matches. Run without --ta-week (the same expansion, train numbers "
              "read as text).")
    return counts


if __name__ == "__main__":
    main()
