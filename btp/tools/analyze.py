"""Station and block tables of the network (was analyze_data.py): traffic, line counts, junctions, the
station/block graph and the train list per station that the segment cutter needs.

Usage: python -m btp.tools.analyze [--route HWH-CSMT] [--data DIR]
Writes output/analysis/{station_stats,block_stats,block_stats_physical,edges,route_length_stats,station_trains}_<route|all>.csv
"""
import argparse
import os

from btp import config
from btp.decomposition.analysis import REFERENCE_TRAINS, network_tables, stations_for_route
from btp.tools import common


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", default=None, help="data folder (default: BTP_DATA_DIR / data/)")
    parser.add_argument("--route", default=None, help="restrict to one 'START-END' corridor traced from trains 12261/12262")
    parser.add_argument("--out", default=config.ANALYSIS_DIR)
    args = parser.parse_args(argv)
    schedule = common.schedule_columns(["MAVSTTNCODE", "MAVBLCKSCTN"], args.data)
    station_lines = common.table("station_lines", args.data)
    if args.route:
        stations = stations_for_route(schedule, args.route)
        print(f"Restricting to route '{args.route}': {len(stations)} stations (traced from reference trains {REFERENCE_TRAINS})")
        schedule = schedule[schedule["MAVSTTNCODE"].isin(stations)]
        station_lines = station_lines[station_lines["MAVSTTNCODE"].isin(stations)]
    tables = network_tables(schedule, station_lines, common.table("blocks", args.data))
    os.makedirs(config.guard_not_data_dir(args.out), exist_ok=True)
    suffix = f"_{args.route}" if args.route else "_all"
    for name, df in tables.items():
        df.to_csv(os.path.join(args.out, f"{name}{suffix}.csv"), index=False)
    st, phys, routes = tables["station_stats"], tables["block_stats_physical"], tables["route_length_stats"]
    print(f"Stations: {len(st)}   Physical blocks: {len(phys)} (directional codes: {len(tables['block_stats'])})   "
          f"Trains: {schedule['MAVTRAINNUMBER'].nunique()}")
    print(f"Single-track physical blocks: {int(phys['single_track'].sum())} / {len(phys)}")
    print(f"Likely-junction stations (canonical block_degree > 2): {int(st['likely_junction'].sum())} / {len(st)}")
    print(f"Route length (stations per train): min={routes['num_stations'].min()}, "
          f"median={routes['num_stations'].median():.0f}, max={routes['num_stations'].max()}")
    print(f"Tables written to {args.out} (suffix: {suffix})")


if __name__ == "__main__":
    main()
