"""
Does each timetable (ours, and the railway's working timetable) obey the model's own rules, and what is odd about
the places where the two differ a lot?  Summary numbers only: no train numbers, no station or block names.

Rules tested per step (a step = a station stay followed by the block to the next station):
  block time  >= minimum running time + extra time (4.8 s per length unit each for engineering and traffic,
                 or a flat 60 + 60 when a running distance counter reaches 25)
  stay        >= required halt (scheduled stopping time, raised to 300 / 600 / 1200 s for reversal / crew / loco change)
  speed       : length / block time not above the block's maximum speed column
"""
import glob
import os
import sys

import numpy as np
import pandas as pd

from config import TRAIN_SCHEDULE_PATH


def pct(x, qs=(5, 25, 50, 75, 95, 99)):
    x = np.asarray(x, dtype=float)
    return "  ".join(f"p{q}={np.percentile(x, q):,.0f}" for q in qs) if len(x) else "(none)"


def main():
    files = sorted(glob.glob(os.path.join(os.environ["BTP_RESULTS_DIR"], "directional_combined_0_250_*.xlsx")), key=os.path.getmtime)
    path = files[-1]
    ours = pd.read_excel(path)
    ours["number"] = ours["Train"].astype(str).str.split("_").str[0].astype(int)
    st = ours[~ours["Node"].astype(str).str.contains("-")].drop_duplicates(["number", "Node"])

    cols = ["MAVTRAINNUMBER", "MAVSTTNCODE", "MANSEQNUMBER", "MAVBLCKSCTN", "MANWTTARVL", "MANWTTDPRT", "MANRUNTIME",
            "MANCSTPGTIME", "MANINTRDIST", "MANMAXSPEED", "MACRVSLSTTN", "MACCREWCHNG", "MACLOCOCHANGE"]
    sc = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False, usecols=cols)
    sc = sc[sc["MAVTRAINNUMBER"].isin(set(st["number"]))].sort_values(["MAVTRAINNUMBER", "MANSEQNUMBER"], kind="stable")
    sc = sc.drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"])
    d = st.merge(sc, left_on=["number", "Node"], right_on=["MAVTRAINNUMBER", "MAVSTTNCODE"]).sort_values(
        ["number", "MANSEQNUMBER"], kind="stable").reset_index(drop=True)
    g = d.groupby("number")

    nulls = {c: int(d[c].isna().sum()) for c in ("MANRUNTIME", "MANCSTPGTIME", "MANINTRDIST", "MANMAXSPEED")}
    run = d["MANRUNTIME"].fillna(0).to_numpy(float)
    length = d["MANINTRDIST"].fillna(0).to_numpy(float)
    vmax = d["MANMAXSPEED"].fillna(0).to_numpy(float)
    halt = np.maximum.reduce([d["MANCSTPGTIME"].fillna(0).to_numpy(float),
                              300.0 * (d["MACRVSLSTTN"] == "Y"), 600.0 * (d["MACCREWCHNG"] == "Y"),
                              1200.0 * (d["MACLOCOCHANGE"] == "Y")])

    nxt_e, nxt_a = g["Entry_Time"].shift(-1), g["MANWTTARVL"].shift(-1)
    step = nxt_e.notna().to_numpy()
    ours_block = (nxt_e - d["Exit_Time"]).to_numpy(float)
    rail_block = (nxt_a - d["MANWTTDPRT"]).to_numpy(float)
    ours_stay = (d["Exit_Time"] - d["Entry_Time"]).to_numpy(float)
    rail_stay = (d["MANWTTDPRT"] - d["MANWTTARVL"]).to_numpy(float)

    # the model's extra time, with the 25-unit counter restarting at each train's first block
    extra = np.zeros(len(d))
    counter, prev = 0.0, None
    for i, (num, is_step) in enumerate(zip(d["number"].to_numpy(), step)):
        if num != prev:
            counter, prev = 0.0, num
        if not is_step:
            continue
        L = length[i]
        base = int(L * 480 / 100)
        counter += L
        if counter >= 25:
            extra[i] = 120.0
            counter -= 25
        else:
            extra[i] = 2.0 * base
    min_model = run + extra

    s = step
    tol = 0  # exact: both timetables are in whole seconds

    print(f"OUR TIMETABLE: {os.path.basename(path)}  | {d['number'].nunique():,} trains, {int(s.sum()):,} steps, {len(d):,} station visits")
    print(f"empty cells among the columns used: {nulls}")

    print("\n=== 1. Rules tested on OUR timetable (recomputed here, independently of the model and of the checker)")
    v_block = int(((ours_block[s] < min_model[s] - tol)).sum())
    v_stay = int((ours_stay < halt - tol).sum())
    spd_ours = np.where(ours_block > 0, length / np.where(ours_block > 0, ours_block, 1) * 3600, 0)
    v_speed = int(((length[s] > 0) & (spd_ours[s] > vmax[s] * 1.02 + 1) & (vmax[s] > 0)).sum())
    print(f"  block time below the minimum (running + extra): {v_block:,} of {int(s.sum()):,}")
    print(f"  stay below the required halt: {v_stay:,} of {len(d):,}")
    print(f"  implied speed above the block's maximum speed column (by more than 2%): {v_speed:,}")
    print(f"  stays shorter than 0 s: {int((ours_stay < 0).sum()):,} | block times shorter than 0 s: {int((ours_block[s] < 0).sum()):,}")

    print("\n=== 2. The same rules tested on the RAILWAY'S timetable")
    r_run = int((rail_block[s] < run[s]).sum())
    r_min = int((rail_block[s] < min_model[s]).sum())
    r_stay = int((rail_stay < halt).sum())
    print(f"  block time below the minimum RUNNING time alone: {r_run:,} of {int(s.sum()):,} ({100 * r_run / s.sum():.2f}%)")
    print(f"  block time below running + extra time (the model's rule): {r_min:,} ({100 * r_min / s.sum():.2f}%)")
    sh = (min_model[s] - rail_block[s])[rail_block[s] < min_model[s]]
    print(f"      how far below, when it is: {pct(sh)}   (seconds)")
    print(f"  stay below the required halt: {r_stay:,} of {len(d):,} ({100 * r_stay / len(d):.2f}%)")
    print(f"  block times shorter than 0 s: {int((rail_block[s] < 0).sum()):,} | stays shorter than 0 s: {int((rail_stay < 0).sum()):,}")
    spd_rail = np.where(rail_block > 0, length / np.where(rail_block > 0, rail_block, 1) * 3600, 0)
    print(f"  implied speed above the maximum speed column (by more than 2%): "
          f"{int(((length[s] > 0) & (spd_rail[s] > vmax[s] * 1.02 + 1) & (vmax[s] > 0)).sum()):,}")

    print("\n=== 3. Blocks where ours is much SHORTER than the railway's (by more than 10 min)")
    S = s & (ours_block < rail_block - 600)
    gap = (rail_block - ours_block)[S]
    slack_rail = (rail_block - min_model)[S]
    print(f"  {int(S.sum()):,} blocks ({100 * S.sum() / s.sum():.1f}% of all) in {d.loc[S, 'number'].nunique():,} trains; "
          f"{d.loc[S, 'MAVBLCKSCTN'].nunique():,} distinct blocks")
    print(f"  ours is shorter by: {pct(gap)}  (total {gap.sum():,.0f} s)")
    print(f"  the railway's block time is above the model minimum by: {pct(slack_rail)}  (so the railway's time is slack, not tight)")
    print(f"  of these, the railway's time exceeds the model minimum by more than 1 h: {int((slack_rail > 3600).sum()):,}, by more than 3 h: {int((slack_rail > 10800).sum()):,}")
    byt = pd.Series(gap).groupby(d.loc[S, "number"].to_numpy()).sum().sort_values(ascending=False)
    byb = pd.Series(gap).groupby(d.loc[S, "MAVBLCKSCTN"].to_numpy()).sum().sort_values(ascending=False)
    print(f"  concentration: the 20 trains with the biggest saving hold {100 * byt.head(20).sum() / byt.sum():.1f}% of it; "
          f"the 20 blocks hold {100 * byb.head(20).sum() / byb.sum():.1f}%")
    base_flag = ((d['MACRVSLSTTN'] == 'Y') | (d['MACCREWCHNG'] == 'Y') | (d['MACLOCOCHANGE'] == 'Y')).to_numpy()
    print(f"  the station at the start of the block has a reversal / crew / loco change: {100 * base_flag[S].mean():.1f}% of these "
          f"blocks (against {100 * base_flag[s].mean():.1f}% of all blocks)")
    print(f"  minimum running time is 0: {int((run[S] == 0).sum()):,} | block length is 0 or empty: {int((length[S] == 0).sum()):,}")
    print(f"  the scheduled stay at the start station is longer than 10 min: {100 * np.mean(rail_stay[S] > 600):.1f}% "
          f"(all steps: {100 * np.mean(rail_stay[s] > 600):.1f}%)")
    inf = rail_block[S] / np.where(run[S] > 0, run[S], np.nan)
    print(f"  the railway's block time as a multiple of the minimum running time: median {np.nanmedian(inf):.2f}x, "
          f"p95 {np.nanpercentile(inf, 95):.2f}x, max {np.nanmax(inf):.1f}x")

    print("\n=== 4. Blocks where ours is much LONGER than the railway's (by more than 10 min)")
    Lg = s & (ours_block > rail_block + 600)
    print(f"  {int(Lg.sum()):,} blocks in {d.loc[Lg, 'number'].nunique():,} trains")
    if Lg.any():
        print(f"  ours is longer by: {pct((ours_block - rail_block)[Lg])}")
        print(f"  ours is above the model minimum by: {pct((ours_block - min_model)[Lg])}  (so the train is held in the block)")
        print(f"  the railway's time on the same blocks is above the model minimum by: {pct((rail_block - min_model)[Lg])}")

    print("\n=== 5. Waiting in OUR timetable beyond the minimum (anywhere, not just against the railway's)")
    sl = (ours_block - min_model)[s]
    print(f"  in blocks: above the minimum on {100 * np.mean(sl > 0):.1f}% of blocks | by more than 60 s: {int((sl > 60).sum()):,} | "
          f"more than 10 min: {int((sl > 600).sum()):,} | more than 1 h: {int((sl > 3600).sum()):,}")
    ssl = ours_stay - halt
    print(f"  at stations: above the required halt on {100 * np.mean(ssl > 0):.1f}% of stays | more than 10 min: {int((ssl > 600).sum()):,} | "
          f"more than 1 h: {int((ssl > 3600).sum()):,}")

    print("\n=== 6. Odd routes (counts of trains)")
    jr = pd.Series(np.where(s, rail_block, 0)).groupby(d["number"].to_numpy()).sum()
    mr = pd.Series(np.where(s, min_model, 0)).groupby(d["number"].to_numpy()).sum()
    ts = pd.Series(np.where(s, run, 0)).groupby(d["number"].to_numpy()).sum()
    print(f"  railway journey (blocks only) shorter than the sum of the minimum running times: {int((jr < ts).sum()):,} trains")
    print(f"  railway journey shorter than the model's minimum (running + extra): {int((jr < mr).sum()):,} trains")
    nb = d.groupby("number").size()
    print(f"  routes with only 2 stations: {int((nb == 2).sum()):,} | routes with 100 or more stations: {int((nb >= 100).sum()):,}")
    print(f"  steps with length 0 or empty: {int((length[s] == 0).sum()):,} | steps with minimum running time 0: {int((run[s] == 0).sum()):,}")
    out_slack = pd.Series(np.where(s, ours_block - min_model, 0)).groupby(d["number"].to_numpy()).sum()
    print(f"  trains whose total waiting inside blocks exceeds 1 h: {int((out_slack > 3600).sum()):,} | exceeds 3 h: {int((out_slack > 10800).sum()):,}")


if __name__ == "__main__":
    main()
