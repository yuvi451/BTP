"""
Runs the SAME existing per-segment solving pipeline (timetabling() ->
scheduling() -> MIP_Heuristic/CP-SAT) that main() already uses, but sources
segment membership from the RMCP decomposition output
(decomposition/segments.csv) instead of main()'s reference-train-walk logic.

Unlike main() (which stops after the first segment), this processes ALL
segments RMCP produced, one after another, each one's shared boundary
station getting pinned to the previous segment's solved result -- same
single-station stitching mechanism as today, just applied repeatedly.

This is the first time segments 2+ will actually get solved end-to-end, so
new issues around cross-segment stitching may surface that never mattered
when only one segment ever ran.

Usage:
    python run_rmcp_pipeline.py --segments decomposition/segments.csv

Results land in results/ the same way the baseline does (via export_results.py).
"""
import argparse
import glob
import os
import time

import pandas as pd

from sequential_timetab_temporal_CP_SAT_latest import timetabling
from config import TRAIN_SCHEDULE_PATH, TEMP_DIR
from export_results import RESULTS_DIR
from rmcp_decomposition import OUTPUT_DIR as DECOMPOSITION_DIR


def load_segment_result(label):
    """Rebuild a finished segment's result dict from its saved results file, so a killed
    run can resume without re-solving. Takes the NEWEST file matching the label and prints
    it -- check the timestamp, since earlier baseline runs also saved 'segment_98765_*'."""
    files = sorted(glob.glob(os.path.join(RESULTS_DIR, f"{label}_*.xlsx")), key=os.path.getmtime)
    if not files:
        raise SystemExit(f"No saved results found for {label!r}; cannot resume from it.")
    newest = files[-1]
    print(f"Resuming from saved result: {os.path.basename(newest)} "
          f"(written {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(os.path.getmtime(newest)))})")
    df = pd.read_excel(newest)
    obj = {'Entry_Timings': {}, 'Exit_Timings': {}, 'Line_Assigned': {}}
    for row in df.itertuples(index=False):
        train, node = str(row.Train), row.Node
        obj['Entry_Timings'].setdefault(train, {})[node] = int(row.Entry_Time)
        obj['Exit_Timings'].setdefault(train, {})[node] = int(row.Exit_Time)
        obj['Line_Assigned'].setdefault(train, {})[node] = int(row.Line_Assigned)
    return obj


def main_rmcp(segments_csv_path, flex_window=600, start_segment=0, end_segment=None):
    df_train_schedule = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False)
    segments_df = pd.read_csv(segments_csv_path)
    #kind='stable' keeps rows in file order within a segment; the default quicksort
    #can reorder ties, which would make stations[0] (the boundary pin) the wrong station.
    segment_groups = (
        segments_df.sort_values('segment_index', kind='stable')
        .groupby('segment_index')['station']
        .apply(list)
    )

    os.makedirs(TEMP_DIR, exist_ok=True)
    obj = None
    prev_stations = None
    if start_segment > 0:
        prev_idx = start_segment - 1
        prev_label = "segment_98765" if prev_idx == 0 else f"segment_{segment_groups.loc[prev_idx][0]}"
        obj = load_segment_result(prev_label)
        prev_stations = set(segment_groups.loc[prev_idx])
    for ind, stations in segment_groups.items():
        if ind < start_segment:
            continue
        if end_segment is not None and ind > end_segment:
            break
        print(f"\n{'='*70}\nRMCP segment {ind}: {len(stations)} stations\n{'='*70}")

        df_temp = df_train_schedule[df_train_schedule['MAVSTTNCODE'].isin(stations)]
        train_schedule_path = os.path.join(TEMP_DIR, f"train_schedule_rmcp_{ind}.csv")
        df_temp.to_csv(train_schedule_path)

        #stations[0] is the boundary station shared with the previous segment
        #(rmcp_decomposition.py seeds each new segment with the prior segment's
        #closing station) -- for segment 0 there is no previous segment, so we
        #use the same dummy "98765" placeholder main() uses for that case.
        start_station = stations[0]
        if prev_stations is not None and start_station not in prev_stations:
            raise SystemExit(f"Segment {ind}: first station {start_station!r} is not in segment "
                             f"{ind - 1}, so there is no shared boundary station to pin. "
                             f"Check segments.csv ordering.")
        prev_stations = set(stations)

        #flex_window is held constant (not 600 + 1200*ind as main() does) so every
        #train's origin has the same +/- window as in the undecomposed baseline run;
        #the objective is run time, not deviation from schedule, so a wider window
        #gives free room and would make decomposed results look better than they are.
        if ind == 0:
            obj = timetabling(train_schedule_path, "98765", [], flex_window)
        else:
            obj = timetabling(train_schedule_path, start_station, [], flex_window, obj)

    return obj


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--segments", default=os.path.join(DECOMPOSITION_DIR, "segments.csv"),
                         help="Path to segments.csv from rmcp_decomposition.py "
                              "(defaults under BTP_DECOMPOSITION_DIR if set)")
    parser.add_argument("--flex-window", type=int, default=600,
                         help="+/- seconds each train's origin time may move from its scheduled time "
                              "(default 600, same as the undecomposed baseline).")
    parser.add_argument("--start-segment", type=int, default=0,
                         help="Resume at this segment index, loading the previous segment's "
                              "solved result from its saved results file (default 0 = from scratch).")
    parser.add_argument("--end-segment", type=int, default=None,
                         help="Stop after this segment index (inclusive); default runs to the end.")
    args = parser.parse_args()
    main_rmcp(args.segments, args.flex_window, args.start_segment, args.end_segment)
