"""Train-priority decomposition: solve the trains in groups by importance, each group around the earlier ones.

Rank the trains by `key`, cut the ranking into `groups` groups of equal size, and solve group g over the whole
instance with the runs of groups 1..g-1 held fixed as obstacles. groups = 1 is the one-model solve; more groups are
faster and more sequential (after Herrigel, Laumanns, Nash and Weidmann 2013: a setting between sequential and
simultaneous planning). The first groups have the corridor to themselves, so the delay falls on the later ones.

    key         'route_length' (stations a train visits), 'stops' (stations where it halts) or 'days' (running days
                a week); descending = true puts the largest value first. Ties are broken by train number.
    max_merge_back   a group that finds no room (INFEASIBLE) is solved again together with the previous
                     group, then with the two before it, ... up to this many groups; a timeout is not retried
    mode, time_limit   as in btp/approaches/segmented.py
"""
import math

import pandas as pd

from btp.approaches import Solution
from btp.problem.rules import required_halts, running_days, train_number
from btp.problem.solver import NoSolution, apply_mode, solve_slice
from btp.problem.timetable import empty_result, result_to_frame, subset

DEFAULTS = {"groups": 3, "key": "route_length", "descending": True, "max_merge_back": 2, "mode": "timed",
            "time_limit": None, "solver": {}}


def train_keys(rows, master, key):
    """Series train number -> ranking value."""
    if key == "route_length":
        return rows.groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].nunique()
    if key == "stops":
        stops = (required_halts(rows) > 0).astype(int)
        return pd.Series(stops).groupby(rows["MAVTRAINNUMBER"].to_numpy()).sum()
    if key == "days":
        days = running_days(master)
        return pd.Series({int(t): len(days.get(int(t), [])) for t in rows["MAVTRAINNUMBER"].unique()})
    raise ValueError(f"unknown key '{key}' (route_length, stops, days)")


def solve(instance, params):
    settings = apply_mode(instance.settings, params["mode"], params["time_limit"], **params.get("solver", {}))
    rows = instance.schedule_rows()
    value = train_keys(rows, instance.data.master, params["key"])
    sign = -1 if params["descending"] else 1
    order = sorted((int(t) for t in value.index), key=lambda t: (sign * float(value[t]), t))
    groups = max(1, min(int(params["groups"]), len(order)))
    size = math.ceil(len(order) / groups)
    done, statuses, merges, solved_groups, trace = empty_result(), [], [], [], []
    for g in range(groups):
        group = set(order[g * size:(g + 1) * size])
        if not group:
            continue
        back = 0
        while True:
            freed = set().union(*solved_groups[len(solved_groups) - back:]) if back else set()
            target = group | freed
            base = subset(done, lambda n: n not in freed)
            decided = {train_number(t) for t in base["Entry_Timings"]}
            part = rows[rows["MAVTRAINNUMBER"].isin(target | decided)]
            where = {"scheme": "priority_groups", "group": g + 1, "groups_total": groups,
                     "trains_in_group": len(group), "trains_held_fixed_before": len(decided),
                     "groups_merged_back": back, "max_merge_back": int(params["max_merge_back"])}
            try:
                result, stats = solve_slice(part, instance.data, settings, fixed=base if decided else None)
                trace.append({"pass": "group", **where, **{k: stats[k] for k in stats if k in (
                    "runs", "status", "solve_s", "build_s", "objective", "bound", "model_variables",
                    "model_constraints")}})
                break
            except NoSolution as err:
                err.details.update(where)
                trace.append({"pass": "group", **where, "status": err.status, "solve_s": err.details.get("solve_s")})
                if err.status != "INFEASIBLE" or back >= min(int(params["max_merge_back"]), len(solved_groups)):
                    err.details["steps_completed"] = [t for t in trace if t["status"] in (
                        "OPTIMAL", "FEASIBLE", "FEASIBLE_AFTER_TIMEOUT")]
                    raise
                back += 1
                merges.append(f"group {g + 1} infeasible alone: solved together with the previous {back} group(s)")
        statuses.append(stats["status"])
        new = subset(result, lambda n: n in target)
        done = base
        for k in done:
            done[k].update(new[k])
        solved_groups = solved_groups[:len(solved_groups) - back] + [target]
    return Solution(result_to_frame(done), info={"solves": len(statuses), "statuses": statuses, "groups": groups,
                                                 "key": params["key"], "merges": merges, "mode": params["mode"],
                                                 "time_limit_s": settings.time_limit, "trace": trace})
