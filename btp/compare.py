"""Leaderboard of every approach on every instance (python -m btp.compare).

    python -m btp.compare            # newest run of each approach per instance
    python -m btp.compare --all      # every run
    python -m btp.compare --repair   # also the before / after table of every repair run

Writes results/leaderboard.md and results/leaderboard.csv and prints the table. gap_to_best_pct is measured against
the best FEASIBLE objective on the same instance.
"""
import argparse
import glob
import json
import os

import pandas as pd

from btp import config

COLUMNS = ["instance", "approach", "run", "status", "feasible", "objective", "gap_to_best_pct", "gap_to_bound_pct",
           "objective_vs_wtt_pct", "violations", "ta_overlaps", "trains_scheduled", "trains_expected", "runtime_s", "solves",
           "merges", "error"]


def collect(results_dir, latest_only=True):
    """One row per (approach, run, instance) from results/<approach>/<run>/<instance>/metrics.json; with
    latest_only, the newest run of each approach per instance."""
    rows = []
    for path in glob.glob(os.path.join(results_dir, "*", "*", "*", "metrics.json")):
        with open(path) as fh:
            rec = json.load(fh)
        m, info = rec.get("metrics") or {}, rec.get("info") or {}
        rows.append({"instance": rec["instance"], "approach": rec["approach"], "run": rec["run"], "status": rec["status"],
                     "feasible": m.get("feasible"), "objective": m.get("objective"),
                     "gap_to_bound_pct": m.get("gap_to_bound_pct"), "objective_vs_wtt_pct": m.get("objective_vs_wtt_pct"),
                     "violations": m.get("violations"),
                     "ta_overlaps": (m["ta_block_overlaps"] + m["ta_station_overlaps"]) if "ta_block_overlaps" in m else None,
                     "trains_scheduled": m.get("trains_scheduled"),
                     "trains_expected": m.get("trains_expected"), "runtime_s": rec.get("runtime_s"),
                     "solves": info.get("solves"), "merges": len(info.get("merges", [])) if "merges" in info else None,
                     "error": (rec.get("error") or "")[:120] or None})
    df = pd.DataFrame(rows, columns=[c for c in COLUMNS if c != "gap_to_best_pct"])
    if df.empty:
        return df.reindex(columns=COLUMNS)
    if latest_only:
        df = df.sort_values("run").groupby(["instance", "approach"]).tail(1)     # the newest run's whole row
    feasible = df[df["feasible"] == True]          # noqa: E712 (column holds None for failed runs)
    best = feasible.groupby("instance")["objective"].min()
    df["gap_to_best_pct"] = [round(100 * (o - best[i]) / best[i], 4) if f is True and i in best and best[i] else None
                             for i, o, f in zip(df["instance"], df["objective"], df["feasible"])]
    df["_rank"] = df["feasible"].map({True: 0, False: 1}).fillna(2)
    df = df.sort_values(["instance", "_rank", "objective", "approach"], na_position="last").drop(columns="_rank")
    return df[COLUMNS].reset_index(drop=True)


def to_markdown(df):
    """A plain GitHub-markdown table (no extra dependency)."""
    def cell(v):
        if v is None or (isinstance(v, float) and v != v):
            return ""
        if isinstance(v, float):
            return f"{v:,.0f}" if v.is_integer() or abs(v) >= 1000 else f"{v:,.2f}"
        return str(v).replace("|", "/")
    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * len(df.columns)]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines) + "\n"




def repair_runs(results_dir):
    """(record, info) of every repair run under results_dir."""
    out = []
    for path in sorted(glob.glob(os.path.join(results_dir, "*", "*", "*", "metrics.json"))):
        try:
            with open(path) as fh:
                record = json.load(fh)
        except (OSError, ValueError):
            continue
        info = record.get("info") or {}
        if "repaired_objective" not in info and not record.get("approach", "").startswith("repair"):
            continue
        out.append((record, info))
    return out


def fmt(x, nd=0):
    if x is None:
        return "-"
    return str(x) if isinstance(x, bool) or not isinstance(x, (int, float)) else f"{x:.{nd}f}"


def print_repair_runs(results_dir):
    """Before / after table of every repair run: totals, change, steps, distance to the lower bound, and per direction
    (forward = pass A, backward = pass B) the mean delay over the minimum journey and the mean journey minus the
    booked one. Counts, totals and means only."""
    found = repair_runs(results_dir)
    if not found:
        print("no repair runs found")
        return
    print(f"{'variant':34s} {'run':16s} {'status':7s} {'feasible':8s} {'start total':>12s} {'repaired':>12s} "
          f"{'change %':>8s} {'steps':>5s} {'better':>6s} {'over LB % before->after':>24s}")
    for record, info in found:
        start, end = info.get("start_objective"), info.get("repaired_objective")
        change = 100 * (end - start) / start if start and end is not None else None
        feasible = (record.get("metrics") or {}).get("feasible")
        lb = f"{fmt(info.get('over_minimum_pct_start'), 2)} -> {fmt(info.get('over_minimum_pct'), 2)}"
        print(f"{record.get('approach', '?'):34s} {record.get('run', '?'):16s} {record.get('status', '?'):7s} "
              f"{fmt(feasible):8s} {fmt(start):>12s} {fmt(end):>12s} {fmt(change, 2):>8s} {fmt(info.get('steps')):>5s} "
              f"{fmt(info.get('improving_steps')):>6s} {lb:>24s}")
        if record.get("error"):
            print(f"    error: {record['error'][:200]}")
    print("\nper direction (forward = pass A, backward = pass B): trains, mean delay over minimum (s) before -> after, "
          "mean journey minus booked (s) before -> after")
    for record, info in found:
        d = info.get("direction")
        if not d:
            continue
        for side in ("forward", "backward"):
            b, a = d["before"][side], d["after"][side]
            print(f"{record.get('approach', '?'):34s} {side:8s} {fmt(b['trains']):>5s}  "
                  f"delay {fmt(b['mean_delay_over_minimum_s'], 1):>8s} -> {fmt(a['mean_delay_over_minimum_s'], 1):>8s}   "
                  f"vs booked {fmt(b['mean_minus_wtt_s'], 1):>8s} -> {fmt(a['mean_minus_wtt_s'], 1):>8s}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", default=config.RESULTS_DIR)
    parser.add_argument("--all", action="store_true", help="every run, not only the latest per approach")
    parser.add_argument("--repair", action="store_true", help="also print the before / after table of repair runs")
    args = parser.parse_args(argv)
    results = os.path.expanduser(args.results)
    df = collect(results, latest_only=not args.all)
    if df.empty:
        raise SystemExit(f"no runs found under {results}; run python -m btp.run first")
    md = to_markdown(df)
    with open(os.path.join(results, "leaderboard.md"), "w") as fh:
        fh.write(md)
    df.to_csv(os.path.join(results, "leaderboard.csv"), index=False)
    print(md)
    if args.repair:
        print_repair_runs(results)
    return df


if __name__ == "__main__":
    main()
