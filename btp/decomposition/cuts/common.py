"""Building blocks shared by the cut modules: turn a load along the trunk into cut positions, and cut positions into
segments in the segment-file convention.

A cut position p means: the trunk station at index p is the shared boundary of two segments (segment j ends at
trunk[p], segment j+1 starts at it). Positions are 1..n-2 (a segment has at least one block). `load[i]` is what the
trunk station i adds to the segment it is in (its own value plus its spur stations'); `cost[i]` is what a cut at i is
charged by the valley rule.
"""
import dataclasses
import logging

import numpy as np

from btp.decomposition.segments import _attach_spurs

log = logging.getLogger(__name__)


def greedy_cuts(load, budget):
    """Walk the trunk, close the segment before the station that would take its load above `budget`."""
    cuts, acc = [], 0.0
    for i, x in enumerate(load):
        if acc > 0 and acc + x > budget:
            cuts.append(i - 1)
            acc = 0.0
        acc += x
    return cuts


def min_budget(load, n_segments):
    """The smallest budget for which the greedy walk needs at most `n_segments` segments (bisection)."""
    lo, hi = float(np.max(load)), float(np.sum(load))
    for _ in range(60):
        mid = (lo + hi) / 2
        if len(greedy_cuts(load, mid)) + 1 <= n_segments:
            hi = mid
        else:
            lo = mid
    return hi


def valley_cuts(load, cost, n_segments, budget):
    """Exactly n_segments segments, each with load <= budget, minimising the summed `cost` of the cut stations
    (dynamic programme over the trunk). None if no such cut exists."""
    load, cost = np.asarray(load, dtype=float), np.asarray(cost, dtype=float)
    n = len(load)
    prefix = np.concatenate([[0.0], np.cumsum(load)])
    inf = 1e18
    f = np.full((n_segments + 1, n), inf)
    back = np.full((n_segments + 1, n), -1, dtype=int)
    for j in range(1, n):
        if prefix[j + 1] <= budget:
            f[1][j] = 0.0
    for k in range(2, n_segments + 1):
        for j in range(k, n):
            i = np.arange(k - 1, j)
            ok = (prefix[j + 1] - prefix[i + 1]) <= budget
            if not ok.any():
                continue
            cand = np.where(ok, f[k - 1][i] + cost[i], inf)
            best = int(np.argmin(cand))
            if cand[best] < inf:
                f[k][j], back[k][j] = cand[best], int(i[best])
    if f[n_segments][n - 1] >= inf:
        return None
    cuts, j = [], n - 1
    for k in range(n_segments, 1, -1):
        j = back[k][j]
        cuts.append(int(j))
    return sorted(cuts)


def clean(cuts, n):
    """Cut positions limited to 1..n-2 (a segment of one station has no block), sorted, without duplicates."""
    return sorted({int(c) for c in cuts if 1 <= int(c) <= n - 2})


def segments_from_cuts(ctx, cuts):
    """Station lists in the segment-file convention for the cut positions `cuts` on ctx.trunk."""
    n = len(ctx.trunk)
    bounds = [-1] + clean(cuts, n) + [n - 1]
    pieces = []
    for j in range(len(bounds) - 1):
        stations = ctx.trunk[bounds[j] + 1:bounds[j + 1] + 1]
        if j > 0:
            stations = [ctx.trunk[bounds[j]]] + stations        # the shared boundary station
        pieces.append({"stations": stations, "traffic": 0, "complexity": 0})
    _attach_spurs(pieces, ctx.spurs, ctx.train_count, ctx.station_trains, ctx.adjacency)
    return [p["stations"] for p in pieces]


def mirror_segments(ctx, segments):
    """The same cut, listed from the other end of the corridor (the last piece first, every piece's trunk stations in
    reverse), in the segment-file convention. The boundary stations are the same; only the orientation changes, so a
    scheme that sweeps "with the trunk order" now sweeps CSMT -> HWH. Used by segmented(reverse_order = true).

    The boundary of piece j+1 is the first station of that piece (the shared station), which is a trunk station; its
    trunk index gives the cut position. Spur stations are attached again by the usual rule, so a spur hanging off a
    boundary station may sit in the neighbouring piece (the trunk stations of every piece are unchanged)."""
    n = len(ctx.trunk)
    index = {s: i for i, s in enumerate(ctx.trunk)}
    positions = [index[seg[0]] for seg in segments[1:]]
    mirrored = dataclasses.replace(ctx, trunk=list(reversed(ctx.trunk)), cache={})
    return segments_from_cuts(mirrored, [n - 1 - p for p in positions])


def metric_cuts(ctx, load, cost, params):
    """Cut positions from a load along the trunk under the params of a metric cut.

    threshold   a segment is closed before the station that would take its load above threshold x the median load
                of one trunk station (a multiple of the median, so one value means the same for every metric)
    n_segments  instead of threshold (when > 0): the smallest budget that needs at most this many segments
    rule        'greedy' (close at the threshold) or 'valley' (the same number of segments, boundaries moved to the
                quietest stations, each segment's load at most slack x the threshold)"""
    n = len(load)
    if params.get("n_segments"):
        k = max(1, min(int(params["n_segments"]), n - 1))
        base = min_budget(load, k)
    else:
        base = float(params["threshold"]) * float(np.median(load[load > 0]))
        k = len(greedy_cuts(load, base)) + 1
    greedy = clean(greedy_cuts(load, base), n)
    if params.get("rule", "greedy") == "greedy" or k < 2:
        return greedy
    cuts = valley_cuts(load, cost, k, float(params.get("slack", 1.25)) * base)
    if cuts is None:
        log.warning("valley cut found no solution with %d segments; using the greedy cut", k)
        return greedy
    return clean(cuts, n)


def split_by_distinct_trains(ctx, cuts, max_trains):
    """Add cut positions so that no segment touches more than `max_trains` distinct trains (a greedy walk in trunk
    order inside every stretch between two existing cuts)."""
    n = len(ctx.trunk)
    out = set(clean(cuts, n))
    bounds = [-1] + sorted(out) + [n - 1]
    for lo, hi in zip(bounds[:-1], bounds[1:]):
        acc = set()
        for i in range(lo + 1, hi + 1):
            here = ctx.trains_at(i)
            if acc and len(acc | here) > max_trains and i - 1 > lo:
                out.add(i - 1)
                acc = set()
            acc |= here
    return clean(out, n)
