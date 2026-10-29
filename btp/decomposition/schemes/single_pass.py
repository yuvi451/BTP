"""One pass over the segments with the trains of both directions together (no pass A / pass B).

Every train has its home in the first segment of the sweep that it touches and is pinned (entry and line at the
shared boundary station) in every later segment it passes, exactly as pass A treats its forward trains. A train that
runs AGAINST the sweep is therefore decided downstream-first: the segment that meets it first fixes the time at which
it enters its piece of the route without having seen the track behind it. Its start window (the booked time at the
first node of the slice, +/- flex_window) anchors it, and is kept at its true origin even when it is pinned; when the
earlier segments' fixing makes a later segment INFEASIBLE, the segment is merged with up to max_merge_back earlier
segments and solved again, as in pass A. The number of merges and infeasible segments in the run's info is the
measure of how well this works. EXPERIMENTAL: not yet validated on the real data.
"""
from btp.approaches.directional import Directional

ALL_FORWARD = True
DEFAULTS = {"max_merge_back": 6, "relax_window_to": 7200}


def run(instance, params):
    return Directional(instance, {"max_merge_back": params["max_merge_back"], "relax_window_to": params["relax_window_to"],
                       "tag": params.get("tag")},
                       single_pass=True).run()
