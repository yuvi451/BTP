"""One-way chain (was run_rmcp_pipeline.py): segments solved in order, each pinned at its first station to the
previous segment's answer (entry, exit and line: the original pin). Every train touching a segment is solved
there. The first version of the decomposition; it fails by design on counter-flow traffic (docs/HISTORY.md,
failures A and B) and is kept as a reference point.
"""
from btp.approaches import NotApplicable, Solution
from btp.decomposition.assignment import merge_last_wins
from btp.problem.solver import NO_PIN_STATION, solve_slice
from btp.problem.timetable import result_to_frame

DEFAULTS = {"pin_mode": "entry_exit_line", "fix_valid_lines": False}


def solve(instance, params):
    if instance.segments is None:
        raise NotApplicable("one_way_chain needs a segments instance")
    states, previous, prev_stations = [], None, None
    for k in range(instance.start, instance.end + 1):
        stations = instance.segments[k]
        if prev_stations is not None and stations[0] not in prev_stations:
            raise ValueError(f"segment {k}: its first station is not in segment {k - 1}, nothing to pin")
        rows = instance.data.schedule[instance.data.schedule["MAVSTTNCODE"].isin(stations)]
        pin = NO_PIN_STATION if previous is None else stations[0]
        previous, _ = solve_slice(rows, instance.data, instance.settings, pin_station=pin, pinned=previous,
                                  pin_mode=params["pin_mode"], fix_valid_lines=params["fix_valid_lines"])
        states.append((k, previous))
        prev_stations = set(stations)
    merged, owner = merge_last_wins(states)
    table = result_to_frame(merged)
    table.insert(0, "Direction", "C")
    table.insert(0, "Segment", [owner[t][n] for t, n in zip(table["Train"], table["Node"])])
    return Solution(table, info={"solves": len(states)})
