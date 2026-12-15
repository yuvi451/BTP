"""Write a timetable in the layout of the railway's schedule file (Train_Schedule_Visualisation_4.csv): same
columns, order and rows for the trains we scheduled, with our times in MANWTTARVL (entry at the station),
MANWTTDPRT (exit) and MANWTTNEXTARVL (entry at the next station), MANWTTDAYOFRUN moved by the whole days our
arrival moved, plus STATION_LINE and BLOCK_LINE. Every other column is copied as text. Prints counts only;
the file goes to output/reports/.

Usage: python -m btp.tools.export_original_format [--input TIMETABLE]
"""
import argparse
import os

import numpy as np
import pandas as pd

from btp.tools import common


def leaving_block_lines(ours):
    """(number, node, block_line): the line of the block that follows each station row in time."""
    s = ours.sort_values(["number", "Entry_Time", "Exit_Time"], kind="stable").reset_index(drop=True)
    s["is_block"] = s["Node"].str.contains("-")
    s["next_line"] = s.groupby("number")["Line_Assigned"].shift(-1)
    s["next_is_block"] = s.groupby("number")["is_block"].shift(-1)
    leaving = s[(~s["is_block"]) & (s["next_is_block"] == True)]   # noqa: E712 (NaN-safe)
    return leaving[["number", "Node", "next_line"]].rename(columns={"next_line": "block_line"})


def export(ours, stations, raw):
    """(table in the railway's layout, matched-row mask, day shift, next-entry series)."""
    stations = stations.merge(leaving_block_lines(ours), on=["number", "Node"], how="left")
    columns = [c for c in raw.columns if not (c == "" or str(c).startswith("Unnamed"))]
    raw = raw[columns].copy()
    raw["_n"] = pd.to_numeric(raw["MAVTRAINNUMBER"], errors="coerce")
    raw = raw[raw["_n"].isin(set(stations["number"]))].copy()
    raw["_row"] = np.arange(len(raw))
    raw = raw.merge(stations[["number", "Node", "Entry_Time", "Exit_Time", "Line_Assigned", "block_line"]],
                    left_on=["_n", "MAVSTTNCODE"], right_on=["number", "Node"], how="left").sort_values("_row")
    raw["_next_entry"] = raw.groupby("_n")["Entry_Time"].shift(-1)
    matched = raw["Entry_Time"].notna()
    old_arr, old_dep, old_next = (pd.to_numeric(raw[c], errors="coerce") for c in ("MANWTTARVL", "MANWTTDPRT", "MANWTTNEXTARVL"))
    new_arr, new_dep = raw["Entry_Time"], raw["Exit_Time"]
    new_next = raw["_next_entry"].where(raw["_next_entry"].notna(), new_dep + (old_next - old_dep))
    moved = (new_arr // 86400) - (old_arr // 86400)
    new_day = pd.to_numeric(raw["MANWTTDAYOFRUN"], errors="coerce") + moved
    out = raw[columns].copy()
    for col, vals in (("MANWTTARVL", new_arr), ("MANWTTDPRT", new_dep), ("MANWTTNEXTARVL", new_next), ("MANWTTDAYOFRUN", new_day)):
        out[col] = np.where(matched, vals.where(matched).round().astype("Int64").astype(str), raw[col])
    out["STATION_LINE"] = np.where(matched, raw["Line_Assigned"].astype("Int64").astype(str), "")
    out["BLOCK_LINE"] = np.where(matched & raw["block_line"].notna(), raw["block_line"].astype("Int64").astype(str), "")
    return out, matched, moved, raw["_next_entry"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=None)
    ap.add_argument("--data", default=None)
    args = ap.parse_args(argv)
    path = args.input or common.latest_solution()
    ours, stations = common.ours(path)
    ours["Node"] = ours["Node"].astype(str)
    raw = pd.read_csv(common.data_path("schedule", args.data), dtype=str, keep_default_na=False, low_memory=False)
    out, matched, moved, next_entry = export(ours, stations, raw)
    dest = common.report_path("timetable_original_format")
    out.to_csv(dest, index=False)
    print(f"our timetable: {os.path.basename(path)}")
    print(f"rows written: {len(out):,} | trains: {out['MAVTRAINNUMBER'].nunique():,} | columns: {out.shape[1]} "
          f"({out.shape[1] - 2} of the railway's + STATION_LINE, BLOCK_LINE)")
    print(f"rows with no match in our timetable (left as the railway's values): {int((~matched).sum()):,}")
    print(f"rows where the last station has no next station (kept the railway's offset): {int(next_entry.isna().sum()):,}")
    print(f"rows whose day-of-run changed: {int((moved.fillna(0) != 0).sum()):,}")
    print(f"rows with no block line (last station of a trip): {int((out['BLOCK_LINE'] == '').sum()):,}")
    print(f"saved: {os.path.basename(dest)} ({os.path.getsize(dest) / 1e6:.1f} MB)")
    return out


if __name__ == "__main__":
    main()
