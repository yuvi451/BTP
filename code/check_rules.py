"""
Rule checker for a (stitched or undecomposed) timetable: minimum times and valid line connections.

Companion to check_timetable.py (structure, continuity, resource conflicts). This one tests the two
model rules that file cannot, WITHOUT using the model's own preprocessing (Data_Preparation, ~17 min at
300 trains). The rules are re-derived here, in one pass over the raw CSVs, from the same source columns
the model uses. So a mistake in the model's data preparation would show up as a disagreement, and the
check is independent of the solver and of the stitching.

Rules tested, per train, on nodes ordered by (entry, exit):
  A. Dwell      : at every station, Exit - Entry >= halt, where halt = MANCSTPGTIME raised to 300 / 600 / 1200 s
                  for reversal (MACRVSLSTTN) / crew change (MACCREWCHNG) / loco change (MACLOCOCHANGE).
  B. Running    : for every block, Entry(next station) - Entry(block) >= MANRUNTIME + eng + traffic allowance.
                  Each allowance is int(length*480/100) s, except 60 s when the running distance counter reaches
                  25 km (then the counter drops by 25). The counter starts at 0 at the train's first block IN THE
                  TABLE, which is what the undecomposed model does for the same stations and what the
                  decomposition's DISTANCE_OFFSET carry reproduces. Block length = MANINTRDIST (Blocksctn), else
                  MANLINELENGTH (Blocksctn_Line), else 0.
  C. Connections: for every consecutive (station, block) or (block, station) pair, the pair of lines
                  (line at first node, line at second node) must be one of the allowed pairs from
                  Line_Connections, using the same super-block rules as the model.

Reads data only through config.py (environment variables). Prints counts only; violation rows (train
number, node, shortfall) go to a CSV beside the input.

Usage:
    python check_rules.py --input results_file.xlsx
"""
import argparse
import os
import sys

import pandas as pd

from check_timetable import canonical, is_block, load


def read_rules(trains):
    """Returns (halt, runtime, block_len, super_of, pairs, blines) restricted to the given train numbers."""
    from config import (TRAIN_SCHEDULE_PATH, LINE_CONNECTIONS_PATH, BLOCK_SECTION_PATH, BLOCK_SECTION_LINE_PATH)
    cols = ["MAVTRAINNUMBER", "MAVSTTNCODE", "MAVBLCKSCTN", "MAVCOABLCKSCTN", "MANRUNTIME", "MANCSTPGTIME",
            "MACRVSLSTTN", "MACCREWCHNG", "MACLOCOCHANGE"]
    sched = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False, usecols=cols)
    sched = sched[sched["MAVTRAINNUMBER"].astype(int).isin(trains)].copy()
    sched["MAVTRAINNUMBER"] = sched["MAVTRAINNUMBER"].astype(int)

    # A. halt per (train, station); last row wins like the model's dict build
    halt_row = sched["MANCSTPGTIME"].fillna(0)
    halt_row = halt_row.where(sched["MACRVSLSTTN"] != "Y", halt_row.clip(lower=300))
    halt_row = halt_row.where(sched["MACCREWCHNG"] != "Y", halt_row.clip(lower=600))
    halt_row = halt_row.where(sched["MACLOCOCHANGE"] != "Y", halt_row.clip(lower=1200))
    halt = dict(zip(zip(sched["MAVTRAINNUMBER"], sched["MAVSTTNCODE"]), halt_row))

    # B. minimum running time per (train, block); first row wins
    blocks = sched.dropna(subset=["MAVBLCKSCTN"])
    first = blocks.drop_duplicates(["MAVTRAINNUMBER", "MAVBLCKSCTN"], keep="first")
    runtime = dict(zip(zip(first["MAVTRAINNUMBER"], first["MAVBLCKSCTN"]), first["MANRUNTIME"]))
    super_of = blocks.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MAVCOABLCKSCTN"].to_dict()

    bs = pd.read_csv(BLOCK_SECTION_PATH, low_memory=False, usecols=["MAVBLCKSCTN", "MANINTRDIST"])
    bsl = pd.read_csv(BLOCK_SECTION_LINE_PATH, low_memory=False, usecols=["MAVBLCKSCTN", "MANLINELENGTH"])
    len_main = bs.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANINTRDIST"].to_dict()
    len_alt = bsl.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANLINELENGTH"].to_dict()
    block_len = {}
    for b in runtime_blocks(runtime):
        if b in len_main:
            block_len[b] = len_main[b]
        elif b in len_alt:
            block_len[b] = len_alt[b]
        else:
            block_len[b] = 0
        if pd.isna(block_len[b]):
            block_len[b] = 0

    # C. allowed line pairs
    lc = pd.read_csv(LINE_CONNECTIONS_PATH, low_memory=False,
                     usecols=["MAVSTTNCODE", "MAVBLCKSCTN", "MANSTTNLINENUMB", "MANBSLINENUMB"]).dropna()
    pairs = {}
    for (s, b), g in lc.groupby(["MAVSTTNCODE", "MAVBLCKSCTN"], sort=False):
        pairs[(s, b)] = sorted(set(zip(g["MANSTTNLINENUMB"].astype(int), g["MANBSLINENUMB"].astype(int))))
    blines = {b: sorted(set(g["MANBSLINENUMB"].astype(int))) for b, g in lc.groupby("MAVBLCKSCTN", sort=False)}
    return halt, runtime, block_len, super_of, pairs, blines


def runtime_blocks(runtime):
    return {b for (_, b) in runtime}


def needs_fallback(a, b, super_of, pairs):
    """True when Line_Connections has no direct rule for this (station, block) pair although the block is its own
    super block. The original model then uses the pairs of the block's FIRST station (see allowed_pairs)."""
    station, block = (a, b) if not is_block(a) else (b, a)
    return super_of.get(block, block) == block and not pairs.get((station, block))


def allowed_pairs(a, b, super_of, pairs, blines, memo, model_fallback=False):
    """Allowed (line at a, line at b) for consecutive nodes a, b (one station, one block). None = no rule found.
    model_fallback=False reads a missing rule physically (the first station's pairs, flipped for block-then-station).
    model_fallback=True reads it as the original model does: the same pairs, NOT flipped."""
    key = (a, b, model_fallback)
    if key in memo:
        return memo[key]
    station_first = not is_block(a)
    station, block = (a, b) if station_first else (b, a)
    sup = super_of.get(block, block)
    got = None
    if block == sup:
        base = pairs.get((station, block))
        fallback = False
        if not base:
            base = pairs.get((sup.split("-")[0], sup))        # model falls back to the block's first station
            fallback = True
        if base:
            keep_order = station_first or (fallback and model_fallback)
            got = list(base) if keep_order else [(y, x) for (x, y) in base]
    else:
        ends = sup.split("-")
        if station_first:
            if station == ends[0]:
                got = pairs.get((station, sup))
            else:
                got = [(x, x) for x in blines.get(sup, [])]
        else:
            if len(ends) > 1 and station == ends[1]:
                got = [(y, x) for (x, y) in pairs.get((station, sup), [])]
            else:
                got = [(x, x) for x in blines.get(sup, [])]
    got = set(got) if got else None
    memo[key] = got
    return got


def run_rule_checks(df, out_path):
    df = df.drop_duplicates(["Train", "Node"], keep="first")
    df = df.dropna(subset=["Line_Assigned"]).copy()
    df["Line_Assigned"] = df["Line_Assigned"].astype(int)
    numbers = {int(t.split("_")[0]) for t in df["Train"].unique()}
    print(f"Rows: {len(df)}   runs: {df['Train'].nunique()}   distinct trains: {len(numbers)}")
    halt, runtime, block_len, super_of, pairs, blines = read_rules(numbers)

    rows = []
    n_station = n_block = n_pair = 0
    dwell_bad = run_bad = conn_bad = conn_fallback = conn_fallback_still_bad = 0
    no_halt = no_runtime = no_rule = 0
    memo = {}
    for train, g in df.groupby("Train", sort=False):
        number = int(train.split("_")[0])
        g = g.sort_values(["Entry_Time", "Exit_Time"], kind="stable")
        nodes = g["Node"].tolist()
        entry = g["Entry_Time"].tolist()
        exit_ = g["Exit_Time"].tolist()
        line = g["Line_Assigned"].tolist()
        counter = 0.0
        for i, node in enumerate(nodes):
            if not is_block(node):
                n_station += 1
                need = halt.get((number, node))
                if need is None:
                    no_halt += 1
                elif exit_[i] - entry[i] < need:
                    dwell_bad += 1
                    rows.append({"rule": "dwell", "train": train, "node": node, "shortfall_s": need - (exit_[i] - entry[i])})
            else:
                if i + 1 < len(nodes):
                    n_block += 1
                    length = block_len.get(node, 0)
                    eng = traf = int(length * 480 / 100)
                    counter += length
                    if counter >= 25:
                        eng = traf = 60
                        counter -= 25
                    run = runtime.get((number, node))
                    if run is None or pd.isna(run):
                        no_runtime += 1
                    else:
                        need = run + eng + traf
                        got = entry[i + 1] - entry[i]
                        if got < need:
                            run_bad += 1
                            rows.append({"rule": "running", "train": train, "node": node, "shortfall_s": need - got})
                else:
                    counter += block_len.get(node, 0)
                    if counter >= 25:
                        counter -= 25
            if i + 1 < len(nodes) and is_block(node) != is_block(nodes[i + 1]):
                n_pair += 1
                ok = allowed_pairs(node, nodes[i + 1], super_of, pairs, blines, memo)
                if ok is None:
                    no_rule += 1
                elif (line[i], line[i + 1]) not in ok:
                    fb = needs_fallback(node, nodes[i + 1], super_of, pairs)
                    if fb:
                        conn_fallback += 1
                        ok_model = allowed_pairs(node, nodes[i + 1], super_of, pairs, blines, memo, model_fallback=True)
                        if ok_model and (line[i], line[i + 1]) in ok_model:
                            rows.append({"rule": "connection_model_fallback", "train": train,
                                         "node": f"{node}>{nodes[i + 1]}", "shortfall_s": 0})
                            continue
                        conn_fallback_still_bad += 1
                    conn_bad += 1
                    rows.append({"rule": "connection", "train": train, "node": f"{node}>{nodes[i + 1]}", "shortfall_s": 0})

    print(f"[A] dwell:       {n_station} station visits tested, {no_halt} without a schedule entry; VIOLATIONS: {dwell_bad}")
    print(f"[B] running:     {n_block} blocks tested, {no_runtime} without a run time; VIOLATIONS: {run_bad}")
    print(f"[C] connections: {n_pair} node pairs tested, {no_rule} with no rule found; VIOLATIONS: {conn_bad}")
    if conn_fallback:
        print(f"    of the pairs that fail the physical reading, {conn_fallback - conn_fallback_still_bad} are accepted by the original "
              f"model's convention (no direct Line_Connections rule: it keeps the first station's pairs unflipped) and are NOT counted "
              f"as violations above; {conn_fallback_still_bad} fail both readings")
    if rows:
        pd.DataFrame(rows).to_csv(out_path, index=False)
        print(f"    violation rows written beside the input ({os.path.basename(out_path)})")
    total = dwell_bad + run_bad + conn_bad
    print("\nVERDICT:", "rules OK" if total == 0 else f"{total} rule violation(s)")
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True, help="Results .xlsx (long format)")
    args = parser.parse_args()
    stem = os.path.splitext(os.path.basename(args.input))[0]
    out = os.path.join(os.path.dirname(os.path.abspath(args.input)), f"rules_{stem}_violations.csv")
    run_rule_checks(load(args.input), out)
