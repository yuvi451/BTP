"""
RMCP-style geographic decomposition: clusters stations into segments bounded
by a traffic-complexity budget Q, using ONLY the already-computed network-
structure outputs from analyze_data.py (station_stats.csv, edges.csv) --
does not read any raw CRIS data file directly.

Method (specialized for a near-linear corridor, per what analyze_data.py's
junction analysis already found -- HWH-CSMT is ~98% a simple path with a
handful of 3-way junctions):

  1. Build a station adjacency graph from edges.csv.
  2. Find the corridor's two endpoints via a double-BFS "graph diameter"
     heuristic (BFS from any node to find the farthest node A, then BFS from
     A to find the farthest node B -- A and B approximate the two true ends
     of the corridor for a near-linear graph).
  3. Reconstruct the unweighted-shortest-path "trunk" between A and B via
     BFS parent pointers. This naturally follows the main line rather than
     detouring into a spur/branch, since a detour would only add hops.
  4. Any station not on the trunk is a "spur" station -- attach it to
     whichever trunk station its parent-pointer chain leads back to (the
     junction it branches off from).
  5. Walk the trunk in order, accumulating stations into the current segment
     (summing train_count) until the budget Q is reached, then close the
     segment -- preferring to close exactly at a nearby junction station if
     one is within a small lookahead window, since cutting there is where
     the corridor already has natural complexity.
  6. Attach each spur's stations to the segment containing its junction.

Output:
    segments.csv       -- one row per (segment_name, station), in trunk order
    segment_summary.csv -- one row per segment: station count, total traffic,
                            first/last station, boundary degree

Usage:
    python rmcp_decomposition.py --complexity-metric trains --target 100
    (reads output/analysis/*_HWH-CSMT.csv by default; --station-stats / --edges / --station-trains override)
"""
import argparse
import ast
import os
from collections import defaultdict, deque

import pandas as pd

#output/decomposition and output/analysis by default (config.py).
from config import DECOMPOSITION_DIR as OUTPUT_DIR, ANALYSIS_DIR


def build_graph(edges_df):
    """station -> set of (neighbor_station, canonical_block)"""
    adjacency = defaultdict(set)
    skipped = 0
    for _, row in edges_df.iterrows():
        raw = row['endpoints']
        endpoints = ast.literal_eval(raw) if isinstance(raw, str) else raw
        if len(endpoints) != 2:
            skipped += 1
            continue
        s1, s2 = endpoints
        adjacency[s1].add((s2, row['canonical_block']))
        adjacency[s2].add((s1, row['canonical_block']))
    if skipped:
        print(f"Skipped {skipped} edge(s) that didn't have exactly 2 endpoints.")
    return adjacency


def bfs_with_parents(adjacency, start):
    visited = {start: 0}
    parent = {start: None}
    queue = deque([start])
    farthest = start
    while queue:
        node = queue.popleft()
        for neighbor, _ in adjacency[node]:
            if neighbor not in visited:
                visited[neighbor] = visited[node] + 1
                parent[neighbor] = node
                queue.append(neighbor)
                if visited[neighbor] > visited[farthest]:
                    farthest = neighbor
    return farthest, visited, parent


def find_trunk(adjacency):
    any_node = next(iter(adjacency))
    end_a, _, _ = bfs_with_parents(adjacency, any_node)
    end_b, distances, parents = bfs_with_parents(adjacency, end_a)

    path = []
    node = end_b
    while node is not None:
        path.append(node)
        node = parents[node]
    path.reverse()  # end_a -> ... -> end_b

    trunk_set = set(path)

    #Attach every off-trunk station to the trunk station its parent chain leads back to
    spur_attachment = {}
    for station in distances:
        if station in trunk_set:
            continue
        node = station
        while node not in trunk_set:
            node = parents[node]
        spur_attachment[station] = node

    return path, spur_attachment, end_a, end_b


def build_segments(trunk, spur_attachment, train_count, junction_set, target_complexity,
                    complexity_metric='stations', lookahead=3, station_trains=None, adjacency=None):
    """complexity_metric='stations' counts stations added (simple, avoids double-counting
    a train that visits many stations in the segment). complexity_metric='traffic' sums
    train_count per station instead -- but note this is NOT the same scale as "distinct
    trains in the segment": the same train gets counted once per station it visits, so
    this metric inflates with segment length and should not be compared directly against
    the baseline's distinct-train counts. complexity_metric='trains' tracks the DISTINCT
    train count touching the segment so far, as a running set union over station_trains
    (station -> set of train numbers, from analyze_data.py's station_trains.csv) -- this
    is the metric that actually matches the pipeline's measured bottleneck: baseline runs
    solve cleanly up to ~300 distinct trains, then blow up in preprocessing before 400
    (see PROGRESS_NOTES.md §9c)."""
    uses_trains = complexity_metric == 'trains'
    if uses_trains and station_trains is None:
        raise ValueError("complexity_metric='trains' requires station_trains to be provided.")

    segments = []          #list of {'stations': [...], 'complexity': int, 'traffic': int}
    current_stations = []
    current_complexity = 0
    current_traffic = 0
    current_train_set = set()

    def add_station(station):
        nonlocal current_complexity, current_traffic, current_train_set
        current_stations.append(station)
        current_traffic += train_count.get(station, 0)
        if uses_trains:
            current_train_set |= station_trains.get(station, set())
            current_complexity = len(current_train_set)
        elif complexity_metric == 'traffic':
            current_complexity += train_count.get(station, 0)
        else:
            current_complexity += 1

    def reset_with(boundary_station):
        nonlocal current_stations, current_complexity, current_traffic, current_train_set
        current_stations = [boundary_station]
        current_traffic = train_count.get(boundary_station, 0)
        if uses_trains:
            current_train_set = set(station_trains.get(boundary_station, set()))
            current_complexity = len(current_train_set)
        elif complexity_metric == 'traffic':
            current_complexity = train_count.get(boundary_station, 0)
        else:
            current_complexity = 1

    hard_cap = target_complexity * 1.2

    i = 0
    n = len(trunk)
    while i < n:
        station = trunk[i]

        #For the 'trains' metric, a single ordinary (non-junction) station can also carry
        #a large batch of previously-unseen trains and blow the segment way past target in
        #one step -- not just the lookahead extension (already guarded below). If we're
        #still under target and about to add a station that would push PAST the hard cap,
        #close now (slightly under target) instead of absorbing the jump. Requires >=2
        #stations already in the segment: a lone boundary station must still accept
        #whatever the next station costs (nothing smaller to close as), and without this
        #guard a segment that shrinks back down to just its boundary station could keep
        #closing-and-resetting onto that same single station forever, never advancing i.
        if uses_trains and len(current_stations) >= 2 and current_complexity < target_complexity:
            would_be = len(current_train_set | station_trains.get(station, set()))
            if would_be > hard_cap:
                segments.append({'stations': list(current_stations), 'complexity': current_complexity, 'traffic': current_traffic})
                reset_with(current_stations[-1])
                continue

        add_station(station)

        if current_complexity >= target_complexity and i < n - 1:
            #look a few stations ahead for a junction to close on, otherwise close now --
            #same hard-cap reasoning as above applies to the extension itself.
            close_at = i
            lookahead_train_set = set(current_train_set) if uses_trains else None
            for lookahead_i in range(i + 1, min(i + 1 + lookahead, n)):
                candidate = trunk[lookahead_i]
                if candidate not in junction_set:
                    continue
                if uses_trains:
                    lookahead_train_set |= station_trains.get(candidate, set())
                    if len(lookahead_train_set) > hard_cap:
                        break
                close_at = lookahead_i
                break
            #extend current_stations/complexity/traffic up to close_at if we looked ahead
            for extra_i in range(i + 1, close_at + 1):
                add_station(trunk[extra_i])

            segments.append({'stations': list(current_stations), 'complexity': current_complexity, 'traffic': current_traffic})

            #Seed the NEXT segment with this same boundary station, so adjacent
            #segments SHARE exactly one station -- the existing pipeline's boundary-
            #pinning logic needs a station present in both segments to pin against.
            boundary_station = trunk[close_at]
            reset_with(boundary_station)
            i = close_at + 1
            continue
        i += 1

    if current_stations:
        segments.append({'stations': current_stations, 'complexity': current_complexity, 'traffic': current_traffic})

    #Attach spur stations to whichever segment contains their trunk attachment point
    station_to_segment = {}
    for idx, seg in enumerate(segments):
        for st in seg['stations']:
            station_to_segment[st] = idx

    #For 'trains' metric, track each segment's live train set so spur attachment doesn't
    #double count trains the segment's trunk stations already touch.
    segment_train_sets = None
    if uses_trains:
        segment_train_sets = []
        for seg in segments:
            s = set()
            for st in seg['stations']:
                s |= station_trains.get(st, set())
            segment_train_sets.append(s)

    for spur_station, attach_point in spur_attachment.items():
        seg_idx = station_to_segment.get(attach_point)
        if seg_idx is None:
            continue
        segments[seg_idx]['stations'].append(spur_station)
        segments[seg_idx]['traffic'] += train_count.get(spur_station, 0)
        if uses_trains:
            segment_train_sets[seg_idx] |= station_trains.get(spur_station, set())
            segments[seg_idx]['complexity'] = len(segment_train_sets[seg_idx])
        elif complexity_metric == 'traffic':
            segments[seg_idx]['complexity'] += train_count.get(spur_station, 0)
        else:
            segments[seg_idx]['complexity'] += 1

    #A spur chain rejoins the trunk at a station that the walk may have put in the NEXT segment, leaving the
    #connecting block (e.g. HCAB-BIA, MBQ-KLVA, KCAB-ROU) inside no segment at all -- so no model ever schedules
    #it and the routes of trains using the spur are cut in two. Close each segment over its spur stations'
    #neighbours. Appended at the end, so positions 0 and 1 (the pin station and the station the next segment
    #overlaps on) are untouched.
    if adjacency is not None:
        spur_stations = set(spur_attachment)
        for seg_idx, seg in enumerate(segments):
            have = set(seg['stations'])
            add = []
            for st in seg['stations']:
                if st not in spur_stations:
                    continue
                for neighbour, _ in adjacency.get(st, ()):
                    if neighbour not in have and neighbour not in add:
                        add.append(neighbour)
            for st in add:
                seg['stations'].append(st)
                seg['traffic'] += train_count.get(st, 0)
                if uses_trains:
                    segment_train_sets[seg_idx] |= station_trains.get(st, set())
                    seg['complexity'] = len(segment_train_sets[seg_idx])
                elif complexity_metric == 'traffic':
                    seg['complexity'] += train_count.get(st, 0)
                else:
                    seg['complexity'] += 1
            if add:
                print(f"  segment {seg_idx}: added {add} to cover the blocks touching its spur stations")

    return segments


def load_station_trains(path):
    df = pd.read_csv(path)
    result = {}
    for _, row in df.iterrows():
        raw = row['trains']
        trains = ast.literal_eval(raw) if isinstance(raw, str) else raw
        result[row['MAVSTTNCODE']] = set(trains)
    return result


def decompose(station_stats_path, edges_path, target, complexity_metric, station_trains_path=None):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    station_stats = pd.read_csv(station_stats_path)
    edges_df = pd.read_csv(edges_path)

    train_count = dict(zip(station_stats['MAVSTTNCODE'], station_stats['train_count']))
    junction_set = set(station_stats[station_stats['likely_junction']]['MAVSTTNCODE'])

    station_trains = None
    if complexity_metric == 'trains':
        if not station_trains_path:
            raise SystemExit("--station-trains is required when --complexity-metric trains is used "
                              "(generate it by re-running analyze_data.py, which now also writes "
                              "station_trains.csv).")
        station_trains = load_station_trains(station_trains_path)

    adjacency = build_graph(edges_df)
    trunk, spur_attachment, end_a, end_b = find_trunk(adjacency)

    print(f"Trunk endpoints: {end_a} <-> {end_b}   Trunk length: {len(trunk)} stations   "
          f"Spur stations: {len(spur_attachment)}")

    segments = build_segments(trunk, spur_attachment, train_count, junction_set, target,
                               complexity_metric=complexity_metric, station_trains=station_trains,
                               adjacency=adjacency)

    #--- Write outputs ---
    rows = []
    summary_rows = []
    for idx, seg in enumerate(segments):
        name = f"{seg['stations'][0]}-{seg['stations'][-1]}"
        for st in seg['stations']:
            rows.append({'segment_index': idx, 'segment_name': name, 'station': st})

        summary_rows.append({
            'segment_index': idx,
            'segment_name': name,
            'num_stations': len(seg['stations']),
            f'complexity_{complexity_metric}': seg['complexity'],
            'total_traffic': seg['traffic'],
            'contains_junction': any(st in junction_set for st in seg['stations']),
        })

    pd.DataFrame(rows).to_csv(os.path.join(OUTPUT_DIR, "segments.csv"), index=False)
    summary_df = pd.DataFrame(summary_rows)
    summary_df.to_csv(os.path.join(OUTPUT_DIR, "segment_summary.csv"), index=False)

    print(f"\n{len(segments)} segments produced (metric='{complexity_metric}', target~{target} per segment):")
    print(summary_df.to_string(index=False))
    if complexity_metric == 'trains':
        print(f"\ncomplexity_trains is the distinct-train-count budget actually used to build these "
              f"segments (target {target}) -- directly comparable to the baseline's 50/100/200/300 "
              f"train-count runs. total_traffic (per-station visit sum) is reported for reference only.")
    else:
        print(f"\n{'num_stations' if complexity_metric == 'stations' else 'total_traffic'} was the "
              f"budget metric used to build these segments (target {target}). It is NOT the same scale "
              f"as distinct-train count -- run with --complexity-metric trains to get numbers directly "
              f"comparable to the baseline's 50/100/200/300 train-count runs.")
    print(f"\nFull outputs written to {OUTPUT_DIR}/")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--station-stats", default=os.path.join(ANALYSIS_DIR, "station_stats_HWH-CSMT.csv"),
                        help="Path to station_stats CSV from analyze_data.py")
    parser.add_argument("--edges", default=os.path.join(ANALYSIS_DIR, "edges_HWH-CSMT.csv"),
                        help="Path to edges CSV from analyze_data.py")
    parser.add_argument("--complexity-metric", choices=["stations", "traffic", "trains"], default="trains",
                         help="'trains' (default, recommended) tracks the DISTINCT train count touching "
                              "each segment, matching the pipeline's actual measured bottleneck (solves "
                              "cleanly to ~300 trains, breaks down before 400 -- see PROGRESS_NOTES.md "
                              "§9c). Requires --station-trains. 'stations' counts stations per segment -- "
                              "simple, evenly sized, no double-counting, but only a loose proxy for train "
                              "load. 'traffic' sums per-station train_count instead, which inflates with "
                              "segment length and is NOT on the same scale as distinct-train counts.")
    parser.add_argument("--station-trains", default=os.path.join(ANALYSIS_DIR, "station_trains_HWH-CSMT.csv"),
                         help="Path to station_trains CSV from analyze_data.py (required for "
                              "--complexity-metric trains).")
    parser.add_argument("--target", type=int, default=None,
                         help="Budget per segment, in whatever --complexity-metric measures. "
                              "Default: 300 if metric='trains' (the validated safe limit from baseline "
                              "runs), 40 if metric='stations', 1500 if metric='traffic'.")
    args = parser.parse_args()
    if args.target is not None:
        target = args.target
    elif args.complexity_metric == "trains":
        target = 300
    elif args.complexity_metric == "stations":
        target = 40
    else:
        target = 1500
    decompose(args.station_stats, args.edges, target, args.complexity_metric, args.station_trains)
