"""Does each timetable (ours, and the railway's working timetable) obey the model's own rules, and what is odd
where the two differ a lot? Summary numbers only: no train numbers, no station or block names.

Per step (a station stay followed by the block to the next station):
  block time >= minimum running time + the model's allowances;  stay >= required halt;
  speed: length / block time not above the block's maximum speed column (+2 %).

Usage: python -m btp.tools.check_both_timetables [--input TIMETABLE]   (default: the latest directional run)
"""
import argparse
import os

import numpy as np
import pandas as pd

from btp.problem.rules import allowance_step, required_halt
from btp.tools import common
from btp.tools.common import pct

COLUMNS = ["MAVSTTNCODE", "MANSEQNUMBER", "MAVBLCKSCTN", "MANWTTARVL", "MANWTTDPRT", "MANRUNTIME", "MANCSTPGTIME",
           "MANINTRDIST", "MANMAXSPEED", "MACRVSLSTTN", "MACCREWCHNG", "MACLOCOCHANGE"]
QS = (5, 25, 50, 75, 95, 99)


def model_minimum(d, step, run, length):
    """Running time + allowances per step, the counter restarting at each train's first block."""
    extra, counter, prev = np.zeros(len(d)), 0.0, None
    for i, (num, is_step) in enumerate(zip(d["number"].to_numpy(), step)):
        if num != prev:
            counter, prev = 0.0, num
        if is_step:
            allowance, counter = allowance_step(length[i], counter)
            extra[i] = 2 * allowance
    return run + extra


def share(part, whole):
    return 100 * part / whole if whole else 0.0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=None)
    ap.add_argument("--data", default=None)
    args = ap.parse_args(argv)
    path = args.input or common.latest_solution()
    _, st = common.ours(path)
    sc = common.schedule_columns(COLUMNS, args.data)
    sc = sc[sc["MAVTRAINNUMBER"].isin(set(st["number"]))].sort_values(["MAVTRAINNUMBER", "MANSEQNUMBER"], kind="stable")
    sc = sc.drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"])
    d = st.merge(sc, left_on=["number", "Node"], right_on=["MAVTRAINNUMBER", "MAVSTTNCODE"]).sort_values(
        ["number", "MANSEQNUMBER"], kind="stable").reset_index(drop=True)
    g = d.groupby("number")

    nulls = {c: int(d[c].isna().sum()) for c in ("MANRUNTIME", "MANCSTPGTIME", "MANINTRDIST", "MANMAXSPEED")}
    run = d["MANRUNTIME"].fillna(0).to_numpy(float)
    length = d["MANINTRDIST"].fillna(0).to_numpy(float)
    vmax = d["MANMAXSPEED"].fillna(0).to_numpy(float)
    halt = np.array([required_halt(s, r, c, lo) for s, r, c, lo in
                     zip(d["MANCSTPGTIME"].fillna(0), d["MACRVSLSTTN"], d["MACCREWCHNG"], d["MACLOCOCHANGE"])], dtype=float)
    nxt_e, nxt_a = g["Entry_Time"].shift(-1), g["MANWTTARVL"].shift(-1)
    s = nxt_e.notna().to_numpy()
    ours_block = (nxt_e - d["Exit_Time"]).to_numpy(float)
    rail_block = (nxt_a - d["MANWTTDPRT"]).to_numpy(float)
    ours_stay = (d["Exit_Time"] - d["Entry_Time"]).to_numpy(float)
    rail_stay = (d["MANWTTDPRT"] - d["MANWTTARVL"]).to_numpy(float)
    min_model = model_minimum(d, s, run, length)
    n_steps = int(s.sum())

    print(f"OUR TIMETABLE: {os.path.basename(path)}  | {d['number'].nunique():,} trains, {n_steps:,} steps, {len(d):,} station visits")
    print(f"empty cells among the columns used: {nulls}")

    print("\n=== 1. Rules tested on OUR timetable (recomputed here, independently of the model and of the checker)")
    spd_ours = np.where(ours_block > 0, length / np.where(ours_block > 0, ours_block, 1) * 3600, 0)
    print(f"  block time below the minimum (running + extra): {int((ours_block[s] < min_model[s]).sum()):,} of {n_steps:,}")
    print(f"  stay below the required halt: {int((ours_stay < halt).sum()):,} of {len(d):,}")
    print(f"  implied speed above the block's maximum speed column (by more than 2%): "
          f"{int(((length[s] > 0) & (spd_ours[s] > vmax[s] * 1.02 + 1) & (vmax[s] > 0)).sum()):,}")
    print(f"  stays shorter than 0 s: {int((ours_stay < 0).sum()):,} | block times shorter than 0 s: {int((ours_block[s] < 0).sum()):,}")

    print("\n=== 2. The same rules tested on the RAILWAY'S timetable")
    r_run, r_min, r_stay = int((rail_block[s] < run[s]).sum()), int((rail_block[s] < min_model[s]).sum()), int((rail_stay < halt).sum())
    print(f"  block time below the minimum RUNNING time alone: {r_run:,} of {n_steps:,} ({share(r_run, n_steps):.2f}%)")
    print(f"  block time below running + extra time (the model's rule): {r_min:,} ({share(r_min, n_steps):.2f}%)")
    print(f"      how far below, when it is: {pct((min_model[s] - rail_block[s])[rail_block[s] < min_model[s]], QS)}   (seconds)")
    print(f"  stay below the required halt: {r_stay:,} of {len(d):,} ({share(r_stay, len(d)):.2f}%)")
    print(f"  block times shorter than 0 s: {int((rail_block[s] < 0).sum()):,} | stays shorter than 0 s: {int((rail_stay < 0).sum()):,}")
    spd_rail = np.where(rail_block > 0, length / np.where(rail_block > 0, rail_block, 1) * 3600, 0)
    print(f"  implied speed above the maximum speed column (by more than 2%): "
          f"{int(((length[s] > 0) & (spd_rail[s] > vmax[s] * 1.02 + 1) & (vmax[s] > 0)).sum()):,}")

    print("\n=== 3. Blocks where ours is much SHORTER than the railway's (by more than 10 min)")
    S = s & (ours_block < rail_block - 600)
    gap, slack_rail = (rail_block - ours_block)[S], (rail_block - min_model)[S]
    print(f"  {int(S.sum()):,} blocks ({share(S.sum(), n_steps):.1f}% of all) in {d.loc[S, 'number'].nunique():,} trains; "
          f"{d.loc[S, 'MAVBLCKSCTN'].nunique():,} distinct blocks")
    if S.any():
        print(f"  ours is shorter by: {pct(gap, QS)}  (total {gap.sum():,.0f} s)")
        print(f"  the railway's block time is above the model minimum by: {pct(slack_rail, QS)}  (so the railway's time is slack, not tight)")
        print(f"  of these, the railway's time exceeds the model minimum by more than 1 h: {int((slack_rail > 3600).sum()):,}, by more than 3 h: {int((slack_rail > 10800).sum()):,}")
        byt = pd.Series(gap).groupby(d.loc[S, "number"].to_numpy()).sum().sort_values(ascending=False)
        byb = pd.Series(gap).groupby(d.loc[S, "MAVBLCKSCTN"].to_numpy()).sum().sort_values(ascending=False)
        print(f"  concentration: the 20 trains with the biggest saving hold {share(byt.head(20).sum(), byt.sum()):.1f}% of it; "
              f"the 20 blocks hold {share(byb.head(20).sum(), byb.sum()):.1f}%")
        flag = ((d["MACRVSLSTTN"] == "Y") | (d["MACCREWCHNG"] == "Y") | (d["MACLOCOCHANGE"] == "Y")).to_numpy()
        print(f"  the station at the start of the block has a reversal / crew / loco change: {100 * flag[S].mean():.1f}% of these "
              f"blocks (against {100 * flag[s].mean():.1f}% of all blocks)")
        print(f"  minimum running time is 0: {int((run[S] == 0).sum()):,} | block length is 0 or empty: {int((length[S] == 0).sum()):,}")
        print(f"  the scheduled stay at the start station is longer than 10 min: {100 * np.mean(rail_stay[S] > 600):.1f}% "
              f"(all steps: {100 * np.mean(rail_stay[s] > 600):.1f}%)")
        ratio = rail_block[S] / np.where(run[S] > 0, run[S], np.nan)
        if np.isfinite(ratio).any():
            print(f"  the railway's block time as a multiple of the minimum running time: median {np.nanmedian(ratio):.2f}x, "
                  f"p95 {np.nanpercentile(ratio, 95):.2f}x, max {np.nanmax(ratio):.1f}x")

    print("\n=== 4. Blocks where ours is much LONGER than the railway's (by more than 10 min)")
    Lg = s & (ours_block > rail_block + 600)
    print(f"  {int(Lg.sum()):,} blocks in {d.loc[Lg, 'number'].nunique():,} trains")
    if Lg.any():
        print(f"  ours is longer by: {pct((ours_block - rail_block)[Lg], QS)}")
        print(f"  ours is above the model minimum by: {pct((ours_block - min_model)[Lg], QS)}  (so the train is held in the block)")
        print(f"  the railway's time on the same blocks is above the model minimum by: {pct((rail_block - min_model)[Lg], QS)}")

    print("\n=== 5. Waiting in OUR timetable beyond the minimum (anywhere, not just against the railway's)")
    sl, ssl = (ours_block - min_model)[s], ours_stay - halt
    print(f"  in blocks: above the minimum on {100 * np.mean(sl > 0):.1f}% of blocks | by more than 60 s: {int((sl > 60).sum()):,} | "
          f"more than 10 min: {int((sl > 600).sum()):,} | more than 1 h: {int((sl > 3600).sum()):,}")
    print(f"  at stations: above the required halt on {100 * np.mean(ssl > 0):.1f}% of stays | more than 10 min: {int((ssl > 600).sum()):,} | "
          f"more than 1 h: {int((ssl > 3600).sum()):,}")

    print("\n=== 6. Odd routes (counts of trains)")
    by_train = d["number"].to_numpy()
    jr = pd.Series(np.where(s, rail_block, 0)).groupby(by_train).sum()
    mr = pd.Series(np.where(s, min_model, 0)).groupby(by_train).sum()
    ts = pd.Series(np.where(s, run, 0)).groupby(by_train).sum()
    print(f"  railway journey (blocks only) shorter than the sum of the minimum running times: {int((jr < ts).sum()):,} trains")
    print(f"  railway journey shorter than the model's minimum (running + extra): {int((jr < mr).sum()):,} trains")
    nb = d.groupby("number").size()
    print(f"  routes with only 2 stations: {int((nb == 2).sum()):,} | routes with 100 or more stations: {int((nb >= 100).sum()):,}")
    print(f"  steps with length 0 or empty: {int((length[s] == 0).sum()):,} | steps with minimum running time 0: {int((run[s] == 0).sum()):,}")
    out_slack = pd.Series(np.where(s, ours_block - min_model, 0)).groupby(by_train).sum()
    print(f"  trains whose total waiting inside blocks exceeds 1 h: {int((out_slack > 3600).sum()):,} | exceeds 3 h: {int((out_slack > 10800).sum()):,}")


if __name__ == "__main__":
    main()
