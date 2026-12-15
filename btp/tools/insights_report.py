"""Explain finished timetables: where the waiting is, who waits, how the passes compare (aggregates only).

    python -m btp.tools.insights_report --instance hwh_corridor --solution path/to/solution.csv [--solution ...]
    python -m btp.tools.insights_report --instance hwh_corridor --variant current2p_timed

The same metrics are stored in every new run's metrics.json under "insights" (btp/pipeline/insights.py); this tool
computes them for results that were made before that existed. Prints counts, shares and means; --out writes the full
JSON. It also tests the claim "a small fraction of trains (about 20 %) takes most of the waiting, and they are short
local trains": see the verdict lines.
"""
import argparse
import glob
import json
import os

from btp import config
from btp.pipeline import insights, instances
from btp.problem.timetable import read_table
from btp.run import load_config


def verdict(ins):
    """Plain-language test of the two parts of the claim."""
    top = ins["delay_share_of_top_trains_pct"]["top_20pct"]
    p = ins["profile_top20_delay_vs_rest"]
    t, o = p["top20pct_delay"], p["other_80pct"]
    thirds = ins["by_route_length_third"]
    part1 = ("SUPPORTED" if top >= 60 else "PARTLY" if top >= 45 else "NOT SUPPORTED")
    shorter = t["share_shorter_than_median_route_pct"] > 50 and t["median_route_stations"] < o["median_route_stations"]
    short_share = thirds["short"]["share_of_delay_pct"]
    part2 = "SUPPORTED" if shorter and short_share >= 40 else "NOT SUPPORTED" if not shorter else "PARTLY"
    return [f"claim part 1 (about 20 % of trains carry most of the waiting): the top 20 % carry {top:.1f} % -> {part1}",
            f"claim part 2 (they are short local trains): their median route is {t['median_route_stations']:.0f} stations vs "
            f"{o['median_route_stations']:.0f} for the rest, {t['share_shorter_than_median_route_pct']:.0f} % of them are shorter than "
            f"the corridor median, the shortest third of trains carries {short_share:.1f} % of the waiting -> {part2}"]


def show(label, ins):
    a, b = ins["by_direction"]["forward_pass_A"], ins["by_direction"]["backward_pass_B"]
    print(f"\n=== {label}: {ins['trains']} trains, total waiting {ins['total_delay_s']:,.0f} s "
          f"({ins.get('over_lower_bound_pct')} % above the lower bound), mean {ins['mean_delay_s']} s, median "
          f"{ins['median_delay_s']} s, p90 {ins['p90_delay_s']} s, max {ins['max_delay_s']} s")
    print(f"  share of all waiting carried by the top x % of trains: {ins['delay_share_of_top_trains_pct']}")
    print(f"  % of trains needed for 50 % / 80 % of the waiting: {ins['trains_needed_for_delay_share_pct']}; Gini {ins['gini_of_delay']}")
    p = ins["profile_top20_delay_vs_rest"]
    for k, v in p.items():
        print(f"  {k}: {v}")
    print(f"  top 20 % by RELATIVE wait (share of own minimum journey): {ins['top20_by_relative_delay']}; "
          f"Spearman wait% vs route length {ins['spearman_delay_pct_vs_route_stations']}")
    for name, g in ins["by_route_length_third"].items():
        print(f"  route-length {name}: {g}")
    print(f"  Spearman wait vs route length {ins['spearman_delay_vs_route_stations']}, vs minimum journey "
          f"{ins['spearman_delay_vs_minimum_journey']}, wait% vs stops/station {ins['spearman_delay_pct_vs_stops_per_station']}")
    print(f"  pass A (forward) {a}\n  pass B (backward) {b}")
    print(f"  by train-number first digit: " + "; ".join(f"{d}: {g['trains']} trains, {g['share_of_delay_pct']} % of wait, mean {g['mean_delay_s']} s"
                                                       for d, g in ins["by_train_number_first_digit"].items()))
    print(f"  by days/week: " + "; ".join(f"{d}: {g['trains']} trains, mean {g['mean_delay_s']} s" for d, g in ins["by_days_per_week"].items()))
    print(f"  by start hour: " + "; ".join(f"{d}: {g['trains']} trains, mean {g['mean_delay_s']} s" for d, g in ins["by_start_hour"].items()))
    print(f"  where trains wait: {ins['waiting_split']}; stations with most station-waiting: {ins.get('stations_with_most_waiting_pct')}")
    for line in verdict(ins):
        print("  >> " + line)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--instance", required=True)
    ap.add_argument("--solution", action="append", default=[], help="a solution.csv (repeatable)")
    ap.add_argument("--results", default=config.RESULTS_DIR)
    ap.add_argument("--variant", action="append", default=[], help="newest result of this variant in --results")
    ap.add_argument("--config", default=config.DEFAULT_CONFIG)
    ap.add_argument("--out", help="write the full JSON here")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    instance = instances.build(args.instance, cfg["instances"][args.instance], cfg["settings"])
    files = {os.path.relpath(p): p for p in args.solution}
    for v in args.variant:
        found = sorted(glob.glob(os.path.join(os.path.expanduser(args.results), v, "*", args.instance, "solution.csv")))
        if found:
            files[v] = found[-1]
        else:
            print(f"{v}: no solution.csv found")
    out = {}
    for label, path in files.items():
        table = read_table(path)
        info = None
        mpath = os.path.join(os.path.dirname(path), "metrics.json")
        if os.path.exists(mpath):
            info = (json.load(open(mpath)).get("info") or {})
        out[label] = insights.for_solution(instance, table, info)
        show(label, out[label])
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(out, fh, indent=1)


if __name__ == "__main__":
    main()
