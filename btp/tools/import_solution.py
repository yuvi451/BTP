"""Put a timetable that was made elsewhere into the leaderboard: score it with the independent checks of this package on
an instance of the config and store it as a run, so that it can be compared with new runs.

Typical use: the verified result of the earlier code, as the baseline of a comparison.

    python -m btp.tools.import_solution --input old_result.xlsx --approach old_two_pass --instance hwh_corridor

The input is an .xlsx or .csv with the columns Train ('<number>_0'), Node, Entry_Time, Exit_Time, Line_Assigned
(extra columns such as Segment and Direction are kept). The run is written to results/<approach>/<timestamp>/<instance>/
like any other run, marked as imported; its runtime is unknown and left empty. Counts only are printed.
"""
import argparse
import hashlib
import logging
import os
import time

import pandas as pd

from btp import config
from btp.pipeline import instances
from btp.pipeline.metrics import evaluate, validate_table
from btp.run import _json, new_run_dir
from btp.problem.timetable import COLUMNS
from btp.run import load_config


def read_any(path):
    df = pd.read_excel(path) if path.lower().endswith((".xlsx", ".xls")) else pd.read_csv(path)
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise SystemExit(f"{os.path.basename(path)} is missing columns {missing}")
    df["Train"], df["Node"] = df["Train"].astype(str), df["Node"].astype(str)
    return df


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True)
    parser.add_argument("--approach", required=True, help="the name it will have in the leaderboard")
    parser.add_argument("--instance", required=True, help="an instance of the config, e.g. hwh_corridor")
    parser.add_argument("--note", default="", help="free text stored with the run")
    parser.add_argument("--config", default=config.DEFAULT_CONFIG)
    parser.add_argument("--results", default=config.RESULTS_DIR)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    cfg = load_config(args.config)
    if args.instance not in cfg.get("instances", {}):
        raise SystemExit(f"unknown instance '{args.instance}' (config has: {', '.join(cfg.get('instances', {}))})")
    table = read_any(args.input)
    validate_table(table)
    instance = instances.build(args.instance, cfg["instances"][args.instance], cfg["settings"])
    metrics = evaluate(instance, table, {})
    run_dir = new_run_dir(args.results, args.approach)
    out = os.path.join(run_dir, args.instance)
    os.makedirs(out)
    table.to_csv(os.path.join(out, "solution.csv"), index=False)
    with open(args.input, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    _json(os.path.join(run_dir, "config.json"), {"approach": args.approach, "imported": True,
          "source_file": os.path.basename(args.input), "source_sha256": digest, "note": args.note,
          "imported_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    record = {"instance": args.instance, "approach": args.approach, "run": os.path.basename(run_dir), "status": "ok",
              "error": None, "runtime_s": None, "info": {"imported_from": os.path.basename(args.input), "note": args.note},
              "metrics": metrics}
    _json(os.path.join(out, "metrics.json"), record)
    _json(os.path.join(run_dir, "summary.json"), [record])
    bad = {k: metrics[k] for k in ("overlaps", "point_conflicts", "continuity_breaks", "window_violations", "dwell", "running",
                                   "connection", "missing_nodes", "extra_nodes", "pattern_breaks", "negative_durations",
                                   "disagreeing_duplicates") if metrics.get(k)}
    print(f"imported {os.path.basename(args.input)} as '{args.approach}' on {args.instance}: objective "
          f"{metrics['objective']:,.0f}; {'FEASIBLE' if metrics['feasible'] else 'NOT feasible'} "
          f"({metrics['violations']} violations, {metrics['trains_scheduled']}/{metrics['trains_expected']} trains"
          f"{', ' + str(bad) if bad else ''})")
    return metrics


if __name__ == "__main__":
    main()
