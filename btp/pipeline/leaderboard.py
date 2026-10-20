"""Collect every run's metrics into one comparison table."""
import glob
import json
import os

import pandas as pd

COLUMNS = ["instance", "approach", "run", "status", "feasible", "objective", "gap_to_best_pct", "gap_to_bound_pct",
           "objective_vs_wtt_pct", "violations", "trains_scheduled", "trains_expected", "runtime_s", "solves",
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
                     "violations": m.get("violations"), "trains_scheduled": m.get("trains_scheduled"),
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


def plot(df, folder):
    """Objective and runtime per instance and approach, as PNG files. Returns the paths written."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    paths = []
    ok = df[df["status"] == "ok"]
    for metric, label in (("objective", "total journey time (s)"), ("runtime_s", "runtime (s)")):
        if ok.empty:
            break
        table = ok.pivot_table(index="instance", columns="approach", values=metric)
        ax = table.plot.bar(figsize=(max(6, 1.5 * len(table)), 4), rot=0)
        ax.set_ylabel(label)
        ax.set_title(f"{metric} by instance and approach")
        path = os.path.join(folder, f"leaderboard_{metric}.png")
        plt.tight_layout()
        plt.savefig(path, dpi=120)
        plt.close()
        paths.append(path)
    return paths
