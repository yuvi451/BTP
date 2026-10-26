"""Smoke test: run every variant of the config (or the ones named) on a small instance and report one line each.

Run it first on a new machine or server, and after adding a cut or a scheme:
    python -m btp.tools.smoke                          # every variant on the synthetic corridor, seconds
    python -m btp.tools.smoke --suite meeting           # the variants of one [suites] list
    python -m btp.tools.smoke --instance hwh_stretch_0_30 --approach m3_first   # real data
Exit code 0 when every run finished and its timetable passed the independent checks; 1 otherwise. A variant that does
not apply to the instance ('n/a') is not an error. Results go to a temporary folder, not into results/.
"""
import argparse
import json
import logging
import os
import sys
import tempfile

from btp import config
from btp.pipeline.runner import run
from btp.run import load_config, suite


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--instance", default="tiny_corridor")
    parser.add_argument("--approach", action="append", help="variant or approach name (repeatable); default: all variants")
    parser.add_argument("--suite", action="append", help="every variant of a [suites] list (repeatable)")
    parser.add_argument("--config", default=config.DEFAULT_CONFIG)
    parser.add_argument("--time-limit", type=float, default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    cfg = load_config(args.config)
    if args.time_limit is not None:
        cfg["settings"].time_limit = args.time_limit
    for spec in cfg.get("approaches", {}).values():
        spec.pop("tag", None)           # no resumable states: a rerun after a code change must solve again
    names = (args.approach or []) + [n for s in args.suite or [] for n in suite(cfg, s)]
    names = list(dict.fromkeys(names)) or list(cfg.get("approaches", {}))
    bad = 0
    with tempfile.TemporaryDirectory() as folder:
        for name in names:
            run_dir = run([name], [args.instance], cfg, folder)[0]
            with open(os.path.join(run_dir, "summary.json")) as fh:
                record = json.load(fh)[0]
            if record["status"] == "ok":
                m = record["metrics"]
                verdict = "FEASIBLE" if m["feasible"] else f"NOT feasible ({m['violations']} violations)"
                verdict += f"  TA overlaps {m['ta_block_overlaps'] + m['ta_station_overlaps']}"
                bad += not m["feasible"]
                print(f"{name:28s} ok     {record['runtime_s']:7.1f} s  objective {m['objective']:>12,.0f}  {verdict}")
            elif record["status"] == "n/a":
                print(f"{name:28s} n/a    {record['error']}")
            else:
                bad += 1
                print(f"{name:28s} FAILED {record['runtime_s']:7.1f} s  {record['error'][:100]}")
    print(f"\n{len(names)} variant(s) on {args.instance}: {bad} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
