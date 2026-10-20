"""
Solve a stretch of the corridor as ONE model (the original, undecomposed method) using exactly the same
stations and the same trains that run_directional_pipeline.py schedules for the same segment range, so the
two results can be compared like for like (see compare_stretch.py).

The solver's time limit comes from BTP_SOLVER_TIME (seconds, default 9000, as in the original code).

Usage:
    python run_monolithic_stretch.py --end-segment 19
"""
import argparse
import os
import time

import pandas as pd

from sequential_timetab_temporal_CP_SAT_latest import timetabling
from config import TRAIN_SCHEDULE_PATH, TEMP_DIR
from export_results import save_dataframe
from rmcp_decomposition import OUTPUT_DIR as DECOMPOSITION_DIR
from run_directional_pipeline import build_assignment, extend_segments


def main(segments_csv, flex_window, start, end):
    schedule = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False)
    segments_df = pd.read_csv(segments_csv).sort_values('segment_index', kind='stable')
    orig = segments_df.groupby('segment_index')['station'].apply(list).to_list()
    seg_list = extend_segments(orig)
    end = len(seg_list) - 1 if end is None else min(end, len(seg_list) - 1)

    include_a, include_b, _, n_fwd, n_bwd = build_assignment(schedule, orig, seg_list, start, end)
    trains = {t for k in range(start, end + 1) for t in include_a[k] + include_b[k]}
    stations = {s for k in range(start, end + 1) for s in seg_list[k]}
    df = schedule[schedule['MAVSTTNCODE'].isin(stations) & schedule['MAVTRAINNUMBER'].isin(trains)]
    os.makedirs(TEMP_DIR, exist_ok=True)
    csv_path = os.path.join(TEMP_DIR, f"monolithic_{start}_{end}.csv")
    df.to_csv(csv_path)
    print(f"Monolithic stretch: {len(stations)} stations, {df['MAVTRAINNUMBER'].nunique()} trains "
          f"(pass-A trains {n_fwd}, pass-B trains {n_bwd}); solver time limit "
          f"{os.environ.get('BTP_SOLVER_TIME', 9000)} s", flush=True)

    t0 = time.time()
    obj = timetabling(csv_path, "98765", [], flex_window)
    elapsed = time.time() - t0
    print(f"MONOLITHIC wall time: {elapsed:.0f} s", flush=True)

    rows = []
    for train, nodes in obj['Entry_Timings'].items():
        for node, entry in nodes.items():
            rows.append({'Segment': -1, 'Direction': 'M', 'Train': train, 'Node': node, 'Entry_Time': entry,
                         'Exit_Time': obj['Exit_Timings'][train].get(node),
                         'Line_Assigned': obj['Line_Assigned'][train].get(node)})
    save_dataframe(pd.DataFrame(rows), f"monolithic_{start}_{end}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--segments", default=os.path.join(DECOMPOSITION_DIR, "segments.csv"))
    parser.add_argument("--flex-window", type=int, default=600)
    parser.add_argument("--start-segment", type=int, default=0)
    parser.add_argument("--end-segment", type=int, default=None)
    args = parser.parse_args()
    main(args.segments, args.flex_window, args.start_segment, args.end_segment)
