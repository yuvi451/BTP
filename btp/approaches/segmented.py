"""Segmented: any cut, either scheme, either mode: the generic way to try a decomposition.

    cut      a module of btp/decomposition/cuts (where the segment boundaries go)
    scheme   'two_pass' (pass A the trains running with the trunk order, then pass B the others around them) or
             'single_pass' (one sweep with both directions); both run btp.approaches.directional.Directional
    mode     'timed' (optimise each segment, stop at the time limit) or 'first_feasible' (stop at the first solution)
    reverse_order  true: the same cut listed from the other end of the corridor, so the first pass solves the trains
             running CSMT -> HWH (pieces from the CSMT end) and the second pass the HWH -> CSMT trains around them.
             "pass A" in the run's info is then the CSMT -> HWH pass.
    solver   other SolverSettings fields for this variant only, e.g. { lean_lines = true, timeout_fallback = 0 }

A new way of cutting is one new file in cuts/ and one entry in experiments/config.toml; nothing here changes. The instance is a plain corridor (a 'route' instance, optionally a stretch of it with trunk_range) or a
segment instance (then the cut 'current' reuses its segments). Parameters of the cut and of the scheme go in
cut_params / scheme_params. `tag` keeps the per-segment states so a stopped run resumes (use a new tag after any
change; the instance name is appended, so one tag can be shared by variants run on several instances).
"""
import dataclasses
import logging

import numpy as np

from btp.approaches.directional import Directional
from btp.decomposition import cuts
from btp.decomposition.assignment import build_assignment, extend_segments
from btp.decomposition.cuts import common
from btp.decomposition.cuts.context import CutContext
from btp.pipeline.metrics import wtt_journeys
from btp.problem.solver import NoSolution, apply_mode

log = logging.getLogger(__name__)

HARD_TRAINS = 140       # distinct trains from which the solves of the first whole-corridor run became slow

# scheme -> its parameters and their defaults. A single pass merges further back: a train running against the sweep is
# decided destination-first, so an infeasible segment usually needs earlier segments to give way.
SCHEMES = {"two_pass": {"max_merge_back": 3, "relax_window_to": 7200},
           "single_pass": {"max_merge_back": 6, "relax_window_to": 7200}}

DEFAULTS = {"cut": "current", "cut_params": {}, "scheme": "two_pass", "scheme_params": {}, "mode": "timed",
            "time_limit": None, "tag": None, "solver": {}, "reverse_order": False}


def solve(instance, params):
    cut_module, cut_params = cuts.resolve(params["cut"], params["cut_params"])
    if params["scheme"] not in SCHEMES:
        raise KeyError(f"no scheme '{params['scheme']}' (have: {', '.join(SCHEMES)})")
    single_pass = params["scheme"] == "single_pass"
    unknown = set(params["scheme_params"]) - set(SCHEMES[params["scheme"]])
    if unknown:
        raise KeyError(f"scheme '{params['scheme']}': unknown parameter(s) {sorted(unknown)}")
    scheme_params = {**SCHEMES[params["scheme"]], **params["scheme_params"]}
    settings = apply_mode(instance.settings, params["mode"], params["time_limit"], **params.get("solver", {}))

    ctx = CutContext.from_instance(instance)
    segments = cut_module.cut(ctx, cut_params)
    expected = set(ctx.position) if instance.segments is None else {s for seg in instance.segments for s in seg}
    if params.get("reverse_order"):
        segments = common.mirror_segments(ctx, segments)
        log.info("reverse order: the same %d pieces, listed from the CSMT end (trunk reversed)", len(segments))
    cuts.validate_segments(segments, expected)
    per_segment = ctx.segment_trains(segments)
    log.info("cut '%s': %d segments, distinct trains per segment: max %d, median %d, over %d: %d", params["cut"],
             len(segments), max(per_segment), int(np.median(per_segment)), HARD_TRAINS,
             sum(t > HARD_TRAINS for t in per_segment))

    extended = extend_segments(segments, instance.data.schedule)
    last = len(segments) - 1
    assignment = build_assignment(instance.data.schedule, segments, extended, 0, last,
                                  all_forward=single_pass)
    seg_instance = dataclasses.replace(
        instance, settings=settings, stations=sorted({s for seg in extended for s in seg}),
        trains=assignment.trains(0, last), segments=segments, extended=extended, start=0, end=last,
        assignment=assignment)
    tag = f"{params['tag']}_{instance.name}" if params["tag"] else None
    try:
        solution = Directional(seg_instance, {**scheme_params, "tag": tag}, single_pass=single_pass).run()
    except NoSolution as err:
        k = err.details.get("segment", err.details.get("first_segment"))
        err.details.update(cut=params["cut"], cut_params=cut_params, mode=params["mode"],
                           segments_total=len(segments), distinct_trains_max=int(max(per_segment)),
                           distinct_trains_in_failed_segment=int(per_segment[k]) if k is not None else None)
        raise

    solution.info.update(
        cut=params["cut"], cut_params=cut_params, scheme=params["scheme"], mode=params["mode"],
        reverse_order=bool(params.get("reverse_order")),
        time_limit_s=settings.time_limit, segments=len(segments), distinct_trains_max=int(max(per_segment)),
        distinct_trains_median=float(np.median(per_segment)),
        **{f"segments_over_{HARD_TRAINS}_trains": int(sum(t > HARD_TRAINS for t in per_segment))},
        direction=_direction_bias(solution.timetable, ctx, instance.data.schedule))
    return solution


def _direction_bias(table, ctx, schedule):
    """Mean of (our journey - the railway's booked journey) per direction of travel along the trunk: a large gap
    between the two means one direction is served worse than the other."""
    gap = {True: [], False: []}
    for first, last, ours, wtt in wtt_journeys(table, schedule).values():
        if first in ctx.position and last in ctx.position:
            gap[ctx.position[last] >= ctx.position[first]].append(ours - wtt)
    return {name: {"trains": len(v), "mean_minus_wtt_s": round(float(np.mean(v)), 1) if v else None}
            for name, v in (("forward", gap[True]), ("backward", gap[False]))}
