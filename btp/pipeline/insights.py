"""Metrics that explain a timetable and the strategy that made it (aggregates only: counts, shares, means).

Definitions (all in seconds unless a % is named):
    journey      a train's journey time in the solution: last entry - first entry (the model's objective term)
    minimum      its shortest possible journey with no other train in the way: required halts + running times +
                 2 x allowance (btp.approaches.repair.minimum_journeys); the sum over trains is the lower bound
    delay        journey - minimum: the time the train loses to the other trains ("waiting time"); it is split into
                 station waiting (stays longer than the required halt) and block slack (everything else: running
                 slower than the minimum, which is also how a train waits for a block to clear)
    vs_wtt       journey - the railway's booked journey between the same two stations
    pass A / B   the trains running with / against the trunk order (the two passes of the two-pass scheme); the same
                 split is reported for any scheme because it shows which direction pays for the congestion

train_frame() builds one row per train; summarise() the aggregates stored in metrics.json under "insights";
trace_summary() the per-solve statistics (segment sizes, solve times, statuses) of a decomposition run.
"""
import numpy as np
import pandas as pd

from btp.approaches.repair import minimum_journeys
from btp.decomposition.cuts.context import CutContext
from btp.pipeline.metrics import wtt_journeys
from btp.problem.rules import block_length_lookup, train_number
from btp.problem.timetable import journeys

TOP_SHARES = (0.05, 0.10, 0.20, 0.30, 0.50)
OK_STATUSES = ("OPTIMAL", "FEASIBLE", "FEASIBLE_AFTER_TIMEOUT")
HOUR_BUCKETS = ((0, 6, "00-06"), (6, 10, "06-10"), (10, 16, "10-16"), (16, 21, "16-21"), (21, 24, "21-24"))


def train_frame(instance, table, ctx=None):
    """One row per train of the solution, with its delay and the facts about the train."""
    ctx = ctx or CutContext.from_instance(instance)
    rows = instance.schedule_rows()
    minimum = minimum_journeys(rows, block_length_lookup(instance.data.blocks, instance.data.block_lines))
    jour = {train_number(t): j for t, j in journeys(table).items()}
    wtt = {train_number(t): (ours - booked) for t, (_, _, ours, booked) in
           wtt_journeys(table, instance.data.schedule).items()}

    visits = ctx.visits()
    by_train = visits.groupby("MAVTRAINNUMBER")
    stations = by_train.size()
    stops = visits[visits["kind"] == "stop"].groupby("MAVTRAINNUMBER").size().reindex(stations.index, fill_value=0)
    days = by_train["d"].first()

    ends = rows[rows["MAVSTTNCODE"].isin(ctx.position)].groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].agg(["first", "last"])
    forward = {int(t): ctx.position[last] >= ctx.position[first] for t, (first, last) in ends.iterrows()}

    first_entry = table.drop_duplicates(["Train", "Node"]).groupby("Train")["Entry_Time"].min()
    start_hour = {train_number(t): int((v % 86400) // 3600) for t, v in first_entry.items()}
    dwell = _station_excess(table, visits)

    out = []
    for number, journey in jour.items():
        if number not in minimum:
            continue
        n_st = int(stations.get(number, 0))
        delay = journey - minimum[number]
        station_wait = min(max(dwell.get(number, (0.0, None))[0], 0.0), max(delay, 0.0)) if delay > 0 else 0.0
        out.append({"train": number, "journey": journey, "minimum": minimum[number], "delay": delay,
                    "vs_wtt": wtt.get(number, np.nan), "stations": n_st, "stops": int(stops.get(number, 0)),
                    "days": int(days.get(number, 0)), "digit": str(number)[0], "forward": forward.get(number),
                    "start_hour": start_hour.get(number), "station_wait": station_wait,
                    "block_slack": max(delay, 0.0) - station_wait})
    df = pd.DataFrame(out).set_index("train")
    df["delay_pct"] = 100 * df["delay"] / df["minimum"].where(df["minimum"] > 0)
    df["stop_ratio"] = df["stops"] / (df["stations"] - 2).clip(lower=1)
    return df


def _station_excess(table, visits):
    """train number -> (total time spent at stations beyond the required halt, {station: that excess}).
    The last station of a train is not part of its journey and is left out."""
    halt = {(int(t), s): h for t, s, h in zip(visits["MAVTRAINNUMBER"], visits["MAVSTTNCODE"], visits["halt"])}
    t = table.drop_duplicates(["Train", "Node"]).copy()
    t = t[~t["Node"].astype(str).str.contains("-")]
    t = t.sort_values(["Train", "Entry_Time"], kind="stable")
    last = t.groupby("Train")["Node"].transform("last")
    t = t[t["Node"] != last]
    out = {}
    for train, node, entry, exit_ in zip(t["Train"], t["Node"], t["Entry_Time"], t["Exit_Time"]):
        number = train_number(train)
        extra = (exit_ - entry) - halt.get((number, node), 0.0)
        total, per = out.setdefault(number, [0.0, {}])
        out[number][0] = total + extra
        per[node] = per.get(node, 0.0) + extra
    return {k: (v[0], v[1]) for k, v in out.items()}


def _spearman(a, b):
    """Spearman rank correlation without scipy (pandas needs scipy for it; the cluster image has none)."""
    return a.rank().corr(b.rank())


def _gini(x):
    x = np.sort(np.asarray(x, float))
    if x.sum() <= 0:
        return 0.0
    n = len(x)
    return float((2 * np.arange(1, n + 1) - n - 1).dot(x) / (n * x.sum()))


def _r(x, nd=1):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), nd)


def _group(df, mask):
    """Counts and means of one group of trains."""
    g = df[mask]
    total = df["delay"].clip(lower=0).sum()
    return {"trains": int(len(g)), "share_of_trains_pct": _r(100 * len(g) / len(df)),
            "share_of_delay_pct": _r(100 * g["delay"].clip(lower=0).sum() / total) if total > 0 else None,
            "mean_delay_s": _r(g["delay"].mean()), "mean_delay_pct_of_minimum": _r(g["delay_pct"].mean()),
            "mean_route_stations": _r(g["stations"].mean())}


def summarise(df, topn_stations=5):
    """Aggregates of a train_frame."""
    delay = df["delay"].clip(lower=0)
    total = float(delay.sum())
    order = df.assign(d=delay).sort_values("d", ascending=False)
    cum = order["d"].cumsum() / total if total > 0 else order["d"] * 0
    lower_bound = float(df["minimum"].sum())
    out = {"trains": int(len(df)), "lower_bound_s": _r(lower_bound, 0),
           "over_lower_bound_pct": _r(100 * (float(df["journey"].sum()) - lower_bound) / lower_bound, 3) if lower_bound else None,
           "total_delay_s": _r(total, 0), "mean_delay_s": _r(delay.mean()),
           "median_delay_s": _r(delay.median()), "p90_delay_s": _r(delay.quantile(0.9)),
           "p99_delay_s": _r(delay.quantile(0.99)), "max_delay_s": _r(delay.max()),
           "mean_delay_pct_of_minimum": _r(df["delay_pct"].mean(), 2),
           "trains_with_delay_under_60s_pct": _r(100 * (df["delay"] < 60).mean()),
           "mean_journey_minus_wtt_s": _r(df["vs_wtt"].mean()),
           "gini_of_delay": _r(_gini(delay), 3)}
    out["delay_share_of_top_trains_pct"] = {f"top_{int(q * 100)}pct": _r(100 * order["d"].head(max(1, round(q * len(df)))).sum() / total)
                                            if total > 0 else None for q in TOP_SHARES}
    out["trains_needed_for_delay_share_pct"] = {f"{p}pct_of_delay": _r(100 * (int((cum < p / 100).sum()) + 1) / len(df))
                                                for p in (50, 80)}

    # who the high-delay trains are: the 20 % of trains with the most delay against everyone else
    k = max(1, round(0.2 * len(df)))
    top = df.index.isin(order.index[:k])
    med_stations = float(df["stations"].median())
    prof = {}
    for label, mask in (("top20pct_delay", top), ("other_80pct", ~top)):
        g = df[mask]
        prof[label] = {"trains": int(len(g)), "median_route_stations": _r(g["stations"].median()),
                       "mean_route_stations": _r(g["stations"].mean()),
                       "share_shorter_than_median_route_pct": _r(100 * (g["stations"] <= med_stations).mean()),
                       "mean_stops_per_station": _r(g["stop_ratio"].mean(), 3),
                       "mean_days_per_week": _r(g["days"].mean(), 2), "median_minimum_journey_min": _r(g["minimum"].median() / 60),
                       "mean_delay_s": _r(g["delay"].mean()), "share_running_forward_pct": _r(100 * g["forward"].astype(float).mean())}
    out["profile_top20_delay_vs_rest"] = prof
    # the same question in relative terms: the 20 % of trains that lose the largest SHARE of their own minimum journey
    rel_order = df["delay_pct"].fillna(0).sort_values(ascending=False)
    rel_top = df.index.isin(rel_order.index[:k])
    rel = df[rel_top]
    out["top20_by_relative_delay"] = {
        "trains": int(len(rel)), "mean_delay_pct_of_minimum": _r(rel["delay_pct"].mean(), 2),
        "rest_mean_delay_pct_of_minimum": _r(df[~rel_top]["delay_pct"].mean(), 2),
        "median_route_stations": _r(rel["stations"].median()), "rest_median_route_stations": _r(df[~rel_top]["stations"].median()),
        "share_shorter_than_median_route_pct": _r(100 * (rel["stations"] <= med_stations).mean()),
        "share_of_total_wait_pct": _r(100 * rel["delay"].clip(lower=0).sum() / total) if total > 0 else None,
        "mean_stops_per_station": _r(rel["stop_ratio"].mean(), 3)}
    out["route_length_median_stations"] = _r(med_stations)
    rl = pd.qcut(df["stations"].rank(method="first"), 3, labels=["short", "medium", "long"])
    out["by_route_length_third"] = {name: {**_group(df, rl == name),
                                           "stations_range": [int(df["stations"][rl == name].min()), int(df["stations"][rl == name].max())]}
                                    for name in ("short", "medium", "long")}
    out["spearman_delay_vs_route_stations"] = _r(_spearman(df["delay"], df["stations"]), 3)
    out["spearman_delay_vs_minimum_journey"] = _r(_spearman(df["delay"], df["minimum"]), 3)
    out["spearman_delay_pct_vs_route_stations"] = _r(_spearman(df["delay_pct"], df["stations"]), 3)
    out["spearman_delay_pct_vs_stops_per_station"] = _r(_spearman(df["delay_pct"], df["stop_ratio"]), 3)

    out["by_train_number_first_digit"] = {d: _group(df, df["digit"] == d) for d in sorted(df["digit"].unique())}
    out["by_days_per_week"] = {("1" if d == 1 else "2-6" if d < 7 else "7"): _group(df, (df["days"] == 1) if d == 1 else
                               ((df["days"] > 1) & (df["days"] < 7)) if d < 7 else (df["days"] == 7)) for d in (1, 2, 7)}
    out["by_direction"] = {"forward_pass_A": _group(df, df["forward"] == True),            # noqa: E712
                           "backward_pass_B": _group(df, df["forward"] == False)}           # noqa: E712
    for name, mask in (("forward_pass_A", df["forward"] == True), ("backward_pass_B", df["forward"] == False)):  # noqa: E712
        out["by_direction"][name]["mean_journey_minus_wtt_s"] = _r(df.loc[mask, "vs_wtt"].mean())
    out["by_start_hour"] = {name: _group(df, (df["start_hour"] >= lo) & (df["start_hour"] < hi)) for lo, hi, name in HOUR_BUCKETS}

    wait = float(df["station_wait"].sum() + df["block_slack"].sum())
    out["waiting_split"] = {"station_waiting_share_pct": _r(100 * df["station_wait"].sum() / wait) if wait > 0 else None,
                            "block_slack_share_pct": _r(100 * df["block_slack"].sum() / wait) if wait > 0 else None}
    return out


def stations_with_most_waiting(table, instance, ctx=None, n=5):
    """The n stations where trains wait longest beyond the required halt: [(station code, share of all station
    waiting in %)]."""
    ctx = ctx or CutContext.from_instance(instance)
    per = {}
    for _, (_, by_station) in _station_excess(table, ctx.visits()).items():
        for s, extra in by_station.items():
            per[s] = per.get(s, 0.0) + max(extra, 0.0)
    total = sum(per.values())
    top = sorted(per.items(), key=lambda kv: -kv[1])[:n]
    return [(s, round(100 * v / total, 2)) for s, v in top] if total > 0 else []


def trace_summary(trace):
    """Per-solve statistics of a decomposition run (info['trace']): how many solves, how big, how long, how they
    ended, per pass."""
    out = {}
    for name in sorted({t.get("pass") for t in trace if t.get("pass")}):
        ts = [t for t in trace if t.get("pass") == name]
        ok = [t for t in ts if t.get("status") in OK_STATUSES]
        secs = [t.get("solve_s") or 0.0 for t in ts]
        gaps = [100 * (t["objective"] - t["bound"]) / t["objective"] for t in ok
                if t.get("objective") and t.get("bound") is not None and t["objective"] > 0]
        out[name] = {"solves": len(ts), "solved_ok": len(ok),
                     "status_counts": {s: sum(1 for t in ts if t.get("status") == s)
                                       for s in sorted({t.get("status") for t in ts})},
                     "trains_per_solve_mean": _r(np.mean([t["runs"] for t in ts if t.get("runs")]) if ts else None),
                     "trains_per_solve_max": max((t.get("runs") or 0 for t in ts), default=0),
                     "solve_seconds_total": _r(sum(secs), 0), "solve_seconds_mean": _r(np.mean(secs) if secs else None),
                     "solve_seconds_max": _r(max(secs) if secs else None),
                     "model_variables_max": max((t.get("model_variables") or 0 for t in ts), default=0),
                     "mean_gap_to_bound_pct": _r(np.mean(gaps), 2) if gaps else None}
    return out


def for_solution(instance, table, info=None):
    """Everything above for one finished solution, ready for metrics.json."""
    ctx = CutContext.from_instance(instance)
    df = train_frame(instance, table, ctx)
    out = summarise(df)
    out["stations_with_most_waiting_pct"] = stations_with_most_waiting(table, instance, ctx)
    if info and info.get("trace"):
        out["solves"] = trace_summary(info["trace"])
    return out
