"""Where do our times and the railway's working timetable differ, and why? (summary numbers only)

Every difference splits exactly into
    deviation at the next station = deviation here + (our stay - railway's stay) + (our block time - railway's)
so the biggest step in a train's deviation can be attributed to waiting at a station or to time between stations.
The per-train table goes to output/reports/.

Usage: python -m btp.tools.compare_anomalies [--input TIMETABLE] [--hard A178,B132,...] [--solves 502] [--flex 600]
"""
import argparse
import os

import numpy as np
import pandas as pd

from btp.tools import common

#The 12 segment solves of the 15 Oct full-corridor run that ended FEASIBLE, not near-optimal (pass, segment).
HARD = "A178,A185,A186,A193,A198,A199,A205,A211,B132,B179,B192,B212"


def parse_hard(text):
    return {(item[0], int(item[1:])) for item in text.split(",") if item}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=None)
    ap.add_argument("--data", default=None)
    ap.add_argument("--hard", default=HARD, help="hard segment solves as <pass><segment>,...")
    ap.add_argument("--solves", type=int, default=502, help="number of segment solves in the run (for the share)")
    ap.add_argument("--flex", type=int, default=600, help="start window used by the run")
    args = ap.parse_args(argv)
    hard = parse_hard(args.hard)
    path = args.input or common.latest_solution()
    ours, st = common.ours(path)
    sched = common.schedule_columns(["MAVSTTNCODE", "MANSEQNUMBER", "MANWTTARVL", "MANWTTDPRT"], args.data)
    sched = sched[sched["MAVTRAINNUMBER"].isin(set(st["number"]))].sort_values(
        ["MAVTRAINNUMBER", "MANSEQNUMBER"], kind="stable").drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"])
    d = st.merge(sched, left_on=["number", "Node"], right_on=["MAVTRAINNUMBER", "MAVSTTNCODE"])
    d = d.sort_values(["number", "MANSEQNUMBER"], kind="stable").reset_index(drop=True)
    d["Direction"] = d["number"].map(ours.drop_duplicates("number").set_index("number")["Direction"].to_dict())

    d["arr_dev"] = d["Entry_Time"] - d["MANWTTARVL"]
    d["stay_diff"] = (d["Exit_Time"] - d["Entry_Time"]) - (d["MANWTTDPRT"] - d["MANWTTARVL"])
    g = d.groupby("number")
    d["block_diff"] = (g["Entry_Time"].shift(-1) - d["Exit_Time"]) - (g["MANWTTARVL"].shift(-1) - d["MANWTTDPRT"])
    d["step"] = d["stay_diff"] + d["block_diff"]
    d["first_dev"] = g["arr_dev"].transform("first")
    d["rel_dev"] = d["arr_dev"] - d["first_dev"]

    print(f"OUR TIMETABLE: {os.path.basename(path)}   ({d['number'].nunique():,} trains, {len(d):,} station visits)")
    print("\n=== 1. Remove the start shift: deviation measured from each train's own start offset")
    r = d["rel_dev"].to_numpy(float)
    print(f"  n={len(r):,}  median={np.median(r):+,.0f}s   {common.pct(r)}")
    print(f"  within +-60s {100 * np.mean(np.abs(r) <= 60):.1f}% | +-300s {100 * np.mean(np.abs(r) <= 300):.1f}% | "
          f"+-600s {100 * np.mean(np.abs(r) <= 600):.1f}% | +-1800s {100 * np.mean(np.abs(r) <= 1800):.1f}% | "
          f"+-3600s {100 * np.mean(np.abs(r) <= 3600):.1f}%")
    print(f"  later than +1h: {int((r > 3600).sum()):,}   earlier than -1h: {int((r < -3600).sum()):,}")

    print("\n=== 2. Where the time difference comes from (all steps, sum of ours minus railway's)")
    sd, bd = d["stay_diff"].to_numpy(float), d["block_diff"].dropna().to_numpy(float)
    print(f"  waiting at stations : {sd.sum():+,.0f} s   (longer by >10 min: {int((sd > 600).sum()):,}; shorter by >10 min: {int((sd < -600).sum()):,})")
    print(f"  time between stations: {bd.sum():+,.0f} s   (longer by >10 min: {int((bd > 600).sum()):,}; shorter by >10 min: {int((bd < -600).sum()):,})")
    print(f"  blocks: equal to the railway's {100 * np.mean(bd == 0):.1f}% | shorter {100 * np.mean(bd < 0):.1f}% | longer {100 * np.mean(bd > 0):.1f}%")
    print(f"      {common.pct(bd)}")
    print(f"  blocks longer than the railway's by more than 1 h: {int((bd > 3600).sum()):,}   by more than 3 h: {int((bd > 10800).sum()):,}")
    print(f"  stays longer than the railway's by more than 1 h: {int((sd > 3600).sum()):,}   shorter by more than 1 h: {int((sd < -3600).sum()):,}")

    per = pd.DataFrame({"journey_rail": g["MANWTTARVL"].last() - g["MANWTTARVL"].first(),
                        "journey_ours": g["Entry_Time"].last() - g["Entry_Time"].first(),
                        "Direction": g["Direction"].first(), "max_abs_dev": g["arr_dev"].apply(lambda s: s.abs().max()),
                        "start_dev": g["first_dev"].first()})
    per["journey_diff"] = per["journey_ours"] - per["journey_rail"]
    big = d.loc[d.groupby("number")["step"].idxmax(),
                ["number", "step", "stay_diff", "block_diff", "Entry_Time", "Segment", "Direction"]].set_index("number")
    big["from_block"] = big["block_diff"] >= big["stay_diff"]
    per = per.join(big.add_prefix("big_"))

    print("\n=== 3. Trains that end up LATE: journey longer than the railway's")
    for label, thr in (("by more than 10 min", 600), ("by more than 1 h", 3600)):
        s = per[per["journey_diff"] > thr]
        if len(s) == 0:
            continue
        print(f"  {label}: {len(s):,} trains | pass A {int((s['Direction'] == 'A').sum()):,}, pass B {int((s['Direction'] == 'B').sum()):,} "
              f"| the single biggest step adds median {s['big_step'].median():,.0f}s")
        print(f"      biggest step is time between stations: {int(s['big_from_block'].sum()):,} | waiting at a station: "
              f"{int((~s['big_from_block']).sum()):,}")
        inhard = sum(((row.Direction, int(row.big_Segment)) in hard) for row in s.itertuples())
        print(f"      biggest step falls in one of the {len(hard)} hard segments: {inhard:,} of {len(s):,}")
        hrs = ((s["big_Entry_Time"] % 86400) // 3600).astype(int)
        bins = [f"{a:02d}-{a + 4:02d}h:{int(((hrs >= a) & (hrs < a + 4)).sum())}" for a in range(0, 24, 4)]
        print(f"      time of day of the biggest step: {'  '.join(bins)}")
        edges, labels = [0, 3 * 3600, 12 * 3600, 24 * 3600, 1e9], ["<3h", "3-12h", "12-24h", ">24h"]
        bylen = pd.cut(s["journey_rail"], edges, labels=labels)
        allbylen = pd.cut(per["journey_rail"], edges, labels=labels)
        print("      railway journey length of these trains (all trains in brackets): " +
              "  ".join(f"{k}:{int(v)}({int((allbylen == k).sum())})" for k, v in bylen.value_counts().sort_index().items()))

    print("\n=== 4. The biggest single steps (steps that add more than 10 min of lateness)")
    st_big = d[d["step"] > 600]
    print(f"  steps: {len(st_big):,} in {st_big['number'].nunique():,} trains | from time between stations "
          f"{int((st_big['block_diff'] >= st_big['stay_diff']).sum()):,}, from waiting {int((st_big['block_diff'] < st_big['stay_diff']).sum()):,}")
    key = list(zip(st_big["Direction"], st_big["Segment"].astype(int)))
    inhard = sum(k in hard for k in key)
    print(f"  steps landing in the {len(hard)} hard segments: {inhard:,} of {len(key):,} ({100 * inhard / max(1, len(key)):.1f}%) "
          f"-- those segments are {100 * len(hard) / args.solves:.1f}% of all solves")
    cnt = pd.Series(key, dtype=object).value_counts()
    print("  segments with the most big steps (pass, segment: count): " +
          ", ".join(f"{a}{b}:{c}" for (a, b), c in cnt.head(8).items()))
    print(f"  distinct segments holding any big step: {len(cnt):,}")

    print("\n=== 5. Trains with a very large deviation at some station")
    for thr in (3600, 10800):
        s = per[per["max_abs_dev"] > thr]
        late = d.groupby("number")["arr_dev"].max().reindex(s.index) > thr
        print(f"  over {thr // 3600} h: {len(s):,} trains | reached by being LATE {int(late.sum()):,}, by being EARLY {int((~late).sum()):,} "
              f"| pass A {int((s['Direction'] == 'A').sum()):,}, pass B {int((s['Direction'] == 'B').sum()):,} "
              f"| railway journey median {s['journey_rail'].median() / 3600:,.1f} h (all trains {per['journey_rail'].median() / 3600:,.1f} h)")

    print("\n=== 6. Start offset")
    so = per["start_dev"].to_numpy(float)
    print(f"  trains starting exactly at the early edge (-{args.flex} s): {int((so == -args.flex).sum()):,} of {len(so):,} "
          f"({100 * np.mean(so == -args.flex):.1f}%) | exactly on time (0 s): {int((so == 0).sum()):,}")

    out = common.report_path("comparison_anomalies_per_train")
    per.reset_index().rename(columns={"number": "train"}).to_csv(out, index=False)
    print(f"\nper-train table saved for you to open (not printed): {os.path.basename(out)}")
    return per


if __name__ == "__main__":
    main()
