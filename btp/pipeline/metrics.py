"""Score a solution independently of the approach that produced it.

Everything here is recomputed from the returned table and the raw data: the objective (total journey time), the
coverage of the instance's trains, every feasibility rule (btp.problem.checks), and the standard validator's two overlap checks
(reference/block_overlap.py, unchanged, through btp/problem/ta_validate.py). From the approach's own report only
`best_bound` is used, and only to show a gap when the approach says it solved the instance as one model.
"""
import tempfile

from btp.problem.checks import RuleTables, check_rules, check_structure, origins
from btp.problem.filtering import select_trains
from btp.problem.rules import running_days, train_number
from btp.problem.solver import model_runs
from btp.problem.timetable import COLUMNS, journeys
from btp.problem import ta_validate

# Counts that make a timetable infeasible (each is 0 in a valid timetable).
VIOLATION_KEYS = ("disagreeing_duplicates", "pattern_breaks", "continuity_breaks", "negative_durations", "overlaps",
                  "point_conflicts", "window_violations", "dwell", "running", "connection", "missing_nodes",
                  "extra_nodes", "ta_block_overlaps", "ta_station_overlaps", "ta_runs_unchecked")


def expected_routes(instance):
    """train number -> the set of nodes a valid timetable must give it on this instance: the stations of its
    schedule rows in scope and its blocks (unique, the last one dropped), exactly the nodes a one-model solve of
    the instance has. Trains the model's filter always drops (numbers starting with 3, ...) are not expected."""
    if getattr(instance, "_expected", None) is None:
        rows = instance.schedule_rows()
        selection = select_trains(rows, instance.data.master)
        trains = {int(n) for n, _ in model_runs(selection)}
        routes = {}
        for number, g in rows[rows["MAVTRAINNUMBER"].isin(trains)].groupby("MAVTRAINNUMBER", sort=False):
            blocks = [b for b in g["MAVBLCKSCTN"].unique()[:-1] if isinstance(b, str)]
            routes[int(number)] = set(g["MAVSTTNCODE"]) | set(blocks)
        instance._expected = routes
    return instance._expected


def node_coverage(table, routes):
    """(missing, extra) (train, node) pairs of the table against the expected routes of its expected trains."""
    have = {}
    for train, node in zip(table["Train"].astype(str), table["Node"].astype(str)):
        have.setdefault(train_number(train), set()).add(node)
    missing = sum(len(nodes - have.get(t, set())) for t, nodes in routes.items() if t in have)
    extra = sum(len(have[t] - nodes) for t, nodes in routes.items() if t in have)
    return missing, extra


def validate_table(table):
    """Raise ValueError if an approach returned something that is not a timetable table."""
    missing = [c for c in COLUMNS if c not in getattr(table, "columns", [])]
    if missing:
        raise ValueError(f"the solution table is missing columns {missing}")
    bad = table[COLUMNS[2:]].isna().any(axis=1).sum()
    if bad:
        raise ValueError(f"{bad} solution rows have no entry time, exit time or line")


def evaluate(instance, table, info=None, workdir=None):
    """Metrics dict for one solution of one instance. The standard validator's workbooks are kept in workdir if one is given."""
    data = instance.data
    routes = expected_routes(instance)
    expected = set(routes)
    scheduled = {train_number(t) for t in table["Train"].astype(str).unique()}
    structure = check_structure(table, running_days(data.master), origins(data.schedule),
                                instance.settings.flex_window)
    rules = check_rules(table, RuleTables(data.schedule, data.connections, data.blocks, data.block_lines, scheduled))
    counts = {k: int(structure[k]) for k in ("disagreeing_duplicates", "pattern_breaks", "continuity_breaks",
                                             "negative_durations", "window_violations")}
    counts.update(overlaps=int(structure["weekly"]["overlaps"]), point_conflicts=int(structure["weekly"]["point_conflicts"]),
                  dwell=int(rules["dwell"]), running=int(rules["running"]), connection=int(rules["connection"]))
    counts["missing_nodes"], counts["extra_nodes"] = node_coverage(table, routes)
    with tempfile.TemporaryDirectory() as scratch:
        ta = ta_validate.validate(table, data.master, workdir or scratch)
    counts.update(ta_block_overlaps=ta["ta_block_overlaps"], ta_station_overlaps=ta["ta_station_overlaps"],
                  ta_runs_unchecked=ta["not_in_master"])      # runs its week expansion skips are checked by nobody
    m = {"objective": float(sum(journeys(table).values())),
         "trains_expected": len(expected), "trains_scheduled": len(scheduled & expected),
         "trains_missing": len(expected - scheduled), "trains_extra": len(scheduled - expected),
         "rows": len(table), **counts, "violations": sum(counts[k] for k in VIOLATION_KEYS),
         "unchecked": {"rows_without_line": int(structure["rows_without_line"]), "no_halt": int(rules["no_halt"]),
                       "no_runtime": int(rules["no_runtime"]), "no_rule": int(rules["no_rule"])}}
    m["feasible"] = bool(m["violations"] == 0 and m["trains_missing"] == 0)
    m.update(against_wtt(table, data.schedule))
    bound = (info or {}).get("best_bound")
    if bound and bound > 0 and m["trains_missing"] == 0:
        m["best_bound"] = float(bound)
        m["gap_to_bound_pct"] = round(100 * (m["objective"] - bound) / bound, 4)
    return m


def wtt_journeys(table, schedule):
    """run -> (our first station, our last station, our journey, the railway's booked journey between those two
    stations), for the runs where the railway books both."""
    ordered = table.drop_duplicates(["Train", "Node"]).sort_values(["Train", "Entry_Time", "Exit_Time"], kind="stable")
    ends = ordered[~ordered["Node"].astype(str).str.contains("-")].groupby("Train", sort=False)["Node"].agg(["first", "last"])
    booked = schedule.drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"]).set_index(["MAVTRAINNUMBER", "MAVSTTNCODE"])["MANWTTARVL"]
    jour, out = journeys(table), {}
    for train, (first, last) in ends.iterrows():
        number = train_number(train)
        if (number, first) in booked.index and (number, last) in booked.index:
            out[train] = (first, last, jour[train], float(booked[(number, last)] - booked[(number, first)]))
    return out


def against_wtt(table, schedule):
    """The railway's own working timetable scored like ours, over the runs of wtt_journeys."""
    pairs = [(ours, wtt) for _, _, ours, wtt in wtt_journeys(table, schedule).values()]
    ours, wtt = sum(o for o, _ in pairs), sum(w for _, w in pairs)
    return {"wtt_objective": wtt, "objective_vs_wtt_pct": round(100 * (ours - wtt) / wtt, 4) if wtt else None}
