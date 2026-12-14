"""Problem instances: what is solved (stations, trains, segments), shared by every approach of a run.

Two kinds, chosen by the keys of an [instances.<name>] table in the config:
  segments  {segments = "file.csv", start = 0, end = 19}
            stations = the segments start..end with their one-block overlap; trains = every train the
            decomposition schedules there (so a one-model solve and the decomposition solve the same problem)
  route     {route = "HWH-CSMT"}
            stations = the corridor traced from reference trains 12261/12262; trains = all of them
Optional in either: data = "<folder>" (default: the data folder of the run).
"""
import os
from dataclasses import dataclass

from btp import config
from btp.decomposition.analysis import stations_for_route
from btp.decomposition.assignment import Assignment, build_assignment, extend_segments
from btp.decomposition.segments import read_segments
from btp.problem.data import ProblemData
from btp.problem.solver import SolverSettings


@dataclass
class Instance:
    name: str
    data: ProblemData
    settings: SolverSettings
    stations: list                 # stations in scope (sorted)
    trains: set | None = None      # train numbers in scope; None = every train at those stations
    segments: list | None = None   # all segments (station lists) of the segment file, without overlap
    extended: list | None = None   # the same with the one-block overlap
    start: int = 0
    end: int = 0
    assignment: Assignment | None = None

    def schedule_rows(self, stations=None, trains=None):
        """Schedule rows at `stations` (default: the instance's) of `trains` (default: the instance's)."""
        sched = self.data.schedule
        mask = sched["MAVSTTNCODE"].isin(self.stations if stations is None else stations)
        trains = self.trains if trains is None else trains
        if trains is not None:
            mask &= sched["MAVTRAINNUMBER"].isin(trains)
        return sched[mask]


def segment_instance(name, data, settings, segments_path, start=0, end=None):
    segments = read_segments(segments_path)
    extended = extend_segments(segments, data.schedule)
    end = len(extended) - 1 if end is None else min(int(end), len(extended) - 1)
    if not 0 <= start <= end:
        raise ValueError(f"instance {name}: segment range {start}..{end} is empty")
    assignment = build_assignment(data.schedule, segments, extended, start, end)
    stations = sorted({s for k in range(start, end + 1) for s in extended[k]})
    return Instance(name=name, data=data, settings=settings, stations=stations, trains=assignment.trains(start, end),
                    segments=segments, extended=extended, start=start, end=end, assignment=assignment)


def route_instance(name, data, settings, route, trunk_range=None):
    """Every train at the stations of the corridor `route`. trunk_range = [first, last] keeps only the trunk stations
    at those positions (0 = one end of the corridor) and the spur stations attached to them: a stretch of the
    corridor that any cut can be applied to."""
    stations = sorted(stations_for_route(data.schedule, route))
    if not stations:
        raise ValueError(f"instance {name}: no stations found for route {route}")
    if trunk_range is not None:
        from btp.decomposition.analysis import network_tables
        from btp.decomposition.segments import build_graph, find_trunk
        rows = data.schedule[data.schedule["MAVSTTNCODE"].isin(stations)]
        tables = network_tables(rows, data.station_lines, data.blocks)
        trunk, spurs, _, _ = find_trunk(build_graph(tables["edges"]))
        first, last = int(trunk_range[0]), int(trunk_range[1])
        if not 0 <= first < last < len(trunk):
            raise ValueError(f"instance {name}: trunk_range {trunk_range} is outside the trunk (0..{len(trunk) - 1})")
        kept = set(trunk[first:last + 1])
        stations = sorted(kept | {s for s, attach in spurs.items() if attach in kept})
    return Instance(name=name, data=data, settings=settings, stations=stations)


def build(name, spec, settings, data_cache=None, base_dir=None):
    """Instance from one [instances.<name>] table. data_cache shares loaded data folders between instances."""
    base_dir = base_dir or config.PROJECT_DIR
    folder = spec.get("data", config.DATA_DIR)
    folder = folder if os.path.isabs(folder) else os.path.join(base_dir, folder)
    data_cache = {} if data_cache is None else data_cache
    if folder not in data_cache:
        data_cache[folder] = ProblemData.load(folder)
    data = data_cache[folder]
    if "segments" in spec:
        path = spec["segments"] if os.path.isabs(spec["segments"]) else os.path.join(base_dir, spec["segments"])
        return segment_instance(name, data, settings, path, int(spec.get("start", 0)), spec.get("end"))
    if "route" in spec:
        return route_instance(name, data, settings, spec["route"], spec.get("trunk_range"))
    raise ValueError(f"instance {name}: give either 'segments' (+ start/end) or 'route' (+ optional trunk_range)")
