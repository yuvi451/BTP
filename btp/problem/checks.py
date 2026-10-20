"""Independent feasibility checks of a timetable (was check_timetable.py and check_rules.py).

They never use the solver or its preprocessing: rules are re-derived from the raw tables (btp.problem.rules), so
a mistake in the model's data preparation, in stitching, or in an approach shows up as a violation. Input is a
table with Train ('<number>_<day>'), Node, Entry_Time, Exit_Time, Line_Assigned; other columns are ignored.

check_structure  duplicates agree, routes alternate station/block, exit = next entry, no two runs on one line of
                 one station / block (A-B = B-A) at once on the repeating week, optional start window
check_rules      dwell >= required halt, block time >= running time + allowances, valid line connections
Both return a dict of counts plus a list of violation rows (train numbers and nodes, for a CSV, not for printing).
"""
import pandas as pd

from btp.problem.rules import (DAY, WEEK, allowance_step, allowed_pairs, block_length_lookup, canonical,
                               connection_tables, is_block, needs_fallback, required_halt, super_blocks, train_number)


# ---------------------------------------------------------------- structure and resource conflicts
def find_conflicts(runs):
    """runs: [(start, end, run_id)] on one line of one resource. Returns {(id_a, id_b): (kind, seconds)}, kind
    'overlap' (both runs have length) or 'point' (a zero-length stop strictly inside another run). Times wrap on
    the week."""
    items = []
    for s, e, rid in runs:
        duration, s0 = e - s, s % WEEK
        for shift, original in ((-WEEK, False), (0, True), (WEEK, False)):
            items.append((s0 + shift, s0 + shift + duration, rid, original))
    items.sort(key=lambda x: (x[0], x[1]))
    found, active = {}, []
    for start, end, rid, original in items:
        active = [a for a in active if a[1] > start]
        for a_start, a_end, a_rid, a_original in active:
            if a_rid == rid or not (original or a_original):
                continue
            key = (min(a_rid, rid), max(a_rid, rid))
            if end > start:
                if a_end > a_start:
                    found[key] = ("overlap", min(a_end, end) - start)
            elif a_start < start < a_end:
                found.setdefault(key, ("point", 0))
        active.append((start, end, rid, original))
    return found


def conflicts(work, calendar, days):
    """Conflicts on every (canonical node, line) group. calendar 'weekly' repeats each run on the weekdays its
    train runs (days: number -> weekdays); 'single' counts each run once (diagnostic only)."""
    out = {"line_groups": 0, "overlaps": 0, "point_conflicts": 0, "same_train_overlaps": 0, "rows": []}
    for (key, line), g in work.groupby(["key", "Line_Assigned"], sort=False):
        if len(g) < 2:
            continue
        out["line_groups"] += 1
        trains = g["Train"].tolist()
        runs = []
        for i, (train, s, e) in enumerate(zip(g["Train"], g["Entry_Time"], g["Exit_Time"])):
            shifts = [0] if calendar == "single" else [d * DAY for d in days.get(train_number(train), [0])]
            runs += [(int(s) + sh, int(e) + sh, i) for sh in shifts]
        for (a, b), (kind, seconds) in find_conflicts(runs).items():
            same = trains[a].split("_")[0] == trains[b].split("_")[0]
            out["overlaps"] += kind == "overlap"
            out["point_conflicts"] += kind == "point"
            out["same_train_overlaps"] += int(same)
            out["rows"].append({"calendar": calendar, "kind": kind, "node": key, "line": line, "train_a": trains[a],
                                "train_b": trains[b], "overlap_seconds": seconds, "same_train_other_day": same})
    return out


def check_structure(df, days, calendars=("weekly",), origin=None, flex=600):
    """Structure, continuity, resource conflicts and (if origin is given) the start window.

    days      train number -> weekdays it runs (rules.running_days)
    origin    DataFrame indexed by train number with MAVSTTNCODE / MANWTTARVL of its first schedule row, or None
    """
    df = df[["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"]].copy()
    df["Train"], df["Node"] = df["Train"].astype(str), df["Node"].astype(str)
    r = {"rows": len(df), "runs": df["Train"].nunique(), "trains": df["Train"].str.split("_").str[0].nunique(),
         "nodes": df["Node"].nunique()}

    groups = df.groupby(["Train", "Node"]).size()
    groups = groups[groups > 1]
    r["duplicate_groups"], r["disagreeing_duplicates"] = len(groups), 0
    if len(groups):
        sub = df.merge(groups.rename("n").reset_index(), on=["Train", "Node"])
        r["disagreeing_duplicates"] = int((sub.groupby(["Train", "Node"])[["Entry_Time", "Exit_Time", "Line_Assigned"]]
                                           .nunique(dropna=False).max(axis=1) > 1).sum())
    df = df.drop_duplicates(["Train", "Node"], keep="first")

    r["pattern_breaks"] = r["continuity_breaks"] = r["negative_durations"] = 0
    for _, g in df.groupby("Train", sort=False):
        g = g.sort_values(["Entry_Time", "Exit_Time"], kind="stable")
        types = [is_block(n) for n in g["Node"]]
        r["pattern_breaks"] += any(types[i] == types[i + 1] for i in range(len(types) - 1))
        entry, exit_ = g["Entry_Time"].to_numpy(), g["Exit_Time"].to_numpy()
        r["negative_durations"] += int((exit_ < entry).sum())
        r["continuity_breaks"] += int((exit_[:-1] != entry[1:]).sum())

    work = df.dropna(subset=["Line_Assigned"]).copy()
    r["rows_without_line"] = len(df) - len(work)
    work["key"] = work["Node"].map(canonical)
    work["Line_Assigned"] = work["Line_Assigned"].astype(int)
    r["violation_rows"] = []
    for cal in calendars:
        c = conflicts(work, cal, days)
        r["violation_rows"] += c.pop("rows")
        r[cal] = c

    r["window_checked"] = origin is not None
    r["window_applicable"] = r["window_violations"] = 0
    r["window_worst"] = 0
    if origin is not None:
        for train, g in df.groupby("Train", sort=False):
            number, day = train.split("_")
            number = int(number)
            if number not in origin.index:
                continue
            g = g.sort_values(["Entry_Time", "Exit_Time"], kind="stable")
            if g.iloc[0]["Node"] != origin.loc[number, "MAVSTTNCODE"]:
                continue
            r["window_applicable"] += 1
            scheduled = origin.loc[number, "MANWTTARVL"] + DAY * int(day)
            dev = ((g.iloc[0]["Entry_Time"] - scheduled + WEEK / 2) % WEEK) - WEEK / 2
            r["window_worst"] = max(r["window_worst"], abs(dev))
            r["window_violations"] += abs(dev) > flex
    r["structural_problems"] = (r["disagreeing_duplicates"] + r["pattern_breaks"] + r["continuity_breaks"] +
                                r["negative_durations"] + r["window_violations"])
    return r


def origins(schedule):
    """First station and booked arrival of every train (the start-window reference)."""
    return schedule.groupby("MAVTRAINNUMBER")[["MAVSTTNCODE", "MANWTTARVL"]].first()


# ---------------------------------------------------------------- minimum times and connections
class RuleTables:
    """The rules for a set of trains, re-derived from the raw tables."""

    def __init__(self, schedule, connections, blocks, block_lines, trains):
        sched = schedule[schedule["MAVTRAINNUMBER"].astype(int).isin(trains)].copy()
        sched["MAVTRAINNUMBER"] = sched["MAVTRAINNUMBER"].astype(int)
        halts = [required_halt(stop, rev, crew, loco) for stop, rev, crew, loco in
                 zip(sched["MANCSTPGTIME"].fillna(0), sched["MACRVSLSTTN"], sched["MACCREWCHNG"], sched["MACLOCOCHANGE"])]
        self.halt = dict(zip(zip(sched["MAVTRAINNUMBER"], sched["MAVSTTNCODE"]), halts))        # last row wins
        with_block = sched.dropna(subset=["MAVBLCKSCTN"])
        first = with_block.drop_duplicates(["MAVTRAINNUMBER", "MAVBLCKSCTN"], keep="first")
        self.runtime = dict(zip(zip(first["MAVTRAINNUMBER"], first["MAVBLCKSCTN"]), first["MANRUNTIME"]))
        self.super_of = super_blocks(sched)
        length = block_length_lookup(blocks, block_lines)
        self.block_len = {b: length(b) for (_, b) in self.runtime}
        self.pairs, self.blines = connection_tables(connections)


def check_rules(df, tables):
    """Dwell, running time (allowance counter from 0 at each run's first block in the table) and connections."""
    df = df.drop_duplicates(["Train", "Node"], keep="first")
    df = df.dropna(subset=["Line_Assigned"]).copy()
    df["Train"], df["Node"] = df["Train"].astype(str), df["Node"].astype(str)
    df["Line_Assigned"] = df["Line_Assigned"].astype(int)
    r = {"rows": len(df), "runs": df["Train"].nunique(), "trains": len({train_number(t) for t in df["Train"].unique()}),
         "station_visits": 0, "blocks": 0, "pairs": 0, "dwell": 0, "running": 0, "connection": 0,
         "connection_model_fallback": 0, "connection_fallback_still_bad": 0, "no_halt": 0, "no_runtime": 0,
         "no_rule": 0, "violation_rows": []}
    rows, memo = r["violation_rows"], {}
    for train, g in df.groupby("Train", sort=False):
        number = train_number(train)
        g = g.sort_values(["Entry_Time", "Exit_Time"], kind="stable")
        nodes, entry, exit_, line = (g[c].tolist() for c in ("Node", "Entry_Time", "Exit_Time", "Line_Assigned"))
        counter = 0.0
        for i, node in enumerate(nodes):
            if not is_block(node):
                r["station_visits"] += 1
                need = tables.halt.get((number, node))
                if need is None:
                    r["no_halt"] += 1
                elif exit_[i] - entry[i] < need:
                    r["dwell"] += 1
                    rows.append({"rule": "dwell", "train": train, "node": node, "shortfall_s": need - (exit_[i] - entry[i])})
            elif i + 1 < len(nodes):
                r["blocks"] += 1
                allowance, counter = allowance_step(tables.block_len.get(node, 0), counter)
                run = tables.runtime.get((number, node))
                if run is None or pd.isna(run):
                    r["no_runtime"] += 1
                else:
                    need, got = run + allowance + allowance, entry[i + 1] - entry[i]
                    if got < need:
                        r["running"] += 1
                        rows.append({"rule": "running", "train": train, "node": node, "shortfall_s": need - got})
            else:
                _, counter = allowance_step(tables.block_len.get(node, 0), counter)
            if i + 1 < len(nodes) and is_block(node) != is_block(nodes[i + 1]):
                _check_pair(r, rows, memo, tables, train, node, nodes[i + 1], line[i], line[i + 1])
    r["violations"] = r["dwell"] + r["running"] + r["connection"]
    return r


def _check_pair(r, rows, memo, t, train, a, b, line_a, line_b):
    r["pairs"] += 1
    ok = allowed_pairs(a, b, t.super_of, t.pairs, t.blines, memo)
    if ok is None:
        r["no_rule"] += 1
        return
    if (line_a, line_b) in ok:
        return
    if needs_fallback(a, b, t.super_of, t.pairs):
        r["connection_model_fallback"] += 1
        ok_model = allowed_pairs(a, b, t.super_of, t.pairs, t.blines, memo, model_fallback=True)
        if ok_model and (line_a, line_b) in ok_model:
            rows.append({"rule": "connection_model_fallback", "train": train, "node": f"{a}>{b}", "shortfall_s": 0})
            return
        r["connection_fallback_still_bad"] += 1
    r["connection"] += 1
    rows.append({"rule": "connection", "train": train, "node": f"{a}>{b}", "shortfall_s": 0})
