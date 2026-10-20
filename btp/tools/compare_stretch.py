"""Compare two timetables of the same stretch (e.g. decomposed against one-model) on total journey time, after
checking that they cover the same trains and nodes. Counts and totals only.

Usage: python -m btp.tools.compare_stretch --decomposed A --monolithic B
"""
import argparse
import statistics

from btp.problem.timetable import journeys, read_table


def node_sets(df):
    df = df.drop_duplicates(["Train", "Node"], keep="first")
    return {t: frozenset(g["Node"]) for t, g in df.groupby("Train", sort=False)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--decomposed", required=True)
    parser.add_argument("--monolithic", required=True)
    args = parser.parse_args(argv)
    dec, mono = read_table(args.decomposed), read_table(args.monolithic)
    dec_j, mono_j, dec_n, mono_n = journeys(dec), journeys(mono), node_sets(dec), node_sets(mono)
    common = sorted(set(dec_j) & set(mono_j))
    print(f"trains: decomposed {len(dec_j)}, monolithic {len(mono_j)}, in both {len(common)}")
    diff_nodes = sum(dec_n[t] != mono_n[t] for t in common)
    print(f"trains whose node sets differ between the two tables: {diff_nodes} "
          f"({'comparison is like for like' if diff_nodes == 0 else 'CHECK before trusting the totals'})")
    if not common:
        return
    d, m = [dec_j[t] for t in common], [mono_j[t] for t in common]
    gap = [a - b for a, b in zip(d, m)]
    print(f"\nsum of journey times (seconds): decomposed {sum(d):,.0f}   monolithic {sum(m):,.0f}")
    print(f"decomposed minus monolithic: {sum(gap):,.0f} s  ({100 * sum(gap) / sum(m) if sum(m) else 0:+.2f}% of the monolithic total)")
    print(f"mean journey per train: decomposed {statistics.mean(d):.0f} s, monolithic {statistics.mean(m):.0f} s")
    print(f"trains better in decomposed: {sum(g < 0 for g in gap)}, equal: {sum(g == 0 for g in gap)}, "
          f"worse: {sum(g > 0 for g in gap)}; largest single-train worsening: {max(gap):.0f} s, "
          f"largest improvement: {-min(gap):.0f} s")
    print("\nNote: the monolithic total is a feasible solution, not a proven optimum. Its proven gap is in the solver log "
          "(look for best_bound next to objective); a difference smaller than that gap is noise, a larger one is real. "
          "A decomposed solution of the same problem can never beat the true optimum, so a decomposed total below the "
          "monolithic one by MORE than that gap means the two runs are not solving the same problem.")


if __name__ == "__main__":
    main()
