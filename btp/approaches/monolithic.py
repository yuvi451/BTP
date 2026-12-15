"""One model: the whole instance as a single CP-SAT model.

The reference the decomposition is compared against: on a `segments` instance it solves exactly the trains and
stations the decomposition solves; on a `route` instance, every train of the corridor. Its best bound is a valid
lower bound for the instance (reported as gap_to_bound_pct).

    solver   SolverSettings fields for this variant only, e.g. { lean_lines = true, workers = 8 }
"""
import dataclasses

from btp.approaches import Solution
from btp.problem.solver import NoSolution, solve_slice
from btp.problem.timetable import result_to_frame


DEFAULTS = {"solver": {}}


def solve(instance, params):
    settings = dataclasses.replace(instance.settings, **params.get("solver", {}))
    try:
        result, stats = solve_slice(instance.schedule_rows(), instance.data, settings)
    except NoSolution as err:
        err.details.update(scheme="one_model", pass_name="whole instance",
                           mode="first_feasible" if settings.first_feasible else "timed")
        raise
    table = result_to_frame(result)
    table.insert(0, "Direction", "M")
    table.insert(0, "Segment", -1)
    return Solution(table, info={"solves": 1, "status": stats["status"], "solver_objective": stats["objective"],
                                 "best_bound": stats["bound"]})
