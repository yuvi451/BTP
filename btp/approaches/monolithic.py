"""One model: the whole instance as a single CP-SAT model.

The reference the decomposition is compared against: on a `segments` instance it solves exactly the trains and
stations the decomposition solves; on a `route` instance, every train of the corridor. Its best bound is a valid
lower bound for the instance (reported as gap_to_bound_pct).
"""
from btp.approaches import Solution
from btp.problem.solver import solve_slice
from btp.problem.timetable import result_to_frame


def solve(instance, params):
    result, stats = solve_slice(instance.schedule_rows(), instance.data, instance.settings)
    table = result_to_frame(result)
    table.insert(0, "Direction", "M")
    table.insert(0, "Segment", -1)
    return Solution(table, info={"solves": 1, "status": stats["status"], "solver_objective": stats["objective"],
                                 "best_bound": stats["bound"]})
