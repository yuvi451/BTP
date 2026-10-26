"""Template for a new scheme: copy to btp/decomposition/schemes/<name>.py.

A scheme decides in which order the segments are solved, which trains each solve schedules, what is pinned or held
fixed between solves, and how a failed solve is recovered. Start from btp.approaches.directional.Directional (both
two_pass.py and single_pass.py are a call to it), which holds the building blocks: solve_a / solve_b / _segment /
StateStore.
"""
from btp.approaches import Solution                    # noqa: F401  (what run() returns)

ALL_FORWARD = False          # True: the assignment treats every train as running with the sweep
DEFAULTS = {}                # parameters the config may set


def run(instance, params):
    """instance.segments / .extended / .start / .end / .assignment carry the cut; instance.settings the solver
    settings (already adjusted for the mode). Return Solution(timetable_dataframe, info={...})."""
    raise NotImplementedError("copy two_pass.py or single_pass.py and change what you need")
