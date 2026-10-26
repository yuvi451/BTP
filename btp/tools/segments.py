"""Cut the corridor into segments under a distinct-train budget.

Usage: python -m btp.tools.segments --target 100 [--route HWH-CSMT]
Reads output/analysis/*_<route>.csv (from btp.tools.analyze); writes output/decomposition/segments.csv and
segment_summary.csv. With target 100 on the HWH-CSMT data this gives the 251 segments of
experiments/segments_251.csv.
"""
import argparse
import os

import pandas as pd

from btp import config
from btp.decomposition.segments import decompose, station_trains_from_table


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--route", default="HWH-CSMT", help="suffix of the analysis tables ('all' for unrestricted)")
    parser.add_argument("--analysis", default=config.ANALYSIS_DIR)
    parser.add_argument("--target", type=int, default=300, help="distinct trains per segment (the 251 segments: 100)")
    parser.add_argument("--out", default=config.DECOMPOSITION_DIR)
    args = parser.parse_args(argv)
    table = lambda name: pd.read_csv(os.path.join(args.analysis, f"{name}_{args.route}.csv"))
    segments, rows, summary = decompose(table("station_stats"), table("edges"), args.target,
                                        station_trains_from_table(table("station_trains")))
    os.makedirs(config.guard_not_data_dir(args.out), exist_ok=True)
    rows.to_csv(os.path.join(args.out, "segments.csv"), index=False)
    summary.to_csv(os.path.join(args.out, "segment_summary.csv"), index=False)
    print(f"{len(segments)} segments produced (target ~{args.target} distinct trains per segment); "
          f"written to {args.out}")


if __name__ == "__main__":
    main()
