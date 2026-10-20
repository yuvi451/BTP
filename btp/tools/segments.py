"""Cut the corridor into segments under a distinct-train budget (was rmcp_decomposition.py).

Usage: python -m btp.tools.segments --target 100 [--route HWH-CSMT] [--metric trains|stations|traffic]
Reads output/analysis/*_<route>.csv (from btp.tools.analyze); writes output/decomposition/segments.csv and
segment_summary.csv. With target 100 on the HWH-CSMT data this gives the 251 segments of
reference/segments_251_current.csv.
"""
import argparse
import os

import pandas as pd

from btp import config
from btp.decomposition.segments import DEFAULT_TARGET, decompose, station_trains_from_table


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--route", default="HWH-CSMT", help="suffix of the analysis tables ('all' for unrestricted)")
    parser.add_argument("--analysis", default=config.ANALYSIS_DIR)
    parser.add_argument("--metric", choices=sorted(DEFAULT_TARGET), default="trains")
    parser.add_argument("--target", type=int, default=None, help="budget per segment (default 300 / 40 / 1500 by metric)")
    parser.add_argument("--out", default=config.DECOMPOSITION_DIR)
    args = parser.parse_args(argv)
    table = lambda name: pd.read_csv(os.path.join(args.analysis, f"{name}_{args.route}.csv"))
    station_trains = station_trains_from_table(table("station_trains")) if args.metric == "trains" else None
    target = args.target or DEFAULT_TARGET[args.metric]
    segments, rows, summary = decompose(table("station_stats"), table("edges"), target, args.metric, station_trains)
    os.makedirs(config.guard_not_data_dir(args.out), exist_ok=True)
    rows.to_csv(os.path.join(args.out, "segments.csv"), index=False)
    summary.to_csv(os.path.join(args.out, "segment_summary.csv"), index=False)
    print(f"{len(segments)} segments produced (metric='{args.metric}', target~{target} per segment); "
          f"written to {args.out}")


if __name__ == "__main__":
    main()
