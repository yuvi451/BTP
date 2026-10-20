"""
Write our timetable in the layout of the railway's schedule file.

Same columns, same order and same rows as Train_Schedule_Visualisation_4.csv for the trains we scheduled. Our times replace
    MANWTTARVL      <- our entry time at the station
    MANWTTDPRT      <- our exit time at the station
    MANWTTNEXTARVL  <- our entry time at the next station
and MANWTTDAYOFRUN moves by the number of whole days our arrival moved. Two columns are added at the end with the tracks we chose:
    STATION_LINE, BLOCK_LINE
Every other column is copied unchanged from the railway's file (as text, so the values are written back exactly).

Reads data only through config.py. Prints counts only.

Usage:  python export_original_format.py [--input our_result.xlsx]
"""
import argparse
import glob
import os
import sys
import time

import numpy as np
import pandas as pd

from config import TRAIN_SCHEDULE_PATH


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=None)
    args = ap.parse_args()
    folder = os.environ["BTP_RESULTS_DIR"]
    path = args.input or sorted(glob.glob(os.path.join(folder, "directional_combined_0_250_*.xlsx")), key=os.path.getmtime)[-1]

    ours = pd.read_excel(path)
    ours["number"] = ours["Train"].astype(str).str.split("_").str[0].astype(int)
    ours["node"] = ours["Node"].astype(str)
    is_block = ours["node"].str.contains("-")
    stations = ours[~is_block].drop_duplicates(["number", "node"]).copy()
    # the track used on the block that leaves each station: the block row that follows the station row in time
    blocks = ours[is_block].drop_duplicates(["number", "node"])
    ours_sorted = ours.sort_values(["number", "Entry_Time", "Exit_Time"], kind="stable").reset_index(drop=True)
    ours_sorted["is_block"] = ours_sorted["node"].str.contains("-")
    ours_sorted["next_line"] = ours_sorted.groupby("number")["Line_Assigned"].shift(-1)
    ours_sorted["next_is_block"] = ours_sorted.groupby("number")["is_block"].shift(-1)
    leaving = ours_sorted[(~ours_sorted["is_block"]) & (ours_sorted["next_is_block"] == True)][["number", "node", "next_line"]]
    stations = stations.merge(leaving.rename(columns={"next_line": "block_line"}), on=["number", "node"], how="left")

    raw = pd.read_csv(TRAIN_SCHEDULE_PATH, dtype=str, keep_default_na=False, low_memory=False)
    first = raw.columns[0]
    index_col = first if (first == "" or str(first).startswith("Unnamed")) else None
    if index_col is not None:
        raw = raw.drop(columns=[index_col])
    raw["_n"] = pd.to_numeric(raw["MAVTRAINNUMBER"], errors="coerce")
    raw = raw[raw["_n"].isin(set(stations["number"]))].copy()
    raw["_seq"] = pd.to_numeric(raw["MANSEQNUMBER"], errors="coerce")
    raw["_row"] = np.arange(len(raw))
    key = stations.set_index(["number", "node"])
    raw = raw.merge(stations[["number", "node", "Entry_Time", "Exit_Time", "Line_Assigned", "block_line"]],
                    left_on=["_n", "MAVSTTNCODE"], right_on=["number", "node"], how="left").sort_values("_row")

    # next station's entry time within each train, in the railway's own row order
    raw["_next_entry"] = raw.groupby("_n")["Entry_Time"].shift(-1)
    matched = raw["Entry_Time"].notna()
    old_arr = pd.to_numeric(raw["MANWTTARVL"], errors="coerce")
    old_dep = pd.to_numeric(raw["MANWTTDPRT"], errors="coerce")
    old_next = pd.to_numeric(raw["MANWTTNEXTARVL"], errors="coerce")
    new_arr, new_dep = raw["Entry_Time"], raw["Exit_Time"]
    # last row of a train has no next station: keep the railway's own offset from departure
    new_next = raw["_next_entry"].where(raw["_next_entry"].notna(), new_dep + (old_next - old_dep))
    day_old = pd.to_numeric(raw["MANWTTDAYOFRUN"], errors="coerce")
    moved = (new_arr // 86400) - (old_arr // 86400)
    new_day = day_old + moved

    out = raw[list(pd.read_csv(TRAIN_SCHEDULE_PATH, nrows=0).columns[1 if index_col is not None else 0:])].copy()
    for col, vals in (("MANWTTARVL", new_arr), ("MANWTTDPRT", new_dep), ("MANWTTNEXTARVL", new_next), ("MANWTTDAYOFRUN", new_day)):
        s = vals.where(matched)
        out[col] = np.where(matched, s.round().astype("Int64").astype(str), raw[col])
    out["STATION_LINE"] = np.where(matched, raw["Line_Assigned"].astype("Int64").astype(str), "")
    out["BLOCK_LINE"] = np.where(matched & raw["block_line"].notna(), raw["block_line"].astype("Int64").astype(str), "")

    name = f"timetable_original_format_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    dest = os.path.join(folder, name)
    out.to_csv(dest, index=False)

    # ---- counts only
    print(f"our timetable: {os.path.basename(path)}")
    print(f"rows written: {len(out):,} | trains: {out['MAVTRAINNUMBER'].nunique():,} | columns: {out.shape[1]} "
          f"({out.shape[1] - 2} of the railway's + STATION_LINE, BLOCK_LINE)")
    print(f"rows with no match in our timetable (left as the railway's values): {int((~matched).sum()):,}")
    print(f"rows where the last station has no next station (kept the railway's offset): {int(raw['_next_entry'].isna().sum()):,}")
    print(f"rows whose day-of-run changed: {int((moved.fillna(0) != 0).sum()):,}")
    print(f"rows with no block line (last station of a trip): {int((out['BLOCK_LINE'] == '').sum()):,}")
    print(f"saved: {name} ({os.path.getsize(dest) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
