"""Network statistics from the working timetable (was analyze_data.py), and the corridor's station set.

Per station: visits, distinct trains, line count, block degree (distinct physical blocks touching it; > 2 means a
junction), and the list of trains (the segment cutter needs the sets, since counts cannot be unioned). Per block:
traffic and line count, per direction and per physical track (A-B and B-A merged).
"""
import pandas as pd

from btp.problem.rules import canonical

#The two reference trains whose real routes bracket the corridor's stations (the original main() logic).
REFERENCE_TRAINS = (12261, 12262)


def stations_for_route(schedule, route, ref_trains=REFERENCE_TRAINS):
    """Stations of a 'START-END' corridor: walk each reference train's route and keep every station from the
    first of START/END it meets up to and including the other one."""
    start, end = route.split("-")
    collected = set()
    for ref_train in ref_trains:
        stations = schedule.loc[schedule["MAVTRAINNUMBER"] == ref_train, "MAVSTTNCODE"].tolist()
        start_seen = end_seen = False
        for st in stations:
            start_seen |= st == start
            end_seen |= st == end
            if start_seen or end_seen:
                collected.add(st)
            if start_seen and end_seen:
                start_seen = end_seen = False
    return collected


def network_tables(schedule, station_lines, blocks):
    """Returns a dict of DataFrames: station_stats, block_stats, block_stats_physical, edges, route_length_stats,
    station_trains (see the module docstring)."""
    station_traffic = schedule.groupby("MAVSTTNCODE").agg(visit_count=("MAVTRAINNUMBER", "size"),
                                                          train_count=("MAVTRAINNUMBER", "nunique")).reset_index()
    station_trains = schedule.groupby("MAVSTTNCODE")["MAVTRAINNUMBER"].apply(
        lambda s: sorted(set(int(t) for t in s))).reset_index()
    station_trains.columns = ["MAVSTTNCODE", "trains"]
    line_count = station_lines.groupby("MAVSTTNCODE")["MAVLINENUMB"].nunique().reset_index()
    line_count.columns = ["MAVSTTNCODE", "line_count"]

    block_traffic = schedule.groupby("MAVBLCKSCTN").agg(visit_count=("MAVTRAINNUMBER", "size"),
                                                        train_count=("MAVTRAINNUMBER", "nunique")).reset_index()
    block_stats = block_traffic.merge(blocks[["MAVBLCKSCTN", "MANNUMBLINES"]].drop_duplicates(), on="MAVBLCKSCTN",
                                      how="left")
    block_stats["single_track"] = block_stats["MANNUMBLINES"] == 1
    block_stats = block_stats.sort_values("train_count", ascending=False)
    block_stats["canonical_block"] = block_stats["MAVBLCKSCTN"].map(canonical)
    physical = block_stats.groupby("canonical_block").agg(
        visit_count=("visit_count", "sum"), train_count=("train_count", "sum"),
        MANNUMBLINES=("MANNUMBLINES", "max"), directions=("MAVBLCKSCTN", "nunique")).reset_index()
    physical["single_track"] = physical["MANNUMBLINES"] == 1
    physical = physical.sort_values("train_count", ascending=False)

    edges, degree = {}, {}
    for _, rows in schedule.groupby("MAVTRAINNUMBER"):
        stations = rows["MAVSTTNCODE"].tolist()
        route_blocks = rows["MAVBLCKSCTN"].dropna().unique().tolist()
        for i in range(min(len(stations) - 1, len(route_blocks))):
            s1, block, s2 = stations[i], canonical(route_blocks[i]), stations[i + 1]
            edges.setdefault(block, set()).update([s1, s2])
            degree.setdefault(s1, set()).add(block)
            degree.setdefault(s2, set()).add(block)
    edges_df = pd.DataFrame([{"canonical_block": b, "endpoints": sorted(s)} for b, s in edges.items()])
    degree_df = pd.DataFrame([{"MAVSTTNCODE": s, "block_degree": len(b)} for s, b in degree.items()])

    station_stats = station_traffic.merge(line_count, on="MAVSTTNCODE", how="left")
    station_stats = station_stats.merge(degree_df, on="MAVSTTNCODE", how="left")
    station_stats["line_count"] = station_stats["line_count"].fillna(0).astype(int)
    station_stats["block_degree"] = station_stats["block_degree"].fillna(0).astype(int)
    station_stats["likely_junction"] = station_stats["block_degree"] > 2
    station_stats = station_stats.sort_values("train_count", ascending=False)

    route_lengths = schedule.groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].nunique().reset_index()
    route_lengths.columns = ["MAVTRAINNUMBER", "num_stations"]
    return {"station_stats": station_stats, "block_stats": block_stats, "block_stats_physical": physical,
            "edges": edges_df, "route_length_stats": route_lengths, "station_trains": station_trains}
