"""
Compare the decomposed (stitched) timetable with the undecomposed one for the same stretch.

Objective per train = entry time at its last node minus entry time at its first node (the solver's own
objective), summed over trains. Both tables must cover the same trains and the same nodes; the script reports
any mismatch first, since a difference in the objective means little otherwise. It prints counts and totals only.

Usage:
    python compare_stretch.py --decomposed directional_combined_0_19_*.xlsx --monolithic monolithic_0_19_*.xlsx
"""
import argparse
import statistics

import pandas as pd


def journeys(df):
    df = df.drop_duplicates(["Train", "Node"], keep="first")
    out, nodes = {}, {}
    for train, g in df.groupby("Train", sort=False):
        g = g.sort_values(["Entry_Time", "Exit_Time"], kind="stable")
        out[train] = float(g["Entry_Time"].iloc[-1] - g["Entry_Time"].iloc[0])
        nodes[train] = frozenset(g["Node"])
    return out, nodes


def main(decomposed, monolithic):
    dec_j, dec_n = journeys(pd.read_excel(decomposed))
    mono_j, mono_n = journeys(pd.read_excel(monolithic))
    common = sorted(set(dec_j) & set(mono_j))
    print(f"trains: decomposed {len(dec_j)}, monolithic {len(mono_j)}, in both {len(common)}")
    diff_nodes = sum(dec_n[t] != mono_n[t] for t in common)
    print(f"trains whose node sets differ between the two tables: {diff_nodes} "
          f"({'comparison is like for like' if diff_nodes == 0 else 'CHECK before trusting the totals'})")
    if not common:
        return
    d = [dec_j[t] for t in common]
    m = [mono_j[t] for t in common]
    gap = [a - b for a, b in zip(d, m)]
    print(f"\nsum of journey times (seconds): decomposed {sum(d):,.0f}   monolithic {sum(m):,.0f}")
    print(f"decomposed minus monolithic: {sum(gap):,.0f} s  ({100 * sum(gap) / sum(m):+.2f}% of the monolithic total)")
    print(f"mean journey per train: decomposed {statistics.mean(d):.0f} s, monolithic {statistics.mean(m):.0f} s")
    print(f"trains better in decomposed: {sum(g < 0 for g in gap)}, equal: {sum(g == 0 for g in gap)}, "
          f"worse: {sum(g > 0 for g in gap)}; largest single-train worsening: {max(gap):.0f} s, "
          f"largest improvement: {-min(gap):.0f} s")
    print("\nNote: the monolithic total is a feasible solution, not a proven optimum. Its proven gap is in the solver log "
          "(look for best_bound next to objective); a difference smaller than that gap is noise, a larger one is real. "
          "A decomposed solution of the same problem can never beat the true optimum, so a decomposed total clearly "
          "BELOW the monolithic one means the two runs are not solving the same problem.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--decomposed", required=True)
    parser.add_argument("--monolithic", required=True)
    args = parser.parse_args()
    main(args.decomposed, args.monolithic)
