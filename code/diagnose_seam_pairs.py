"""
For trains that meet on a block shared by two adjacent segments: which pass is each train in, and is it a member
of the neighbour segment's model?  Prints yes/no and segment numbers only (no times, no tracks).

Usage:  python diagnose_seam_pairs.py --tag full_v1 --pair 1140:177,1668:178 --pair 68014:31,18034:30
(each item train:home_segment)
"""
import argparse
import os

import pandas as pd

import run_directional_pipeline as rdp
from config import TRAIN_SCHEDULE_PATH
from rmcp_decomposition import OUTPUT_DIR as DECOMPOSITION_DIR


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="full_v1")
    ap.add_argument("--pair", action="append", required=True)
    args = ap.parse_args()

    schedule = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False)
    seg_df = pd.read_csv(os.path.join(DECOMPOSITION_DIR, "segments.csv")).sort_values("segment_index", kind="stable")
    orig = seg_df.groupby("segment_index")["station"].apply(list).to_list()
    seg_list = rdp.extend_segments(orig)
    end = len(seg_list) - 1
    inc_a, inc_b, fixed_a, _, _ = rdp.build_assignment(schedule, orig, seg_list, 0, end)

    for item in args.pair:
        parts = [p.split(":") for p in item.split(",")]
        print(f"\npair {item}")
        for number, home in ((int(t), int(s)) for t, s in parts):
            pass_name = "A" if any(number in v for v in inc_a.values()) and not any(number in v for v in inc_b.values()) else \
                        ("B" if any(number in v for v in inc_b.values()) else "?")
            inc = inc_a if pass_name == "A" else inc_b
            members = sorted(k for k, v in inc.items() if number in v)
            stations = set(schedule.loc[schedule["MAVTRAINNUMBER"] == number, "MAVSTTNCODE"])
            touches = sorted(k for k in range(end + 1) if stations & set(seg_list[k]))
            print(f"  train {number}: pass {pass_name}; member of segments {members}; route touches segments {touches[:3]}..{touches[-3:]}"
                  f" ({len(touches)} in all)")
        for number, home in ((int(t), int(s)) for t, s in parts):
            for other_train, other_home in ((int(t), int(s)) for t, s in parts):
                if other_train == number:
                    continue
                pass_name = "A" if any(number in v for v in inc_a.values()) and not any(number in v for v in inc_b.values()) else "B"
                inc = inc_a if pass_name == "A" else inc_b
                print(f"  is train {number} a member of segment {other_home} (where {other_train} is homed)? "
                      f"{'YES' if number in inc.get(other_home, []) else 'NO'};  "
                      f"does its route touch segment {other_home}'s stations? "
                      f"{'YES' if set(schedule.loc[schedule['MAVTRAINNUMBER'] == number, 'MAVSTTNCODE']) & set(seg_list[other_home]) else 'NO'}")
        shared = set(seg_list[int(parts[0][1])]) & set(seg_list[int(parts[1][1])])
        print(f"  stations shared by segments {parts[0][1]} and {parts[1][1]}: {len(shared)}")


if __name__ == "__main__":
    main()
