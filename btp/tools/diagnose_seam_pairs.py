"""For trains that meet on a block shared by two adjacent segments: which pass is each train in, and is it a
member of the neighbour segment's model? Prints yes/no and segment numbers only (no times, no tracks).

Usage: python -m btp.tools.diagnose_seam_pairs --segments SEGMENTS.csv --pair 1140:177,1668:178 [--pair ...]
(each item train:home_segment)
"""
import argparse
import os

import pandas as pd

from btp import config
from btp.decomposition.assignment import build_assignment, extend_segments
from btp.decomposition.segments import read_segments
from btp.tools import common


def pass_of(number, inc_a, inc_b):
    in_a = any(number in v for v in inc_a.values())
    in_b = any(number in v for v in inc_b.values())
    return "A" if in_a and not in_b else ("B" if in_b else "?")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--segments", default=os.path.join(config.DECOMPOSITION_DIR, "segments.csv"))
    ap.add_argument("--pair", action="append", required=True)
    ap.add_argument("--data", default=None)
    args = ap.parse_args(argv)
    schedule = common.schedule_columns(["MAVSTTNCODE"], args.data)
    segments = read_segments(args.segments)
    extended = extend_segments(segments)
    end = len(extended) - 1
    a = build_assignment(schedule, segments, extended, 0, end)
    stations_of = schedule.groupby("MAVTRAINNUMBER")["MAVSTTNCODE"].apply(set)

    for item in args.pair:
        parts = [(int(t), int(s)) for t, s in (p.split(":") for p in item.split(","))]
        print(f"\npair {item}")
        for number, _ in parts:
            p = pass_of(number, a.include_a, a.include_b)
            inc = a.include_a if p == "A" else a.include_b
            members = sorted(k for k, v in inc.items() if number in v)
            touches = sorted(k for k in range(end + 1) if stations_of.get(number, set()) & set(extended[k]))
            print(f"  train {number}: pass {p}; member of segments {members}; route touches segments {touches[:3]}..{touches[-3:]}"
                  f" ({len(touches)} in all)")
        for number, _ in parts:
            for other, other_home in parts:
                if other == number:
                    continue
                inc = a.include_a if pass_of(number, a.include_a, a.include_b) == "A" else a.include_b
                print(f"  is train {number} a member of segment {other_home} (where {other} is homed)? "
                      f"{'YES' if number in inc.get(other_home, []) else 'NO'};  "
                      f"does its route touch segment {other_home}'s stations? "
                      f"{'YES' if stations_of.get(number, set()) & set(extended[other_home]) else 'NO'}")
        shared = set(extended[parts[0][1]]) & set(extended[parts[1][1]])
        print(f"  stations shared by segments {parts[0][1]} and {parts[1][1]}: {len(shared)}")


if __name__ == "__main__":
    main()
