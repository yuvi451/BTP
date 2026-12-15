"""Compute the explanatory metrics (btp/pipeline/insights.py) for finished runs that have none, and store them as
insights.json next to the run's metrics.json (metrics.json and solution.csv are not changed).

    python -m btp.tools.add_insights --prefix m1_ --instance hwh_corridor

Needed for runs made while the metrics step failed (e.g. a library missing on the cluster). runs_report reads insights.json
when metrics.json has no insights. Only successful runs are handled; counts and means only.
"""
import argparse
import glob
import json
import os

from btp import config
from btp.pipeline import insights, instances
from btp.problem.timetable import read_table
from btp.run import load_config


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default=config.RESULTS_DIR)
    ap.add_argument("--prefix", default="")
    ap.add_argument("--instance", default="hwh_corridor")
    ap.add_argument("--config", default=config.DEFAULT_CONFIG)
    ap.add_argument("--force", action="store_true", help="recompute even where insights exist")
    args = ap.parse_args(argv)
    todo = []
    for mpath in sorted(glob.glob(os.path.join(os.path.expanduser(args.results), args.prefix + "*", "*", args.instance, "metrics.json"))):
        try:
            rec = json.load(open(mpath))
        except (OSError, ValueError):
            continue
        folder = os.path.dirname(mpath)
        done = os.path.exists(os.path.join(folder, "insights.json")) or (rec.get("insights") and not args.force)
        if rec.get("status") == "ok" and os.path.exists(os.path.join(folder, "solution.csv")) and not done:
            todo.append((folder, rec))
    if not todo:
        print("nothing to do")
        return
    cfg = load_config(args.config)
    instance = instances.build(args.instance, cfg["instances"][args.instance], cfg["settings"])
    for folder, rec in todo:
        table = read_table(os.path.join(folder, "solution.csv"))
        out = insights.for_solution(instance, table, rec.get("info"))
        with open(os.path.join(folder, "insights.json"), "w") as fh:
            json.dump(out, fh, indent=1)
        print(f"{rec.get('approach')}: insights.json written")


if __name__ == "__main__":
    main()
