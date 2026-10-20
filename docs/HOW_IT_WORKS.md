# How it works

## The problem

For 1,211 trains on 318 stations, choose each train's **time** and **track** at every station and
block, so that no two trains are on the same track at the same time, every stop and every block takes
at least its minimum time, and the **total journey time is as small as possible**. The original code
builds this as one model and solves it with CP-SAT. For real traffic it does not finish (a real
300-train section found nothing in 2 h 24 min).

## The idea

Cut the corridor into small pieces, solve one piece at a time with the original model, and pass each
piece's decisions to the next.

The cutting is easy. **Joining the pieces so the full timetable is still valid is the hard part**, and
most of the work in this project is that.

## The steps

1. **Cut by traffic.** Count the *different trains* touching a group of stations (a union, not a sum:
   a train through 20 stations counts once). Close a segment at about 100. Result: 251 segments.
2. **Overlap.** Neighbouring segments share a whole block, so the track chosen at the shared station
   is valid on both sides.
3. **One home per train.** Each train is decided in exactly one segment.
4. **Hand over.** The next segment takes each train's arrival time and track at the shared station as
   fixed. It decides the departure itself.
5. **Two passes.** Trains running with our order first (pass A, segments 0→250), then the opposite
   trains going backwards (pass B, segments 250→0) with pass A's trains held fixed.
6. **Carry the extra-time counter.** A counter along each train's route decides which blocks get a
   flat allowance. Each segment starts it where the whole-route count would be.
7. **Remove dead-end tracks.** Before solving, forbid track choices that cannot lead to the end of a
   train's route.
8. **Branch rules.** Extra rules for side branches and junctions.
9. **Recovery.** If a segment is impossible, solve it together with its neighbour.
10. **Stitch and check.** Join all answers into one table, then test it with a separate checker.

## The pipeline: where the data is cut and how it moves on

```
RAW DATA (six CSVs in data/, paths set in code/config.py)
   │
   ▼  validate_data.py           →  data consistency report (optional, recommended first)
   │
   ▼  analyze_data.py            →  station tables (which trains touch which station)
   ▼  rmcp_decomposition.py      →  segments.csv  (segment number, station)
   │
   ▼  run_directional_pipeline.py            ← the main program
        │
        ├─ extend_segments()      each segment also gets the next one's 2nd station (overlap)
        ├─ build_assignment()     which train is decided in which segment, in which pass
        │
        ├─ for each segment, in order  ─────────────────────────────────────┐
        │    write_segment_csv()    cut the schedule down to this segment   │ ← the data is cut here
        │    timetabling()          solve it with the ORIGINAL model        │
        │    save_state()           save the answer for these trains        │
        │    merged_so_far()        the next segment reads the saved answers│ ← and fed forward here
        │ ◄──────────────────────────────────────────────────────────────┘
        │
        ├─ pass A (segments 0→250), then pass B (250→0)
        ▼
   merge_last_wins()  →  one table (.xlsx)
   │
   ▼  check_timetable.py, check_rules.py  →  verdict
```

The call chain for one solve is: `run_directional_pipeline.solve_a/solve_b` → `timetabling()` →
`Filtering` → `scheduling()` → `MIP_Heuristic` (the model) → `Data_Preparation`. All of these except
the first are the original files.

## The code, step by step

**Cut the corridor** (`rmcp_decomposition.py`). Walk along the main line, keeping the set of different
trains seen so far, and close the segment at about 100.
```python
current_train_set |= station_trains.get(station, set())     # union, not a sum
current_complexity = len(current_train_set)
if current_complexity >= target_complexity: ...             # close the segment here
```
Output: `segments.csv`, one row per (segment number, station).

**Overlap** (`extend_segments`).
```python
if orig[i + 1][1] not in stations:
    stations.append(orig[i + 1][1])     # borrow the next segment's second station
```

**Who belongs where** (`build_assignment`).
```python
home_a = max(min(owner_a[s] for s in touched), start)          # the train's home segment
if forward:
    if home_a == k or (home_a < k and seg_list[k][0] in stations_of[number]):
        include_a[k].append(int(number))                       # decided in segment k
```

**The data is cut here** (`write_segment_csv`). Each segment gets its own small schedule file.
```python
df = schedule[schedule['MAVSTTNCODE'].isin(stations) & schedule['MAVTRAINNUMBER'].isin(trains)]
df.to_csv(path)
```

**Solve** (unchanged original solver settings).
```python
solver.parameters.max_time_in_seconds = float(os.environ.get("BTP_SOLVER_TIME", 9000))
solver.parameters.num_search_workers = 1
solver.parameters.relative_gap_limit = 0.03
status = solver.Solve(obj.model)
```

**How the previous answer comes in** (`scheduling()` fixes values before solving).
```python
obj.model.Add(obj.Entry_Timings[train][pin_station] == obj_1['Entry_Timings'][train][pin_station])
obj.model.Add(obj.Line_Assigned[train][pin_station] == int(obj_1['Line_Assigned'][train][pin_station]))
# the exit time is NOT fixed: this segment decides it
```
In pass B, pass A's trains are fixed completely: entry, exit and line at every node.

**What comes out of a solve**: a dictionary, saved to disk (`A_seg123.pkl` or `B_seg123.pkl`).
```python
{'Entry_Timings': {train: {node: value}}, 'Exit_Timings': {...}, 'Line_Assigned': {...}}
```

**How the next segment gets it** (`merged_so_far`).
```python
states = [(j, load_state(state_path(pass_name, j))) for j in indices]
merged, _ = merge_last_wins(states)      # all earlier answers of this pass, the later one winning
return merged                             # this becomes obj_1 for the next solve
```

**Recovery**: if a segment is impossible (INFEASIBLE), solve it together with up to three neighbours.
If it only ran out of time (UNKNOWN), do not merge (the model would only get bigger): allow more time.

**Stitching**: a later segment overwrites an earlier one for the same train and node.
```python
merged[key].setdefault(train, {}).update(state[key].get(train, {}))
```

## What the extra pieces do, and why each exists

| Piece | The problem it solves |
|---|---|
| Overlap by one block | A track fixed at a segment's last station may have no valid way onward |
| Two passes | A train running against our order had its boundary time set by a segment that never saw the track before it |
| Home segment | With overlaps a station sits in three segments; a train would be decided three times, differently |
| Counter carried over | Restarting the extra-time counter gave every train less required time (3.66% *better than optimal*, which is impossible) |
| Track lookahead | A segment can choose a track that dead-ends a few blocks later in the next segment |
| Branch rules | Blocks in no segment; start-window clashing with a pinned time; values re-decided by a later segment |
| Recovery by merging | A genuine contradiction between a segment and the values handed to it |

Each of these exists because something broke. The full story is in `03_HISTORY_OF_PROBLEMS.md`.

## The three-move core

> **cut the schedule → solve with the original model → save the answer and feed it to the next one**

Repeated 502 times (251 segments in each of the two passes).
