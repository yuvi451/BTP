"""
Two-pass sequential solve over the RMCP segments, one travel direction at a time, with one-block overlap
between neighbours and a "home segment" rule so every train is scheduled exactly once.

Why two passes: a train running against the chain order has its boundary time fixed by a segment that never
saw the track ahead of it, which made the next segment infeasible (segment 18 of a one-way chain).

Why overlap: the line a train uses at a station must pair validly with the block line on BOTH sides. Each
segment is extended by the next segment's second station, so neighbours share a block (two stations b, c):
[..,a,b,c] and [b,c,d,..]. Station b is interior in the earlier segment, so its entry, line and exit are valid
on both sides; the later segment pins entry + line at b and decides b's exit time and everything after.

Why a home segment: with 2-station segments a station can sit in three segments. A train that does not cross
a handoff station would otherwise be scheduled independently in each of them and the versions would disagree.
Pass A (trains running with increasing trunk order, segments 0,1,2,...): a train's home is the lowest segment
whose stations it touches; segment k schedules it only if home == k, or home < k and the train passes segment
k's pin station (its first station). Pass B (the other direction, segments in reverse): home is the highest
segment owning a station of the train (a segment owns its stations except its first, which the previous
segment owns); segment k schedules it only if home == k, or home > k and it passes the pin station
(second station of segment k+1). In pass B all pass-A trains touching the segment are held fixed at their
final pass-A values, so they act as obstacles and are never rescheduled.

Allowances: the model adds an engineering+traffic allowance to every block's minimum time, driven by a running
25 km counter that restarts at the start of each train's modelled route. Restarting it in every segment gave the
decomposed model smaller minimum times than the undecomposed one (about 170 s per train), which made it look
3.7% better than the proven optimum. The counter's value at the start of each segment is therefore computed
from the train's whole route in the range and passed in (distance_offset).

Merging: a later-processed segment overwrites an earlier one for nodes both contain (that is how the pinned
station's exit time and the nodes after it are taken from the later segment). The combined table has one row
per (train, node).

State is saved per segment under BTP_RESULTS_DIR/directional_state_<tag>; existing state is loaded instead of
re-solved, so a killed run resumes by re-running the same command.

Usage:
    python run_directional_pipeline.py [--start-segment 0] [--end-segment 19] [--tag carry]
Then verify with:  python check_timetable.py --input <directional_combined_..xlsx> --window
"""
import os

#Pin the entry time and the line at the handoff station; the exit time is left to the later segment.
os.environ.setdefault("BTP_PIN_MODE", "entry_line")
#Schedule every train given to a segment; the original code caps the list at 700 (BTP_TRAIN_CAP), which these
#pipelines must not silently apply.
os.environ.setdefault("BTP_TRAIN_CAP", "100000")

import argparse
import pickle
import statistics
import time

import pandas as pd

from sequential_timetab_temporal_CP_SAT_latest import timetabling
from config import TRAIN_SCHEDULE_PATH, TEMP_DIR
from export_results import RESULTS_DIR, save_dataframe
from rmcp_decomposition import OUTPUT_DIR as DECOMPOSITION_DIR

EMPTY = {'Entry_Timings': {}, 'Exit_Timings': {}, 'Line_Assigned': {}}
STATE_DIR = None
#Trains the block-less rule removed from a segment, per pass: BLOCKLESS["B"][k] = {train numbers}. Filled by build_assignment.
BLOCKLESS = {"A": {}, "B": {}}
#BTP_OBSTACLES=1: such a train is not scheduled by the segment, but if its values at the segment's stations were already
#decided by another segment they are held fixed in the model, so the no-overlap rule sees the train there.
OBSTACLES = os.environ.get("BTP_OBSTACLES") == "1"
#How many earlier segments pass A may merge into a segment that is infeasible on its own.
MAX_MERGE_BACK = 3


def state_path(pass_name, ind):
    return os.path.join(STATE_DIR, f"{pass_name}_seg{ind:03d}.pkl")


def load_state(path):
    if os.path.exists(path):
        with open(path, "rb") as handle:
            return pickle.load(handle)
    return None


def save_state(path, obj):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(path, "wb") as handle:
        pickle.dump(obj, handle)


def train_num(name):
    return int(name.split("_")[0])


def subset(obj, keep):
    return {key: {t: v for t, v in obj[key].items() if keep(train_num(t))} for key in obj}


def empty():
    return {k: {} for k in EMPTY}


def extend_segments(orig):
    """Each segment also gets the next segment's second station, so neighbours share a block."""
    ext = []
    for i, stations in enumerate(orig):
        stations = list(stations)
        if i + 1 < len(orig) and len(orig[i + 1]) > 1 and orig[i + 1][1] not in stations:
            stations.append(orig[i + 1][1])
        ext.append(stations)
    return ext


def merge_last_wins(indexed_states):
    """Merge result dicts in the order given; a later state overwrites earlier values for the same
    (train, node). Returns (merged, owner) with owner[train][node] = index of the state that wrote it last."""
    merged = {k: {} for k in EMPTY}
    owner = {}
    for idx, state in indexed_states:
        for train, nodes in state['Entry_Timings'].items():
            for key in merged:
                target = merged[key].setdefault(train, {})
                target.update(state[key].get(train, {}))
            owned = owner.setdefault(train, {})
            for node in nodes:
                owned[node] = idx
    return merged, owner


def build_assignment(schedule, orig, seg_list, start, end):
    """Decide which trains each segment schedules in pass A and pass B (the home-segment rule)."""
    owner_a, owner_b = {}, {}
    for k in range(start, end + 1):
        for s in orig[k]:
            owner_a.setdefault(s, k)
        for s in orig[k][1:]:
            owner_b[s] = k
    chunk_stations = set(owner_a)

    station_pos = {}
    for k in range(len(orig)):
        for s in orig[k]:
            station_pos.setdefault(s, len(station_pos))
    grouped = schedule.groupby('MAVTRAINNUMBER')['MAVSTTNCODE']
    firsts, lasts = grouped.first(), grouped.last()
    stations_of = grouped.apply(set)

    seg_sets = [set(s) for s in seg_list]
    include_a = {k: [] for k in range(start, end + 1)}
    include_b = {k: [] for k in range(start, end + 1)}
    fixed_a = {k: [] for k in range(start, end + 1)}
    n_fwd = n_bwd = 0
    direction = {}
    for number in stations_of.index:
        touched = stations_of[number] & chunk_stations
        if not touched:
            continue
        forward = station_pos.get(lasts[number], 0) >= station_pos.get(firsts[number], 0)
        direction[int(number)] = forward
        n_fwd += forward
        n_bwd += (not forward)
        home_a = max(min(owner_a[s] for s in touched), start)
        home_b = min(max(owner_b.get(s, start) for s in touched), end)
        for k in range(start, end + 1):
            if not (stations_of[number] & seg_sets[k]):
                continue
            if forward:
                fixed_a[k].append(int(number))
                if home_a == k or (home_a < k and seg_list[k][0] in stations_of[number]):
                    include_a[k].append(int(number))
            else:
                pin_b = seg_list[k + 1][1] if (k < end and len(seg_list[k + 1]) > 1) else None
                if home_b == k or (home_b > k and pin_b is not None and pin_b in stations_of[number]):
                    include_b[k].append(int(number))

    #Hole filling. The rules above decide membership by one station per segment (the trunk pin station). A train
    #that travels a spur instead of the trunk touches neither pin station of the segments covering the spur, so it
    #is left out of them and its route is scheduled with a gap in the middle -- the blocks in that gap end up in no
    #model at all (segments 38, 91, 96 of the 251-segment list; see PROGRESS_NOTES.md). Add, per train, the
    #segment that covers each otherwise-uncovered block of its route. Purely additive: a train whose segments
    #already cover its whole route is untouched, so clean ranges behave exactly as before.
    filled = {"A": 0, "B": 0}
    dropped = {"A": 0, "B": 0}
    blocks_of = route_pairs(schedule, chunk_stations)
    for inc, label in ((include_a, "A"), (include_b, "B")):
        members = {k: set(v) for k, v in inc.items()}

        #A segment can only schedule a train if it owns at least one BLOCK of that train's route. A train whose
        #only presence here is a lone station (a spur train passing the trunk's junction station, say) has nothing
        #to decide, yet it would re-decide that station's exit time and line while the block that follows stays
        #with another segment -- which is exactly how station BIA (segment 94) and block BIA-HCAB (segment 96)
        #came to disagree, giving 2 continuity breaks and 82 invalid connections. Every block is covered by some
        #segment, so dropping these memberships loses nothing.
        BLOCKLESS[label] = {}
        for k in list(members):
            keep = {n for n in members[k]
                    if any(s1 in seg_sets[k] and s2 in seg_sets[k] for s1, s2 in blocks_of.get(n, ()))}
            dropped[label] += len(members[k]) - len(keep)
            BLOCKLESS[label][k] = set(members[k]) - keep
            members[k] = keep
        for number, pairs in blocks_of.items():
            if direction.get(number) != (label == "A"):
                continue                           # this train belongs to the other pass
            mine = [k for k in range(start, end + 1) if number in members[k]]
            #`mine` may be empty: a train living entirely on a spur (58660 on ROU-KCAB-BNDM-BNDE) is given a home
            #segment by station ownership that holds none of its blocks, so after the block-less drop it was left
            #scheduled nowhere and vanished from the timetable. Seeding from block coverage below fixes that, so
            #this loop must NOT skip a train with no memberships.
            for s1, s2 in pairs:
                if any(s1 in seg_sets[k] and s2 in seg_sets[k] for k in mine):
                    continue
                options = [k for k in range(start, end + 1) if s1 in seg_sets[k] and s2 in seg_sets[k]]
                if not options:
                    continue                       # no segment covers this block at all: a segmentation defect
                pick = min(options) if label == "A" else max(options)
                members[pick].add(number)
                mine = sorted(set(mine) | {pick})
                filled[label] += 1
        for k in inc:
            inc[k] = sorted(members[k])
    if filled["A"] or filled["B"] or dropped["A"] or dropped["B"]:
        print(f"Segment memberships: hole filling added pass A {filled['A']}, pass B {filled['B']}; "
              f"dropped as block-less pass A {dropped['A']}, pass B {dropped['B']}", flush=True)
    return include_a, include_b, fixed_a, n_fwd, n_bwd


def route_pairs(schedule, stations):
    """train number -> list of (station, next station) pairs of its route restricted to `stations`."""
    rows = schedule[schedule['MAVSTTNCODE'].isin(stations)]
    out = {}
    for number, g in rows.groupby('MAVTRAINNUMBER', sort=False):
        sts = g['MAVSTTNCODE'].tolist()
        out[int(number)] = list(zip(sts[:-1], sts[1:]))
    return out


def load_block_lengths():
    """Block length exactly as data_preprocessing derives it: MANINTRDIST of the first Blocksctn row, else the
    first Blocksctn_Line MANLINELENGTH, else 0."""
    from config import BLOCK_SECTION_PATH, BLOCK_SECTION_LINE_PATH
    bs = pd.read_csv(BLOCK_SECTION_PATH, low_memory=False, usecols=["MAVBLCKSCTN", "MANINTRDIST"])
    bl = pd.read_csv(BLOCK_SECTION_LINE_PATH, low_memory=False, usecols=["MAVBLCKSCTN", "MANLINELENGTH"])
    by_section = bs.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANINTRDIST"].to_dict()
    by_line = bl.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANLINELENGTH"].to_dict()

    def length(block):
        value = by_section[block] if block in by_section else by_line.get(block, 0)
        return 0.0 if pd.isna(value) else float(value)
    return length


def route_blocks(rows):
    """A train's block sequence in route order, as the model builds it (unique blocks, last one dropped)."""
    return list(rows['MAVBLCKSCTN'].unique()[:-1])


def counter_states(blocks, length):
    """Value of the model's 25 km allowance counter before each block (it starts at 0 and, on reaching 25 km,
    gives back 25). Carrying this into a segment makes its allowances equal those of the undecomposed model."""
    states, dist = [], 0.0
    for block in blocks:
        states.append(dist)
        dist += length(block)
        if dist >= 25:
            dist -= 25
    return states


def chunk_counters(schedule, stations, length):
    """train number -> (block list over the whole range, counter state before each block)."""
    out = {}
    rows = schedule[schedule['MAVSTTNCODE'].isin(stations)]
    for number, g in rows.groupby('MAVTRAINNUMBER', sort=False):
        blocks = route_blocks(g)
        out[int(number)] = (blocks, counter_states(blocks, length))
    return out


def segment_offsets(seg_df, counters):
    """Counter value at the first block of each train's piece of the route inside this segment."""
    offsets = {}
    for number, g in seg_df.groupby('MAVTRAINNUMBER', sort=False):
        blocks = route_blocks(g)
        whole, states = counters.get(int(number), ([], []))
        if blocks and blocks[0] in whole:
            offsets[int(number)] = states[whole.index(blocks[0])]
    return offsets


def write_segment_csv(schedule, stations, trains, name):
    df = schedule[schedule['MAVSTTNCODE'].isin(stations) & schedule['MAVTRAINNUMBER'].isin(trains)]
    path = os.path.join(TEMP_DIR, name)
    df.to_csv(path)
    return df, path


def run(segments_csv, flex_window, start, end, lookahead=True):
    schedule = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False)
    segments_df = pd.read_csv(segments_csv).sort_values('segment_index', kind='stable')
    orig = segments_df.groupby('segment_index')['station'].apply(list).to_list()
    seg_list = extend_segments(orig)
    n_seg = len(seg_list)
    end = n_seg - 1 if end is None else min(end, n_seg - 1)

    include_a, include_b, fixed_a, n_fwd, n_bwd = build_assignment(schedule, orig, seg_list, start, end)
    sizes_a = [len(v) for v in include_a.values()]
    sizes_b = [len(v) for v in include_b.values()]
    print(f"Trains touching the range: {n_fwd} run with the chain (pass A), {n_bwd} against it (pass B). "
          f"Segments {start}..{end} of {n_seg}.", flush=True)
    print(f"Trains scheduled per segment, pass A: min {min(sizes_a)} median {statistics.median(sizes_a)} max {max(sizes_a)}"
          f" (total {sum(sizes_a)});  pass B: min {min(sizes_b)} median {statistics.median(sizes_b)} "
          f"max {max(sizes_b)} (total {sum(sizes_b)}). Each train is scheduled once, plus pinned continuations.", flush=True)
    os.makedirs(TEMP_DIR, exist_ok=True)

    length = load_block_lengths()
    range_stations = {s for k in range(start, end + 1) for s in seg_list[k]}
    counters = chunk_counters(schedule, range_stations, length)

    def merged_so_far(pass_name, indices):
        """The merged result of every already-solved segment of this pass, in processing order (later wins).
        Pinning against this rather than against the immediately preceding segment alone matters for a train whose
        segments are not consecutive -- a spur train skips the trunk segments in between, so the segment just
        before it holds nothing for that train while an earlier one does."""
        states = [(j, load_state(state_path(pass_name, j))) for j in indices]
        states = [(j, st) for j, st in states if st is not None]
        if not states:
            return None
        merged, _ = merge_last_wins(states)
        return merged

    if lookahead:
        import sequential_timetab_temporal_CP_SAT_latest as seq
        from line_lookahead import build_line_domains
        seq.LINE_DOMAIN, la_stats = build_line_domains(schedule, range_stations)
        print(f"Line lookahead on: {la_stats}", flush=True)

    def blockless_obstacles(label, indices, stations, decided, scheduled):
        """Trains the block-less rule removed from these segments whose values at the window's stations are all
        already in `decided`. Returns (their values, their numbers); nothing unless BTP_OBSTACLES=1."""
        if not OBSTACLES or decided is None:
            return empty(), set()
        dropped = set()
        for j in indices:
            dropped |= BLOCKLESS[label].get(j, set())
        dropped -= set(scheduled)
        if not dropped:
            return empty(), set()
        rows = schedule[schedule['MAVSTTNCODE'].isin(stations) & schedule['MAVTRAINNUMBER'].isin(dropped)]
        needs = rows.groupby('MAVTRAINNUMBER')['MAVSTTNCODE'].apply(set)
        names = {n for n, nodes in decided['Entry_Timings'].items()
                 if train_num(n) in needs.index and needs[train_num(n)] <= set(nodes)}
        return ({key: {n: v for n, v in decided[key].items() if n in names} for key in decided},
                {train_num(n) for n in names})

    def without(decided, obstacles):
        return {key: {n: v for n, v in decided[key].items() if n not in obstacles[key]} for key in decided}

    def solve_a(first, last):
        """Pass A on segments first..last as ONE model (first == last is the normal case). The window's first
        station is pinned from the state of segment first-1; the window's inner handoffs disappear."""
        stations = list(seg_list[first])
        for j in range(first + 1, last + 1):
            stations += [s for s in seg_list[j] if s not in stations]
        trains = set()
        for j in range(first, last + 1):
            trains |= set(include_a[j])
        tag = f"{first}" if first == last else f"{first}_{last}"
        df, csv_path = write_segment_csv(schedule, stations, trains, f"directional_A_{tag}.csv")
        label = f"segment {first}" if first == last else f"MERGED segments {first}..{last}"
        print(f"\n=== PASS A {label}: {len(stations)} stations, {df['MAVTRAINNUMBER'].nunique()} trains ===", flush=True)
        if df.empty:
            return empty()
        before = merged_so_far("A", range(start, first))
        if before is None:
            return timetabling(csv_path, "98765", [], flex_window, None, None, segment_offsets(df, counters))
        obstacles, obstacle_numbers = blockless_obstacles("A", range(first, last + 1), stations, before, trains)
        if obstacle_numbers:
            df, csv_path = write_segment_csv(schedule, stations, trains | obstacle_numbers, f"directional_A_{tag}.csv")
            before = without(before, obstacles)
            print(f"block-less trains held as fixed obstacles: {len(obstacle_numbers)}", flush=True)
        return timetabling(csv_path, seg_list[first][0], [], flex_window, before,
                           obstacles if obstacle_numbers else None, segment_offsets(df, counters))

    for ind in range(start, end + 1):
        path = state_path("A", ind)
        obj = load_state(path)
        if obj is None:
            t0 = time.time()
            try:
                obj = solve_a(ind, ind)
            except RuntimeError as err:
                if "No solution" not in str(err):
                    raise
                if "status UNKNOWN" in str(err):
                    #UNKNOWN means the solver found nothing within the time limit, which is NOT a contradiction.
                    #Merging makes the model bigger, so it can only make a timeout worse; merging is for an
                    #INFEASIBLE segment, where a pinned value contradicts the segment's own constraints.
                    raise RuntimeError(
                        f"Segment {ind} timed out (solver status UNKNOWN) rather than being infeasible, so "
                        f"merging it with its neighbours would only enlarge the model. Re-run the same command "
                        f"with a larger BTP_SOLVER_TIME to give this segment more time.") from err
                # Recovery: merge with the previous segment(s) and solve them together, widening the window
                # until it works. The merged answer replaces the saved states of every segment in the window.
                obj, first = None, ind
                for back in range(1, MAX_MERGE_BACK + 1):
                    first = ind - back
                    if first < start:
                        break
                    print(f"Segment {ind} failed ({str(err)[:60]}...). Merging {first}..{ind}.", flush=True)
                    try:
                        obj = solve_a(first, ind)
                        break
                    except RuntimeError as err2:
                        if "No solution" not in str(err2):
                            raise
                if obj is None:
                    raise
                for j in range(first, ind + 1):
                    old = state_path("A", j)
                    if os.path.exists(old):
                        os.replace(old, old + ".pre_merge")
                    save_state(old, obj)
                with open(os.path.join(STATE_DIR, "merges.txt"), "a") as log:
                    log.write(f"pass A: segments {first}..{ind} merged after segment {ind} was infeasible alone\n")
            save_state(path, obj)
            print(f"PASS A segment {ind} done in {time.time() - t0:.0f}s", flush=True)

    a_states = [(ind, load_state(state_path("A", ind))) for ind in range(start, end + 1)]
    a_final, a_owner = merge_last_wins(a_states)

    def solve_b(first, last):
        """Pass B on segments first..last (first == last is the normal case) as ONE model. Trains to schedule and
        pass-A trains to hold fixed are the unions over the window; the window is pinned from segment last+1."""
        stations = list(seg_list[last])
        for j in range(last - 1, first - 1, -1):
            stations += [s for s in seg_list[j] if s not in stations]
        to_schedule, fixed_numbers = set(), set()
        for j in range(first, last + 1):
            to_schedule |= set(include_b[j])
            fixed_numbers |= set(fixed_a[j])
        tag = f"{first}" if first == last else f"{first}_{last}"
        df, csv_path = write_segment_csv(schedule, stations, to_schedule | fixed_numbers, f"directional_B_{tag}.csv")
        fixed = subset(a_final, lambda t: t in fixed_numbers)
        label = f"segment {first}" if first == last else f"MERGED segments {first}..{last}"
        print(f"\n=== PASS B {label}: {len(stations)} stations, {len(to_schedule)} trains to schedule, "
              f"{len(fixed['Entry_Timings'])} held fixed ===", flush=True)
        if not to_schedule:
            return empty()
        above = merged_so_far("B", range(end, last, -1))
        obstacles, obstacle_numbers = blockless_obstacles("B", range(first, last + 1), stations, above, to_schedule)
        if obstacle_numbers:
            for key in fixed:
                fixed[key].update(obstacles[key])
            df, csv_path = write_segment_csv(schedule, stations, to_schedule | fixed_numbers | obstacle_numbers,
                                             f"directional_B_{tag}.csv")
            above = without(above, obstacles)
            print(f"block-less trains held as fixed obstacles: {len(obstacle_numbers)}", flush=True)
        fixed_arg = fixed if fixed['Entry_Timings'] else None
        if above is None:
            full = timetabling(csv_path, "98765", [], flex_window, None, fixed_arg, segment_offsets(df, counters))
        else:
            full = timetabling(csv_path, seg_list[last + 1][1], [], flex_window, above, fixed_arg,
                               segment_offsets(df, counters))
        return subset(full, lambda t: t in to_schedule)

    for ind in range(end, start - 1, -1):
        path = state_path("B", ind)
        obj_b = load_state(path)
        if obj_b is None:
            t0 = time.time()
            try:
                obj_b = solve_b(ind, ind)
            except RuntimeError as err:
                if "No solution" not in str(err):
                    raise
                if "status UNKNOWN" in str(err):
                    #UNKNOWN means the solver found nothing within the time limit, which is NOT a contradiction.
                    #Merging makes the model bigger, so it can only make a timeout worse; merging is for an
                    #INFEASIBLE segment, where a pinned value contradicts the segment's own constraints.
                    raise RuntimeError(
                        f"Segment {ind} timed out (solver status UNKNOWN) rather than being infeasible, so "
                        f"merging it with its neighbours would only enlarge the model. Re-run the same command "
                        f"with a larger BTP_SOLVER_TIME to give this segment more time.") from err
                # Recovery: merge with the segment(s) above (already solved) and solve them together, widening the
                # window until it works. The merged answer replaces the saved states of every segment in the window.
                obj_b, last = None, ind
                for back in range(1, MAX_MERGE_BACK + 1):
                    last = ind + back
                    if last > end:
                        break
                    print(f"Segment {ind} failed ({str(err)[:60]}...). Merging {ind}..{last}.", flush=True)
                    try:
                        obj_b = solve_b(ind, last)
                        break
                    except RuntimeError as err2:
                        if "No solution" not in str(err2):
                            raise
                if obj_b is None:
                    raise
                for j in range(ind, last + 1):
                    old = state_path("B", j)
                    if os.path.exists(old):
                        os.replace(old, old + ".pre_merge")
                    save_state(old, obj_b)
                with open(os.path.join(STATE_DIR, "merges.txt"), "a") as log:
                    log.write(f"pass B: segments {ind}..{last} merged after segment {ind} was infeasible alone\n")
            save_state(path, obj_b)
            print(f"PASS B segment {ind} done in {time.time() - t0:.0f}s", flush=True)

    report(seg_list, start, end, a_final, a_owner)


def report(seg_list, start, end, a_final, a_owner):
    b_states = [(ind, load_state(state_path("B", ind))) for ind in range(end, start - 1, -1)]
    b_final, b_owner = merge_last_wins(b_states)

    rows = []
    for direction, final, owner in (("A", a_final, a_owner), ("B", b_final, b_owner)):
        for train, nodes in final['Entry_Timings'].items():
            for node, entry in nodes.items():
                rows.append({'Segment': owner[train][node], 'Direction': direction, 'Train': train, 'Node': node,
                             'Entry_Time': entry, 'Exit_Time': final['Exit_Timings'][train].get(node),
                             'Line_Assigned': final['Line_Assigned'][train].get(node)})

    compared, mismatch = 0, {"entry": 0, "line": 0, "exit": 0}
    for ind in range(start, end):
        for direction, early, late, station in (("A", ind, ind + 1, seg_list[ind + 1][0]),
                                                ("B", ind + 1, ind, seg_list[ind + 1][1])):
            left = load_state(state_path(direction, early))
            right = load_state(state_path(direction, late))
            for train, nodes in left['Entry_Timings'].items():
                if station in nodes and train in right['Entry_Timings'] and station in right['Entry_Timings'][train]:
                    compared += 1
                    mismatch["entry"] += nodes[station] != right['Entry_Timings'][train][station]
                    mismatch["line"] += left['Line_Assigned'][train][station] != right['Line_Assigned'][train][station]
                    mismatch["exit"] += left['Exit_Timings'][train][station] != right['Exit_Timings'][train][station]
    print(f"\nHandoff consistency over segments {start}..{end}: {compared} train handoffs compared; "
          f"entry mismatches={mismatch['entry']} line mismatches={mismatch['line']} "
          f"exit changed by the later segment={mismatch['exit']}")
    print(f"Combined table: {len(rows)} rows, {len(a_final['Entry_Timings'])} pass-A runs, "
          f"{len(b_final['Entry_Timings'])} pass-B runs")
    if rows:
        save_dataframe(pd.DataFrame(rows), f"directional_combined_{start}_{end}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--segments", default=os.path.join(DECOMPOSITION_DIR, "segments.csv"))
    parser.add_argument("--flex-window", type=int, default=600)
    parser.add_argument("--start-segment", type=int, default=0)
    parser.add_argument("--end-segment", type=int, default=None, help="Last segment index (inclusive).")
    parser.add_argument("--tag", default="carry", help="State folder suffix; use a new tag to start fresh.")
    parser.add_argument("--no-lookahead", action="store_true",
                        help="Do not forbid lines that dead-end later on a train's route (the pre-7-Oct behaviour).")
    args = parser.parse_args()
    STATE_DIR = os.path.join(RESULTS_DIR, f"directional_state_{args.tag}")
    run(args.segments, args.flex_window, args.start_segment, args.end_segment, not args.no_lookahead)
