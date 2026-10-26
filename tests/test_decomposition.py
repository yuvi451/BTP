"""The decomposition: network tables, the segment cut, the assignment of trains to segments, the lookahead
domains and the allowance counters, on the synthetic data."""
import pandas as pd
import pytest

from btp.decomposition.analysis import network_tables, stations_for_route
from btp.decomposition.assignment import chunk_counters
from btp.decomposition.lookahead import build_line_domains
from btp.decomposition.segments import decompose, station_trains_from_table
from btp.pipeline.instances import segment_instance
from btp.problem.rules import block_length_lookup
from btp.problem.solver import SolverSettings
from conftest import TINY_SEGMENTS, expect


@pytest.mark.parametrize("route", [None, "HWH-CSMT"])
def test_network_tables(tiny, route):
    sched, lines = tiny.schedule, tiny.station_lines
    if route:
        stations = stations_for_route(sched, route)
        sched, lines = sched[sched["MAVSTTNCODE"].isin(stations)], lines[lines["MAVSTTNCODE"].isin(stations)]
    for name, df in network_tables(sched, lines, tiny.blocks).items():
        expect(f"analysis_{name}_{route or 'all'}.csv", df)


def test_segments_reproduce_the_tiny_segment_file(tiny):
    tables = network_tables(tiny.schedule, tiny.station_lines, tiny.blocks)
    _, rows, summary = decompose(tables["station_stats"], tables["edges"], 6,
                                 station_trains_from_table(tables["station_trains"]))
    pd.testing.assert_frame_equal(rows.reset_index(drop=True), pd.read_csv(TINY_SEGMENTS))
    expect("segment_summary.csv", summary)


def test_assignment_lookahead_counters(tiny):
    instance = segment_instance("tiny", tiny, SolverSettings(), TINY_SEGMENTS)
    a = instance.assignment
    domains, stats = build_line_domains(tiny.schedule, set(instance.stations), tiny.connections)
    length = block_length_lookup(tiny.blocks, tiny.block_lines)
    expect("assignment.json", {
        "extended": instance.extended, "include_a": a.include_a, "include_b": a.include_b, "fixed_a": a.fixed_a,
        "n_forward": a.n_forward, "n_backward": a.n_backward, "blockless": a.blockless,
        "domains": {t: {n: [sorted(v[0]), v[1], v[2]] for n, v in d.items()} for t, d in domains.items()},
        "domain_stats": stats, "counters": chunk_counters(tiny.schedule, set(instance.stations), length)})
