"""Compare a timetable with the railway's own working timetable (the schedule the model starts from).

For every train and station present in both: arrival (our Entry_Time vs MANWTTARVL) and departure (Exit_Time vs
MANWTTDPRT), both in seconds from the trip's first day; deviation = ours - railway's (positive = later).
Prints counts, percentiles and shares only; the per-train table goes to output/reports/.

Usage: python -m btp.tools.compare_with_railway [--input TIMETABLE]   (default: the latest directional run)
"""
import argparse
import os

import numpy as np
import pandas as pd

from btp.tools import common

COLUMNS = ["MAVSTTNCODE", "MANSEQNUMBER", "MANWTTARVL", "MANWTTDPRT"]


def share(x, limit):
    return f"{100 * np.mean(np.abs(np.asarray(x, dtype=float)) <= limit):5.1f}%"


def describe(label, dev):
    dev = np.asarray(dev, dtype=float)
    print(f"  {label}: n={len(dev):,}  mean={dev.mean():,.0f}s  median={np.median(dev):,.0f}s")
    print(f"      {common.pct(dev)}")
    print(f"      within +-60s {share(dev, 60)} | +-300s {share(dev, 300)} | +-600s {share(dev, 600)} | "
          f"+-1800s {share(dev, 1800)} | +-3600s {share(dev, 3600)}")
    print(f"      later than +1h: {int((dev > 3600).sum()):,}   earlier than -1h: {int((dev < -3600).sum()):,}")


def per_train(both):
    both = both.sort_values(["number", "MANSEQNUMBER"], kind="stable")
    g = both.groupby("number")
    per = pd.DataFrame({"first_arr_dev": g["arr_dev"].first(), "last_arr_dev": g["arr_dev"].last(),
                        "max_abs_arr_dev": g["arr_dev"].apply(lambda s: np.abs(s).max()),
                        "min_arr_dev": g["arr_dev"].min(), "max_arr_dev": g["arr_dev"].max(),
                        "stations": g.size(), "Direction": g["Direction"].first()})
    per["journey_rail"] = g["MANWTTARVL"].last() - g["MANWTTARVL"].first()
    per["journey_ours"] = g["Entry_Time"].last() - g["Entry_Time"].first()
    per["journey_diff"] = per["journey_ours"] - per["journey_rail"]
    per["drift"] = per["last_arr_dev"] - per["first_arr_dev"]
    return per


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default=None)
    parser.add_argument("--data", default=None)
    args = parser.parse_args(argv)
    path = args.input or common.latest_solution()
    ours, stations = common.ours(path)
    stations = stations.copy()
    sched = common.schedule_columns(COLUMNS, args.data)
    trains_ours = set(stations["number"])
    sched = sched[sched["MAVTRAINNUMBER"].isin(trains_ours)].sort_values(["MAVTRAINNUMBER", "MANSEQNUMBER"], kind="stable")
    dup_pairs = int(sched.duplicated(["MAVTRAINNUMBER", "MAVSTTNCODE"]).sum())
    sched = sched.drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"], keep="first")
    m = stations.merge(sched, left_on=["number", "Node"], right_on=["MAVTRAINNUMBER", "MAVSTTNCODE"], how="outer",
                       indicator=True)
    both = m[m["_merge"] == "both"].copy()
    both["arr_dev"] = both["Entry_Time"] - both["MANWTTARVL"]
    both["dep_dev"] = both["Exit_Time"] - both["MANWTTDPRT"]
    both["stay_ours"] = both["Exit_Time"] - both["Entry_Time"]
    both["stay_rail"] = both["MANWTTDPRT"] - both["MANWTTARVL"]
    both["stay_diff"] = both["stay_ours"] - both["stay_rail"]
    direction = ours.drop_duplicates("number").set_index("number")["Direction"].to_dict() if "Direction" in ours else {}
    both["Direction"] = both["number"].map(direction)

    print(f"\nOUR TIMETABLE: {os.path.basename(path)}")
    print("=== A. Coverage")
    print(f"  trains in ours: {len(trains_ours):,} | trains found in the railway schedule: {sched['MAVTRAINNUMBER'].nunique():,}")
    print(f"  (train, station) pairs in both: {len(both):,} | only in ours: {int((m['_merge'] == 'left_only').sum()):,} "
          f"| only in the railway schedule (for these trains): {int((m['_merge'] == 'right_only').sum()):,}")
    print(f"  repeated (train, station) pairs in the railway schedule (reversals), dropped: {dup_pairs:,}")
    print("\n=== B. Arrival time: ours minus railway's (seconds; positive = later)")
    describe("all stations", both["arr_dev"])
    print("\n=== C. Departure time: ours minus railway's")
    describe("all stations", both["dep_dev"])

    print("\n=== D. Time spent standing at a station: ours minus railway's")
    sd = both["stay_diff"].to_numpy(float)
    print(f"  n={len(sd):,}  equal to the railway's: {100 * np.mean(sd == 0):.1f}%  shorter: {100 * np.mean(sd < 0):.1f}%  "
          f"longer: {100 * np.mean(sd > 0):.1f}%")
    print(f"  longer by more than 10 min: {int((sd > 600).sum()):,}   by more than 1 h: {int((sd > 3600).sum()):,}   "
          f"shorter by more than 10 min: {int((sd < -600).sum()):,}")
    print(f"      {common.pct(sd)}")

    per = per_train(both)
    print("\n=== E. Where the trains start: first common station, ours minus railway's")
    describe("per train", per["first_arr_dev"])
    print("\n=== F. Journey time (first to last station, arrival to arrival)")
    tr, to = per["journey_rail"].sum(), per["journey_ours"].sum()
    print(f"  total: railway {tr:,.0f} s | ours {to:,.0f} s | difference {to - tr:+,.0f} s ({100 * (to - tr) / tr:+.2f}%)")
    jd = per["journey_diff"].to_numpy(float)
    print(f"  per train, ours minus railway's: mean {jd.mean():+,.0f}s  median {np.median(jd):+,.0f}s")
    print(f"      {common.pct(jd)}")
    print(f"  trains with a shorter journey: {100 * np.mean(jd < 0):.1f}% | equal: {100 * np.mean(jd == 0):.1f}% | "
          f"longer: {100 * np.mean(jd > 0):.1f}%")
    print(f"  trains whose journey is longer than the railway's by more than 10 min: {int((jd > 600).sum()):,}, "
          f"by more than 1 h: {int((jd > 3600).sum()):,}")

    print("\n=== G. Pass A trains against pass B trains")
    for d in ("A", "B"):
        s = per[per["Direction"] == d]
        if len(s) == 0:
            continue
        jdx, ld = s["journey_diff"].to_numpy(float), s["last_arr_dev"].to_numpy(float)
        print(f"  pass {d}: trains {len(s):,} | journey difference median {np.median(jdx):+,.0f}s mean {jdx.mean():+,.0f}s | "
              f"longer than the railway's by >10 min: {100 * np.mean(jdx > 600):.1f}% | "
              f"arrival deviation at the last station: median {np.median(ld):+,.0f}s, p95 {np.percentile(ld, 95):+,.0f}s")

    print("\n=== H. Anomalies (counts only)")
    ad = both["arr_dev"].to_numpy(float)
    print(f"  arrival deviations of one day or more in size (possible time-encoding mismatch): {int((np.abs(ad) >= 86400).sum()):,}")
    print(f"  arrival deviations of 6 hours or more: {int((np.abs(ad) >= 21600).sum()):,}")
    print(f"  trains whose largest arrival deviation is over 1 h: {int((per['max_abs_arr_dev'] > 3600).sum()):,}, "
          f"over 3 h: {int((per['max_abs_arr_dev'] > 10800).sum()):,}")
    print(f"  trains that arrive more than 10 min EARLIER than the railway's at some station: {int((per['min_arr_dev'] < -600).sum()):,}")
    print(f"  trains that arrive more than 10 min LATER than the railway's at some station: {int((per['max_arr_dev'] > 600).sum()):,}")
    print(f"  trains whose lateness at the end differs from their start offset by more than 30 min (drift): "
          f"{int((per['drift'].abs() > 1800).sum()):,}")
    print(f"  our stays shorter than 0 s: {int((both['stay_ours'] < 0).sum()):,} | stays in the railway schedule shorter than 0 s: "
          f"{int((both['stay_rail'] < 0).sum()):,}")
    by_station = both.groupby("Node")["arr_dev"].median()
    print(f"  stations (of {len(by_station):,}) whose median arrival deviation is beyond +-10 min: {int((by_station.abs() > 600).sum()):,}"
          f", beyond +-1 h: {int((by_station.abs() > 3600).sum()):,}")

    out = common.report_path("comparison_vs_railway_per_train")
    per.reset_index().rename(columns={"number": "train"}).to_csv(out, index=False)
    print(f"\nper-train table saved for you to open (not printed): {os.path.basename(out)}")
    return per


if __name__ == "__main__":
    main()
