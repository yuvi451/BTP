"""Segmented: any cut, any scheme, either mode: the generic way to try a decomposition.

    cut      a module of btp/decomposition/cuts (where the segment boundaries go)
    scheme   a module of btp/decomposition/schemes (how the segments are solved: two passes, one pass, ...)
    mode     'timed' (optimise each segment, stop at the time limit) or 'first_feasible' (stop at the first solution)

A new decomposition is one new file in cuts/ (or schemes/) and one entry in experiments/config.toml; nothing here
changes. The instance is a plain corridor (a 'route' instance, optionally a stretch of it with trunk_range) or a
segment instance (then the cut 'current' reuses its segments). Parameters of the cut and of the scheme go in
cut_params / scheme_params. `tag` keeps the per-segment states so a stopped run resumes (use a new tag after any
change; the instance name is appended, so one tag can be shared by variants run on several instances).
"""
import dataclasses
import logging

import numpy as np

from btp.approaches import Solution  # noqa: F401  (what the scheme returns)
from btp.decomposition import cuts, schemes
from btp.decomposition.assignment import build_assignment, extend_segments
from btp.decomposition.cuts.context import CutContext
from btp.pipeline.modes import apply_mode
from btp.problem.rules import train_number
from btp.problem.timetable import journeys

log = logging.getLogger(__name__)

HARD_TRAINS = 140       # distinct trains from which the solves of the first whole-corridor run became slow

DEFAULTS = {"cut": "current", "cut_params": {}, "scheme": "two_pass", "scheme_params": {}, "mode": "timed",
            "time_limit": None, "tag": None}


def solve(instance, params):
    cut_module, cut_params = cuts.resolve(params["cut"], params["cut_params"])
    scheme_module, scheme_params = schemes.resolve(params["scheme"], params["scheme_params"])
    settings = apply_mode(instance.settings, params["mode"], params["time_limit"])

    ctx = CutContext.from_instance(instance)
    segments = cut_module.cut(ctx, cut_params)
    expected = set(ctx.position) if instance.segments is None else {s for seg in instance.segments for s in seg}
    cuts.validate_segments(segments, expected)
    per_segment = ctx.segment_trains(segments)
    log.info("cut '%s': %d segments, distinct trains per segment: max %d, median %d, over %d: %d", params["cut"],
             len(segments), max(per_segment), int(np.median(per_segment)), HARD_TRAINS,
             sum(t > HARD_TRAINS for t in per_segment))

    extended = extend_segments(segments)
    last = len(segments) - 1
    assignment = build_assignment(instance.data.schedule, segments, extended, 0, last,
                                  all_forward=bool(getattr(scheme_module, "ALL_FORWARD", False)))
    seg_instance = dataclasses.replace(
        instance, settings=settings, stations=sorted({s for seg in extended for s in seg}),
        trains=assignment.trains(0, last), segments=segments, extended=extended, start=0, end=last,
        assignment=assignment)
    tag = f"{params['tag']}_{instance.name}" if params["tag"] else None
    solution = scheme_module.run(seg_instance, {**scheme_params, "tag": tag})

    solution.info.update(
        cut=params["cut"], cut_params=cut_params, scheme=params["scheme"], mode=params["mode"],
        time_limit_s=settings.time_limit, segments=len(segments), distinct_trains_max=int(max(per_segment)),
        distinct_trains_median=float(np.median(per_segment)),
        segments_over_140_trains=int(sum(t > HARD_TRAINS for t in per_segment)),
        direction=_direction_bias(solution.timetable, ctx, instance.data.schedule))
    return solution


def _direction_bias(table, ctx, schedule):
    """Mean of (our journey - the railway's booked journey) per direction of travel along the trunk: a large gap
    between the two means one direction is served worse than the other."""
    ordered = table.drop_duplicates(["Train", "Node"]).sort_values(["Train", "Entry_Time", "Exit_Time"], kind="stable")
    stations = ordered[~ordered["Node"].astype(str).str.contains("-")]
    ends = stations.groupby("Train", sort=False)["Node"].agg(["first", "last"])
    booked = schedule.drop_duplicates(["MAVTRAINNUMBER", "MAVSTTNCODE"]).set_index(
        ["MAVTRAINNUMBER", "MAVSTTNCODE"])["MANWTTARVL"]
    ours = journeys(table)
    gap = {True: [], False: []}
    for train, (first, last) in ends.iterrows():
        n = train_number(train)
        if first in ctx.position and last in ctx.position and (n, first) in booked.index and (n, last) in booked.index:
            gap[ctx.position[last] >= ctx.position[first]].append(
                ours[train] - float(booked[(n, last)] - booked[(n, first)]))
    return {name: {"trains": len(v), "mean_minus_wtt_s": round(float(np.mean(v)), 1) if v else None}
            for name, v in (("forward", gap[True]), ("backward", gap[False]))}
