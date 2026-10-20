"""Cut a near-linear corridor into segments under a traffic budget (was rmcp_decomposition.py; RMCP-style, after
the Motional D6.1 deliverable).

  1. station graph from the analysis edges;
  2. trunk = the path between the two ends found by a double BFS (graph diameter heuristic);
  3. every other station is a spur station, attached to the trunk station its BFS parent chain leads to;
  4. walk the trunk adding stations while the budget allows (closing at a junction up to `lookahead` stations
     ahead when possible, closing early instead of exceeding 1.2 x budget), the closing station also opening the
     next segment;
  5. spur stations join their attachment point's segment, and each segment also takes the neighbours of its spur
     stations (so a block where a spur rejoins the trunk lies inside a segment).
Complexity metrics: 'trains' (distinct trains, a union over stations; the one used), 'stations', 'traffic'.
Neighbours are visited in sorted order so the result does not depend on Python's string hashing.
"""
import ast
import logging
from collections import defaultdict, deque

import pandas as pd

log = logging.getLogger(__name__)

HARD_CAP_FACTOR = 1.2
DEFAULT_TARGET = {"trains": 300, "stations": 40, "traffic": 1500}


def build_graph(edges_df):
    """station -> set of (neighbour station, canonical block), from rows with exactly two endpoints."""
    adjacency = defaultdict(set)
    skipped = 0
    for raw, block in zip(edges_df["endpoints"], edges_df["canonical_block"]):
        endpoints = ast.literal_eval(raw) if isinstance(raw, str) else raw
        if len(endpoints) != 2:
            skipped += 1
            continue
        s1, s2 = endpoints
        adjacency[s1].add((s2, block))
        adjacency[s2].add((s1, block))
    if skipped:
        log.info("skipped %d edge(s) without exactly 2 endpoints", skipped)
    return adjacency


def bfs_with_parents(adjacency, start):
    """(farthest station, distances, parents) of a BFS from `start`."""
    visited, parent = {start: 0}, {start: None}
    queue, farthest = deque([start]), start
    while queue:
        node = queue.popleft()
        for neighbour, _ in sorted(adjacency[node]):
            if neighbour not in visited:
                visited[neighbour] = visited[node] + 1
                parent[neighbour] = node
                queue.append(neighbour)
                if visited[neighbour] > visited[farthest]:
                    farthest = neighbour
    return farthest, visited, parent


def find_trunk(adjacency):
    """(trunk path end_a -> end_b, spur station -> trunk attachment, end_a, end_b)."""
    end_a, _, _ = bfs_with_parents(adjacency, next(iter(adjacency)))
    end_b, distances, parents = bfs_with_parents(adjacency, end_a)
    path, node = [], end_b
    while node is not None:
        path.append(node)
        node = parents[node]
    path.reverse()
    trunk = set(path)
    spur_attachment = {}
    for station in distances:
        if station in trunk:
            continue
        node = station
        while node not in trunk:
            node = parents[node]
        spur_attachment[station] = node
    return path, spur_attachment, end_a, end_b


class _Segment:
    """The segment being grown: its stations, traffic and complexity under one metric."""

    def __init__(self, metric, train_count, station_trains):
        self.metric, self.train_count, self.station_trains = metric, train_count, station_trains
        self.stations, self.traffic, self.complexity, self.trains = [], 0, 0, set()

    def add(self, station):
        self.stations.append(station)
        self.traffic += self.train_count.get(station, 0)
        if self.metric == "trains":
            self.trains |= self.station_trains.get(station, set())
            self.complexity = len(self.trains)
        elif self.metric == "traffic":
            self.complexity += self.train_count.get(station, 0)
        else:
            self.complexity += 1

    def restart_at(self, station):
        self.stations, self.traffic, self.complexity, self.trains = [], 0, 0, set()
        self.add(station)

    def close(self):
        return {"stations": list(self.stations), "complexity": self.complexity, "traffic": self.traffic}


def build_segments(trunk, spur_attachment, train_count, junction_set, target, metric="stations", lookahead=3,
                   station_trains=None, adjacency=None):
    """List of {'stations', 'complexity', 'traffic'}; consecutive segments share their boundary station."""
    uses_trains = metric == "trains"
    if uses_trains and station_trains is None:
        raise ValueError("metric 'trains' needs station_trains (station -> set of train numbers)")
    hard_cap = target * HARD_CAP_FACTOR
    segments, cur = [], _Segment(metric, train_count, station_trains or {})
    i, n = 0, len(trunk)
    while i < n:
        station = trunk[i]
        #Close early (under target) rather than absorb one station that jumps past the hard cap; never with a
        #lone boundary station, which must accept whatever comes next or the walk would not advance.
        if uses_trains and len(cur.stations) >= 2 and cur.complexity < target:
            if len(cur.trains | station_trains.get(station, set())) > hard_cap:
                segments.append(cur.close())
                cur.restart_at(cur.stations[-1])
                continue
        cur.add(station)
        if cur.complexity >= target and i < n - 1:
            close_at = _junction_ahead(trunk, i, lookahead, junction_set, cur, station_trains, hard_cap)
            for extra in range(i + 1, close_at + 1):
                cur.add(trunk[extra])
            segments.append(cur.close())
            cur.restart_at(trunk[close_at])
            i = close_at + 1
            continue
        i += 1
    if cur.stations:
        segments.append(cur.close())
    _attach_spurs(segments, spur_attachment, train_count, station_trains, metric, adjacency)
    return segments


def _junction_ahead(trunk, i, lookahead, junction_set, cur, station_trains, hard_cap):
    """Index to close the segment at: a junction within `lookahead` stations if it fits under the hard cap."""
    trains = set(cur.trains) if cur.metric == "trains" else None
    for j in range(i + 1, min(i + 1 + lookahead, len(trunk))):
        if trunk[j] not in junction_set:
            continue
        if trains is not None:
            trains |= station_trains.get(trunk[j], set())
            if len(trains) > hard_cap:
                break
        return j
    return i


def _attach_spurs(segments, spur_attachment, train_count, station_trains, metric, adjacency):
    where = {st: idx for idx, seg in enumerate(segments) for st in seg["stations"]}
    trains = [set().union(*(station_trains.get(st, set()) for st in seg["stations"])) for seg in segments] \
        if metric == "trains" else None

    def grow(idx, st):
        seg = segments[idx]
        seg["stations"].append(st)
        seg["traffic"] += train_count.get(st, 0)
        if metric == "trains":
            trains[idx] |= station_trains.get(st, set())
            seg["complexity"] = len(trains[idx])
        elif metric == "traffic":
            seg["complexity"] += train_count.get(st, 0)
        else:
            seg["complexity"] += 1

    for spur, attach in spur_attachment.items():
        if attach in where:
            grow(where[attach], spur)
    if adjacency is None:
        return
    spurs = set(spur_attachment)
    for idx, seg in enumerate(segments):
        have, add = set(seg["stations"]), []
        for st in seg["stations"]:
            if st in spurs:
                add += [nb for nb, _ in sorted(adjacency.get(st, ())) if nb not in have and nb not in add]
        for st in add:
            grow(idx, st)
        if add:
            log.info("segment %d: added %d station(s) to cover the blocks touching its spur stations", idx, len(add))


def decompose(station_stats, edges, target, metric="trains", station_trains=None):
    """Run the whole cut. Returns (segments, segments table, summary table)."""
    train_count = dict(zip(station_stats["MAVSTTNCODE"], station_stats["train_count"]))
    junctions = set(station_stats.loc[station_stats["likely_junction"], "MAVSTTNCODE"])
    adjacency = build_graph(edges)
    trunk, spurs, end_a, end_b = find_trunk(adjacency)
    log.info("trunk %s <-> %s: %d stations, %d spur stations", end_a, end_b, len(trunk), len(spurs))
    segments = build_segments(trunk, spurs, train_count, junctions, target, metric=metric,
                              station_trains=station_trains, adjacency=adjacency)
    rows, summary = [], []
    for idx, seg in enumerate(segments):
        name = f"{seg['stations'][0]}-{seg['stations'][-1]}"
        rows += [{"segment_index": idx, "segment_name": name, "station": st} for st in seg["stations"]]
        summary.append({"segment_index": idx, "segment_name": name, "num_stations": len(seg["stations"]),
                        f"complexity_{metric}": seg["complexity"], "total_traffic": seg["traffic"],
                        "contains_junction": any(st in junctions for st in seg["stations"])})
    return segments, pd.DataFrame(rows), pd.DataFrame(summary)


def station_trains_from_table(df):
    """station -> set of train numbers, from the analysis station_trains table (lists stored as text)."""
    return {st: set(ast.literal_eval(t) if isinstance(t, str) else t) for st, t in zip(df["MAVSTTNCODE"], df["trains"])}


def read_segments(path):
    """Station lists per segment, in segment order, stations in file order."""
    df = pd.read_csv(path).sort_values("segment_index", kind="stable")
    return df.groupby("segment_index")["station"].apply(list).to_list()
