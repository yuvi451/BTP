"""The model's rules, defined once and shared by the model, the decomposition, the checkers and the tools.

Every function here is what the CP-SAT model does; the checkers re-derive the rules from the raw
tables through these functions (not through the model's own preprocessing), so they stay independent of it.
"""
import numpy as np
import pandas as pd

DAY = 86400
WEEK = 7 * DAY
ALLOWANCE_DISTANCE = 25        # km after which the flat allowance applies and the counter drops by 25
FLAT_ALLOWANCE = 60            # s, each of engineering and traffic allowance at a 25 km step
FLAG_MIN_HALT = {"MACRVSLSTTN": 300, "MACCREWCHNG": 600, "MACLOCOCHANGE": 1200}   # reversal / crew / loco change


def is_block(node):
    """Blocks are written 'A-B'; stations have no dash."""
    return "-" in node


def canonical(node):
    """One name for both directions of a block (A-B and B-A are the same physical track)."""
    return "-".join(sorted(node.split("-"))) if "-" in node else node


def reverse(block):
    return "-".join(str(block).split("-")[::-1])


def train_number(run_name):
    """'12261_0' -> 12261."""
    return int(str(run_name).split("_")[0])


def allowance_step(length, counter):
    """One block of the model's allowance rule. Returns (engineering = traffic allowance in s, new counter).

    Each allowance is int(length*480/100) s, except when the running distance counter reaches 25 km: then each is
    60 s and the counter drops by 25 (incremental_heuristic…: add_constraints, constraint 2)."""
    allowance = int((length * 480) / 100)
    counter += length
    if counter >= ALLOWANCE_DISTANCE:
        allowance = FLAT_ALLOWANCE
        counter -= ALLOWANCE_DISTANCE
    return allowance, counter


def counter_states(blocks, length):
    """Value of the allowance counter before each block of a route that starts at 0."""
    states, counter = [], 0.0
    for block in blocks:
        states.append(counter)
        _, counter = allowance_step(length(block), counter)
    return states


def required_halt(stop_time, reversal, crew, loco):
    """Minimum stay at a station: the booked stop time raised for reversal / crew / loco change flagged 'Y'."""
    need = stop_time
    for flag, minimum in zip((reversal, crew, loco), FLAG_MIN_HALT.values()):
        if flag == "Y":
            need = max(need, minimum)
    return need


def required_halts(rows):
    """required_halt of every row of a schedule frame, as an array (a blank stop time counts as 0)."""
    halt = rows["MANCSTPGTIME"].fillna(0).to_numpy(float)
    for flag, minimum in FLAG_MIN_HALT.items():
        halt = np.maximum(halt, minimum * (rows[flag] == "Y").to_numpy())
    return halt


def block_length_lookup(blocks, block_lines):
    """Function block -> length exactly as the model derives it: Blocksctn MANINTRDIST of the first row, else
    Blocksctn_Line MANLINELENGTH of the first row, else 0. A blank length counts as 0."""
    by_section = blocks.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANINTRDIST"].to_dict()
    by_line = block_lines.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANLINELENGTH"].to_dict()

    def length(block):
        value = by_section[block] if block in by_section else by_line.get(block, 0)
        return 0.0 if pd.isna(value) else float(value)
    return length


def super_blocks(schedule):
    """block -> its combined section (MAVCOABLCKSCTN) from the first schedule row that names the block."""
    rows = schedule.dropna(subset=["MAVBLCKSCTN"]).drop_duplicates("MAVBLCKSCTN")
    return dict(zip(rows["MAVBLCKSCTN"], rows["MAVCOABLCKSCTN"]))


def connection_tables(connections):
    """(pairs, blines): pairs[(station, block)] = sorted allowed (station line, block line); blines[block] =
    sorted block lines named in any row of that block. Rows with a blank field are ignored."""
    lc = connections[["MAVSTTNCODE", "MAVBLCKSCTN", "MANSTTNLINENUMB", "MANBSLINENUMB"]].dropna()
    pairs = {}
    for (s, b), g in lc.groupby(["MAVSTTNCODE", "MAVBLCKSCTN"], sort=False):
        pairs[(s, b)] = sorted(set(zip(g["MANSTTNLINENUMB"].astype(int), g["MANBSLINENUMB"].astype(int))))
    blines = {b: sorted(set(g["MANBSLINENUMB"].astype(int))) for b, g in lc.groupby("MAVBLCKSCTN", sort=False)}
    return pairs, blines


def needs_fallback(a, b, super_of, pairs):
    """True when Line_Connections has no direct rule for this (station, block) although the block is its own
    super block. The model then uses the pairs of the block's FIRST station (see allowed_pairs)."""
    station, block = (a, b) if not is_block(a) else (b, a)
    return super_of.get(block, block) == block and not pairs.get((station, block))


def allowed_pairs(a, b, super_of, pairs, blines, memo=None, model_fallback=False):
    """Allowed (line at a, line at b) for consecutive nodes a, b (one station, one block); None = no rule.

    model_fallback=False reads a missing rule physically (the first station's pairs, flipped for
    block-then-station); model_fallback=True reads it as the model does: the same pairs, NOT flipped."""
    key = (a, b, model_fallback)
    if memo is not None and key in memo:
        return memo[key]
    station_first = not is_block(a)
    station, block = (a, b) if station_first else (b, a)
    sup = super_of.get(block, block)
    got = None
    if block == sup:
        base = pairs.get((station, block))
        fallback = False
        if not base:
            base = pairs.get((sup.split("-")[0], sup))
            fallback = True
        if base:
            keep_order = station_first or (fallback and model_fallback)
            got = list(base) if keep_order else [(y, x) for (x, y) in base]
    else:
        ends = sup.split("-")
        if station_first:
            got = pairs.get((station, sup)) if station == ends[0] else [(x, x) for x in blines.get(sup, [])]
        elif len(ends) > 1 and station == ends[1]:
            got = [(y, x) for (x, y) in pairs.get((station, sup), [])]
        else:
            got = [(x, x) for x in blines.get(sup, [])]
    got = set(got) if got else None
    if memo is not None:
        memo[key] = got
    return got


def running_days(master):
    """train number -> weekday indices (0..6) it runs, from Train_Master MAVDAYSOFSRVC (first row per train)."""
    days = {}
    for number, flags in zip(master["MAVTRAINNUMBER"], master["MAVDAYSOFSRVC"]):
        try:
            n = int(number)
            if n not in days:
                days[n] = [i for i, v in enumerate(str(flags).split(",")[:7]) if int(v) == 1]
        except ValueError:
            continue
    return days
