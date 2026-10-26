"""
Write a tiny, fully synthetic CRIS-format data set to tests/fixtures/tiny_data/ (no real data involved).

Corridor HWH - B - C - D - E - F - CSMT with a spur D - X. It is built to exercise the code paths that matter:
  * a combined section (super block) B-D over the one-line halt C (sub blocks B-C, C-D), both directions;
  * a block (E-F, F-E) whose two lines are numbered 1 and 3 although MANNUMBLINES = 2 (line-numbering gap);
  * a station (CSMT) whose connection rows name line 4 but whose Station_Line lists 3 lines;
  * no arrival rows for (CSMT, F-CSMT): the model's un-flipped last-station fallback;
  * trains filtered out for each reason (number starting with 3, not in Train_Master);
    (a train revisiting a station is NOT included: the original code crashes on it, see docs/OPEN_ISSUES.md, Known limits);
  * multi-day and single-day trains, a train crossing midnight, crew / loco / reversal flags;
  * a non-numeric train number in Train_Master, as in the real file (forces a text column).

Run:  python tests/fixtures/make_tiny_data.py
"""
import os

import pandas as pd

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tiny_data")

LENGTH = {"HWH-B": 12.5, "B-C": 6.0, "C-D": 7.5, "B-D": 13.5, "D-E": 14.0, "E-F": 9.0, "F-CSMT": 11.0, "D-X": 5.0}
SUPER = {"B-C": "B-D", "C-D": "B-D"}
STATION_LINES = {"HWH": 4, "B": 3, "C": 1, "D": 4, "E": 3, "F": 3, "CSMT": 3, "X": 2}
GAP_BLOCK_LINES = {"E-F": (1, 3)}          # block lines numbered 1 and 3 with MANNUMBLINES = 2


def rev(block):
    return "-".join(block.split("-")[::-1])


def length(block):
    return LENGTH.get(block, LENGTH.get(rev(block)))


def super_of(block):
    if block in SUPER:
        return SUPER[block]
    if rev(block) in SUPER:
        return rev(SUPER[rev(block)])
    return block


def block_lines(block):
    canon = block if block in LENGTH else rev(block)
    return GAP_BLOCK_LINES.get(canon, (1, 2))


def connection_rows():
    rows = []
    physical = [b for b in LENGTH if b not in SUPER]          # sub blocks get no rows of their own
    for blk in physical + [rev(b) for b in physical]:
        a, b = blk.split("-")
        bl = block_lines(blk)
        for station in (a, b):
            if station == "CSMT" and blk == "F-CSMT":
                continue                                      # no arrival rule: the fallback case
            n = STATION_LINES[station] + (1 if station == "CSMT" else 0)   # CSMT names a 4th line
            for sl in range(1, n + 1):
                rows.append((station, sl, blk, bl[0] if sl % 2 else bl[1]))
                if sl == 1:
                    rows.append((station, sl, blk, bl[1]))
    return pd.DataFrame(rows, columns=["MAVSTTNCODE", "MANSTTNLINENUMB", "MAVBLCKSCTN", "MANBSLINENUMB"])


def blocksctn_rows():
    rows = []
    for blk in list(LENGTH) + [rev(b) for b in LENGTH]:
        n = 0 if super_of(blk) != blk else 2
        rows.append((blk, length(blk), n, "AB"))
    return pd.DataFrame(rows, columns=["MAVBLCKSCTN", "MANINTRDIST", "MANNUMBLINES", "MAVSGNLTYPE"])


def blocksctn_line_rows():
    rows = []
    for blk in list(LENGTH) + [rev(b) for b in LENGTH]:
        if super_of(blk) != blk:
            continue
        for seq in block_lines(blk):
            rows.append((blk, seq, str(seq), length(blk)))
    return pd.DataFrame(rows, columns=["MAVBLCKSCTN", "MANSEQNUMB", "MAVLINENUMB", "MANLINELENGTH"])


def station_line_rows():
    rows = []
    for st, n in STATION_LINES.items():
        for seq in range(1, n + 1):
            rows.append((st, seq, str(seq), "Y" if seq <= 2 else "N"))
    return pd.DataFrame(rows, columns=["MAVSTTNCODE", "MANSEQNUMB", "MAVLINENUMB", "MACPLATFORM"])


# (number, route, start time of day in s, days "Mon..Sun", type, stops {station: dwell}, flags {station: column})
TRAINS = [
    (12261, ["HWH", "B", "C", "D", "E", "F", "CSMT"], 6 * 3600, "1,1,1,1,1,1,1", "SUF", {"D": 300}, {"D": "MACCREWCHNG"}),
    (12262, ["CSMT", "F", "E", "D", "C", "B", "HWH"], 6 * 3600 + 1800, "1,1,1,1,1,1,1", "SUF", {"D": 300}, {}),
    (12301, ["HWH", "B", "C", "D", "E"], 6 * 3600 + 300, "1,0,1,0,1,0,0", "PAS", {"B": 120, "C": 60, "D": 120}, {}),
    (12302, ["E", "D", "C", "B", "HWH"], 7 * 3600, "0,1,0,1,0,1,0", "PAS", {"D": 120, "B": 120}, {"HWH": "MACRVSLSTTN"}),
    (22105, ["B", "C", "D", "E", "F", "CSMT"], 6 * 3600 + 600, "1,1,1,1,1,1,1", "MEX", {"E": 120}, {}),
    (22106, ["CSMT", "F", "E", "D", "C", "B"], 6 * 3600 + 900, "1,1,1,1,1,1,1", "MEX", {"F": 60}, {}),
    (12507, ["HWH", "B", "C", "D", "X"], 6 * 3600 + 120, "1,1,1,1,1,1,1", "PAS", {"D": 180}, {}),
    (12508, ["X", "D", "C", "B", "HWH"], 6 * 3600 + 2400, "1,1,1,1,1,1,1", "PAS", {}, {}),
    (13009, ["D", "E", "F", "CSMT"], 6 * 3600 + 1200, "1,1,1,1,1,0,0", "EXP", {"E": 60}, {"D": "MACLOCOCHANGE"}),
    (12813, ["HWH", "B", "C", "D"], 23 * 3600 + 2400, "0,0,0,0,0,0,1", "EXP", {}, {}),
    (31001, ["HWH", "B", "C", "D"], 6 * 3600 + 60, "1,1,1,1,1,1,1", "EMU", {}, {}),        # filtered: starts with 3
    (12711, ["B", "C", "D"], 9 * 3600, None, "PAS", {}, {}),                                 # not in Train_Master
]


def schedule_rows():
    rows = []
    for number, route, t0, _, _, stops, flags in TRAINS:
        t, cum = t0, 0.0
        for i, st in enumerate(route):
            last = i == len(route) - 1
            dwell = 0 if last else stops.get(st, 0)
            arr, dep = t, t + dwell
            blk = None if last else f"{st}-{route[i + 1]}"
            row = {"MAVTRAINNUMBER": number, "MANSEQNUMBER": i + 1, "MAVSTTNCODE": st,
                   "MAVBLCKSCTN": blk, "MAVCOABLCKSCTN": None if last else super_of(blk),
                   "MANWTTARVL": arr, "MANWTTDPRT": dep, "MANWTTDAYOFRUN": arr // 86400 + 1,
                   "MANSTPGTIME": dwell, "MANCSTPGTIME": dwell,
                   "MACRVSLSTTN": "Y" if flags.get(st) == "MACRVSLSTTN" else "N",
                   "MACCREWCHNG": "Y" if flags.get(st) == "MACCREWCHNG" else "N",
                   "MACLOCOCHANGE": "Y" if flags.get(st) == "MACLOCOCHANGE" else "N",
                   "MANCUMDISTANCE": round(cum, 2), "MAVSTTNLINE": "1" if dwell else None}
            if last:
                #CRIS writes 0 (not blank) in the last row; a blank would turn the column into floats
                row.update({"MANWTTNEXTARVL": 0, "MANRUNTIME": 0, "MANACCTIME": 0, "MANDECTIME": 0,
                            "MANTRFCALWC": 0, "MANENGGALWC": 0, "MANCONSTRAINTTIME": 0,
                            "MANINTRDIST": 0.0, "MANMAXSPEED": 0, "MAVBLCKSCTNLINE": None})
            else:
                L = length(blk)
                run = int(L * 50)
                allow = int(L * 480 / 100)
                acc = 30 if dwell else 0
                dec = 30 if stops.get(route[i + 1]) else 0
                constraint = 60 if blk in ("D-E", "E-D") else 0
                block_time = run + acc + dec + 2 * allow + constraint
                row.update({"MANWTTNEXTARVL": dep + block_time, "MANRUNTIME": run, "MANACCTIME": acc,
                            "MANDECTIME": dec, "MANTRFCALWC": allow, "MANENGGALWC": allow,
                            "MANCONSTRAINTTIME": constraint, "MANINTRDIST": L, "MANMAXSPEED": 110,
                            "MAVBLCKSCTNLINE": None})
                t = dep + block_time
                cum += L
            rows.append(row)
    return pd.DataFrame(rows)


def train_master_rows():
    rows = [(str(n), days, typ, None) for n, _, _, days, typ, _, _ in TRAINS if days is not None]
    rows.append(("0A123", "1,1,1,1,1,1,1", "PAS", None))      # non-numeric number, as in the real file
    df = pd.DataFrame(rows, columns=["MAVTRAINNUMBER", "MAVDAYSOFSRVC", "MAVTRAINTYPE", "MANDISTANCE"])
    return df


def main():
    os.makedirs(OUT, exist_ok=True)
    schedule_rows().to_csv(os.path.join(OUT, "Train_Schedule_Visualisation_4.csv"), index=False)
    train_master_rows().to_csv(os.path.join(OUT, "Train_Master.csv"), index=False)
    station_line_rows().to_csv(os.path.join(OUT, "Station_Line.csv"), index=False)
    connection_rows().to_csv(os.path.join(OUT, "Line_Connections_4.csv"), index=False)
    blocksctn_rows().to_csv(os.path.join(OUT, "Blocksctn.csv"), index=False)
    blocksctn_line_rows().to_csv(os.path.join(OUT, "Blocksctn_Line.csv"), index=False)
    print(f"wrote tiny data set to {OUT}")


if __name__ == "__main__":
    main()
