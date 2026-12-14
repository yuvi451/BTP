"""Which train is decided in which segment, and the per-segment allowance counter. See README.md section 4.2 (the two-pass
method).

Pass A = trains running with increasing trunk order, segments solved 0, 1, 2, ...; pass B = the others,
segments solved in reverse. A train's home is the lowest segment it touches (A) / the highest segment owning one
of its stations (B, a segment owning its stations except its first). A later segment schedules the train only
if it passes that segment's pin station (then the train is pinned there, not re-decided). Two corrections: a
segment never schedules a train it holds no block of ("block-less"), and every block of a route lies in a
segment that schedules the train ("hole filling").
"""
import logging
from dataclasses import dataclass, field

from btp.problem.rules import allowance_step, counter_states, required_halts
from btp.problem.timetable import KEYS

log = logging.getLogger(__name__)


@dataclass
class Assignment:
    include_a: dict = field(default_factory=dict)   # segment -> train numbers pass A schedules there
    include_b: dict = field(default_factory=dict)   # segment -> train numbers pass B schedules there
    fixed_a: dict = field(default_factory=dict)     # segment -> pass-A trains touching it (held fixed in pass B)
    blockless: dict = field(default_factory=dict)   # "A"/"B" -> segment -> trains removed for owning no block
    n_forward: int = 0
    n_backward: int = 0

    def trains(self, start, end):
        """Every train either pass schedules in segments start..end."""
        return {t for k in range(start, end + 1) for t in self.include_a[k] + self.include_b[k]}


def extend_segments(segments, schedule=None):
    """Each segment also gets the next segment's second station, so neighbours share a whole block. With the
    schedule, a window also gets every station a train's route passes between two of its stations (close_gaps)."""
    extended = []
    for i, stations in enumerate(segments):
        stations = list(stations)
        if i + 1 < len(segments) and len(segments[i + 1]) > 1 and segments[i + 1][1] not in stations:
            stations.append(segments[i + 1][1])
        extended.append(stations)
    if schedule is not None:
        close_gaps(extended, schedule)
    return extended


def close_gaps(extended, schedule):
    """Add to each window the stations a train's route passes between two of the window's stations.

    A loop beside the trunk (TNA-KLVA-MBQ-DIVA next to TNA-DIVA, with KLVA and MBQ hung off DIVA in the next segment)
    can leave a window with both ends of the loop but not its middle; the model would then join the block after the
    first end straight to the second end (the route keys nodes by the window's rows). Stations are appended, so the
    first two of every window (the pin stations) stay where they are. Repeats until nothing is added."""
    known = {s for w in extended for s in w}
    rows = schedule[schedule["MAVSTTNCODE"].isin(known)]
    routes = [g.tolist() for _, g in rows.groupby("MAVTRAINNUMBER", sort=False)["MAVSTTNCODE"]]
    on_route = {}
    for r, route in enumerate(routes):
        for s in route:
            on_route.setdefault(s, set()).add(r)
    added = 0
    for window in extended:
        have, grown = set(window), True
        while grown:
            grown = False
            candidates = set().union(*(on_route.get(s, set()) for s in have))
            for r in candidates:
                idx = [i for i, s in enumerate(routes[r]) if s in have]
                for s in (routes[r][i] for a, b in zip(idx, idx[1:]) for i in range(a + 1, b)):
                    if s not in have:
                        have.add(s)
                        window.append(s)
                        added += 1
                        grown = True
    if added:
        log.info("windows: %d station(s) added to close gaps in train routes (loops beside the trunk)", added)


def route_pairs(schedule, stations):
    """train number -> consecutive (station, next station) pairs of its route restricted to `stations`."""
    rows = schedule[schedule["MAVSTTNCODE"].isin(stations)]
    out = {}
    for number, g in rows.groupby("MAVTRAINNUMBER", sort=False):
        sts = g["MAVSTTNCODE"].tolist()
        out[int(number)] = list(zip(sts[:-1], sts[1:]))
    return out


def build_assignment(schedule, segments, extended, start, end, all_forward=False):
    """Assignment of the trains touching segments start..end (segments = without overlap, extended = with
    overlap).

    all_forward=True treats every train as running with the sweep (the single-pass scheme): all trains are then
    in include_a and include_b stays empty. The default (False) is the two-pass assignment, unchanged."""
    owner_a, owner_b = {}, {}
    for k in range(start, end + 1):
        for s in segments[k]:
            owner_a.setdefault(s, k)
        for s in segments[k][1:]:
            owner_b[s] = k
    range_stations = set(owner_a)
    position = {}
    for stations in segments:
        for s in stations:
            position.setdefault(s, len(position))
    #Direction from the first and last CORRIDOR station of each train (a route may run beyond the corridor).
    grouped = schedule[schedule["MAVSTTNCODE"].isin(position)].groupby("MAVTRAINNUMBER")["MAVSTTNCODE"]
    firsts, lasts, stations_of = grouped.first(), grouped.last(), grouped.apply(set)

    seg_sets = [set(s) for s in extended]
    a = Assignment(include_a={k: [] for k in range(start, end + 1)}, include_b={k: [] for k in range(start, end + 1)},
                   fixed_a={k: [] for k in range(start, end + 1)})
    direction = {}
    for number in stations_of.index:
        touched = stations_of[number] & range_stations
        if not touched:
            continue
        forward = True if all_forward else position[lasts[number]] >= position[firsts[number]]
        direction[int(number)] = forward
        a.n_forward += forward
        a.n_backward += not forward
        home_a = max(min(owner_a[s] for s in touched), start)
        home_b = min(max(owner_b.get(s, start) for s in touched), end)
        for k in range(start, end + 1):
            if not stations_of[number] & seg_sets[k]:
                continue
            if forward:
                a.fixed_a[k].append(int(number))
                if home_a == k or (home_a < k and extended[k][0] in stations_of[number]):
                    a.include_a[k].append(int(number))
            else:
                pin_b = extended[k + 1][1] if (k < end and len(extended[k + 1]) > 1) else None
                if home_b == k or (home_b > k and pin_b is not None and pin_b in stations_of[number]):
                    a.include_b[k].append(int(number))
    _drop_blockless_and_fill_holes(a, schedule, range_stations, seg_sets, direction, start, end)
    return a


def _drop_blockless_and_fill_holes(a, schedule, range_stations, seg_sets, direction, start, end):
    """A segment schedules a train only if it holds one of the train's blocks (else it would re-decide a lone
    station whose next block another segment owns: the BIA seam), and every block of a train's route must lie in
    a segment that schedules the train (spur trains: the junction segments)."""
    filled, dropped = {"A": 0, "B": 0}, {"A": 0, "B": 0}
    blocks_of = route_pairs(schedule, range_stations)
    for include, label in ((a.include_a, "A"), (a.include_b, "B")):
        members = {k: set(v) for k, v in include.items()}
        a.blockless[label] = {}
        for k in list(members):
            keep = {n for n in members[k] if any(s1 in seg_sets[k] and s2 in seg_sets[k]
                                                 for s1, s2 in blocks_of.get(n, ()))}
            dropped[label] += len(members[k]) - len(keep)
            a.blockless[label][k] = members[k] - keep
            members[k] = keep
        for number, pairs in blocks_of.items():
            if direction.get(number) != (label == "A"):
                continue
            #A train may have no membership left (it lives on a spur whose home segment holds none of its blocks);
            #seeding it from block coverage below is what keeps it in the timetable, so do not skip it.
            mine = [k for k in range(start, end + 1) if number in members[k]]
            for s1, s2 in pairs:
                if any(s1 in seg_sets[k] and s2 in seg_sets[k] for k in mine):
                    continue
                options = [k for k in range(start, end + 1) if s1 in seg_sets[k] and s2 in seg_sets[k]]
                if not options:
                    continue
                pick = min(options) if label == "A" else max(options)
                members[pick].add(number)
                mine = sorted(set(mine) | {pick})
                filled[label] += 1
        for k in include:
            include[k] = sorted(members[k])
    if any(filled.values()) or any(dropped.values()):
        log.info("segment memberships: hole filling added A %d, B %d; dropped as block-less A %d, B %d",
                 filled["A"], filled["B"], dropped["A"], dropped["B"])


def route_blocks(rows):
    """A train's blocks in route order as the model builds them (unique, last one dropped)."""
    return list(rows["MAVBLCKSCTN"].unique()[:-1])


def chunk_counters(schedule, stations, length):
    """train number -> (blocks over the whole range, allowance counter before each block)."""
    rows = schedule[schedule["MAVSTTNCODE"].isin(stations)]
    out = {}
    for number, g in rows.groupby("MAVTRAINNUMBER", sort=False):
        blocks = route_blocks(g)
        out[int(number)] = (blocks, counter_states(blocks, length))
    return out


def counterflow_windows(schedule, stations, position, counters, length, flex):
    """Start windows for the trains that run against the sweep (single pass), which are decided destination-first.

    For such a train, b0 = its booked arrival at its first station in `stations`, M(s) = the model's minimum time from
    there to station s (required halts, running times and 2 x allowance, with the decomposition's counters) and b(s)
    its booked arrival at s. Returns number -> {station: (b0 - flex + M(s), max(b(s), b0 + M(s)) + flex)}: where a
    segment first decides the train at s, this replaces b(s) +/- flex, so the earlier part of its route can still
    start inside its window at b0 even when the model's minimum times exceed the booked ones."""
    rows = schedule[schedule["MAVSTTNCODE"].isin(stations)].copy()
    rows["_halt"] = required_halts(rows)
    out = {}
    for number, g in rows.groupby("MAVTRAINNUMBER", sort=False):
        sts = g["MAVSTTNCODE"].tolist()
        if len(sts) < 2 or position[sts[-1]] >= position[sts[0]]:
            continue
        blocks, states = counters.get(int(number), (route_blocks(g), None))
        if states is None or len(blocks) != len(sts) - 1:
            continue
        runtime = g.drop_duplicates("MAVBLCKSCTN").set_index("MAVBLCKSCTN")["MANRUNTIME"].to_dict()
        booked, halts = g["MANWTTARVL"].tolist(), g["_halt"].tolist()
        b0, m, windows = float(booked[0]), 0.0, {}
        for i, s in enumerate(sts):
            windows[s] = (b0 - flex + m, max(float(booked[i]), b0 + m) + flex)
            if i < len(blocks):
                allowance, _ = allowance_step(length(blocks[i]), states[i])
                m += halts[i] + float(runtime.get(blocks[i], 0) or 0) + 2 * allowance
        out[int(number)] = windows
    return out


def segment_offsets(segment_rows, counters):
    """train number -> counter value at its first block inside this segment (so allowances equal those of the
    undecomposed model)."""
    offsets = {}
    for number, g in segment_rows.groupby("MAVTRAINNUMBER", sort=False):
        blocks = route_blocks(g)
        whole, states = counters.get(int(number), ([], []))
        if blocks and blocks[0] in whole:
            offsets[int(number)] = states[whole.index(blocks[0])]
    return offsets


def merge_last_wins(indexed_states):
    """Merge result dicts in the given order, a later one overwriting the same (run, node). Returns
    (merged, owner) with owner[run][node] = index of the state that wrote it last."""
    merged = {key: {} for key in KEYS}
    owner = {}
    for idx, state in indexed_states:
        for train, nodes in state["Entry_Timings"].items():
            for key in merged:
                merged[key].setdefault(train, {}).update(state[key].get(train, {}))
            owned = owner.setdefault(train, {})
            for node in nodes:
                owned[node] = idx
    return merged, owner
