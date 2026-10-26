"""One pass over the segments with the trains of both directions together (no pass A / pass B).

Every train has its home in the first segment of the sweep that it touches and is pinned (entry and line at the
shared boundary station) in every later segment it passes, exactly as pass A treats its forward trains. A train that
runs AGAINST the sweep is therefore decided downstream-first: the segment that meets it first fixes the time at which
it enters its piece of the route without having seen the track behind it. Its start window (the booked time at the
first node of the slice, +/- flex_window) anchors it; when the earlier segments' fixing makes a later segment
INFEASIBLE, the segment is merged with up to max_merge_back earlier segments and solved again, as in pass A.
The number of merges and infeasible segments in the run's info is the measure of how well this works.
The start window at the true origin is kept even when the train is pinned (see _solve).
EXPERIMENTAL: not yet validated on the real data.
"""
import logging

from btp.approaches import Solution
from btp.approaches.directional import Directional, _combined_table
from btp.decomposition.assignment import merge_last_wins, segment_offsets
from btp.problem.checks import origins
from btp.problem.solver import solve_slice

log = logging.getLogger(__name__)

ALL_FORWARD = True
DEFAULTS = {"max_merge_back": 6}


class SinglePass(Directional):
    def __init__(self, instance, params):
        super().__init__(instance, params)
        first = origins(instance.data.schedule)["MAVSTTNCODE"]
        self.true_origins = {int(t): s for t, s in first.items()}

    def _solve(self, rows, pin_station, pinned, fixed):
        """As Directional._solve, but a train keeps its start window at its true origin even when it is pinned: a
        train running against the sweep is pinned downstream before the segment holding its origin is solved."""
        result, stats = solve_slice(rows, self.inst.data, self.inst.settings, pinned=pinned, pin_station=pin_station,
                                    fixed=fixed, distance_offset=segment_offsets(rows, self.counters),
                                    line_domain=self.line_domain, true_origins=self.true_origins)
        self.statuses.append(stats["status"])
        return result

    def run(self):
        sizes = [len(self.asg.include_a[k]) for k in range(self.start, self.end + 1)]
        log.info("single pass over segments %d..%d; trains scheduled per segment: max %d, median %d", self.start,
                 self.end, max(sizes), sorted(sizes)[len(sizes) // 2])
        for k in range(self.start, self.end + 1):
            self._segment("A", k, self.solve_a)
        final, owner = merge_last_wins([(k, self.store.load("A", k)) for k in range(self.start, self.end + 1)])
        table = _combined_table([("A", final, owner)])
        handoffs = self.handoff_consistency()
        log.info("handoffs: %s; combined table %d rows", handoffs, len(table))
        from collections import Counter
        return Solution(table, info={"solves": len(self.statuses), "statuses": dict(Counter(self.statuses)),
                                     "merges": self.merges, "handoffs": handoffs, "runs": len(final["Entry_Timings"])})

    def handoff_consistency(self):
        """At each boundary station: do neighbouring segments agree on entry and line (exit may change by design)?"""
        compared, mismatch = 0, {"entry": 0, "line": 0, "exit": 0}
        for k in range(self.start, self.end):
            left, right = self.store.load("A", k), self.store.load("A", k + 1)
            station = self.seg[k + 1][0]
            for train, nodes in left["Entry_Timings"].items():
                if station in nodes and station in right["Entry_Timings"].get(train, {}):
                    compared += 1
                    for key, name in (("Entry_Timings", "entry"), ("Line_Assigned", "line"), ("Exit_Timings", "exit")):
                        mismatch[name] += left[key][train][station] != right[key][train][station]
        return {"compared": compared, "entry_mismatches": mismatch["entry"], "line_mismatches": mismatch["line"],
                "exit_changed_later": mismatch["exit"]}


def run(instance, params):
    return SinglePass(instance, {"max_merge_back": params["max_merge_back"], "tag": params.get("tag")}).run()
