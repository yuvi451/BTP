# Results: the decomposition comparison on the full HWH–CSMT route (29–30 Oct 2026)

The 7 strategies × 2 run types of the 26 Oct meeting (suite `meeting`), plus the 4 extras, run on the whole corridor:
instance `hwh_corridor`, 318 stations (trunk 310), **1,211 trains**, every train the model's filter keeps. All figures
are aggregates; the timetables themselves stay in `results/` on the lab cluster (NDA).

## In one paragraph

Only the **two-pass decomposition** (the current cut, trains decided by direction) produced a timetable, and it is
fully valid: every train and node present, no rule violated, no conflict, and the TA's `block_overlap.py` finds no
overlap. Its total journey time is **5.9 % (first feasible) and 8.5 % (time-bound) below the railway's own working
timetable** for the same trains. Every **single-pass** strategy (current cut, the three congestion metrics, the
extras, junctions) stopped at a segment for which no valid timetable exists under the hand-over pins, even merged
with 6 earlier segments and with start windows widened to ±2 h. The two coarsest strategies (**7 equal parts**,
**priority groups**) could not solve their first piece at all within the time allowed.

## The runs

| Strategy | Run type | Outcome | Segments | Where it ended | Time |
|---|---|---|---|---|---|
| current cut, **2 passes** | first feasible | **valid timetable**, −5.86 % vs WTT | 251 | finished (470 solves, 9 merges) | 2.2 h |
| current cut, **2 passes** | time-bound | **valid timetable**, **−8.49 % vs WTT** | 251 | finished (340 solves, 5 merges) | 3.3 h |
| current cut, single pass | first feasible | infeasible segment | 251 | segment 88 | 2.3 h |
| current cut, single pass | time-bound | infeasible segment | 251 | segment 116 | 8.7 h |
| congestion on stations (M1) | first feasible | infeasible segment | 62 | segment 10 | 12.7 h |
| congestion on stations (M1) | time-bound | infeasible segment | 62 | segment 12 | 11.7 h |
| congestion on block lines (M2) | first feasible | infeasible segment | 58 | segment 8 | 3.4 h |
| congestion on block lines (M2) | time-bound | infeasible segment | 58 | segment 8 | 3.3 h |
| train weights pass/stop/terminal (M3) | first feasible | infeasible segment | 60 | segment 7 | 6.3 h |
| train weights pass/stop/terminal (M3) | time-bound | infeasible segment | 60 | segment 25 | 4.8 h |
| basic division, 7 parts | first feasible | no solution for part 1 (230 trains) in 3600 s | 7 | part 0 | 1.0 h |
| basic division, 7 parts | time-bound | no solution for part 1 in 600 + 3600 s | 7 | part 0 | 1.2 h |
| priority of trains, 3 groups | first feasible | no solution for group 1 (~404 trains, whole corridor) in 3600 s | – | group 1 | 1.0 h |
| priority of trains, 3 groups | time-bound | no solution for group 1 in 600 + 3600 s | – | group 1 | 1.2 h |
| *extra:* M1 day-weighted | first feasible | infeasible segment | 62 | segment 13 | 8.1 h |
| *extra:* M3 occupation time | first feasible | infeasible segment | 58 | segment 7 | 5.5 h |
| *extra:* junctions | first feasible | infeasible segment | 124 | segment 40 | 6.0 h |
| *extra:* junctions | time-bound | infeasible segment | 124 | segment 42 | 3.8 h |

Times are wall-clock on one core of the lab cluster (Intel Xeon Gold 6338), summed over the attempts of a run (a
stopped run resumed from its saved segments). "Infeasible segment" means: the segment, then the segment merged
with up to 6 earlier ones, then each of those with start windows of ±1200, ±2400, ±4800 and ±7200 s, were all
proven INFEASIBLE or found nothing within their time limit. Settings: one CP-SAT worker, seed 1, relative gap 3 %,
start window ±600 s; per segment 600 s (time-bound) or 3600 s as a safety cap (first feasible).

## The two valid timetables

| | 2 passes, first feasible | 2 passes, time-bound |
|---|---|---|
| total journey time (s) | 16,993,673 | **16,519,429** |
| the railway's WTT on the same trains (s) | 18,051,060 | 18,051,060 |
| against the WTT | −5.86 % | **−8.49 %** |
| trains scheduled / expected | 1,211 / 1,211 | 1,211 / 1,211 |
| rows (train, node) | 93,475 | 93,475 |
| violations (all rules, from the raw data) | 0 | 0 |
| line conflicts on the repeating week | 0 | 0 |
| start-window violations (±600 s) | 0 | 0 |
| TA `overlap()` / `station_overlap()` | 0 / 0 | 0 / 0 |
| solves (statuses) | 470 (376 OPTIMAL, 94 FEASIBLE) | 340 (328 OPTIMAL, 11 FEASIBLE, 1 FEASIBLE_AFTER_TIMEOUT) |
| merges after an infeasible segment | 9 | 5 |
| hand-overs compared / entry or line mismatches | 41,219 / 0 | 41,219 / 0 |
| forward trains (628): mean journey vs WTT | −1,329 s | −1,509 s |
| backward trains (583): mean journey vs WTT | −383 s | −1,002 s |
| time | 2.2 h | 3.3 h |

**The TA's validator, in full.** Both timetables were also checked with `reference/block_overlap.py` running every
step itself (`python -m btp.tools.ta_validate --ta-week`: his `day_to_week`, `overlap()`, `station_overlap()`):
47,343 station rows, 305,668 week rows (the same as our vectorised expansion), 0 trains missing from Train_Master,
**0 block and 0 station overlaps**, for both.

Forward trains gain more than backward ones because pass A places them first, on an empty corridor; pass B fits
the backward trains around them. The time-bound run narrows that gap (−1,002 s against −383 s for the backward
trains).

## Why the single pass fails

A single pass decides a train running against the sweep at its destination end first, and every later segment
must fit the earlier part of its route so that it arrives at the times already fixed downstream: a deadline that
waiting cannot meet. A two-pass run never does this: every train is decided in the order it travels, so its past is
fixed and its future free, and a train in the way can always be waited behind. In a single pass the low boundary of
every window is fixed from both sides (trains with the sweep enter at fixed times, trains against it leave at fixed
times); in the dense first third of the corridor (segments 7 to 42 for the metric and junction cuts, 88 to 116 for
the current cut) those fixings clash.

What was tried, in order (all in the code, tested, and in the logs of these runs):
1. **Counter-flow windows**: the window of a counter-flow train where it is first decided follows the time it can
   reach from its own origin window with the model's minimum times (which exceed the booked ones on most blocks,
   `validate_data`: 30,143 `run_below_model_minimum`). This removed the first failures (current cut: segment 30 →
   88 / 116; junctions: 28 → 40 / 42).
2. **Merging** with up to 6 earlier segments.
3. **Widened start windows**, alone and merged, up to ±7200 s.
4. **Timeout fallback**: a time-bound segment that finds nothing in 600 s goes on to its first feasible solution.

A diagnostic on three failing windows (solved without pins) showed two causes: the hand-over pins (the windows
of the current and junction cuts were feasible in 30–80 s without pins) and, for M2's first segments, plain
capacity (feasible only with ±3600 s windows or one direction at a time).

## Why the coarse strategies fail

The 7 equal parts have a median of 230 and a maximum of 422 distinct trains per part over about 46 stations, and
each priority group is about 400 trains over the whole corridor: each is close to a one-model solve, which does not
finish for real traffic (the first part / group found no feasible solution in an hour).

## What this suggests

- **The two-pass decomposition is the method to keep**: valid, 8.5 % shorter journeys than the WTT, 3.3 h.
- A single pass would need a different hand-over: not fixing a counter-flow train's times before the sweep reaches
  its origin, or a repair step that re-decides both directions on a clashing stretch. Before building either, CP-SAT
  can name the clashing pins in one failing window (an infeasibility core): the next diagnostic.
- Priority groups and the basic division could be retried with smaller pieces (8+ parts, 6+ groups) and several
  CP-SAT workers, or with a geographic cut inside each group.

## Reproducing

Code: commit `5130038` (2 passes, first feasible, priority first), `38934d0` (2 passes time-bound, priority
time-bound), `2daa78b` (7 parts), `0ec8dab` (every other single-pass run); each run's `config.json` records it.
On the lab cluster: `python3 scripts/job_list.py --suite meeting --suite extras --instance hwh_corridor --slurm`
prints the 18 sbatch lines (docs/RUNNING_ON_A_SERVER.md); `python -m btp.compare` builds the leaderboard.
