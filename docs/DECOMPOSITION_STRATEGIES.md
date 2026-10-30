# Decomposition strategies: the comparison, the heuristics, an example and the edge cases

This is the explanation of the strategies compared after the meeting of 26 Oct: what each one does, as formulas,
with a worked example and every edge case the code handles. Everything below is implemented and tested on the
synthetic data, and was run on the whole corridor on 29–30 Oct: the results are in `docs/RESULTS.md` (only the two-pass
decomposition produced a timetable).

## 0. What is compared, and how to run it

Seven strategies, each under two run types, are 14 variants of `experiments/config.toml` (suite `meeting`):

| # | Strategy | Variants | Code |
|---|---|---|---|
| 1 | basic division into 7 parts (6 to 8 asked: `parts`) | `parts7_first`, `parts7_timed` | `cuts/equal_parts.py` |
| 2 | current decomposition, 2 passes by direction (baseline) | `current2p_first`, `current2p_timed` | `cuts/current.py`, `schemes/two_pass.py` |
| 3 | current decomposition, single pass | `current1p_first`, `current1p_timed` | `cuts/current.py`, `schemes/single_pass.py` |
| 4 | priority of trains | `priority_first`, `priority_timed` | `approaches/priority_groups.py` |
| 5 | congestion on stations (trains per station line) | `m1_first`, `m1_timed` | `cuts/metric_m1.py` |
| 6 | congestion on block lines (trains per block line) | `m2_first`, `m2_timed` | `cuts/metric_m2.py` |
| 7 | train weights on stations: passing, stopping, starting / ending | `m3_first`, `m3_timed` | `cuts/metric_m3.py` |

Suite `extras` holds the variants of the same machinery not asked for: M1 weighted by running days
(`m1_daily_first`), M3 by occupation time (`m3_occupation_first`), cuts at junctions (`junctions_*`).

Run types (`mode` of a variant, `btp/pipeline/modes.py`):
- **`first_feasible`**: every segment stops at its first feasible solution (CP-SAT `stop_after_first_solution`);
  the variant's `time_limit` (3600 s) is only a safety cap per segment.
- **`timed`** (time-bound optimality): every segment optimises until `time_limit` (600 s) or the 3 % gap; the
  overall solution is the stitched segment solutions. A segment that finds no solution at all within its limit goes on
  to its first feasible one (at most `timeout_fallback`, 3600 s, in `[settings]`) instead of failing the run; such
  solves are counted as `FEASIBLE_AFTER_TIMEOUT` in the run's `statuses`.

```
python -m btp.tools.cut_report --suite meeting --instance hwh_corridor       # the cuts, counts only, no solving
python -m btp.run --suite meeting --instance hwh_stretch_0_30                # all 14, one after the other
python scripts/job_list.py --suite meeting --instance hwh_corridor           # one command per variant, for a server
python -m btp.compare                                                        # the leaderboard
```

Every result is scored by the same code, whatever made it: total journey time, every feasibility rule re-derived
from the raw data, and the TA's two overlap checks (`reference/block_overlap.py`, unchanged). A timetable counts as
feasible only if all of these find nothing.

## 1. Common frame

Notation. Stations s, blocks b, trains t. n_s = lines that exist at station s, n_b = lines of block b. d_t = days a
week train t runs (Train_Master `MAVDAYSOFSRVC`). h(t,s) = required halt of t at s: `MANCSTPGTIME`, raised to
300 / 600 / 1200 s for a reversal / crew change / loco change (`rules.required_halt`).

A **decomposition** is an ordered list of sub-problems. Each has the trains it schedules, the stations and blocks it
contains, the runs held fixed (obstacles) and the values pinned at its boundary. One engine solves any such list:
the same CP-SAT model (`docs/MATHS.md`), the same settings for every strategy.

A **cut** decides the segments; a **scheme** decides how they are solved:
- **two passes** (`two_pass`, the method so far): pass A solves the trains running with the trunk order, segments
  0→K−1; pass B the others, K−1→0, with every pass-A train held fixed.
- **single pass** (`single_pass`, the meeting's "do not do a 2-pass by direction"): one sweep 0→K−1 with the trains
  of both directions. A train's home is the first segment of the sweep it touches. In every later segment it passes,
  its entry time and line at the shared boundary station are pinned to what the earlier segment decided.

In both schemes, neighbouring segments share one block (overlap), the allowance counter is carried from segment to
segment, lines that cannot complete a route are removed (lookahead), and an INFEASIBLE segment is solved again
merged with up to `max_merge_back` neighbours (3 in two passes, 6 in a single pass). A segment that runs out of time
(UNKNOWN) is not merged: that would only make the model bigger. A segment still INFEASIBLE after merging is solved
alone again with its start windows widened (2, 4, 8 × 600 s, up to `relax_window_to` = 7200 s) instead of failing
the run; every widening is listed in the run's `relaxed`, and the scoring still checks every start against ±600 s, so
a widened start counts as a window violation.

**Counter-flow trains in a single pass.** A train running against the sweep is decided destination-first: the
segment that first meets it fixes its time there, and the segments towards its origin must fit the earlier part of
its route before that time. On the real corridor the model's minimum times exceed the booked ones on most blocks
(`validate_data`: 30,143 `run_below_model_minimum`), so anchoring the train at its booked time ±600 s there made its
origin unreachable inside its own window: the first full-route runs of 29 Oct failed with INFEASIBLE segments (unpinned,
the same windows were feasible). The single pass therefore gives such a train, where it is first decided at station s,
the window [b0 − 600 + M(s), max(b(s), b0 + M(s)) + 600] instead of b(s) ± 600: b0 = its booked time at its first
corridor station, M(s) = the model's minimum time from there to s, b(s) its booked time at s
(`assignment.counterflow_windows`). Any timetable that meets its origin window passes s inside it.

## 2. Cutting along the trunk by a metric (strategies 5, 6, 7)

**The trunk.** The station graph of the corridor (stations joined by blocks) is near-linear. The trunk is the
longest shortest path (double BFS); every other station is a **spur station**, attached to the trunk station its
BFS path leads to. Stations i = 0..n−1 along the trunk.

**Load.** A metric gives every station (or block) a value m. The load of trunk station i is
L(i) = m(i) + Σ m(spur stations attached to i) for a station metric, and the sum of the blocks that start at i (spur
blocks included) for a block metric (M2).

**Threshold rule** ("decompose when the metric exceeds a threshold"). Walk the trunk, adding loads:

    B = threshold × median_i L(i)          (median over trunk stations with L > 0)
    close the segment before station i when  acc + L(i) > B  and  acc > 0 ;   then acc = 0

The threshold is a multiple of the median station load, so one value means the same for every metric (the metrics
have different units). The station where a segment closes is also the first station of the next one (the shared
boundary); its load counts once, in the segment that took it in. Spur stations join the segment of their
attachment point, plus the neighbours a spur needs so that the block where it rejoins the trunk lies inside one
segment.

Alternatives (parameters of every metric cut): `n_segments` > 0 instead of the threshold (the smallest budget that
needs at most that many segments, by bisection); `rule = "valley"`: the same number of segments, but the boundaries
moved to the quietest stations, minimising Σ m(boundary station) subject to every segment load ≤ slack × B
(dynamic programme over the trunk, `cuts/common.valley_cuts`).

A segment can never be lighter than its heaviest station, so for B below the largest L(i) the cut does not get
finer (section 10: on the corridor, below about 6 × the median).

## 3. The metrics

**M1, congestion on stations** (`metric_m1`): m(s) = N(s) / n_s, N(s) = distinct trains at s.

**M2, congestion on block lines** (`metric_m2`): m(b) = N(b) / n_b, both directions of a block together (A-B and
B-A are one physical track).

**M3, train weights on stations** (`metric_m3`): every visit of a train to a station gets a weight by its kind,

    w(t,s) = w_pass      if t passes through s              (no required halt)
             w_stop      if t stops at s                     (required halt h(t,s) > 0)
             w_terminal  if s is the first or last station of t's whole route (it starts or ends there)
    m(s) = Σ_t w(t,s) / n_s                                   default (w_pass, w_stop, w_terminal) = (1, 2, 3)

"Terminal" uses the train's whole route, not the corridor: a train that enters the corridor from outside passes or
stops at the corridor's end, it does not start there. `weighting = "occupation"` replaces the weights by the time a
visit holds a line, (h(t,s) + δ) seconds, δ = clearance (60 s): m(s) = Σ_t (d_t/7)(h(t,s) + δ) / (n_s · 86400), the
share of an average day the lines are occupied (the UIC 406 idea).

**Lines that exist** (n_s, n_b): the set of line numbers named in Station_Line / Blocksctn_Line, 1..N of the
(parent) block's `MANNUMBLINES`, and every line named in a Line_Connections pair. A station numbered 2, 3, 4 has three
lines; a block that connects to line 3 has at least three. A block with 0 lines of its own takes its parent block's
(the schedule's `MAVCOABLCKSCTN`), as the model does.

**Running days** (`day_weighted = true`, M1, M2 and M3 type weights): every train counts d_t / 7 instead of 1, its
expected load on an average day. See section 8.

## 4. The other cuts

**Basic division** (`equal_parts`): the trunk cut at positions round(n·i/P), i = 1..P−1, so P parts have the same
number of trunk stations to within one. No metric, no threshold: the baseline.

**Current decomposition** (`current`): grow a segment along the trunk until the distinct trains touching it,
C(P) = |⋃_{s∈P} T(s)| (a union, not a sum), reach the budget (100). It closes at a junction up to 3 stations ahead
when that stays under 1.2 × the budget, and closes early rather than exceed 1.2 × the budget. That gives the 251
segments of `experiments/segments_251.csv`.

**Junctions** (extras): boundaries at the trunk stations with more than two physical blocks; a stretch with more
than `max_trains` distinct trains is split further.

## 5. Priority of trains (strategy 4)

Rank the trains by a key: `route_length` (stations visited, default), `stops`, or `days` (running days a week),
largest first, ties by train number. Cut the ranking into G equal groups (3). Solve group g over the whole instance
with groups 1..g−1 held fixed as obstacles. A group that finds no room (INFEASIBLE) is solved again together with the
previous group, then the two before it, up to `max_merge_back`. G = 1 is the one-model solve. Each group here is one
model of about 1,211 / 3 ≈ 400 trains over the whole corridor, so expect `timed` to stop on its time limit there.

## 6. The heuristic in steps (single pass, any cut)

1. Build the trunk, the spur attachments and the metric loads (sections 2, 3); cut (threshold rule).
2. Extend every segment k by the second station of segment k+1 (one shared block).
3. Assign every train its home segment (the first it touches) and the later segments it passes through the boundary
   station of; drop it from a segment where it holds no block; add it where one of its blocks would otherwise be in
   no segment.
4. For k = 0..K−1: take the schedule rows of segment k's stations and trains; pin the entry time and line of every
   train already decided at the boundary station, and hold fixed the trains already decided there that this segment
   does not schedule; carry the allowance counter in; restrict lines to those that can complete the route; solve
   (`first_feasible` or `timed`). If INFEASIBLE, solve segments k−j..k together, j = 1, 2, ...
5. Stitch: a later segment overwrites an earlier one for the same (train, node). Score.

## 7. Worked example (the synthetic corridor `tiny_corridor`, 7 trunk stations, 11 trains)

Per trunk station: visits by kind, lines n_s, and the three station loads.

| station | trains | pass / stop / terminal | n_s | M1 | M1 day-weighted | M3 (1, 2, 3) |
|---|---|---|---|---|---|---|
| CSMT | 5 | 0 / 0 / 5 | 4 | 1.25 | 1.18 | 3.75 |
| F | 5 | 4 / 1 / 0 | 3 | 1.67 | 1.57 | 2.00 |
| E | 7 | 3 / 2 / 2 | 3 | 2.33 | 1.86 | 4.33 |
| D | 12 | 3 / 5 / 4 | 4 | 3.00 | 2.18 | 6.25 |
| C | 11 | 10 / 1 / 0 | 1 | 11.00 | 8.00 | 12.00 |
| B | 11 | 6 / 2 / 3 | 3 | 3.67 | 2.67 | 6.33 |
| HWH | 8 | 0 / 0 / 8 | 4 | 2.00 | 1.50 | 6.00 |

M3 at D: (3·1 + 5·2 + 4·3) / 4 = 25 / 4 = 6.25. Station C has one line, so with 11 trains it is the bottleneck under
every metric; the day weights lower it from 11 to 8 because some of its trains do not run every day.

M3 cut with threshold 2.5: the median load is 6.0, so B = 15. Walking from CSMT: 3.75 + 2.00 + 4.33 = 10.08; adding D
would give 16.33 > 15, so the segment closes at E. Then D: 6.25, adding C gives 18.25 > 15, close at D. Then C: 12,
adding B gives 18.33, close at C. Then B + HWH = 12.33 ≤ 15. Segments:

    [CSMT, F, E]   [E, D]   [D, C]   [C, B, HWH]        distinct trains per segment 7, 12, 12, 11

With threshold 1.5 (B = 9) every block is its own segment (6 segments); with 4.0 (B = 24) there are 3.

## 8. Trains running at multiple frequencies

- **The model** schedules one weekly pattern per train (run `<number>_0`) and repeats it on every weekday it runs:
  its interval at every node and line is placed at entry + 86400·day for each running day, and once more a week
  later, and the no-overlap rule is applied to all of them (`docs/MATHS.md` §1). Two trains that never run on the
  same day may use the same line at the same time of day; two that share a day may not.
  `tests/test_units.py::test_running_days_decide_conflicts` holds a copy of a Mon/Wed/Fri train on exactly its
  times and line: accepted on Tue/Thu/Sat, refused when the two share Monday.
- **The checks** expand every run to its running days on the repeating week (`btp/problem/checks.py`); so does the
  TA's `day_to_week` (a copy per running day, and a second week).
- **The cuts** count a train once whatever its frequency (M1, M2, M3 type weights), or d_t / 7 with `day_weighted`.
  On this corridor 530 of the 1,211 trains run one day a week, 144 two days and 364 daily (section 10), so the
  plain count overstates the weekly ones. Which is better for cutting is an open question, which is why
  `m1_daily_first` is in the extras.
- **The start window** (±600 s around the booked start) applies to the pattern, so to every running day alike.

## 9. Edge cases and how each is handled

| Case | Handling |
|---|---|
| a spur (branch) station | joins the segment of its trunk attachment, with the neighbours that keep the rejoining block inside one segment |
| a station shared by two segments | belongs to both; its load counts once; the later segment pins entry and line there, and decides the exit |
| one station heavier than the budget | the walk never splits a station; that station is a segment on its own with its neighbour (cut cannot get finer) |
| threshold above the whole load | one segment: the one-model solve of the instance |
| fewer trunk stations than parts | cut positions are deduplicated; at most n−1 segments |
| a block with 0 lines of its own | its parent block's lines (as the model) |
| lines numbered above the line count | counted (the set of lines that exist, section 3) |
| a train that starts or ends outside the corridor | not terminal at the corridor's end (whole-route test); its direction comes from its first and last corridor station |
| a train running against the sweep (single pass) | decided downstream-first, inside the window it can reach from its origin (section 1); its start window is kept at its true origin even when it is pinned; an INFEASIBLE segment is merged backwards (up to 6), then relaxed |
| a segment infeasible even after merging | solved alone with its start windows widened step by step up to ±7200 s; listed in `relaxed`, counted as window violations |
| a timed segment that finds nothing in 600 s | goes on to its first feasible solution (up to 3600 s), status `FEASIBLE_AFTER_TIMEOUT` |
| a segment that holds none of a train's blocks | the train is not scheduled there ("block-less"), but is held as an obstacle where an earlier segment decided it |
| a block of a route in no segment that schedules the train | the train is added to a segment holding that block (hole filling) |
| a train that revisits a station | left out of any solve where the revisit falls (the model keys nodes by station) |
| a train not in Train_Master, or numbered 3…, 4…, 9… or > 99999 | not scheduled (the model's filter); not expected in the timetable |
| a segment that times out | not merged (it would only grow); recorded as a failure: give it more time |
| a weekly train | see section 8 |

## 10. Trends on the real data (aggregates only) and the choice of thresholds

Measured on the corridor extract (318 stations, trunk 310, 8 spur stations, 6 junctions; 1,211 trains, all kept by
the model's filter):

- running days a week: 1 day 530, 2 days 144, 3 days 73, 4 days 34, 5 days 15, 6 days 51, 7 days 364 (30 % daily);
- visits: 84.3 % passing, 10.6 % stopping, 5.1 % starting or ending; a stop's required halt p50 120 s, p90 300 s;
- lines: stations p50 5, p90 8, max 23; blocks p50 3, max 6;
- the busiest station carries about 390 distinct trains, so no cut makes the largest segment smaller than that.

Segments for a threshold (× the median station load), single pass, distinct trains per segment:

| cut | threshold | segments | median | p90 | max |
|---|---|---|---|---|---|
| current (budget 100 distinct trains) | | 251 | 141 | 289 | 392 |
| equal parts 6 / 7 / 8 | | 6 / 7 / 8 | 282 / 230 / 273 | 420 / 385 / 393 | 439 / 422 / 422 |
| M1, M2, M3 (1, 2, 3) | 46 | 8 | 318 | 386 | 398 |
| M1, M2, M3 (1, 2, 3) | 13 | about 30 | 181 to 192 | about 300 to 316 | 396 |
| M1, M2, M3 (1, 2, 3) | **7 (in use)** | 58 to 62 | 175 to 176 | 291 to 298 | 392 to 396 |
| M1, M2, M3 (1, 2, 3) | ≤ 6 | 64 to 74, no finer | 174 | 297 | 392 |

The threshold in use, 7, is about the finest each metric allows and gives the three metrics nearly the same number
of segments (58 to 62), so they are compared at equal granularity, against the current cut's finer 251 segments and
the basic division's 7.

## 11. Open decisions

1. The threshold (7) and the M3 weights (1, 2, 3): choices, not data; `cut_report` previews any value.
2. Plain or day-weighted counts for the cuts (section 8).
3. The time limit of `timed` (600 s per segment) and the safety cap of `first_feasible` (3600 s).
4. Priority: the key and the number of groups; whether to keep a geographic cut inside each group.
5. The single pass's handling of trains against the sweep (merging backwards, depth 6), measured by the number of
   merges and infeasible segments in each run's `metrics.json`.

## 12. Literature

Leutwiler and Corman 2023 (survey of decomposition, EJTL 12:100107); Trepat Borecka et al. 2025 (geographic
decomposition: fewer, larger areas gave the lowest runtimes; Comput. Oper. Res. 184:107240); Caimi et al. 2008 (dense
station areas and sparse lines treated separately); Herrigel et al. 2013 and 2018 (trains added group by group,
earlier ones fixed); Liu and Kozan 2011; Lamorgese and Mannino 2015; UIC Code 406 (occupation time as capacity use).
