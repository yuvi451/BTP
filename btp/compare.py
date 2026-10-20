"""Leaderboard of every approach on every instance (python -m btp.compare).

    python -m btp.compare            # latest run of each approach per instance
    python -m btp.compare --all      # every run
    python -m btp.compare --plots    # also PNG bar charts of objective and runtime

Writes results/leaderboard.md and results/leaderboard.csv and prints the table.
gap_to_best_pct is measured against the best FEASIBLE objective on the same instance.
"""
import argparse
import os

from btp import config
from btp.pipeline.leaderboard import collect, plot, to_markdown


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", default=config.RESULTS_DIR)
    parser.add_argument("--all", action="store_true", help="every run, not only the latest per approach")
    parser.add_argument("--plots", action="store_true")
    args = parser.parse_args(argv)
    df = collect(args.results, latest_only=not args.all)
    if df.empty:
        raise SystemExit(f"no runs found under {args.results}; run python -m btp.run first")
    md = to_markdown(df)
    with open(os.path.join(args.results, "leaderboard.md"), "w") as fh:
        fh.write(md)
    df.to_csv(os.path.join(args.results, "leaderboard.csv"), index=False)
    print(md)
    if args.plots:
        for path in plot(df, args.results):
            print("plot:", path)
    return df


if __name__ == "__main__":
    main()
