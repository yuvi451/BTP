"""
Structural/traffic analysis of the rail network from the raw schedule data.

Computes, per station and per block section:
- traffic (how many trains actually pass through it)
- line/track count (capacity)
- block-degree for stations (how many DISTINCT block sections touch it --
  a proxy for whether a station is a real junction/route-alternative point,
  vs a simple pass-through on a single corridor. A plain pass-through station
  on one corridor touches exactly 2 blocks; anything more suggests branching.)

This is meant to inform later geographic-decomposition parameters (e.g. the
Motional paper's RMCP complexity budget Q and boundary-degree cap Delta, or
the SBB paper's area-quality metrics) with real numbers pulled from your own
data, instead of guessing -- and to feed the station/block adjacency graph
that any future clustering-based decomposition will need as input.

Usage:
    Whole file, unrestricted (whatever corridors happen to be in your source data):
        python analyze_data.py

    Restricted to one named corridor, using the SAME station-bucketing logic
    main() uses (tracing trains 12261/12262's real routes to bracket which
    stations belong to "HWH-CSMT") -- use this for your actual project scope:
        python analyze_data.py --route HWH-CSMT

    --source <folder> reads the CSVs from another folder than data/.

Run this against your FULL dataset (not a tiny subset) -- traffic/junction
patterns need a real sample of trains to be meaningful. Without --route, the
stats cover EVERYTHING in Train_Schedule_Visualisation_4.csv, which may
include corridors well beyond the one you're actually decomposing.

Reads (from --source):
    Train_Schedule_Visualisation_4.csv
    Station_Line.csv
    Blocksctn.csv

Writes (into output/analysis/, see config.py):
    station_stats.csv      -- per station: traffic, line count, block-degree, likely_junction flag
    block_stats.csv        -- per block: traffic, line count, single_track flag
    edges.csv               -- block -> its endpoint stations (the station/block adjacency graph)
    route_length_stats.csv  -- per train: number of distinct stations on its route
    station_trains.csv      -- per station: the actual list of distinct train numbers touching
                                it (not just the count) -- needed by rmcp_decomposition.py's
                                'trains' complexity metric, which tracks a running UNION of
                                train IDs across accumulated stations (station_stats' train_count
                                alone can't do this, since it can't tell which trains overlap
                                between adjacent stations).

Known limitation: a train whose route revisits a station (a loop) will add a
slightly noisy edge/degree count for that station -- fine for this first-pass
exploration, but worth remembering if you build exact graph algorithms on
top of edges.csv later.
"""
import argparse
import os
import pandas as pd

from config import ANALYSIS_DIR as OUTPUT_DIR, DATA_DIR   # output/analysis and data/ by default (config.py)

#Same two reference trains main() uses to trace which stations belong to a
#named corridor -- kept identical so this analysis matches what the solver
#actually sees.
REFERENCE_TRAINS = (12261, 12262)


def stations_for_route(schedule_df, route, ref_trains=REFERENCE_TRAINS):
    """Replicates main()'s station-bucketing walk for a single 'Start-End' route
    string, using the given reference trains' real, ordered station sequences."""
    start, end = route.split("-")
    collected = set()
    for ref_train in ref_trains:
        route_stations_list = schedule_df[schedule_df['MAVTRAINNUMBER'] == ref_train]['MAVSTTNCODE'].tolist()
        if not route_stations_list:
            print(f"WARNING: reference train {ref_train} not found in this data -- "
                  f"its route contributes nothing to the '{route}' station set.")
            continue
        start_seen, end_seen = False, False
        for st in route_stations_list:
            if st == start:
                start_seen = True
            if st == end:
                end_seen = True
            if start_seen != end_seen:
                collected.add(st)
            if start_seen and end_seen:
                collected.add(st)
                start_seen, end_seen = False, False
    return collected


def analyze(source_dir, route=None):
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    schedule = pd.read_csv(os.path.join(source_dir, "Train_Schedule_Visualisation_4.csv"), low_memory=False)
    station_lines = pd.read_csv(os.path.join(source_dir, "Station_Line.csv"), low_memory=False)
    block_sections = pd.read_csv(os.path.join(source_dir, "Blocksctn.csv"), low_memory=False)

    if route:
        route_stations = stations_for_route(schedule, route)
        print(f"Restricting to route '{route}': {len(route_stations)} stations "
              f"(traced from reference trains {REFERENCE_TRAINS})")
        schedule = schedule[schedule['MAVSTTNCODE'].isin(route_stations)]
        station_lines = station_lines[station_lines['MAVSTTNCODE'].isin(route_stations)]
    else:
        print("No --route given -- analyzing EVERYTHING in the source schedule file, "
              "which may cover more than your target corridor.")

    #--- Per-station traffic (visit_count = rows; train_count = distinct trains through) ---
    station_traffic = schedule.groupby('MAVSTTNCODE').agg(
        visit_count=('MAVTRAINNUMBER', 'size'),
        train_count=('MAVTRAINNUMBER', 'nunique'),
    ).reset_index()

    #--- Per-station train ID lists (for the decomposition's distinct-train complexity metric) ---
    station_trains = schedule.groupby('MAVSTTNCODE')['MAVTRAINNUMBER'].apply(
        lambda s: sorted(set(int(t) for t in s))
    ).reset_index()
    station_trains.columns = ['MAVSTTNCODE', 'trains']

    #--- Per-station line/platform count (capacity) ---
    station_line_count = station_lines.groupby('MAVSTTNCODE')['MAVLINENUMB'].nunique().reset_index()
    station_line_count.columns = ['MAVSTTNCODE', 'line_count']

    #--- Per-block traffic and line count ---
    block_traffic = schedule.groupby('MAVBLCKSCTN').agg(
        visit_count=('MAVTRAINNUMBER', 'size'),
        train_count=('MAVTRAINNUMBER', 'nunique'),
    ).reset_index()

    block_line_count = block_sections[['MAVBLCKSCTN', 'MANNUMBLINES']].drop_duplicates()

    block_stats = block_traffic.merge(block_line_count, on='MAVBLCKSCTN', how='left')
    block_stats['single_track'] = block_stats['MANNUMBLINES'] == 1
    block_stats = block_stats.sort_values('train_count', ascending=False)

    #--- Physical (direction-merged) block stats -- collapses e.g. 'BDI-JL' and
    #    'JL-BDI' into one physical track segment, so traffic/single-track counts
    #    reflect real infrastructure, not direction-doubled entries ---
    block_stats['canonical_block'] = block_stats['MAVBLCKSCTN'].apply(lambda b: '-'.join(sorted(b.split('-'))))
    block_stats_physical = block_stats.groupby('canonical_block').agg(
        visit_count=('visit_count', 'sum'),
        train_count=('train_count', 'sum'),
        MANNUMBLINES=('MANNUMBLINES', 'max'),
        directions=('MAVBLCKSCTN', 'nunique'),
    ).reset_index()
    block_stats_physical['single_track'] = block_stats_physical['MANNUMBLINES'] == 1
    block_stats_physical = block_stats_physical.sort_values('train_count', ascending=False)

    #--- Build station<->block edges and station block-degree, from each train's real route ---
    #Block sections are stored DIRECTIONALLY (e.g. 'BDI-JL' and 'JL-BDI' are two
    #different codes for the same physical track) -- canonicalize by sorting the
    #endpoint station codes, same convention data_preprocessing.py already uses
    #for block_route_sorted, so a plain pass-through station doesn't get double-
    #counted as if it had twice as many physical connections as it really does.
    edges = {}                  #canonical block -> set of endpoint stations
    station_block_degree = {}   #station -> set of distinct touching CANONICAL blocks

    for train, df2 in schedule.groupby('MAVTRAINNUMBER'):
        stations = df2['MAVSTTNCODE'].tolist()
        blocks = df2['MAVBLCKSCTN'].dropna().unique().tolist()
        for i in range(min(len(stations) - 1, len(blocks))):
            s1, blk, s2 = stations[i], blocks[i], stations[i + 1]
            canon_blk = '-'.join(sorted(blk.split('-')))
            edges.setdefault(canon_blk, set()).update([s1, s2])
            station_block_degree.setdefault(s1, set()).add(canon_blk)
            station_block_degree.setdefault(s2, set()).add(canon_blk)

    edges_df = pd.DataFrame([
        {'canonical_block': blk, 'endpoints': sorted(sts)}
        for blk, sts in edges.items()
    ])

    degree_df = pd.DataFrame([
        {'MAVSTTNCODE': st, 'block_degree': len(blks)}
        for st, blks in station_block_degree.items()
    ])

    #--- Combine station stats ---
    station_stats = station_traffic.merge(station_line_count, on='MAVSTTNCODE', how='left')
    station_stats = station_stats.merge(degree_df, on='MAVSTTNCODE', how='left')
    station_stats['line_count'] = station_stats['line_count'].fillna(0).astype(int)
    station_stats['block_degree'] = station_stats['block_degree'].fillna(0).astype(int)
    station_stats['likely_junction'] = station_stats['block_degree'] > 2
    station_stats = station_stats.sort_values('train_count', ascending=False)

    #--- Route length distribution (helps calibrate a complexity budget Q later) ---
    route_lengths = schedule.groupby('MAVTRAINNUMBER')['MAVSTTNCODE'].nunique().reset_index()
    route_lengths.columns = ['MAVTRAINNUMBER', 'num_stations']

    #--- Write outputs (suffix filenames with the route so a restricted run never
    #    silently overwrites an unrestricted one, or vice versa) ---
    suffix = f"_{route}" if route else "_all"
    station_stats.to_csv(os.path.join(OUTPUT_DIR, f"station_stats{suffix}.csv"), index=False)
    block_stats.to_csv(os.path.join(OUTPUT_DIR, f"block_stats{suffix}.csv"), index=False)
    block_stats_physical.to_csv(os.path.join(OUTPUT_DIR, f"block_stats_physical{suffix}.csv"), index=False)
    edges_df.to_csv(os.path.join(OUTPUT_DIR, f"edges{suffix}.csv"), index=False)
    route_lengths.to_csv(os.path.join(OUTPUT_DIR, f"route_length_stats{suffix}.csv"), index=False)
    station_trains.to_csv(os.path.join(OUTPUT_DIR, f"station_trains{suffix}.csv"), index=False)

    #--- Console summary ---
    print(f"Stations: {len(station_stats)}   Physical blocks: {len(block_stats_physical)} "
          f"(directional codes: {len(block_stats)})   Trains: {schedule['MAVTRAINNUMBER'].nunique()}")
    print(f"Single-track physical blocks: {int(block_stats_physical['single_track'].sum())} / {len(block_stats_physical)}")
    print(f"Likely-junction stations (canonical block_degree > 2): {int(station_stats['likely_junction'].sum())} / {len(station_stats)}")
    print(f"Route length (stations per train): min={route_lengths['num_stations'].min()}, "
          f"median={route_lengths['num_stations'].median():.0f}, max={route_lengths['num_stations'].max()}")
    print()
    print("Top 10 busiest stations:")
    print(station_stats[['MAVSTTNCODE', 'train_count', 'line_count', 'block_degree']].head(10).to_string(index=False))
    print()
    print("Top 10 busiest blocks (physical, direction-merged):")
    print(block_stats_physical[['canonical_block', 'train_count', 'MANNUMBLINES', 'directions', 'single_track']].head(10).to_string(index=False))
    print(f"\nFull tables written to {OUTPUT_DIR}/ (suffix: {suffix})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=DATA_DIR, help="Folder containing the CRIS data files (default: data/)")
    parser.add_argument("--route", default=None,
                         help="Restrict analysis to one 'Start-End' corridor (e.g. HWH-CSMT), "
                              "traced via reference trains 12261/12262 the same way main() does. "
                              "Omit to analyze everything in the source schedule file.")
    args = parser.parse_args()
    analyze(args.source, route=args.route)
