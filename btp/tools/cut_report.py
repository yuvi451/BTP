"""Preview a cut without solving anything: how many segments, how many distinct trains each touches, where the
boundaries fall. Counts only; the segment list is written to output/decomposition/ and can be used as a segment file.

Usage:
    python -m btp.tools.cut_report --suite meeting --instance hwh_corridor
    python -m btp.tools.cut_report --approach m3_timed --approach m1_timed --instance hwh_stretch_0_60
    python -m btp.tools.cut_report --cut metric_m3 --param threshold=13 --param rule=valley --instance hwh_stretch_0_60

It also prints the trains by running days a week and the share of passing / stopping / terminal visits. An approach
must be a 'segmented' variant of the config (its cut and cut_params are used). 'distinct trains' is the
number of different trains that touch the segment's stations: the size of what its solver has to place (in a single
pass, both directions together).
"""
import argparse
import ast
import logging
import os

import numpy as np
import pandas as pd

from btp import config
from btp.approaches.segmented import HARD_TRAINS
from btp.decomposition import cuts
from btp.decomposition.cuts.context import CutContext
from btp.pipeline import instances
from btp.run import load_config, suite


def parse_params(items):
    out = {}
    for item in items or []:
        key, value = item.split("=", 1)
        try:
            out[key] = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            out[key] = value
    return out


def describe(ctx, segments, label):
    trains = np.array(ctx.segment_trains(segments))
    junction_cuts = sum(1 for seg in segments[1:] if seg[0] in ctx.junctions)
    return (f"{label}: {len(segments)} segments; stations per segment median {int(np.median([len(s) for s in segments]))}; "
            f"distinct trains per segment: median {int(np.median(trains))}, p90 {int(np.percentile(trains, 90))}, max "
            f"{int(trains.max())}; segments over {HARD_TRAINS} trains: {int((trains > HARD_TRAINS).sum())}; "
            f"boundaries at junctions: {junction_cuts}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--approach", action="append", help="a 'segmented' variant of the config (repeatable)")
    parser.add_argument("--suite", action="append", help="the 'segmented' variants of a [suites] list (repeatable)")
    parser.add_argument("--cut", help="a cut module, instead of --approach")
    parser.add_argument("--param", action="append", help="key=value for --cut (repeatable)")
    parser.add_argument("--instance", required=True)
    parser.add_argument("--config", default=config.DEFAULT_CONFIG)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    cfg = load_config(args.config)
    if args.instance not in cfg.get("instances", {}):
        raise SystemExit(f"unknown instance '{args.instance}' (config has: {', '.join(cfg.get('instances', {}))})")
    instance = instances.build(args.instance, cfg["instances"][args.instance], cfg["settings"])
    ctx = CutContext.from_instance(instance)
    print(f"instance {args.instance}: {len(instance.stations)} stations, trunk {len(ctx.trunk)}, spur stations "
          f"{len(ctx.spurs)}, junctions on the trunk {len(ctx.junction_positions())}")
    visits = ctx.visits()
    days = visits.drop_duplicates("MAVTRAINNUMBER")["d"].value_counts().sort_index()
    print("trains by running days a week: " + ", ".join(f"{d}: {n}" for d, n in days.items()))
    print("visits: " + ", ".join(f"{k} {share:.1%}" for k, share in visits["kind"].value_counts(normalize=True).items()))
    jobs = []
    for name in dict.fromkeys((args.approach or []) + [n for s in args.suite or [] for n in suite(cfg, s)]):
        spec = dict(cfg.get("approaches", {}).get(name, {}))
        if spec.get("module", name) != "segmented":
            print(f"{name}: not a 'segmented' variant, skipped")
            continue
        jobs.append((name, spec.get("cut", "current"), spec.get("cut_params", {})))
    if args.cut:
        jobs.append((args.cut, args.cut, parse_params(args.param)))
    if not jobs:
        raise SystemExit("nothing to do: give --approach, --suite and/or --cut")
    out_dir = config.guard_not_data_dir(config.DECOMPOSITION_DIR)
    os.makedirs(out_dir, exist_ok=True)
    for label, cut_name, cut_params in jobs:
        module, params = cuts.resolve(cut_name, cut_params)
        segments = module.cut(ctx, params)
        cuts.validate_segments(segments, set(ctx.position))
        print(describe(ctx, segments, label))
        rows = [(k, f"{seg[0]}-{seg[-1]}", s) for k, seg in enumerate(segments) for s in seg]
        pd.DataFrame(rows, columns=["segment_index", "segment_name", "station"]).to_csv(
            os.path.join(out_dir, f"{label}__{args.instance}.csv"), index=False)
    print(f"segment lists written to {os.path.relpath(out_dir, config.PROJECT_DIR) if out_dir.startswith(config.PROJECT_DIR) else 'BTP_OUTPUT_DIR/decomposition'}/")


if __name__ == "__main__":
    main()
