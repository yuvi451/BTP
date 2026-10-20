"""<One line: what this approach does.>

Copy this file to btp/approaches/<your_name>.py, fill in solve(), and run
    python -m btp.run --approach <your_name>
Everything else (instances, the same solver settings for everyone, timing, independent feasibility checks,
metrics, saving, the leaderboard) is done by the pipeline. See docs/ADDING_AN_APPROACH.md.
"""
from btp.approaches import Solution
from btp.problem.solver import solve_slice
from btp.problem.timetable import result_to_frame

#Parameters of this approach and their defaults; the config can override them per named variant.
DEFAULTS = {"example_parameter": 1}


def solve(instance, params):
    """Return a timetable for every train of `instance`.

    instance.data          the six input tables (ProblemData)
    instance.stations      stations in scope; instance.trains: train numbers in scope (None = all at those stations)
    instance.schedule_rows(stations, trains)   the matching schedule rows
    instance.segments / .extended / .start / .end / .assignment   the decomposition, for segment instances
    instance.settings      shared solver settings (time limit, seed, start window, ...): pass them on unchanged
    """
    rows = instance.schedule_rows()
    result, stats = solve_slice(rows, instance.data, instance.settings)   # replace with your idea
    return Solution(result_to_frame(result), info={"solves": 1, "status": stats["status"]})
