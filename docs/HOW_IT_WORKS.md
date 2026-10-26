# How it works

## The problem

For the trains of the HWH–CSMT corridor (1,211 trains on 318 stations in the data behind the documented runs),
choose each train's **time** and **track** at every station and block, so that no two trains are on the same
track at the same time, every stop and every block takes at least its minimum time, and the **total journey
time** is as small as possible. As one CP-SAT model this does not finish for real traffic (a real 300-train
section found nothing in 2 h 24 min).

## The idea

Cut the corridor into small pieces, solve one piece at a time with the same model, and pass each piece's
decisions to the next. The cutting is easy. **Joining the pieces so the full timetable is still valid is the
hard part**, and most of the work in this project is that.

## The steps

1. **Cut by traffic.** Count the *different trains* touching a group of stations (a union, not a sum: a train
   through 20 stations counts once). Close a segment at about 100. Result: 251 segments.
2. **Overlap.** Neighbouring segments share a whole block, so the track chosen at the shared station is valid on
   both sides.
3. **One home per train.** Each train is decided in exactly one segment.
4. **Hand over.** The next segment takes each train's arrival time and track at the shared station as fixed. It
   decides the departure itself.
5. **Two passes.** Trains running with our order first (pass A, segments 0→250), then the opposite trains going
   backwards (pass B, segments 250→0) with pass A's trains held fixed.
6. **Carry the extra-time counter.** A counter along each train's route decides which blocks get a flat
   allowance. Each segment starts it where the whole-route count would be.
7. **Remove dead-end tracks.** Before solving, forbid track choices that cannot lead to the end of a train's route.
8. **Branch rules.** Extra rules for side branches and junctions.
9. **Obstacles.** A train a segment does not schedule, but whose times there an earlier segment already fixed,
   is held in place so the segment's own trains cannot run into it.
10. **Recovery.** If a segment is impossible, solve it together with its neighbour.
11. **Stitch and check.** Join all answers into one table, then test it with a separate checker.

## The pipeline: where the data is cut and how it moves on

```
RAW DATA (the CSVs in data/)                       btp/problem/data.py reads them once per instance
   │
   ▼  btp.tools.validate_data          →  data consistency report (optional, recommended first)
   ▼  btp.tools.analyze --route …      →  station tables (which trains touch which station)
   ▼  btp.tools.segments --target 100  →  segments.csv  (segment number, station; the 251 in use are
   │                                        experiments/segments_251.csv)
   │
   ▼  python -m btp.run --approach directional --instance …      (btp/approaches/directional.py)
        │
        ├─ extend_segments()      each segment also gets the next one's 2nd station (overlap)
        ├─ build_assignment()     which train is decided in which segment, in which pass
        │                         (btp/decomposition/assignment.py, computed once per instance)
        ├─ for each segment, in order  ─────────────────────────────────────────┐
        │    Directional._rows()      cut the schedule down to this segment      │ ← the data is cut here
        │    solve_slice()            solve it with the one CP-SAT model         │
        │    StateStore.save()        keep the answer for these trains           │
        │    _merged_so_far()         the next segment reads the kept answers    │ ← and fed forward here
        │ ◄──────────────────────────────────────────────────────────────────┘
        ├─ pass A (segments 0→250), then pass B (250→0)
        ▼
   merge_last_wins()  →  one table  →  btp/pipeline/metrics.py: independent checks, the TA's block_overlap checks,
                                        objective  →  results/
```

One solve, `btp.problem.solver.solve_slice()`: `select_trains()` (filtering.py) → `prepare()`
(preprocessing.py, also `connection_rules()`) → `TimetableModel` (model.py) → `restrict_lines` (lookahead),
`pin_boundary`, `hold_fixed` → CP-SAT.

## The code, step by step

**Cut the corridor** (`btp/decomposition/segments.py`). Walk along the main line, keeping the set of different
trains seen so far, and close the segment at about 100.
```python
self.trains |= self.station_trains.get(station, set())     # union, not a sum
self.complexity = len(self.trains)
if cur.complexity >= target: ...                            # close the segment here
```

**Overlap** (`extend_segments`).
```python
if segments[i + 1][1] not in stations:
    stations.append(segments[i + 1][1])     # borrow the next segment's second station
```

**Who belongs where** (`build_assignment`).
```python
home_a = max(min(owner_a[s] for s in touched), start)                 # the train's home segment
if forward:
    if home_a == k or (home_a < k and extended[k][0] in stations_of[number]):
        a.include_a[k].append(int(number))                           # decided in segment k
```

**The data is cut here** (`Directional._rows`): the schedule rows of this segment's stations and trains.

**Solve** (the settings from `[settings]` in `experiments/config.toml`).
```python
solver.parameters.max_time_in_seconds = float(settings.time_limit)     # 9000 s by default
solver.parameters.num_search_workers = settings.workers                # 1
solver.parameters.relative_gap_limit = settings.relative_gap           # 0.03
```

**How the previous answer comes in** (`TimetableModel.pin_boundary` fixes values before solving).
```python
self.model.Add(self.entry[name][station] == decided[station])     # the exit is left to this segment
self.model.Add(self.line[name][station] == int(pinned["Line_Assigned"][name][station]))
```
In pass B, pass A's trains are fixed completely: entry, exit and line at every node (`hold_fixed`); so are the
obstacles of step 9 in either pass.

**What comes out of a solve**: a result dict, kept per segment (in memory, or as `A_seg123.pkl` / `B_seg123.pkl`
under `output/state/directional_<tag>/` when the variant has a `tag`, so a stopped run resumes).
```python
{'Entry_Timings': {train: {node: value}}, 'Exit_Timings': {...}, 'Line_Assigned': {...}}
```

**How the next segment gets it** (`_merged_so_far`): all earlier answers of the pass, merged, the later one
winning; this is what the next solve is pinned to.

**Recovery**: if a segment is INFEASIBLE, solve it together with up to three neighbours. If it only ran out of
time (UNKNOWN), do not merge (the model would only get bigger): allow more time.

**Stitching**: a later segment overwrites an earlier one for the same train and node (`merge_last_wins`).

## What the extra pieces do, and why each exists

| Piece | The problem it solves |
|---|---|
| Overlap by one block | A track fixed at a segment's last station may have no valid way onward |
| Two passes | A train running against our order would have its boundary time set by a segment that never saw the track before it |
| Home segment | With overlaps a station sits in three segments; a train would be decided three times, differently |
| Counter carried over | Restarting the extra-time counter in each segment would give every train less required time than the one-model solve (a result *better than optimal*, which is impossible) |
| Track lookahead | A segment can choose a track that dead-ends a few blocks later in the next segment |
| Branch rules | Blocks in no segment; start-window clashing with a pinned time; values re-decided by a later segment |
| Recovery by merging | A genuine contradiction between a segment and the values handed to it |
| Obstacles | Two trains of adjacent segments meeting on the shared block without either model seeing the other |
| All lines covered by no-overlap | Lines numbered above a node's line count would have no no-overlap rule |

## Other decompositions

The steps above are the method in use (`directional`; in `segmented` terms, cut `current` with scheme
`two_pass`). `segmented` swaps the cut (where the boundaries go: basic division, current, congestion on stations or
block lines, train weights, junctions; `btp/decomposition/cuts/`) and the scheme (`two_pass`, or `single_pass` with
both directions in one sweep) and picks a run type (`first_feasible` or `timed`); the model, pins, recovery and
checks stay the same. `priority_groups` cuts by train instead of by place. The comparison of the 26 Oct meeting is
suite `meeting` (`python -m btp.run --suite meeting --instance …`). Formulas, an example and the edge cases:
`docs/DECOMPOSITION_STRATEGIES.md`; how to add one: `docs/ADDING_A_CUT_OR_SCHEME.md`.

## The three-move core

> **cut the schedule → solve with the model → keep the answer and feed it to the next one**

Repeated 502 times (251 segments in each of the two passes).
