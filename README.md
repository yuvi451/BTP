# Decomposition for railway timetabling on the HWH–CSMT corridor

An IIT Delhi B.Tech project (BTP, project I3). This file is the only documentation: it explains the problem, the
results, the model, the methods, the data and the code, and it is written so that a person or an AI agent can continue
the work from it alone.

## 1. The problem and the answer

The Indian Railways working timetable (the **WTT**) for the Howrah (HWH) to Mumbai CSMT corridor is planned largely by
hand. The question is how much waiting it holds. For the 1,211 trains of the corridor (318 stations), a CP-SAT model
chooses every train's time and track at every station and stretch of line between stations. It must keep two trains
off the same track at the same time, and it minimises the **total journey time**: the sum, over all trains, of the time
from the first to the last station. One model of the whole corridor is too large to solve, so the corridor is cut
into pieces (**segments**) that are solved one after another and joined.

**Answer.** Cutting the corridor where it is busy and solving it in **two passes** (first the trains running towards
CSMT, then the trains running the other way, fitted around them) gives a valid timetable. The best one is **9.34 %
shorter** in total than the WTT: 23.2 minutes less per train on average, 468 hours less over one journey of every
train. It is at most 3.8 % from the best total any timetable could have. The railway's own validator found no
conflict in it. Every attempt to solve both directions in a single sweep failed.

## 2. Results

### How to read the numbers

- **Total journey time** of all 1,211 trains, each counted once (one journey of its weekly pattern). Lower is better.
- **WTT total**: 18,051,060 s (5,014 h; 248 min per train on average).
- **Lower bound**: 15,763,658 s. This is the sum of every train's **minimum journey**: its required stops plus its
  minimum running times, as if it were alone on the corridor. No timetable can beat it. The WTT is 14.51 % above it.
- **vs WTT**: (our total − WTT total) / WTT total. Negative means faster than the railway.
- **Valid**: the independent check (section 3.4) finds no broken rule, the course TA's overlap checker finds no
  overlap, and every train and station is present.
- **First feasible** runs stop each segment at its first valid answer. **Timed** runs let each segment improve its
  answer for up to 600 s, or until it is proven within 3 % of the best possible for that segment.

Settings of every run: one CP-SAT worker, seed 1, 3 % gap, start window ±600 s, 600 s per segment (timed) or 3,600 s
as a cap (first feasible). Times are wall-clock hours on one core of the lab cluster (Intel Xeon Gold 6338).

### 2.1 The valid timetables

| Method | Total (s) | vs WTT | Saved per train | Above lower bound | Source |
|---|---|---|---|---|---|
| M1 cut (busy stations, about 62 segments), two passes, timed | **16,365,502** | **−9.34 %** | 23.2 min | 3.82 % | B |
| M2 cut (busy tracks, threshold 4), two passes, timed | 16,397,016 | −9.16 % | 22.8 min | 4.02 % | B |
| current cut (251 segments), two passes, timed | 16,519,429 | −8.485 % | 21.1 min | 4.79 % | A |
| M2 cut, two passes, first feasible | 16,838,163 | −6.72 % | | | B |
| M1 cut, two passes, first feasible | 16,872,289 | −6.53 % | | | B |
| current cut, two passes, first feasible | 16,993,673 | −5.86 % | 14.6 min | 7.80 % | A |
| M3 cut (occupation weights, threshold 4), two passes, first feasible | 17,138,712 | −5.05 % | | 8.72 % | B |
| priority, 24 groups, first feasible and timed (same total) | 17,216,267 | −4.62 % | 11.5 min | 9.21 % | B |

Sources:
- **A**: commit `c55717d` (the comparison of 29–30 Oct); both totals are also in
  `reports/wave8_and_previous_results_v2.xlsx`.
- **B**: `reports/wave8_and_previous_results_v2.xlsx`, sheets "Previous model" and "All runs". **Not verified
  here.** These runs were made on the cluster (the sheet cites its `results_table.csv`). Their run folders are not in
  this repository, and `experiments/config.toml` has no variant for them (section 6.3).

"Saved per train" is (WTT − total) / 1,211 and "above lower bound" is total / 15,763,658 − 1. Both are computed from
the totals and agree with the spreadsheet. −8.485 % is printed as −8.49 % in `c55717d` and as −8.48 % in the reports.

**The best timetable in detail** (M1, two passes, timed). The evidence is in `output/m1_two_pass_timed/`, which is
not in the repository: it is derived from the NDA data (available from the authors):
- `timetable_ta_layout.xlsx`: the timetable itself, in the TA's layout. `python -m btp.tools.check --input` on it
  finds no broken rule.
- `per_train_vs_wtt.csv`: made by `compare_with_railway`. 75.9 % of trains are faster than in the WTT; the median
  train saves 12 min; 5.7 % lose more than 15 min. The per-train savings add up to the same 1,685,558 s.
- `ta_overlap_check.txt`: the TA's two overlap checks, both empty.
- `railway_validation_report.pdf`: the railway's own validator. It shows 0 block, 0 station and 0 platform conflicts
  (the WTT itself has 934, 134 and 134). As the railway measures it, total time is −9.6 % (268,380 min against
  296,953 min).
- `railway_switch_audit.csv`: the 3,891 track-switch moves the railway flagged (section 9).

**The two timetables of commit `c55717d`** (current cut, two passes) in more detail:

| | First feasible | Timed |
|---|---|---|
| trains scheduled / expected; (train, node) rows | 1,211 / 1,211; 93,475 | 1,211 / 1,211; 93,475 |
| broken rules, line conflicts, start-window violations, TA overlaps | 0, 0, 0, 0 | 0, 0, 0, 0 |
| solves (statuses) | 470 (376 OPTIMAL, 94 FEASIBLE) | 340 (328 OPTIMAL, 11 FEASIBLE, 1 FEASIBLE_AFTER_TIMEOUT) |
| segments merged after an infeasible one | 9 | 5 |
| hand-overs compared / mismatches | 41,219 / 0 | 41,219 / 0 |
| mean journey vs WTT: 628 forward / 583 backward trains | −1,329 s / −383 s | −1,509 s / −1,002 s |
| time | 2.2 h | 3.3 h |

Both also pass the TA's own week expansion (`check --ta-week`): 305,668 week rows, the same as ours, with 0 overlaps.

### 2.2 What failed (commit `c55717d`, suites `meeting` and `extras`)

| Strategy (config variants) | Segments | First feasible | Timed |
|---|---|---|---|
| current cut, single pass (`current1p_*`) | 251 | stuck at segment 88, 2.3 h | segment 116, 8.7 h |
| M1, single pass (`m1_*`) | 62 | segment 10, 12.7 h | segment 12, 11.7 h |
| M2, single pass (`m2_*`) | 58 | segment 8, 3.4 h | segment 8, 3.3 h |
| M3 weights 1/2/3, single pass (`m3_*`) | 60 | segment 7, 6.3 h | segment 25, 4.8 h |
| M1 counted by running days (`m1_daily_first`) | 62 | segment 13, 8.1 h | – |
| M3 occupation (`m3_occupation_first`) | 58 | segment 7, 5.5 h | – |
| junctions (`junctions_*`) | 124 | segment 40, 6.0 h | segment 42, 3.8 h |
| 7 equal parts (`parts7_*`) | 7 | no answer for part 1 (230 trains) in 3,600 s | none in 600 + 3,600 s |
| priority, 3 groups (`priority_*`) | – | no answer for group 1 (about 404 trains) in 3,600 s | none in 600 + 3,600 s |

"Stuck at segment k" means: segment k alone, then merged with up to 6 earlier segments, then with start windows
widened up to ±7,200 s, was each proven impossible or found nothing in its time limit. From the reports (B): M3 with
two passes, timed, stopped at pass-B segment 72 (it timed out); priority with 6 and 12 groups also failed.

### 2.3 Why

- **Why one model fails.** The whole corridor as one model has about 1 million variables (wave 8 below:
  1,015,663 variables, 2,423,617 constraints) and found no answer in 2 h. Pieces with a few hundred trains behave the
  same: a 7-part piece of 230 trains, or a priority group of about 400 trains over the whole corridor, found nothing
  in an hour.
- **Why two passes work and a single pass does not.** In a single pass, a train running against the sweep meets the
  sweep at its destination end first. That segment fixes when it arrives there. The segments towards its origin must
  then fit the earlier part of its journey before that fixed time: a deadline, and waiting cannot help meet a
  deadline. In two passes every train is decided in the order it travels. Its past is fixed and its future is free,
  so it can always wait behind a train in its way. Evidence:
  - Windows that start from where a counter-flow train can come from (section 4.3) moved the first failures later
    (current cut: segment 30 → 88/116; junctions: 28 → 40/42).
  - Solved without the hand-over pins, failing windows of the current and junction cuts were feasible in 30–80 s.
    So the pins cause the failure, not the traffic.
  - M2's first segments were feasible only with ±3,600 s windows or one direction at a time.
  - In wave 8 (below), 16 of 20 single-pass runs were proven impossible at their second segment within about 2 s.
- **Why the M1 cut beats the 251-segment cut.** Its segments are short where stations are busy and long where they
  are quiet, so each busy area is solved whole (62 segments against 251). This comes from single runs of different
  code versions, so it is not proven better.
- **Why timed beats first feasible.** By 2.4 to 2.8 points (current, M1, M2), because each segment is optimised,
  not just made valid. Timing costs about 1.5 times the run time (current cut: 3.3 h against 2.2 h).
- **Why forward trains gain more.** Pass A places them on an empty corridor; pass B fits the backward trains around
  them. In the WTT-comparison table above, timed runs narrow the gap (backward −383 s → −1,002 s).

### 2.4 Other measurements (from the reports, not verified here)

From `reports/wave8_and_previous_results_v2.xlsx`:
- **Repair** (section 4.5) on the corridor. M1 and M2 two-pass timed: 0 % change (41 steps, none improving, 2 h).
  M3 occupation first feasible: −0.41 %. Priority 24 groups timed: −0.01 %.
- **Wave 8**: 46 runs at 10 and 20 segments with a different model, "the TA's rewritten CP-SAT formulation (lean line
  literals)", which is **not in this repository**. Four were valid:
  - priority 10 groups, first feasible: −5.70 % (17,021,606 s);
  - M1 20 segments, two passes, first feasible: −6.16 % (16,939,253 s);
  - priority 20 groups, first feasible and timed: −5.53 % (17,052,190 s).
- **Who waits** (also in `reports/I3_Endterm_Report_v3.docx`). Waiting is a train's journey minus its minimum journey. The 20 % of trains that wait most carry
  83–88 % of all waiting, and they are long-route trains (median 62 stations against 21), not short local trains.
  77–86 % of waiting is at stations. Most waiting is at BSL, BDI and JL.

From `reports/BTP_Endterm_Presentation_v9.pptx`:
- **Fewer segments** (M1, two passes, timed; segments per direction):
  - 62: −9.34 %;
  - 30: proven impossible at pass-B segment 27 (4.2 h);
  - 15: −8.52 % (7.0 h);
  - 8 and 4: no answer within the time limit.
- **Reversed pass order** (CSMT → HWH trains first): proven impossible in the second pass (5.1 h). The normal order
  gave −8.75 % in 3.5 h; the slide does not name the cut.
- **About 1,700 train-hours saved per week (10.6 %)**, counting every running day.

## 3. The model

One CP-SAT model is used by every method (`btp/problem/model.py`, solved by `btp/problem/solver.py`). CP-SAT is
Google OR-Tools' constraint solver. It returns OPTIMAL, FEASIBLE (an answer, not proven best), INFEASIBLE (proven
impossible) or UNKNOWN (no answer within the time limit, which is not a proof that none exists).

### 3.1 Variables

A train's route alternates **stations** (`BSL`) and **blocks** (`BSL-BDI`, the line between two stations; `A-B`
and `B-A` are the same physical block). A station or block is a **node**. Each node has numbered tracks
(**lines**). For train t and node v the model chooses:
- E(t,v), X(t,v): entry and exit time, in seconds from the start of the week;
- ℓ(t,v): the line used.

Each train is modelled once, as its weekly pattern (`<number>_0`), and repeated on every day it runs.

### 3.2 Constraints

```
Domains      E, X ∈ [0, 21·86400]     X − E ∈ [0, 14400]     ℓ ∈ [1, 100]
Continuity   X(t,v_i) = E(t,v_{i+1})                            leaving one node is entering the next
Lines        exactly one allowed pair (a,b) ∈ P(v_i, v_{i+1}):  ℓ(t,v_i) = a and ℓ(t,v_{i+1}) = b
Stops        X(t,s) − E(t,s) ≥ h(t,s)                           at least the required stop
Blocks       E(t,s') − E(t,b) ≥ r(t,b) + 2·α(t,b)               s' = the station after block b
Allowance    α = ⌊4.8·L_b⌋ s each for engineering and traffic, except: a counter c starts at 0 at the train's
             first block; c ← c + L_b; when c ≥ 25 km, α = 60 s and c ← c − 25
Start        o_t − 600 ≤ E(t, first node) ≤ o_t + 600           o_t = booked start
No overlap   per physical node and line: the intervals [E + 86400·d, X + 86400·d) for every running day d of
             every train using it, and the same shifted by one week (604,800 s), do not overlap
Objective    minimise Σ_t ( E(t, last node) − E(t, first node) )
```

In words:
- **Required stop** h(t,s) is the booked stop time `MANCSTPGTIME`, raised to 300 / 600 / 1,200 s for a reversal /
  crew change / engine change (`btp/problem/rules.py`).
- **Minimum running time** r(t,b) is from the WTT.
- **Allowances** α are extra minutes added to a block's running time, as the railway does.
- **Allowed pairs** P come from `Line_Connections`. Where it has no row for a (station, block) pair, the model uses
  the block's first station's pairs, un-flipped, at a train's last station (an open question, section 9). The same
  fallback decides which lines the no-overlap rule covers there.
- **No overlap** covers every line a train can use at a node: 1..N plus every line named in P. Some nodes number
  their lines above their count N (lines 1 and 3 of a 2-line block).
- **Running days.** Two trains that never run on the same day may use one line at the same time of day.

Two properties matter for cutting the corridor:
- The allowance counter has memory: a block's allowance depends on all blocks before it.
- No overlap is checked on the repeating week.

### 3.3 Which trains are scheduled

A train is scheduled if all of these hold (`btp/problem/filtering.py`):
- `Train_Master` has readable running days for it;
- its number does not start with 3, 4 or 9, and is at most 99,999;
- it does not visit a station of the slice twice. A train that visits a station twice cannot be represented, because
  nodes are keyed by name.

### 3.4 The independent check and the lower bound

`btp/problem/checks.py` re-derives every rule from the raw files, not from the model:
- duplicate rows agree, and routes alternate station and block;
- exit = next entry, and the start window holds;
- stops, running times with allowances, and allowed line pairs;
- no two trains on one line at once on the repeating week (every pair compared).

The TA's `reference/block_overlap.py` is also run, unchanged (`btp/problem/ta_validate.py`). The scoring
(`btp/pipeline/metrics.py`) calls a timetable **feasible** only if both find nothing and every expected train and node
is present. The lower bound is `minimum_journeys` in `btp/approaches/repair.py`. It ignores all conflicts between
trains, so it is weak.

## 4. The methods

Cutting the corridor is easy; joining the pieces so the whole timetable stays valid is the hard part. Every method
returns one timetable table, which is scored the same way. A method is an **approach** (`btp/approaches/`):

| Approach | What it does |
|---|---|
| `monolithic` | the whole instance as one model; its proven bound gives `gap_to_bound_pct` |
| `directional` | two passes over the instance's segment file (section 4.2) |
| `segmented` | any cut, either scheme (`two_pass` or `single_pass`), either mode, chosen in the config |
| `priority_groups` | trains in groups by importance, each group solved over the whole instance around the earlier ones |
| `repair` | improves a finished timetable a few trains at a time |

**Modes.** `first_feasible` stops each solve at its first answer, with the time limit only a cap. `timed` optimises
until the time limit or the 3 % gap. A timed solve that finds nothing goes on to its first answer for up to
`timeout_fallback` (3,600 s), with status FEASIBLE_AFTER_TIMEOUT.

### 4.1 Cuts (`btp/decomposition/cuts/`)

The **trunk** is the main line: the longest shortest path of the station graph, found by two breadth-first searches.
A **spur station** off the trunk joins the segment of the trunk station it hangs off. Neighbouring segments share
their boundary station.

| Cut | Rule |
|---|---|
| `equal_parts` | `parts` stretches with the same number of trunk stations |
| `current` | grow a segment until it touches `budget` = 100 different trains (counting the union of trains at its stations, not the sum); close at a junction up to 3 stations ahead if that stays under 1.2 × budget. This gives the 251 segments of `experiments/segments_251.csv` |
| `metric_m1` | load of a station = different trains there / its lines ("busy stations") |
| `metric_m2` | load of a block = different trains on it, both directions / its lines ("busy tracks") |
| `metric_m3` | load of a station = Σ weights / lines: 1 per passing train, 2 per stopping train, 3 per train starting or ending there; or `weighting = "occupation"`: Σ (days a week / 7) × (stop + 60 s) / (lines × 86,400) |
| `junctions` | boundaries at trunk junctions; stretches over `max_trains` different trains are split |

A metric cut walks the trunk adding loads. It closes a segment when the sum would pass `threshold` × the median
station load. Other options:
- `n_segments` asks for a number of segments instead;
- `rule = "valley"` moves the boundaries to the quietest stations;
- `day_weighted = true` counts a train by days a week / 7.

On the corridor, threshold 7 gives 58 to 62 segments for M1–M3, 13 gives about 30, and 46 gives 8. A segment cannot
be lighter than its busiest station (about 390 trains), so below about 6 the cut gets no finer.

Example on the synthetic corridor (M3, threshold 2.5; median load 6.0, so the limit is 15):
- station loads: CSMT 3.75, F 2.00, E 4.33, D 6.25, C 12.00, B 6.33, HWH 6.00;
- segments: `[CSMT, F, E] [E, D] [D, C] [C, B, HWH]` (checked in `tests/test_tools.py`).

### 4.2 Two passes (`directional`, or scheme `two_pass`)

1. **Overlap.** Each segment also takes the next segment's second station, so neighbours share a whole block.
   Otherwise a line fixed at a segment's last station may have no way onward. A segment also takes any station that a
   train passes between two of its stations (a loop beside the trunk).
2. **Pass and home.**
   - A **forward** train's last corridor station is further along the trunk than its first. Forward trains are pass
     A; the others are pass B.
   - A pass-A train's **home** is the lowest segment it touches. It is also solved in each later segment whose first
     station it visits. Pass B mirrors this from the top.
   - A train is dropped from a segment where it holds no whole block. It is added to a segment holding any block of
     its route that no other segment covers (`btp/decomposition/assignment.py`).
3. **Order.** Pass A solves segments 0 → 250; pass B solves 250 → 0 with every pass-A train held fixed.
4. **Hand-over.** A train already decided by an earlier segment of the same pass is **pinned**: its entry time and line
   at the shared boundary station are fixed.
   - Its exit there is left free; fixing it made counter-flow trains infeasible.
   - Nodes before the pin are fixed fully, and so is its last node if already decided, so a later segment cannot
     overwrite them.
   - The start window applies only to trains with nothing decided yet.
5. **Obstacles.** A train decided elsewhere but not scheduled here is held fixed where it is. Otherwise two trains
   of neighbouring segments could meet on the shared block with neither model seeing the other.
6. **Counter carried.** Each segment starts the allowance counter where the whole route would have it. Restarting
   it removed about 170 s of required time per train, giving totals below the true optimum.
7. **Line lookahead.** Lines from which a train cannot reach the end of its route are removed in advance
   (`btp/decomposition/lookahead.py`).
8. **Recovery.** A segment proven impossible is solved again merged with up to `max_merge_back` (3) segments of the
   same pass solved before it. A timed-out segment is not merged, because merging only makes it bigger. If it is
   still impossible, its start windows are widened 2, 4, 8 × 600 s up to `relax_window_to` (7,200 s), alone and
   merged. Each widening is listed in the run's `relaxed`, and the scoring counts it as a window violation.
9. **Join.** For each (train, node), the last segment that solved it wins.

A `tag` saves each segment's answer under `output/state/directional_<tag>/`, so a stopped run resumes (`segmented`
adds the instance name to the tag). Use a new tag after any change of code or settings, or old answers are reused.

### 4.3 Single pass (scheme `single_pass`)

One sweep 0 → K−1 with both directions, merging up to 6 segments back. A train running against the sweep is first
decided at station s, at its destination end. There its window is [b0 − 600 + M(s), max(b(s), b0 + M(s)) + 600]:
- b0 is its booked time at its first corridor station;
- M(s) is the model's minimum time from there to s;
- b(s) is its booked time at s (`counterflow_windows`).

Any timetable that meets its start window then passes s inside this window. Its start window is also kept at its true
origin. It still fails (section 2.3).

### 4.4 Priority groups (`priority_groups`)

Rank trains by `key`: `route_length` (default), `stops` or `days`, largest first, ties by train number. Cut the
ranking into `groups` equal groups. Solve group g over the whole instance with groups 1..g−1 held fixed. A group
proven impossible is merged with up to `max_merge_back` earlier groups. With `groups = 1` this is the one-model solve.

### 4.5 Repair (`repair`)

Repair is a large-neighbourhood search. It starts from a valid timetable (`start`):
- none: run `segmented` with its defaults;
- a variant name: the newest feasible result of that variant on the instance;
- a path: that `solution.csv`.

It then repeats until `budget` s, `max_steps`, or no train is left to try:
1. A train's **delay** is its journey minus its minimum journey.
2. Take the most delayed train not tried since the last improvement. Free it and the `trains` − 1 trains that pass
   most of its stations and blocks within `near` s of it.
3. Hold every other train fixed. Solve the freed trains for `step_limit` s, starting from their current times.
4. Keep the answer if their total dropped; otherwise mark the train as tried.

The timetable is valid after every step and its total never rises. `python -m btp.compare --repair` tabulates
repair runs.

**What is guaranteed.** Each segment is solved within 3 % of its own best, or less well where it hits the time
limit. The joined timetable is a heuristic. It gives no feedback to earlier segments, and there is no bound for the
whole corridor beyond the weak lower bound. A segment often has several optimal answers. Which one CP-SAT returns
changes what later segments are pinned to, so any model change can move the corridor total either way.

## 5. Data

**The data is not in this repository.** It is six CSV files from CRIS (the railways' information system) and is under
NDA. Ask the project supervisor for it, then put the files in a folder named `data/` at the repository root, or
anywhere else and set `BTP_DATA_DIR=/path/to/folder`. Without the data, the tests, the smoke check and the synthetic
instances (`tiny`, `tiny_corridor`) still work; the real-corridor instances (`hwh_*`) and the tools need it.

Everything derived from the data is under the same NDA: `output/`, `results/`, timetables and per-train reports. These
folders are gitignored, and so is `reports/` (the slides and reports); the files of section 2 that live there are
available from the authors. Tools and logs print counts only; `--verbose` prints train numbers, so do not share those
logs. No code writes into the data folder (`btp/config.py`, `guard_not_data_dir`).

| File | Used for |
|---|---|
| `Train_Schedule_Visualisation_4.csv` | the WTT: one row per (train, station): the block to the next station (`MAVBLCKSCTN`), its parent block (`MAVCOABLCKSCTN`), times, run and stop times, flags |
| `Train_Master.csv` | running days (`MAVDAYSOFSRVC`), type, distance |
| `Station_Line.csv` | station lines; the model's line count is the number of distinct `MAVLINENUMB` |
| `Line_Connections_4.csv` | allowed (station line, block line) pairs |
| `Blocksctn.csv` | block length `MANINTRDIST`, line count `MANNUMBLINES`, signalling `MAVSGNLTYPE` |
| `Blocksctn_Line.csv` | per-line length (fallback block length), line numbering |

**What is in `data/`.** The HWH–CSMT extract:
- 47,343 schedule rows, 1,211 trains, 318 stations (310 on the trunk, 8 spur stations, 6 junctions);
- `Line_Connections_4.csv` has 99,611 rows in 5 columns (a leading unnamed index, no `MACRECVSENDFLAG`);
- `Train_Schedule.csv` (374,935 rows) is also there but not read.

Profile of the trains:
- running days a week: 1 day 530 trains, 2 days 144, 3 days 73, 4 days 34, 5 days 15, 6 days 51, 7 days 364
  (44 % run one day a week);
- visits: 84.3 % passing, 10.6 % stopping, 5.1 % starting or ending.

**Quirks** (measured on the all-India files; `python -m btp.tools.validate_data` re-measures any folder):
- **Times** are cumulative seconds from the start day.
- **Booked run** = `MANRUNTIME + MANACCTIME + MANDECTIME + MANTRFCALWC + MANENGGALWC + MANCONSTRAINTTIME` in all but
  15 rows.
- **Line numbers and names.**
  - A station line's **number** is `Station_Line.MANSEQNUMB`, which `Line_Connections` uses; `MAVLINENUMB` is its
    **name** (37 % contain letters).
  - A block line's number is `Blocksctn_Line.MANSEQNUMB`.
  - The WTT books lines by **name**, against the station and against the parent block (97.4 % and 98.9 % resolve;
    only 7 % of rows are booked).
- **Blocks with no lines.** Some blocks (AKT-KPNA, KPNA-NIA, R-WRC, JRMG-KTSH, …) have `MANNUMBLINES = 0` and no rows
  of their own. The model uses their parent block's lines and pairs.
- **Model slower than the booking.** On the corridor the model's minimum times exceed the booked ones on most blocks
  (30,143 `run_below_model_minimum`).
- **Cleaned on reading** (`btp/problem/data.py`):
  - rows with a non-numeric train number are dropped;
  - undecodable bytes in `Train_Master.csv` are replaced;
  - whole-number times stored as floats become integers.

## 6. How to run

### 6.1 Locally

Without the data (section 5), everything here except the last line works:

```
git clone https://github.com/yuvi451/BTP.git && cd BTP
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt    # Python >= 3.10
.venv/bin/python -m pytest -q                                         # the tests, synthetic data, about 2 min
.venv/bin/python -m btp.tools.smoke --suite meeting                   # every variant on the synthetic corridor
.venv/bin/python -m btp.run --list                                    # approaches, variants, instances, suites
.venv/bin/python -m btp.run --approach directional --instance tiny    # one run, seconds
.venv/bin/python -m btp.compare                                       # leaderboard: results/leaderboard.{md,csv}
.venv/bin/python -m btp.run --approach current2p_timed --instance hwh_0_19   # real data: 20 segments of the corridor
```

A whole-corridor run (`--instance hwh_corridor`) takes hours and is meant for the cluster (section 6.2).

**The config.** `experiments/config.toml` holds:
- the shared `[settings]`, the same for every approach;
- the **instances**:
  - `tiny`, `tiny_corridor`: synthetic data from `tests/fixtures/make_tiny_data.py`;
  - `hwh_0_19`: segments 0..19 of the 251;
  - `hwh_stretch_0_30`: the first 31 trunk stations;
  - `hwh_corridor`: everything;
- the named **variants** of each approach, and the **suites** (lists of variants).

`--time-limit S` overrides the time limit. `BTP_DATA_DIR`, `BTP_OUTPUT_DIR` and `BTP_RESULTS_DIR` move the folders.

**What a run writes.** Each run writes `results/<variant>/<timestamp>/`:
- `config.json`: settings, parameters, git commit, hash of the approach file;
- `run.log` and `summary.json`;
- per instance: `solution.csv`, `metrics.json`, `ta/` (the TA's files), and `error.txt` if it failed. A failed
  instance does not stop the run.

**Leaderboard columns:**
- `feasible`, `objective` (the total journey time, recomputed from the table);
- `gap_to_best_pct` (against the best feasible run on the instance);
- `gap_to_bound_pct` (one-model runs only, against CP-SAT's bound);
- `objective_vs_wtt_pct`, `violations`, `ta_overlaps`;
- trains scheduled / expected, runtime, solves, merges.

| Tool (count-only output) | Job |
|---|---|
| `python -m btp.tools.smoke [--suite S]` | every variant on the synthetic corridor; must end with `0 problem(s)` |
| `python -m btp.tools.check --input T [--window] [--complete] [--ta-week]` | every rule from the raw data, plus the TA's checks. `T` is a `solution.csv` or an `.xlsx` in the TA's layout. `--complete` compares station lists with the booking. `--ta-week` uses the TA's own week expansion (about 2 h on the corridor) |
| `python -m btp.tools.cut_report --suite S --instance I` | preview cuts without solving; also `--approach V` or `--cut C --param k=v`; writes the segment lists to `output/decomposition/` |
| `python -m btp.tools.compare_with_railway [--input T]` | our times against the WTT, per train to `output/reports/` |
| `python -m btp.tools.validate_data [--route HWH-CSMT]` | the raw data against itself, every problem as one row in `output/reports/` |

`compare_with_railway` without `--input` uses the newest `results/directional*/…/solution.csv`.

### 6.2 On the lab cluster (SLURM, Apptainer, Python 3.10)

The head node (`HEAD_NODE` below; ask the lab for its address) is where you edit, submit and read results; never solve on it. Jobs run inside
`/opt/shared/containers/lab_base_image.sif`, one core each. Copy the data only with the data owner's permission.

```
rsync -a --exclude .venv --exclude reports --exclude output --exclude results --exclude '__pycache__' \
      --exclude .pytest_cache BTP/ USER@HEAD_NODE:~/BTP/
ssh USER@HEAD_NODE 'chmod 700 ~/BTP'
cd ~/BTP && mkdir -p ~/libs slurm_logs           # once, on the head node
apptainer exec /opt/shared/containers/lab_base_image.sif python3 -m pip install --target $HOME/libs -r requirements.txt
sbatch --job-name=tests --time=01:00:00 --export=ALL,CMD=pytest,ARGS="-q" scripts/slurm_job.sh
python3 scripts/job_list.py --suite meeting --instance hwh_corridor --slurm    # one sbatch line per variant
squeue -u USER;  tail -30 slurm_logs/<name>_<jobid>.err
```

**The job scripts.** `scripts/slurm_job.sh` runs `python3 -m ${CMD:-btp.run} $ARGS`. `--time` and `--mem` on the
sbatch line override its defaults of 48 h and 16 GB. `scripts/job_list.py` reads the config without importing
`btp`, so it runs on the head node without the solver libraries.

**Memory measured on the whole corridor:**
- a segment run: 0.3–1.8 GB; reserve `--mem=4G`;
- a 7-part run: about 1.4 GB; reserve `8G` for `parts7_*`;
- a priority run: 4–5.5 GB; reserve `12G` for `priority_*`.

Keep `workers = 1` for deterministic results. Keep the OR-Tools version of `requirements.txt` fixed across a
comparison: `tests/test_model.py` hashes models built with 9.15.

### 6.3 Reproducing each result

- **Commit `c55717d` results (section 2.1 source A, and 2.2).** Check out the code each run's `config.json` names:
  - `5130038`: two passes first feasible, priority first feasible;
  - `38934d0`: two passes timed, priority timed;
  - `2daa78b`: 7 parts;
  - `0ec8dab`: every other single pass.

  Then: `python3 scripts/job_list.py --suite meeting --suite extras --instance hwh_corridor --slurm`, run the jobs,
  and `python -m btp.compare`.
- **The reports' results (source B).** There is no variant for these in the config. From the spreadsheet's labels
  (not verified), M1 two passes timed would be:

  ```toml
  [approaches.m1_2p_timed]
  module = "segmented"
  cut = "metric_m1"
  cut_params = { threshold = 7.0 }
  scheme = "two_pass"
  mode = "timed"
  time_limit = 600
  tag = "m1_2p_timed_v1"
  ```

  For M2 and M3 use `threshold = 4.0` (M3 with `weighting = "occupation"`). For 24 priority groups use
  `module = "priority_groups"` with `groups = 24`.
- **The segment file.** `python -m btp.tools.cut_report --cut current --param budget=100 --param use_instance=False
  --instance hwh_corridor` gives 251 segments. Five of them (40–42, 93, 96, around spur stations near BNDM/KCAB) differ
  from the recorded `experiments/segments_251.csv`, which an earlier code version made. The recorded file is the one
  the results used.

## 7. Code map

| File | What it does |
|---|---|
| `btp/run.py` | `python -m btp.run`: reads the config, runs approaches on instances, scores and stores each run |
| `btp/compare.py` | `python -m btp.compare`: the leaderboard; `--repair` the repair table |
| `btp/config.py` | folder locations (overridable by environment variables); refuses writes into `data/` |
| `btp/plugins.py` | finds approach and cut modules by file name |
| `btp/problem/data.py` | reads the six CSV files |
| `btp/problem/rules.py` | the rules shared by model, checks and decomposition: halts, allowances, running days, block names |
| `btp/problem/filtering.py` | which trains a model keeps |
| `btp/problem/preprocessing.py` | per-train inputs and allowed line pairs for the model |
| `btp/problem/model.py` | the CP-SAT model, plus pins, held trains, line limits and hints |
| `btp/problem/solver.py` | one solve (`solve_slice`), the shared `SolverSettings`, the modes |
| `btp/problem/timetable.py` | the timetable table and result dict; total journey time |
| `btp/problem/checks.py` | the independent rule checks |
| `btp/problem/ta_validate.py` | runs the TA's `reference/block_overlap.py` unchanged; converts to and from his layout |
| `btp/decomposition/analysis.py` | network tables (trains per station, blocks, edges) and the corridor's stations |
| `btp/decomposition/segments.py` | trunk, spur stations, the distinct-train segment walk, reading segment files |
| `btp/decomposition/assignment.py` | overlap, home segments, hand-over merging, allowance counters, counter-flow windows |
| `btp/decomposition/lookahead.py` | lines that can still reach the end of a route |
| `btp/decomposition/cuts/` | one file per cut; `context.py` holds what a cut can see, and `common.py` the shared helpers |
| `btp/approaches/` | one file per approach (section 4); `__init__.py` defines the `Solution` they return |
| `btp/pipeline/instances.py` | builds instances (segment files or corridor stretches) |
| `btp/pipeline/metrics.py` | scores a timetable independently of the approach |
| `btp/tools/` | `check`, `cut_report`, `compare_with_railway`, `validate_data`, `smoke`; `common.py` shared helpers |
| `experiments/` | `config.toml`, `segments_251.csv` |
| `reference/block_overlap.py` | the TA's validator, unchanged (a test pins its hash) |
| `scripts/` | `job_list.py`, `slurm_job.sh` (section 6.2) |
| `tests/` | pytest suite on synthetic data; expected outputs in `tests/fixtures/expected/` |
| `output/m1_two_pass_timed/` | evidence for the best timetable (section 2.1); not in the repository (NDA) |
| `reports/` | not in the repository: the slides, reports and results spreadsheet that section 2 cites (available from the authors) |

**Tests.** `.venv/bin/python -m pytest -q` runs them. After a deliberate change to the model or an approach,
`BTP_RECORD=1 .venv/bin/python -m pytest -q` rewrites `tests/fixtures/expected/`; review that diff.
- `test_model.py::test_model_optima` guards the formulation.
- Solver tests compare model hashes, statuses, objectives within the gap and (train, node) pairs, because CP-SAT can
  return another equally good timetable on another CPU.
- `tests/test_docs.py` runs the code blocks of section 8 and checks every path and command in this file.

## 8. How to extend

An approach or a cut is one new file, found by its file name (a name starting with `_` is ignored). Give it a variant
in `experiments/config.toml`, and the pipeline runs it with the shared settings, checks it independently and ranks
it. A fix to the model or the checks goes in `btp/problem/`, once.

### A new approach: minimal example

```python
"""One line: what this approach does."""
from btp.approaches import Solution
from btp.problem.solver import solve_slice
from btp.problem.timetable import result_to_frame

DEFAULTS = {"example_parameter": 1}      # parameters; a config variant may override them


def solve(instance, params):
    rows = instance.schedule_rows()
    result, stats = solve_slice(rows, instance.data, instance.settings)     # replace with your idea
    return Solution(result_to_frame(result), info={"solves": 1, "status": stats["status"]})
```

Save it as `btp/approaches/<name>.py`, then run `python -m btp.run --approach <name> --instance tiny`.

**`instance`** (`btp/pipeline/instances.py`) provides:
- `data` (read-only), `stations`, `trains` (`None` means every train at those stations), `schedule_rows()`,
  `settings`;
- on segment instances also `segments`, `extended`, `start`, `end`, `assignment`.

**`params`** is `DEFAULTS` updated with the variant's values.

**Rules for an approach:**
- Pass `instance.settings` to every solve unchanged, so the comparison stays fair.
- Return `Solution(timetable, info)`. `timetable` has one row per (train, node): `Train` (`"<number>_0"`), `Node`,
  `Entry_Time`, `Exit_Time`, `Line_Assigned`. `info` is stored but never trusted; only `best_bound` is used.
- Raise `btp.approaches.NotApplicable` if the approach does not fit the instance.

**Building blocks:**
- `solve_slice` options: `pinned`, `pin_station`, `fixed`, `distance_offset`, `line_domain`, `true_origins`,
  `start_bounds`, `hint`. It raises `NoSolution`.
- `btp/problem/timetable.py`: `subset`, `empty_result`, `journeys`.
- `btp/decomposition/assignment.py`: `extend_segments`, `build_assignment`, `merge_last_wins`.

### Worked example: split the trains by start time

```python
"""Time split: solve the trains in groups by start time of day, each group around the groups before it."""
from btp.approaches import Solution
from btp.problem.solver import solve_slice
from btp.problem.rules import train_number
from btp.problem.timetable import empty_result, result_to_frame, subset

DEFAULTS = {"groups": 2}


def solve(instance, params):
    rows = instance.schedule_rows()
    start = rows.drop_duplicates("MAVTRAINNUMBER").set_index("MAVTRAINNUMBER")["MANWTTARVL"] % 86400
    order = start.sort_values(kind="stable").index.tolist()
    size = -(-len(order) // params["groups"])                  # ceiling division
    done, solves = empty_result(), 0
    for g in range(params["groups"]):
        group = set(order[g * size:(g + 1) * size])
        if not group:
            continue
        decided = {train_number(t) for t in done["Entry_Timings"]}
        part = rows[rows["MAVTRAINNUMBER"].isin(group | decided)]
        result, _ = solve_slice(part, instance.data, instance.settings, fixed=done if decided else None)
        solves += 1
        new = subset(result, lambda n: n in group)
        for key in done:
            done[key].update(new[key])
    return Solution(result_to_frame(done), info={"solves": solves})
```

Save it as `btp/approaches/time_split.py`. With 2 and 4 groups, its total on `tiny` is within 5 % of the one-model
solve (`tests/test_docs.py`).

### A new cut

```python
"""Every n: a boundary every n trunk stations."""
from btp.decomposition.cuts.common import clean, segments_from_cuts

DEFAULTS = {"n": 10}


def cut(ctx, params):
    positions = range(params["n"], len(ctx.trunk) - 1, params["n"])
    return segments_from_cuts(ctx, clean(positions, len(ctx.trunk)))
```

Save it as `btp/decomposition/cuts/every_n.py`. A cut returns lists of stations in trunk order; neighbours share
their boundary station.
- `ctx` (`btp/decomposition/cuts/context.py`) gives the trunk, spurs, junctions, the trains at each station and the
  load tables.
- `validate_segments` refuses a bad cut with a clear message.

Use the cut in a variant with `module = "segmented"`, `cut = "every_n"`, `cut_params = { n = 10 }` and
`scheme = "two_pass"`. Preview it with `cut_report --approach <variant>`, and add it to the list in
`tests/test_cuts.py`.

## 9. Open issues and next steps

**Decisions needed:**
- **Connections with no rule.** Which orientation of the fallback line pairs (section 3.2) is physically right?
  `check` counts the pairs accepted only under the fallback separately.
- **Thresholds and weights are choices, not data:** threshold 7 (4 in the later M2/M3 runs), M3 weights 1/2/3, and
  the 60 s occupation clearance.
- **Day-weighted or plain counts** for the cuts.

**Gaps in reproducibility:** see section 6.3. The source-B variants and run folders are missing, the wave-8 model is
not in the repository, and the current code regenerates five segments of `segments_251.csv` differently.

**Known limits:**
- No optimality gap exists for the whole corridor. Where `monolithic` finishes (`hwh_0_19`, about 1 h per approach),
  the gap of the decomposition could be measured; this has not been run.
- Dense segments (around BSL, BDI, JL, MMR, NI, NGP, GO) end "feasible" rather than near-optimal.
- Railway rules are not in the model yet (from the railway validation): track switches (3,891 moves), booked stops
  (538 of 6,129 kept short), priority at overtakes (43 violations against the WTT's 29), a cap on slowing passenger
  trains (278 of 1,191 slower), and booked allowances (29,912 min against 33,967 min). Booked stops alone would add
  up to 2.8 %, so the −9.34 % will shrink.
- The TA's checker compares each row only with the row just before it on the same line, so it can miss an overlap.
  Our check compares every pair.

**Next steps:**
1. **Single pass.** Ask CP-SAT which pins clash in one failing segment (an infeasibility core). Then try a hand-over
   that does not fix a counter-flow train before the sweep reaches its origin.
2. **Optimality gap.** Run `monolithic` against the two-pass cuts on `hwh_0_19`.
3. **More solver power** for large pieces: several CP-SAT workers (not deterministic: run it as a separate, labelled
   experiment) and longer limits. Most large-piece failures are time-outs, not proofs.
4. **Repair.** Make each repair model smaller (filter the held trains by time), and tune `trains`, `near` and
   `step_limit`.
5. **Feedback between segments.** A master problem that re-decides boundary values and learns from impossible
   segments (Lamorgese and Mannino 2015; Leutwiler and Corman 2022).
6. **Other pieces.** Cut by time windows as well as by place (the worked example in section 8 is a sketch), and try
   longer overlaps of 2 and 3 blocks.
7. **Railway rules** from the list above.

**Do not:**
- Relax a pin to a ± window: two segments would then disagree about the same train.
- Read UNKNOWN as "impossible".

**Literature:**
- Leutwiler and Corman 2023 (survey, EJTL 12:100107);
- Trepat Borecka et al. 2025 (geographic decomposition, Comput. Oper. Res. 184:107240);
- Mascis and Pacciarelli 2002 (blocking job shop);
- Caimi et al. 2008;
- Herrigel et al. 2013 and 2018 (trains added group by group);
- Liu and Kozan 2011;
- UIC Code 406 (occupation time).

**Rules for anyone continuing:**
- Never modify, copy or send `data/`.
- Never edit `reference/block_overlap.py`.
- Add a result here only with its source (a commit, a run folder or a `reports/` file).
- Keep this file the only documentation.

## 10. Glossary

| Term | Meaning |
|---|---|
| WTT | working timetable: the railway's own schedule, the input and the yardstick |
| node, station, block | a block is the line between two stations; both are nodes of a route |
| line | one numbered track of a station or block |
| segment | consecutive trunk stations solved as one model |
| trunk, spur station | the corridor's main line; a station off it |
| cut | the rule that places segment boundaries |
| scheme | the order of solving: two passes by direction, or a single sweep |
| pass A, pass B | the trains running towards the trunk's far end, and the others |
| pin, hand-over | a value decided by an earlier segment and fixed in a later one |
| obstacle | a train decided elsewhere, held fixed so others avoid it |
| allowance | extra running time per block, set by a distance counter |
| first feasible, timed | stop each solve at its first answer, or optimise it until the time limit or 3 % gap |
| lower bound | the sum of minimum journeys; no timetable can beat it |
| TA | the course teaching assistant; his validator is `reference/block_overlap.py` |
| M1, M2, M3 | load-based cuts: busy stations, busy tracks, weighted visits (section 4.1) |
| wave 8 | November runs with a different model, not in this repository (section 2.4) |
