"""Repair: improve a finished timetable by freeing a few trains at a time (large-neighbourhood search).

Start from a valid timetable (by default the two-pass decomposition, or any earlier result). Then repeat:
  1. seed = the train with the largest delay (its journey time minus its minimum journey: required halts + running
     times + allowances, no other train in the way) that has not been tried since the last improvement;
  2. free the seed and the `trains` - 1 trains closest to it (most stations / blocks shared within `near` seconds of
     the seed's time of day there), over their whole route in the instance;
  3. hold every other train exactly where it is, and solve the freed trains around them with the one CP-SAT model,
     starting from their current values as a hint, for at most `step_limit` seconds;
  4. keep the answer if the freed trains' total journey time dropped; otherwise mark the seed as tried.
It stops when every delayed train has been tried without gain, after `budget` seconds or after `max_steps` steps. The
timetable is valid after every step, so it can be stopped at any time; the total never gets worse.

Parameters
    start        where the starting timetable comes from: none = run the two-pass decomposition first (segmented with
                 its defaults); a path ending in .csv = that solution.csv; any other text = the newest result of the
                 approach / variant of that name on this instance (results/<name>/<run>/<instance>/solution.csv),
                 looked for in the results folder and, if set, in $BTP_START_RESULTS_DIR; only runs whose metrics.json
                 says feasible are used
    trains       trains freed per step (the seed included)
    near         s: how close in time of day a train must pass a shared station / block to count as close to the seed
    step_limit   s per repair solve
    budget       s for all repair steps together (the starting run is not counted)
    max_steps    stop after this many steps (0 = no limit)
"""
import copy
import dataclasses
import glob
import json
import logging
import os
import time

import numpy as np

from btp import config
from btp.approaches import NotApplicable, Solution
from btp.decomposition.assignment import route_blocks
from btp.decomposition.cuts.context import CutContext
from btp.problem.rules import DAY, allowance_step, block_length_lookup, canonical, required_halts, train_number
from btp.problem.solver import NoSolution, solve_slice
from btp.problem.timetable import empty_result, read_table, result_to_frame, subset

log = logging.getLogger(__name__)

DEFAULTS = {"start": None, "trains": 8, "near": 1800, "step_limit": 30, "budget": 3600, "max_steps": 0}


def solve(instance, params):
    table, source = starting_timetable(instance, params["start"])
    current = to_result(table)
    numbers = {train_number(name) for name in current["Entry_Timings"]}
    rows = instance.schedule_rows()
    rows = rows[rows["MAVTRAINNUMBER"].isin(numbers)]
    minimum = minimum_journeys(rows, block_length_lookup(instance.data.blocks, instance.data.block_lines))
    stations_of = rows.groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].apply(set).to_dict()
    #The objective of a repair solve also counts the held trains (a constant), so a relative gap would stop it at once.
    settings = dataclasses.replace(instance.settings, time_limit=float(params["step_limit"]), relative_gap=0.0,
                                   first_feasible=False, timeout_fallback=0.0)
    start_total = sum(journey(current, t) for t in numbers)
    start_table = result_to_frame(current)
    log.info("repair: start %s, %d trains, total %.0f, minimum possible %.0f", source, len(numbers), start_total,
             sum(minimum[t] for t in numbers))
    t0, tried, steps, gains = time.time(), set(), 0, []
    while time.time() - t0 < params["budget"] and (not params["max_steps"] or steps < params["max_steps"]):
        delay = {t: journey(current, t) - minimum[t] for t in numbers}
        seeds = [t for t in sorted(delay, key=lambda t: (-delay[t], t)) if delay[t] > 0 and t not in tried]
        if not seeds:
            break
        free = neighbourhood(current, seeds[0], int(params["trains"]), params["near"])
        #ponytail: every train sharing a station with a freed train is in the model as a fixed obstacle (on a long
        #corridor that is most trains, so the model is big to build); keep only obstacles near the freed trains in
        #time if the steps turn out slow, and then check the accepted answer against the ones left out.
        reach = set().union(*(stations_of[t] for t in free))
        involved = {t for t, stations in stations_of.items() if stations & reach}
        held = subset(current, lambda n: n in involved and n not in free)
        steps += 1
        try:
            new, _ = solve_slice(rows[rows["MAVTRAINNUMBER"].isin(involved)], instance.data, settings,
                                 fixed=held if held["Entry_Timings"] else None, hint=subset(current, lambda n: n in free))
        except NoSolution:
            new = None
        gain = 0.0
        if new is not None and all(f"{t}_0" in new["Entry_Timings"] for t in free):
            gain = sum(journey(current, t) - journey(new, t) for t in free)
        if gain > 0:
            for key in current:
                current[key].update({f"{t}_0": new[key][f"{t}_0"] for t in free})
            tried.clear()
            gains.append(round(gain))
            log.info("repair step %d (%.0f s in): %d trains freed around the most delayed one, total down by %.0f s",
                     steps, time.time() - t0, len(free), gain)
        else:
            tried.add(seeds[0])
            log.info("repair step %d (%.0f s in): no gain", steps, time.time() - t0)
    total = sum(journey(current, t) for t in numbers)
    bound = sum(minimum[t] for t in numbers)
    table = result_to_frame(current)
    try:
        direction = direction_summary(instance, rows, minimum, start_table, table)
    except Exception as err:            # a summary must never cost the repaired timetable
        log.warning("repair: direction summary failed: %s", err)
        direction = None
    return Solution(table, info={"direction": direction,
        "start": source, "start_objective": start_total, "repaired_objective": total, "solves": steps, "steps": steps,
        "improving_steps": len(gains), "gains_s": gains, "repair_seconds": round(time.time() - t0, 1),
        "minimum_possible": bound, "over_minimum_pct_start": round(100 * (start_total - bound) / bound, 4) if bound else None,
        "over_minimum_pct": round(100 * (total - bound) / bound, 4) if bound else None})


def starting_timetable(instance, start):
    """(table, where it came from) for the `start` parameter."""
    if start is None:
        from btp.approaches import segmented
        return segmented.solve(instance, copy.deepcopy(segmented.DEFAULTS)).timetable, "two-pass decomposition (segmented defaults)"
    if str(start).endswith(".csv"):
        path = start if os.path.isabs(start) else os.path.join(config.PROJECT_DIR, start)
        return read_table(path), os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(path)))) or "file"
    roots = [config.RESULTS_DIR] + [d for d in [os.environ.get("BTP_START_RESULTS_DIR")] if d]
    files = [f for root in roots for f in glob.glob(os.path.join(root, start, "*", instance.name, "solution.csv"))
             if _feasible(f)]
    if not files:
        raise NotApplicable(f"no feasible result of '{start}' on {instance.name} to start from: run it first")
    path = max(files, key=os.path.getmtime)
    log.info("repair: starting timetable from run %s", os.path.basename(os.path.dirname(os.path.dirname(path))))
    return read_table(path), f"{start}/{os.path.basename(os.path.dirname(os.path.dirname(path)))}"


def _feasible(solution_csv):
    """True if the metrics.json next to this solution.csv records a feasible timetable."""
    try:
        with open(os.path.join(os.path.dirname(solution_csv), "metrics.json")) as fh:
            return bool(json.load(fh).get("metrics", {}).get("feasible"))
    except (OSError, ValueError):
        return False


def direction_summary(instance, rows, minimum, before, after):
    """Per direction of travel along the trunk (forward = pass A of the two-pass scheme, backward = pass B), before
    and after repair: number of trains, mean delay over the minimum journey, mean journey minus the railway's booked
    journey. Counts and means only."""
    from btp.approaches.segmented import _direction_bias
    ctx = CutContext.from_instance(instance)
    ends = rows[rows["MAVSTTNCODE"].isin(ctx.position)].groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].agg(["first", "last"])
    forward = {int(t): ctx.position[last] >= ctx.position[first] for t, (first, last) in ends.iterrows()}
    out = {}
    for label, table in (("before", before), ("after", after)):
        result = to_result(table)
        delay = {True: [], False: []}
        for t in {train_number(name) for name in result["Entry_Timings"]}:
            if t in forward and t in minimum:
                delay[forward[t]].append(journey(result, t) - minimum[t])
        wtt = _direction_bias(table, ctx, instance.data.schedule)
        out[label] = {d: {"trains": len(delay[f]),
                          "mean_delay_over_minimum_s": round(float(np.mean(delay[f])), 1) if delay[f] else None,
                          "mean_minus_wtt_s": wtt[d]["mean_minus_wtt_s"]}
                      for d, f in (("forward", True), ("backward", False))}
    return out


def to_result(table):
    """The result dict of a timetable table (one entry per run and node; a repeated row keeps its first values)."""
    result = empty_result()
    table = table.drop_duplicates(["Train", "Node"], keep="first")
    for train, node, entry, exit_, line in zip(table["Train"].astype(str), table["Node"].astype(str), table["Entry_Time"],
                                               table["Exit_Time"], table["Line_Assigned"]):
        result["Entry_Timings"].setdefault(train, {})[node] = int(entry)
        result["Exit_Timings"].setdefault(train, {})[node] = int(exit_)
        result["Line_Assigned"].setdefault(train, {})[node] = int(line)
    return result


def journey(result, number):
    entries = result["Entry_Timings"][f"{number}_0"].values()
    return max(entries) - min(entries)


def minimum_journeys(rows, length):
    """train number -> its shortest possible journey over `rows` under the model's rules, with no other train in the
    way: required halts (not at the last station) + running times + 2 x allowance. The sum over trains is a lower
    bound on the total journey time of any timetable of these trains."""
    rows = rows.assign(_halt=required_halts(rows))
    out = {}
    for number, g in rows.groupby("MAVTRAINNUMBER", sort=False):
        blocks, halts = route_blocks(g), g["_halt"].tolist()
        runtime = g.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANRUNTIME"].to_dict()
        counter, total = 0.0, 0.0
        for i, block in enumerate(blocks):
            allowance, counter = allowance_step(length(block), counter)
            total += halts[i] + float(runtime.get(block, 0) or 0) + 2 * allowance
        out[int(number)] = total
    return out


def neighbourhood(result, seed, size, near):
    """The seed and the size - 1 trains that share the most stations / blocks with it within `near` seconds of its
    time of day there (ties by train number)."""
    at = {canonical(node): entry for node, entry in result["Entry_Timings"][f"{seed}_0"].items()}
    score = {}
    for name, entries in result["Entry_Timings"].items():
        number = train_number(name)
        if number != seed:
            score[number] = sum(1 for node, entry in entries.items() if canonical(node) in at
                                and abs((entry - at[canonical(node)] + DAY // 2) % DAY - DAY // 2) < near)
    return {seed} | set(sorted(score, key=lambda t: (-score[t], t))[:max(0, size - 1)])
