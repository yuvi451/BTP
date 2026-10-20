"""One model: the whole instance as a single CP-SAT model (the original method).

On a `route` instance this is the original main() (whole corridor; with settings.train_cap = 700 exactly the
original default); on a `segments` instance it is run_monolithic_stretch.py, the reference the decomposition is
compared against. Its best bound is a valid lower bound for the instance.
"""
from btp.approaches import Solution
from btp.problem.solver import solve_slice
from btp.problem.timetable import result_to_frame

DEFAULTS = {"fix_valid_lines": False}    # protect every line named in a connection pair (20 Oct switch)


def solve(instance, params):
    result, stats = solve_slice(instance.schedule_rows(), instance.data, instance.settings,
                                fix_valid_lines=params["fix_valid_lines"])
    table = result_to_frame(result)
    table.insert(0, "Direction", "M")
    table.insert(0, "Segment", -1)
    return Solution(table, info={"solves": 1, "status": stats["status"], "solver_objective": stats["objective"],
                                 "best_bound": stats["bound"]})
