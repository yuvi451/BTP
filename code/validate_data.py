"""
Validate the raw CRIS data and its working timetable (WTT) for internal consistency, before trusting any solve.

Reads the six CSVs from data/ (config.py; BTP_DATA_DIR overrides) and re-checks the WTT in
Train_Schedule_Visualisation_4.csv against itself and against the infrastructure files (Station_Line,
Line_Connections_4, Blocksctn, Blocksctn_Line, Train_Master). Every problem becomes one row, with its reason, in
    output/results/data_validation_<time>_issues.csv    one row per problem (train, row in route, station, block, ...)
    output/results/data_validation_<time>_summary.csv   how many of each check, with one example reason
Only counts are printed. Nothing is written to data/.

Severity
    ERROR  the data contradicts itself or the infrastructure (e.g. a block code that does not join the two stations
           it sits between, a run faster than its minimum running time, more trains at once than lines exist)
    MODEL  the data is consistent, but the original model would mishandle it or could not reproduce the WTT
           (e.g. a line number above the line count the model protects, a run below the model's own allowances)
    INFO   worth knowing, not wrong (unknown flag codes, routes that continue beyond the file, trains filtered out)

How the files refer to lines (established on this data, see 04_RUNNING_THE_CODE.md):
    a station line NUMBER is Station_Line.MANSEQNUMB, its NAME is Station_Line.MAVLINENUMB;
    a block line NUMBER is Blocksctn_Line.MANSEQNUMB, its NAME is Blocksctn_Line.MAVLINENUMB;
    Line_Connections uses the numbers; the schedule books lines by NAME (MAVSTTNLINE, MAVBLCKSCTNLINE).

Checks
    Train_Master   days-of-service format, duplicates, schedule trains missing from it
    Blocksctn      length / line count blank or invalid, conflicting between the two directions, vs Blocksctn_Line
    Station_Line   line numbers invalid, duplicated, or not numbered 1..N (the model only protects 1..N),
                   duplicated line names
    Line_Conn.     station/block unknown, station not an end of the block, station line unknown or above N,
                   block line unknown or above MANNUMBLINES
    Schedule rows  block code vs the two stations around it, missing blocks, repeated stations / blocks,
                   super block missing / conflicting / unknown, times missing or going backwards,
                   next-arrival field vs next row, dwell == MANSTPGTIME, dwell vs MANCSTPGTIME and the model's
                   flagged minima, run == MANRUNTIME + acc + dec + traffic + engineering + constraint time,
                   run vs MANRUNTIME and vs the model's own allowance rule, the model's 4 h node cap,
                   cumulative distance vs block length, route length vs Train_Master MANDISTANCE, unknown flag codes
    Booked lines   (MAVSTTNLINE / MAVBLCKSCTNLINE by default) the named line exists, the booked (station line,
                   block line) pairs are allowed connections, and no two trains hold one line at the same time
    Line chain     per train, an allowed (line, line) pair at every station/block step and a complete chain of
                   them over the whole route, read the way the model reads Line_Connections
    Capacity       on the repeating week (running days from Train_Master): more trains at once in a block than its
                   lines (both directions together, and per direction against the lines Line_Connections lets that
                   direction use), or standing at a station than its lines. Automatic-block (MAVSGNLTYPE = AT)
                   sections are skipped (several trains per line is normal there); OTO sections hold one train.
                   Pass-through trains (zero dwell) are not counted at stations.

Usage (from inside code/, like the other scripts):
    python3 validate_data.py
    python3 validate_data.py --no-booked-lines
    python3 validate_data.py --station-line-col <column> --block-line-col <column>
    python3 validate_data.py --length-tol 0.05        # relative tolerance for length comparisons (default 0.02)
"""
import argparse
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime

import pandas as pd

from config import (DATA_DIR, TRAIN_SCHEDULE_PATH, TRAIN_MASTER_PATH, STATION_LINE_PATH, LINE_CONNECTIONS_PATH,
                    BLOCK_SECTION_PATH, BLOCK_SECTION_LINE_PATH, RESULTS_DIR)
from check_rules import allowed_pairs, needs_fallback
from check_timetable import canonical

WEEK, DAY = 604800, 86400
NODE_CAP = 14400                      # the model's Duration domain: no station or block visit can last longer
FLAG_MIN = {"MACRVSLSTTN": 300, "MACCREWCHNG": 600, "MACLOCOCHANGE": 1200}   # the model's minima for 'Y'
RUN_PARTS = ["MANACCTIME", "MANDECTIME", "MANTRFCALWC", "MANENGGALWC", "MANCONSTRAINTTIME"]
COLUMNS = ["severity", "check", "train", "row_in_route", "station", "block", "line", "value", "expected", "reason"]

issues = []
LENGTH_TOL = 0.02


def add(severity, check, reason, train=None, row=None, station=None, block=None, line=None, value=None,
        expected=None):
    issues.append({"severity": severity, "check": check, "train": train, "row_in_route": row, "station": station,
                   "block": block, "line": line, "value": value, "expected": expected, "reason": reason})


def num(x):
    """float, or None for blank / unparseable."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def is_int(v):
    return v is not None and v == int(v)


def key(x):
    """Text form of a code exactly as written (train numbers keep their leading zeros)."""
    return str(x).strip()


def blank(x):
    return x is None or (isinstance(x, float) and x != x) or str(x).strip() == ""


def reverse(block):
    return "-".join(str(block).split("-")[::-1])


def differ(a, b):
    return abs(a - b) > max(0.05, LENGTH_TOL * max(abs(a), abs(b)))


def clock(sec):
    sec = int(sec)
    return f"day {sec // DAY} {sec % DAY // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _decode_errors(raw):
    """Every UnicodeDecodeError in raw bytes, by decoding past each one."""
    pos = 0
    while pos < len(raw):
        try:
            raw[pos:].decode("utf-8")
            return
        except UnicodeDecodeError as e:
            yield UnicodeDecodeError(e.encoding, raw, pos + e.start, pos + e.end, e.reason)
            pos += e.end


def read(path, name, required):
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        raw.decode("utf-8")
        df = pd.read_csv(path, low_memory=False)
    except UnicodeDecodeError:
        bad_lines = sorted({raw.count(b"\n", 0, e.start) + 1 for e in _decode_errors(raw)})
        add("ERROR", "file_encoding", f"{name} is not valid UTF-8 ({len(bad_lines)} lines with undecodable bytes, e.g. "
            f"Windows-1252 dashes); pandas' default read, used by filtering_trains.py and the model, crashes on it. "
            f"Read here with those bytes replaced", value=f"file lines {bad_lines[:50]}", expected="UTF-8")
        df = pd.read_csv(path, low_memory=False, encoding_errors="replace")
    missing = [c for c in required if c not in df.columns]
    if missing:
        sys.exit(f"{name} is missing columns {missing}; columns present: {list(df.columns)}")
    return df


# ---------------------------------------------------------------- Train_Master
def check_train_master(tm):
    days = {}
    dist = {}
    has_dist = "MANDISTANCE" in tm.columns
    for i, (number, flags) in enumerate(zip(tm["MAVTRAINNUMBER"], tm["MAVDAYSOFSRVC"])):
        t = key(number)
        parts = [p.strip() for p in str(flags).split(",")]
        if len(parts) < 7 or any(p not in ("0", "1") for p in parts[:7]):
            add("ERROR", "master_days_format", "MAVDAYSOFSRVC is not seven comma-separated 0/1 flags; the model "
                "crashes on it or misreads the running days", train=t, value=flags, expected="e.g. 1,0,1,0,1,0,1")
            continue
        d = [k for k, p in enumerate(parts[:7]) if p == "1"]
        if not d:
            add("ERROR", "master_no_days", "the train runs on no day of the week", train=t, value=flags)
        if t in days and days[t] != d:
            add("ERROR", "master_duplicate", "the train is in Train_Master more than once with different running "
                "days; the model takes the first row", train=t, value=flags)
        days.setdefault(t, d)
        if has_dist:
            dist.setdefault(t, num(tm["MANDISTANCE"].iloc[i]))
    return days, dist


# ---------------------------------------------------------------- Blocksctn / Blocksctn_Line
def check_blocks(bs, bsl):
    length, lines, signal = {}, {}, {}
    for b, g in bs.groupby("MAVBLCKSCTN", sort=False):
        ds = {v for v in map(num, g["MANINTRDIST"]) if v is not None}
        ns = {v for v in map(num, g["MANNUMBLINES"]) if v is not None}
        if len(ds) > 1:
            add("ERROR", "block_length_conflict", "Blocksctn gives this block different lengths in different rows; "
                "the model uses the first", block=b, value=sorted(ds))
        if len(ns) > 1:
            add("ERROR", "block_lines_conflict", "Blocksctn gives this block different line counts in different rows; "
                "the model uses the first", block=b, value=sorted(ns))
        d0, n0 = num(g["MANINTRDIST"].iloc[0]), num(g["MANNUMBLINES"].iloc[0])
        if d0 is None or d0 <= 0:
            add("ERROR", "block_length_invalid", "MANINTRDIST is blank or <= 0 (blank crashes the model's allowance "
                "calculation, 0 gives the block no allowance)", block=b, value=g["MANINTRDIST"].iloc[0])
        if not (is_int(n0) and n0 >= 1):
            add("ERROR", "block_lines_invalid", "MANNUMBLINES is blank, fractional or < 1: the block has no line the "
                "model can protect", block=b, value=g["MANNUMBLINES"].iloc[0])
        length[b] = d0 if d0 is not None and d0 > 0 else None
        lines[b] = int(n0) if is_int(n0) and n0 >= 1 else None
        if "MAVSGNLTYPE" in g.columns:
            signal[b] = key(g["MAVSGNLTYPE"].iloc[0]) if not blank(g["MAVSGNLTYPE"].iloc[0]) else None

    for b in lines:
        r = reverse(b)
        if r in lines and b < r:
            if lines[b] is not None and lines[r] is not None and lines[b] != lines[r]:
                add("ERROR", "block_directions_lines", f"{b} and {r} are the same physical track (the model treats them "
                    f"as one resource) but have different line counts", block=b, value=lines[b], expected=lines[r])
            if length[b] and length[r] and differ(length[b], length[r]):
                add("ERROR", "block_directions_length", f"{b} and {r} are the same physical track but have different "
                    f"lengths", block=b, value=length[b], expected=length[r])

    alt, names = {}, {}
    seq = "MANSEQNUMB" if "MANSEQNUMB" in bsl.columns else None
    for b, g in bsl.groupby("MAVBLCKSCTN", sort=False):
        alt[b] = num(g["MANLINELENGTH"].iloc[0])
        line_lengths = {v for v in map(num, g["MANLINELENGTH"]) if v is not None}
        if length.get(b) and line_lengths and all(differ(v, length[b]) for v in line_lengths):
            add("ERROR", "block_length_files_disagree", "no line length in Blocksctn_Line matches MANINTRDIST in "
                "Blocksctn", block=b, value=sorted(line_lengths), expected=length[b])
        if not seq:
            continue
        got = sorted({int(v) for v in map(num, g[seq]) if is_int(v)})
        n = lines.get(b)
        if n is not None and got:
            if len(got) != n:
                add("ERROR", "block_line_rows_vs_count", f"Blocksctn_Line lists {len(got)} lines but Blocksctn says "
                    f"MANNUMBLINES = {n}", block=b, line=got, expected=n)
            outside = [x for x in got if not 1 <= x <= n]
            if outside:
                add("MODEL", "block_line_numbering", f"Blocksctn_Line numbers lines outside 1..{n}; the model only "
                    f"protects 1..MANNUMBLINES, so these can be double-booked", block=b, line=outside)
        if "MAVLINENUMB" in g.columns:
            names[b] = {key(nm): int(num(sq)) for nm, sq in zip(g["MAVLINENUMB"], g[seq])
                        if not blank(nm) and is_int(num(sq))}

    def model_length(block):
        """Exactly as data_preprocessing: Blocksctn first row, else Blocksctn_Line first row, else 0."""
        if block in length:
            return length[block] or 0.0
        return alt.get(block) or 0.0
    return lines, length, model_length, signal, names


def block_capacity(lines, signal, b):
    """Lines of the physical track (either direction's code), 1 for one-train-only sections, None = not checked."""
    codes = (b, reverse(b))
    if any(signal.get(c) == "AT" for c in codes):
        return None
    if any(signal.get(c) == "OTO" for c in codes):
        return 1
    vals = [lines[c] for c in codes if lines.get(c)]
    return max(vals) if vals else None


# ---------------------------------------------------------------- Station_Line
def check_station_lines(sl):
    lines, count, platforms, names = {}, {}, {}, {}
    seq = "MANSEQNUMB" if "MANSEQNUMB" in sl.columns else "MAVLINENUMB"
    plat = "MACPLATFORM" if "MACPLATFORM" in sl.columns else None
    odd = Counter()
    for s, g in sl.groupby("MAVSTTNCODE", sort=False):
        good = []
        for r in g[seq]:
            v = num(r)
            if is_int(v) and v >= 1:
                good.append(int(v))
            else:
                add("ERROR", "station_line_invalid", f"{seq} (the line number) is blank, fractional or < 1",
                    station=s, value=r)
        if len(set(good)) != len(good):
            add("ERROR", "station_line_duplicate", f"the same line number ({seq}) is listed more than once",
                station=s, line=sorted(x for x, c in Counter(good).items() if c > 1))
        n = g["MAVLINENUMB"].nunique()          # what the model uses as the line count
        got = sorted(set(good))
        above = [x for x in got if x > n]
        missing = [x for x in range(1, n + 1) if x not in got]
        if above or missing:
            add("MODEL", "station_line_numbering", f"lines are not numbered 1..N (N = {n} distinct MAVLINENUMB). The "
                f"model protects only lines 1..N: lines {above} can be double-booked, lines {missing} do not exist",
                station=s, line=got, expected=f"1..{n}")
        lines[s], count[s] = set(got), n
        if seq != "MAVLINENUMB":
            nm = [key(x) for x in g["MAVLINENUMB"] if not blank(x)]
            if len(set(nm)) != len(nm):
                add("ERROR", "station_line_name_duplicate", "the same line name (MAVLINENUMB) is used for two lines: a "
                    "booked line name in the schedule cannot be resolved", station=s,
                    line=sorted(x for x, c in Counter(nm).items() if c > 1))
            names[s] = {key(a): int(num(b)) for a, b in zip(g["MAVLINENUMB"], g[seq])
                        if not blank(a) and is_int(num(b))}
        if plat:
            for v in g[plat]:
                if not blank(v) and key(v) not in ("Y", "N"):
                    odd[key(v)] += 1
            platforms[s] = int((g[plat].astype(str).str.strip() == "Y").sum())
    for v, c in odd.items():
        add("INFO", "platform_flag_code", f"MACPLATFORM has a value other than Y/N/blank in {c} rows", value=v)
    return lines, count, platforms, names


# ---------------------------------------------------------------- Line_Connections
def check_connections(lc, st_lines, st_count, blk_lines, blk_names):
    pairs, blines = defaultdict(set), defaultdict(set)
    cols = ["MAVSTTNCODE", "MAVBLCKSCTN", "MANSTTNLINENUMB", "MANBSLINENUMB"]
    dups = int(lc.duplicated(cols).sum())
    if dups:
        add("INFO", "connection_duplicate_rows", f"{dups} rows of Line_Connections are exact duplicates")
    for s, b, x, y in lc[cols].drop_duplicates().itertuples(index=False):
        xv, yv = num(x), num(y)
        if blank(s) or blank(b) or not is_int(xv) or not is_int(yv):
            add("ERROR", "connection_blank", "a Line_Connections row has a blank or non-integer field (the model and "
                "checkers ignore it)", station=s, block=b, value=f"station line {x}, block line {y}")
            continue
        xv, yv = int(xv), int(yv)
        pairs[(s, b)].add((xv, yv))
        blines[b].add(yv)
        if s not in str(b).split("-"):
            add("ERROR", "connection_station_not_on_block", "the station is not an end of the block it connects to",
                station=s, block=b)
        if s not in st_lines:
            add("ERROR", "connection_unknown_station", "the station is not in Station_Line", station=s, block=b)
        elif xv not in st_lines[s]:
            add("ERROR", "connection_station_line_unknown", "the station line is not a line number (MANSEQNUMB) of "
                "this station in Station_Line", station=s, block=b, line=xv, expected=sorted(st_lines[s]))
        elif xv > st_count[s]:
            add("MODEL", "connection_station_line_unprotected", f"station line {xv} is above the station's line count "
                f"{st_count[s]}; the model's no-overlap never covers it", station=s, block=b, line=xv)
        if b not in blk_lines:
            add("ERROR", "connection_unknown_block", "the block is not in Blocksctn", station=s, block=b, line=yv)
        elif blk_lines[b] is not None and not 1 <= yv <= blk_lines[b]:
            add("MODEL", "connection_block_line_unprotected", f"block line {yv} is outside 1..MANNUMBLINES "
                f"({blk_lines[b]}); the model's no-overlap never covers it (the cause of 22 of the 24 conflicts "
                f"in the full-corridor run)", station=s, block=b, line=yv, expected=f"1..{blk_lines[b]}")
        elif b in blk_names and blk_names[b] and yv not in blk_names[b].values():
            add("ERROR", "connection_block_line_unknown", "the block line is not a line number (MANSEQNUMB) of this "
                "block in Blocksctn_Line", station=s, block=b, line=yv, expected=sorted(blk_names[b].values()))
    return ({k: sorted(v) for k, v in pairs.items()}, {k: sorted(v) for k, v in blines.items()})


# ---------------------------------------------------------------- the schedule (the WTT itself)
def check_super_blocks(sched, blk_lines, corridor=None):
    rows = sched.dropna(subset=["MAVBLCKSCTN"])
    if corridor is not None:            # blocks leading out of the corridor are not part of it
        rows = rows[rows["MAVBLCKSCTN"].map(lambda b: set(str(b).split("-")) <= corridor)]
    n_super = rows.groupby("MAVBLCKSCTN")["MAVCOABLCKSCTN"].nunique()
    for b in n_super[n_super > 1].index:
        add("ERROR", "super_block_conflict", "different rows give this block different super blocks "
            "(MAVCOABLCKSCTN); the model uses the first it meets", block=b,
            value=sorted(rows.loc[rows["MAVBLCKSCTN"] == b, "MAVCOABLCKSCTN"].dropna().astype(str).unique()))
    first = rows.drop_duplicates("MAVBLCKSCTN")
    super_of = dict(zip(first["MAVBLCKSCTN"], first["MAVCOABLCKSCTN"]))
    for b, sup in super_of.items():
        if blank(sup):
            add("ERROR", "super_block_missing", "MAVCOABLCKSCTN is blank; the model crashes on it", block=b)
        elif sup not in blk_lines:
            add("MODEL", "super_block_not_in_blocksctn", "the super block is not in Blocksctn, so the model has no "
                "line count for it and crashes building the no-overlap rule", block=b, value=sup)
        if b not in blk_lines:
            add("MODEL", "block_not_in_blocksctn", "the block is not in Blocksctn; the model takes its length from "
                "Blocksctn_Line or uses 0 (no allowance)", block=b)
    return {b: s for b, s in super_of.items() if not blank(s)}


def resolve(value, names):
    """A booked line NAME (as the schedule writes it) -> its line number; None if it does not resolve."""
    return names.get(key(value)) if names else None


def check_trains(sched, tm_days, tm_dist, blk_lines, blk_length, model_length, st_lines, st_count, platforms,
                 st_names, blk_names, super_of, pairs, blines, station_line_col, block_line_col, corridor=None):
    occ_block, occ_dir, occ_station, occ_line = (defaultdict(list) for _ in range(4))
    odd_flags = Counter()
    no_lines, stops_no_platform = Counter(), Counter()
    unbooked = Counter()
    memo = {}
    parts_present = all(c in sched.columns for c in RUN_PARTS)
    has_stpg = "MANSTPGTIME" in sched.columns
    has_intr = "MANINTRDIST" in sched.columns

    for number, g in sched.groupby("MAVTRAINNUMBER", sort=False):
        t = key(number)
        v = num(number)
        if not is_int(v):
            add("MODEL", "train_number_alphanumeric", "the train number is not purely numeric; filtering_trains.py "
                "fails on it (train <= 99999 on a string) and silently drops the train", train=t)
        elif str(int(v))[0] in "349" or v > 99999:
            add("INFO", "train_filtered_out", "filtering_trains.py drops every train whose number starts with 3, 4 "
                "or 9 or is above 99999: the model never schedules it", train=t)
        days = tm_days.get(t)
        if days is None:
            add("ERROR", "train_not_in_master", "the train is not in Train_Master (or its row is unreadable); the "
                "model silently drops it", train=t)

        sts = g["MAVSTTNCODE"].tolist()
        blk = g["MAVBLCKSCTN"].tolist()
        arr = [num(x) for x in g["MANWTTARVL"]]
        dep = [num(x) for x in g["MANWTTDPRT"]]
        nxt = [num(x) for x in g["MANWTTNEXTARVL"]]
        run = [num(x) for x in g["MANRUNTIME"]]
        stop = [num(x) for x in g["MANCSTPGTIME"]]
        stpg = [num(x) for x in g["MANSTPGTIME"]] if has_stpg else None
        cum = [num(x) for x in g["MANCUMDISTANCE"]]
        intr = [num(x) for x in g["MANINTRDIST"]] if has_intr else None
        parts = [[num(x) for x in g[c]] for c in RUN_PARTS] if parts_present else None
        flags = {c: g[c].tolist() for c in FLAG_MIN}
        sline = g[station_line_col].tolist() if station_line_col else None
        bline = g[block_line_col].tolist() if block_line_col else None
        n = len(sts)

        if n < 2:
            add("MODEL", "train_single_row", "the train has one row: no block, nothing to schedule", train=t)
        repeated = sorted({s for s, c in Counter(sts).items() if c > 1})
        if repeated:
            add("MODEL", "station_revisited", "the route visits a station more than once; filtering_trains.py drops "
                "the train from every model where the repeat falls, and the model keys nodes by station name",
                train=t, station=repeated)
        named = [b for b in blk if not blank(b)]
        repeated_b = sorted({b for b, c in Counter(named).items() if c > 1})
        if repeated_b:
            add("MODEL", "block_repeated", "the route uses a block more than once; the model's unique() collapses "
                "it and every later block is paired with the wrong station", train=t, block=repeated_b)
        if corridor is None and intr is not None and t in tm_dist and tm_dist[t] is not None:
            total = sum(x for x in intr[:-1] if x is not None)
            if differ(total, tm_dist[t]):
                add("ERROR", "route_length_vs_master", "the sum of MANINTRDIST along the route differs from "
                    "Train_Master MANDISTANCE", train=t, value=round(total, 2), expected=tm_dist[t])

        # --- booked station lines, resolved from their names to line numbers (None = not booked / unknown)
        lines_here = [None] * n
        for i in range(n if sline is not None else 0):
            s = sts[i]
            if blank(sline[i]):
                unbooked["station"] += 1
                continue
            lines_here[i] = resolve(sline[i], st_names.get(s))
            if lines_here[i] is None:
                add("ERROR", "wtt_station_line_unknown", f"the booked station line ({station_line_col}) is not a line "
                    f"name (MAVLINENUMB) of this station in Station_Line", train=t, row=f"{i + 1}/{n}", station=s,
                    value=sline[i], expected=sorted(st_names.get(s, {})))
            elif s in st_count and lines_here[i] > st_count[s]:
                add("MODEL", "wtt_station_line_unprotected", "the booked station line is above the line count the "
                    "model protects", train=t, row=f"{i + 1}/{n}", station=s, line=lines_here[i],
                    expected=f"1..{st_count[s]}")

        counter = 0.0
        for i in range(n):
            s, row = sts[i], f"{i + 1}/{n}"
            where = "origin" if i == 0 else "terminus" if i == n - 1 else "intermediate"
            if s not in st_lines:
                no_lines[s] += 1
            for c in FLAG_MIN:
                fv = flags[c][i]
                if not blank(fv) and key(fv) not in ("Y", "N"):
                    odd_flags[(c, key(fv))] += 1

            # --- times at the station
            a, d = arr[i], dep[i]
            if a is None or d is None:
                add("ERROR", "time_missing", f"arrival or departure is blank ({where})", train=t, row=row, station=s,
                    value=f"arrival {a}, departure {d}")
            else:
                dwell = d - a
                if dwell < 0:
                    add("ERROR", "dwell_negative", f"departure before arrival ({where})", train=t, row=row,
                        station=s, value=dwell)
                elif stop[i] is None or stop[i] < 0:
                    add("ERROR", "stop_time_invalid", "MANCSTPGTIME is blank or negative (blank crashes the model)",
                        train=t, row=row, station=s, value=g["MANCSTPGTIME"].iloc[i])
                else:
                    if stpg is not None and stpg[i] is not None and dwell != stpg[i]:
                        add("ERROR", "dwell_vs_stopping_time", f"WTT dwell (departure - arrival) differs from "
                            f"MANSTPGTIME ({where})", train=t, row=row, station=s, value=dwell, expected=stpg[i])
                    need = stop[i]
                    for c, m in FLAG_MIN.items():
                        if key(flags[c][i]) == "Y":
                            need = max(need, m)
                    if dwell < stop[i]:
                        add("ERROR", "dwell_below_booked", f"WTT dwell is shorter than the booked stopping time "
                            f"MANCSTPGTIME ({where})", train=t, row=row, station=s, value=dwell, expected=stop[i])
                    elif dwell < need:
                        add("MODEL", "dwell_below_model_minimum", f"WTT dwell meets MANCSTPGTIME but not the model's "
                            f"minimum for flagged stops (reversal 300 / crew 600 / loco 1200 s) ({where}); the "
                            f"model cannot reproduce the WTT here", train=t, row=row, station=s, value=dwell,
                            expected=need)
                    if max(dwell, need) > NODE_CAP:
                        add("MODEL", "node_too_long", f"the stop lasts more than {NODE_CAP} s, the model's limit for "
                            f"one node: the model is infeasible for this train", train=t, row=row, station=s,
                            value=max(dwell, need))
                    if stop[i] > 0 and platforms and platforms.get(s, 1) == 0:
                        stops_no_platform[s] += 1
                if days and dwell > 0:
                    occ_station[s].append((a, d, t, days))
                    if lines_here[i] is not None:
                        occ_line[(s, lines_here[i])].append((a, d, t, days))

            if i == n - 1:
                if not blank(blk[i]):
                    add("INFO", "route_continues", "the last row has a block: the route continues beyond this file "
                        "(the model drops that block)", train=t, row=row, station=s, block=blk[i])
                continue

            # --- the block to the next station
            b, s2 = blk[i], sts[i + 1]
            if blank(b):
                add("ERROR", "block_missing", "no block between this station and the next; the model's block list "
                    "shifts by one from here", train=t, row=row, station=s, expected=f"{s}-{s2}")
                continue
            ends = str(b).split("-")
            if corridor is not None and len(ends) == 2 and ends[0] == s and ends[1] not in corridor:
                add("INFO", "route_leaves_corridor", "the train leaves the corridor here and comes back at the next "
                    "row's station; the stretch outside is not checked (the model sees the same gap)", train=t,
                    row=row, station=s, block=b, expected=f"{s}-{s2}")
                continue
            if len(ends) != 2:
                add("ERROR", "block_code_format", "the block code is not 'STATION-STATION'", train=t, row=row,
                    station=s, block=b)
            elif ends != [s, s2]:
                add("ERROR", "block_station_mismatch", "the block code does not join this station to the next one in "
                    "the route", train=t, row=row, station=s, block=b, expected=f"{s}-{s2}")

            length = model_length(b)
            allowance = int(length * 480 / 100)
            counter += length
            if counter >= 25:
                allowance = 60
                counter -= 25

            a2 = arr[i + 1]
            if nxt[i] is None:
                add("ERROR", "next_arrival_missing", "MANWTTNEXTARVL is blank", train=t, row=row, station=s, block=b)
            elif a2 is not None and nxt[i] != a2:
                add("ERROR", "next_arrival_mismatch", "MANWTTNEXTARVL differs from the next row's arrival "
                    "(the model's preprocessing uses MANWTTNEXTARVL - MANWTTDPRT)", train=t, row=row, station=s,
                    block=b, value=nxt[i], expected=a2)
            if d is not None and a2 is not None:
                wtt_run = a2 - d
                if wtt_run < 0:
                    add("ERROR", "time_backwards", "the next station is reached before this one is left", train=t,
                        row=row, station=s, block=b, value=wtt_run)
                if run[i] is None or run[i] <= 0:
                    add("ERROR", "runtime_invalid", "MANRUNTIME is blank or <= 0", train=t, row=row, station=s,
                        block=b, value=g["MANRUNTIME"].iloc[i])
                else:
                    booked = None
                    if parts is not None:
                        booked = run[i] + sum(p[i] or 0 for p in parts)
                        if wtt_run != booked:
                            add("ERROR", "run_vs_components", "the WTT run (next arrival - departure) differs from "
                                "MANRUNTIME + MANACCTIME + MANDECTIME + MANTRFCALWC + MANENGGALWC + "
                                "MANCONSTRAINTTIME", train=t, row=row, station=s, block=b, value=wtt_run,
                                expected=booked)
                    if wtt_run < run[i]:
                        add("ERROR", "run_below_minimum", "the WTT runs this block faster than its minimum running "
                            "time MANRUNTIME", train=t, row=row, station=s, block=b, value=wtt_run, expected=run[i])
                    elif wtt_run < run[i] + 2 * allowance:
                        add("MODEL", "run_below_model_minimum", f"the model requires MANRUNTIME + 2 x {allowance} s "
                            f"(its own 4.8 s/km or 60 s rule) instead of the recorded acc/dec/traffic/engineering/"
                            f"constraint times, which is more than the WTT books: the model cannot reproduce the WTT "
                            f"here", train=t, row=row, station=s, block=b, value=wtt_run,
                            expected=run[i] + 2 * allowance)
                if wtt_run > NODE_CAP:
                    add("MODEL", "node_too_long", f"the run lasts more than {NODE_CAP} s, the model's limit for one "
                        f"node: the model is infeasible for this train", train=t, row=row, station=s, block=b,
                        value=wtt_run)
                if days and wtt_run > 0:
                    occ_block[canonical(str(b))].append((d, a2, t, days))
                    occ_dir[str(b)].append((d, a2, t, days))

            if cum[i] is not None and cum[i + 1] is not None:
                step = cum[i + 1] - cum[i]
                ref = intr[i] if intr is not None and intr[i] is not None else blk_length.get(b)
                if step < 0:
                    add("ERROR", "distance_backwards", "MANCUMDISTANCE decreases along the route", train=t, row=row,
                        station=s, block=b, value=step)
                elif ref and differ(step, ref):
                    add("ERROR", "cumulative_distance_vs_block", "the step in MANCUMDISTANCE differs from the block "
                        "length MANINTRDIST (which agrees with Blocksctn and, summed, with Train_Master MANDISTANCE, "
                        "so MANCUMDISTANCE is the suspect field). The model does not use MANCUMDISTANCE in any "
                        "constraint", train=t, row=row, station=s, block=b, value=round(step, 3), expected=ref)
            if intr is not None and intr[i] is not None and blk_length.get(b) and differ(intr[i], blk_length[b]):
                add("ERROR", "block_length_schedule_vs_blocksctn", "the schedule's MANINTRDIST differs from Blocksctn "
                    "MANINTRDIST (the model uses Blocksctn)", train=t, row=row, block=b, value=intr[i],
                    expected=blk_length[b])

            # --- booked block line and the two connections around it
            if bline is not None:
                if blank(bline[i]):
                    unbooked["block"] += 1
                    continue
                #The schedule names the block line on the SUPER block (combined section); fall back to the block.
                sup = super_of.get(b, b)
                lv = resolve(bline[i], blk_names.get(sup))
                if lv is None:
                    lv = resolve(bline[i], blk_names.get(str(b)))
                if lv is None:
                    add("ERROR", "wtt_block_line_unknown", f"the booked block line ({block_line_col}) is not a line "
                        f"name (MAVLINENUMB) of its super block {sup} or of the block in Blocksctn_Line", train=t,
                        row=row, block=b, value=bline[i], expected=sorted(blk_names.get(sup, blk_names.get(str(b), {}))))
                    continue
                if days and d is not None and a2 is not None and a2 > d:
                    occ_line[(canonical(str(b)), lv)].append((d, a2, t, days))
                for x, y, lx, ly in ((s, b, lines_here[i], lv), (b, s2, lv, lines_here[i + 1])):
                    if lx is None or ly is None:
                        continue
                    ok = allowed_pairs(x, y, super_of, pairs, blines, memo)
                    if ok is not None and (lx, ly) in ok:
                        continue
                    ok_model = allowed_pairs(x, y, super_of, pairs, blines, memo, model_fallback=True)
                    if needs_fallback(x, y, super_of, pairs) and ok_model and (lx, ly) in ok_model:
                        add("INFO", "wtt_connection_model_fallback", "the booked pair is allowed only by the model's "
                            "un-flipped fallback (no direct Line_Connections rule)", train=t, row=row, station=s,
                            block=b, line=f"{lx}>{ly}")
                    else:
                        add("ERROR", "wtt_connection_invalid", "the booked (line, line) pair between these two nodes "
                            "is not an allowed connection in Line_Connections", train=t, row=row, station=s,
                            block=b, line=f"{x}:{lx} > {y}:{ly}", expected=sorted(ok) if ok else "no rule")

        check_line_chain(t, sts, blk, super_of, pairs, blines, memo)

    for s, c in no_lines.items():
        add("MODEL", "station_no_lines", f"the station is not in Station_Line ({c} schedule rows); the model has no "
            f"line for it, so nothing stops two trains sharing it", station=s)
    for s, c in stops_no_platform.items():
        add("INFO", "stop_without_platform", f"{c} booked stops here, but no line is marked MACPLATFORM = Y",
            station=s)
    for (c, v), k in odd_flags.items():
        add("INFO", "flag_code_unknown", f"{c} has a value other than Y/N/blank in {k} rows; the model only acts on "
            f"'Y', so check what this code means", value=v)
    for what, c in unbooked.items():
        add("INFO", f"wtt_{what}_line_not_booked", f"{c} schedule rows have no booked {what} line, so they were not "
            f"checked for line validity or same-line conflicts")
    return occ_block, occ_dir, occ_station, occ_line


def check_line_chain(t, sts, blk, super_of, pairs, blines, memo):
    """The model's own reading: blocks = unique()[:-1]; one allowed pair per step; a complete chain must exist."""
    blocks = [b for b in pd.unique(pd.Series(blk, dtype=object))][:-1]
    if (len(sts) < 2 or len(blocks) != len(sts) - 1 or len(set(sts)) != len(sts)
            or any(str(b) != f"{a}-{c}" for a, b, c in zip(sts, blocks, sts[1:]))):
        return              # reported row by row (or a gap outside the corridor, which the model also cannot chain)
    nodes = [x for pair in zip(sts[:-1], blocks) for x in pair] + [sts[-1]]
    steps = []
    for i in range(len(nodes) - 1):
        station, block = (nodes[i], nodes[i + 1]) if i % 2 == 0 else (nodes[i + 1], nodes[i])
        ok = allowed_pairs(nodes[i], nodes[i + 1], super_of, pairs, blines, memo, model_fallback=True)
        if ok is None:
            add("MODEL", "connection_no_rule", "Line_Connections has no rule for this step, so the model has no "
                "line to choose and is infeasible for this train", train=t, station=station, block=block)
            return
        if needs_fallback(nodes[i], nodes[i + 1], super_of, pairs):
            add("INFO", "connection_fallback", "no direct Line_Connections rule for this (station, block); the model "
                "reuses the block's first-station pairs un-flipped (orientation unknown)", train=t,
                station=station, block=block)
        steps.append(ok)
    reach = {a for a, _ in steps[0]}
    for i, ok in enumerate(steps):
        reach = {b for a, b in ok if a in reach}
        if not reach:
            station, block = (nodes[i], nodes[i + 1]) if i % 2 == 0 else (nodes[i + 1], nodes[i])
            add("MODEL", "line_chain_broken", "no sequence of allowed (line, line) pairs gets the train past this "
                "step from its origin: the one-piece model is infeasible for this train", train=t,
                station=station, block=block)
            return


# ---------------------------------------------------------------- capacity on the repeating week
def check_capacity(occ, capacity, check, reason, severity="ERROR"):
    for res, runs in occ.items():
        cap = capacity(res)
        if cap is None:
            continue
        events = []
        for s, e, t, days in runs:
            for day in days:
                a = (s + day * DAY) % WEEK
                b = a + min(e - s, WEEK)
                for x, y in [(a, min(b, WEEK))] + ([(0, b - WEEK)] if b > WEEK else []):
                    events += [(x, 1, t), (y, -1, t)]
        events.sort(key=lambda ev: (ev[0], ev[1]))          # a run ending at t frees its line for one starting at t
        active, count, start, peak, involved = Counter(), 0, None, 0, set()
        for time_, delta, t in events:
            count += delta
            active[t] += delta
            if not active[t]:
                del active[t]
            if count > cap:
                if start is None:
                    start, peak, involved = time_, count, set()
                peak = max(peak, count)
                involved |= set(active)
            elif start is not None:
                where, line = (res[0], res[1]) if isinstance(res, tuple) else (res, None)
                station, block = (None, where) if "-" in where else (where, None)
                add(severity, check, reason, train=", ".join(sorted(involved)[:20]), station=station, block=block,
                    line=line, value=f"{peak} at once, {clock(start)} to {clock(time_)} (week time)",
                    expected=f"<= {cap}")
                start = None


SUBURBAN_TYPES = {"SUB", "EMU", "MEMU", "DMU"}


def model_trains(sched, tm, corridor, no_suburban):
    """Keep the corridor trains the decomposition actually schedules; report every other one (INFO) with why.
    Rules = filtering_trains.py (numeric number, not starting 3/4/9, <= 99999, in Train_Master, no repeated station)
    + run_directional_pipeline.build_assignment (a train needs at least one block with both ends in the corridor)."""
    in_master = set(tm["MAVTRAINNUMBER"].map(key))
    types = dict(zip(tm["MAVTRAINNUMBER"].map(key), tm["MAVTRAINTYPE"])) if "MAVTRAINTYPE" in tm.columns else {}
    keep = []
    for t, g in sched.groupby("MAVTRAINNUMBER", sort=False):
        v = num(t)
        sts = g["MAVSTTNCODE"].tolist()
        why = None
        if not is_int(v):
            why = "the train number is not purely numeric (filtering_trains.py drops it)"
        elif str(int(v))[0] in "349" or v > 99999:
            why = "the number starts with 3, 4 or 9 or is above 99999 (filtering_trains.py drops it)"
        elif t not in in_master:
            why = "not in Train_Master (filtering_trains.py drops it)"
        elif len(set(sts)) != len(sts):
            why = "visits a corridor station twice (filtering_trains.reverse_trains drops it)"
        elif not any(isinstance(b, str) and set(b.split("-")) <= corridor for b in g["MAVBLCKSCTN"]):
            why = "touches the corridor without running any block inside it (the pipeline schedules it nowhere)"
        elif no_suburban and types.get(t) in SUBURBAN_TYPES:
            why = f"suburban type {types.get(t)} (--no-suburban)"
        if why:
            add("INFO", "train_not_in_model", f"left out of the corridor check: {why}", train=t)
        else:
            keep.append(t)
    return sched[sched["MAVTRAINNUMBER"].isin(keep)]


def main():
    global LENGTH_TOL
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--station-line-col", default="MAVSTTNLINE",
                        help="schedule column with the booked station line NAME (default MAVSTTNLINE)")
    parser.add_argument("--block-line-col", default="MAVBLCKSCTNLINE",
                        help="schedule column with the booked block line NAME (default MAVBLCKSCTNLINE)")
    parser.add_argument("--no-booked-lines", action="store_true", help="skip the booked-line checks")
    parser.add_argument("--length-tol", type=float, default=0.02, help="relative tolerance when comparing lengths")
    parser.add_argument("--all-trains", action="store_true",
                        help="with --route: check every train touching the corridor, not only those the model keeps")
    parser.add_argument("--no-suburban", action="store_true",
                        help="with --route: also leave out suburban types (MAVTRAINTYPE SUB/EMU/MEMU/DMU), as the "
                             "data behind the documented 1,211-train run evidently did")
    parser.add_argument("--route", default=None,
                        help="check one corridor only, e.g. HWH-CSMT: its stations are traced from reference trains "
                             "12261/12262 exactly as analyze_data.py does, and only those stations' rows are kept")
    args = parser.parse_args()
    LENGTH_TOL = args.length_tol
    if os.path.abspath(RESULTS_DIR) == os.path.abspath(DATA_DIR):
        sys.exit("BTP_RESULTS_DIR is the data folder; point it somewhere else so nothing is written next to the data.")

    sched = read(TRAIN_SCHEDULE_PATH, "Train_Schedule", ["MAVTRAINNUMBER", "MAVSTTNCODE", "MAVBLCKSCTN",
                 "MAVCOABLCKSCTN", "MANWTTARVL", "MANWTTDPRT", "MANWTTNEXTARVL", "MANRUNTIME", "MANCSTPGTIME",
                 "MANCUMDISTANCE"] + list(FLAG_MIN))
    tm = read(TRAIN_MASTER_PATH, "Train_Master", ["MAVTRAINNUMBER", "MAVDAYSOFSRVC"])
    sl = read(STATION_LINE_PATH, "Station_Line", ["MAVSTTNCODE", "MAVLINENUMB"])
    lc = read(LINE_CONNECTIONS_PATH, "Line_Connections", ["MAVSTTNCODE", "MAVBLCKSCTN", "MANSTTNLINENUMB",
              "MANBSLINENUMB"])
    bs = read(BLOCK_SECTION_PATH, "Blocksctn", ["MAVBLCKSCTN", "MANINTRDIST", "MANNUMBLINES"])
    bsl = read(BLOCK_SECTION_LINE_PATH, "Blocksctn_Line", ["MAVBLCKSCTN", "MANLINELENGTH"])
    corridor = None
    if args.route:
        from analyze_data import stations_for_route, REFERENCE_TRAINS
        sched["MAVTRAINNUMBER"] = sched["MAVTRAINNUMBER"].map(key)
        corridor = stations_for_route(sched, args.route, tuple(str(t) for t in REFERENCE_TRAINS))
        if not corridor:
            sys.exit(f"No stations found for route {args.route} (reference trains {REFERENCE_TRAINS}).")
        sched = sched[sched["MAVSTTNCODE"].isin(corridor)]
        on_route = lambda b: len(str(b).split("-")) == 2 and set(str(b).split("-")) <= corridor
        blocks = {b for col in ("MAVBLCKSCTN", "MAVCOABLCKSCTN") for b in sched[col].dropna().unique() if on_route(b)}
        blocks |= {reverse(b) for b in blocks}
        tm = tm[tm["MAVTRAINNUMBER"].map(key).isin(set(sched["MAVTRAINNUMBER"]))]
        sl = sl[sl["MAVSTTNCODE"].isin(corridor)]
        lc = lc[lc["MAVSTTNCODE"].isin(corridor) & lc["MAVBLCKSCTN"].isin(blocks)]
        bs = bs[bs["MAVBLCKSCTN"].isin(blocks)]
        bsl = bsl[bsl["MAVBLCKSCTN"].isin(blocks)]
        print(f"Route {args.route}: {len(corridor)} stations, {sched['MAVTRAINNUMBER'].nunique()} trains touch it, "
              f"{len(blocks)} block codes")
        if not args.all_trains:
            sched = model_trains(sched, tm, corridor, args.no_suburban)
            tm = tm[tm["MAVTRAINNUMBER"].map(key).isin(set(sched["MAVTRAINNUMBER"]))]
            print(f"Trains the model would schedule on it (the logic behind the documented 1,211): "
                  f"{sched['MAVTRAINNUMBER'].nunique()}")
    station_col = None if args.no_booked_lines or args.station_line_col not in sched.columns else args.station_line_col
    block_col = None if args.no_booked_lines or args.block_line_col not in sched.columns else args.block_line_col
    print(f"Booked-line checks: station line column {station_col}, block line column {block_col}")

    print("Checking Train_Master, Blocksctn, Station_Line, Line_Connections ...", flush=True)
    tm_days, tm_dist = check_train_master(tm)
    blk_lines, blk_length, model_length, signal, blk_names = check_blocks(bs, bsl)
    st_lines, st_count, platforms, st_names = check_station_lines(sl)
    pairs, blines = check_connections(lc, st_lines, st_count, blk_lines, blk_names)
    print("Checking the schedule, train by train ...", flush=True)
    super_of = check_super_blocks(sched, blk_lines, corridor)
    occ_block, occ_dir, occ_station, occ_line = check_trains(
        sched, tm_days, tm_dist, blk_lines, blk_length, model_length, st_lines, st_count, platforms, st_names,
        blk_names, super_of, pairs, blines, station_col, block_col, corridor)

    print("Checking capacity on the repeating week ...", flush=True)
    automatic = sum(1 for b, sg in signal.items() if sg == "AT")
    if automatic:
        add("INFO", "capacity_automatic_skipped", f"{automatic} automatic-block (AT) sections are not capacity-checked: "
            f"several trains per line is normal there, and the model (one train per line) cannot represent it")
    check_capacity(occ_block, lambda b: block_capacity(blk_lines, signal, b), "capacity_block",
                   "more trains in this block section at the same time (both directions) than it has lines "
                   "(MANNUMBLINES; 1 for OTO sections)")

    def dir_capacity(b):
        if block_capacity(blk_lines, signal, b) is None:
            return None
        usable = blines.get(b)
        return len(usable) if usable else None
    check_capacity(occ_dir, dir_capacity, "capacity_block_direction",
                   "more trains in this block at the same time, in this direction, than the lines Line_Connections "
                   "lets this direction use")
    check_capacity(occ_station, lambda s: st_count.get(s), "capacity_station",
                   "more trains standing at this station at the same time than it has lines (Station_Line); "
                   "pass-through trains are not counted")
    if station_col or block_col:
        check_capacity(occ_line, lambda r: None if "-" in r[0] and block_capacity(blk_lines, signal, r[0]) is None
                       else 1, "wtt_line_conflict",
                       "two trains are booked on the same line of this station / block at the same time")

    os.makedirs(RESULTS_DIR, exist_ok=True)
    stamp = (f"{args.route}_" if args.route else "") + datetime.now().strftime("%Y%m%d_%H%M%S")
    out = pd.DataFrame(issues, columns=COLUMNS)
    order = {"ERROR": 0, "MODEL": 1, "INFO": 2}
    out = out.sort_values(["severity", "check"], key=lambda c: c.map(order) if c.name == "severity" else c,
                          kind="stable")
    for col in ("value", "expected", "line", "station", "block"):
        out[col] = out[col].map(lambda x: ", ".join(map(str, x)) if isinstance(x, (list, set, tuple)) else x)
    issues_path = os.path.join(RESULTS_DIR, f"data_validation_{stamp}_issues.csv")
    summary_path = os.path.join(RESULTS_DIR, f"data_validation_{stamp}_summary.csv")
    out.to_csv(issues_path, index=False)
    summary = (out.groupby(["severity", "check"], sort=False)
               .agg(count=("reason", "size"), example_reason=("reason", "first")).reset_index())
    summary.to_csv(summary_path, index=False)

    print(f"\nRows {len(sched)}, trains {sched['MAVTRAINNUMBER'].nunique()}, stations {sched['MAVSTTNCODE'].nunique()}, "
          f"blocks {sched['MAVBLCKSCTN'].nunique()}")
    print(summary[["severity", "check", "count"]].to_string(index=False) if len(summary) else "No issues found.")
    print(f"\nTotal: {len(out)} issues ({(out['severity'] == 'ERROR').sum()} ERROR, "
          f"{(out['severity'] == 'MODEL').sum()} MODEL, {(out['severity'] == 'INFO').sum()} INFO)")
    print(f"Details: {issues_path}\nSummary: {summary_path}")


if __name__ == "__main__":
    main()
