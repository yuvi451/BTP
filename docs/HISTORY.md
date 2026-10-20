# The history of every problem: what we did, and why

File names below are those of the time (before the refactor): `run_directional_pipeline.py` is now
`btp/approaches/directional.py` + `btp/decomposition/assignment.py`, `rmcp_decomposition.py` is
`btp/decomposition/segments.py`, `line_lookahead.py` is `btp/decomposition/lookahead.py`, `check_timetable.py`
and `check_rules.py` are `btp/problem/checks.py` (CLIs `btp.tools.check_timetable` / `check_rules`), the
original model and solver files are `btp/problem/model.py` / `solver.py` (see `docs/REFACTOR_PLAN.md` §2).

## 1. The starting point

The two questions we were given were: how do you cut the network, and how do you put the pieces back
together?

The original code (`original_code/`) answers neither yet. Reading it carefully:

- `main()` holds a list of nine route strings and code that assigns stations to each by tracing two
  reference trains (12261, 12262) through their station sequences.
- A `sys.exit()` fires when `ind == 1`, i.e. **before the second route is ever solved**. So every
  run that has ever happened solved exactly one piece: HWH–CSMT, the whole corridor, as one model.
- The scaffolding for splitting is therefore all dead: `common_stations` is computed, threaded
  three functions deep, and never used; `border_blocks` is defined and never passed; the
  `flex_window = 600 + 1200*ind` growth formula only ever evaluates at `ind = 0`, giving 600.
- The boundary-pin mechanism (`scheduling()`, the `if obj_1 != None` block) *is* written: it fixes a
  train's entry time, exit time and line at one shared station. It has just never run.

So the corridor has always been solved whole. That is the thing to beat.

**The model itself** (in `incremental_heuristic_decomposition_CP_SAT_latest.py`): each train gets an
entry time, exit time and line at every station and block on its route. Constraints are route
continuity, minimum running and dwell times, valid line-to-line connections, and `AddNoOverlap` on
optional intervals so no two trains share a line at once. The objective minimises, summed over
trains, *entry time at the last node minus entry time at the first node* — i.e. total journey time.

## 2. What the data looks like

From `analyze_data.py` on the real corridor:

- **318 stations, 1,211 trains, 368 physical blocks** (682 directional codes, since `BDI-JL` and
  `JL-BDI` are the same track under two names — this had to be canonicalised).
- Only **6 of 368 blocks are single-track**. The corridor is overwhelmingly multi-track.
- Only **6 real junction stations** (block-degree > 2): DIVA, TNA, BIA, KMI, ROU, BNDE, all degree 3.
- Route length per train: min 2, median 22, max 314 stations.

**Implication:** the corridor is essentially one long line with a handful of small branches. That
is good news for any clustering method — there are very few junction decisions to get wrong. It is
also why the later junction problem (§6, failure F) was a surprise rather than an obvious risk.

## 3. The literature, and what we actually took from it

Four papers were read first (all in the project's `papers/` folder):

| Paper | What it gave us |
|---|---|
| Motional D6.1 §7.5.3 (EU rail deliverable) | **The decomposition idea we used.** RMCP: cluster the network under a complexity budget `Q` and a boundary-degree cap `Δ` |
| Trepat Borecka, Leutwiler, Corman, Bešinović 2025, *Geographic decompositions in railway timetable planning*, Comp. & OR | Independent prior work on exactly our question, on Swiss data. Finding: few large regions beat many small ones |
| Union Pacific AMP 2025 (arXiv 2503.19535) | Same disjunctive-graph model; named the "naive rolling horizon with no backtracking" failure mode |
| TU Delft survey (arXiv 2509.11470) | General partitioning for distributed MPC, not railway-specific |

Two more were read in full later, when recombination became the hard part:

- **Leutwiler & Corman 2022** (EJOR 303:525–540), logic-based Benders for microscopic timetabling.
  Their **Eq. 7 "coordination constraints"** are exactly our boundary pin: fix the shared variables,
  solve the subproblem. The difference is that they wrap it in a master problem that re-decides all
  boundary values and learns cuts from infeasible subproblems. We have the pin without the master.
- **Lamorgese & Mannino 2015** (Oper. Res. 63:48–64), line/station master–slave with Benders-like
  cuts, in production in Norway since 2014.

**What we took:** the budget-based cutting idea (Motional), and the framing of our pin as a
coordination constraint (Leutwiler & Corman). **What we did not build:** the master-with-cuts loop
that both papers centre on. That remains the principled next step (see `06_OPEN_ISSUES_AND_NEXT.md`).

**What we invented ourselves,** because no paper covered it: the one-block overlap, the two
directional passes, the home-segment rule, the distance-counter carry-over, and the checker. Each
came from a specific failure, not from the literature.

## 4. Decomposition attempt 1 — cut by station count

**What:** walk the corridor's main line, close a segment every ~40 stations.

**Why start here:** the paper's budget needs a per-station complexity `q(s)`. The simplest possible
choice is `q(s) = 1`, i.e. just count stations. It is also the obvious first thing to try.

**What it produces** (reproducible with `--complexity-metric stations --target 40`):

```
8 segments, 38–44 stations each
but 170–422 DISTINCT TRAINS each
4 of the 8 carry more than 300 trains
busiest: 40 stations, 422 trains
```

**What we learned:** station count tells you almost nothing about how hard a segment is. The
segments are even in stations and wildly uneven in trains — and trains are what drive solver size.

**What it was still worth:** it built the whole chain (segment list → per-segment solve → pin →
next segment) and gave us the first infeasible segment, which exposed **five separate bugs** in the
original retry logic that had never run in the history of the codebase (see `05_CODE_CHANGES.md`).

## 5. Decomposition attempt 2 — cut by distinct train count

**Why:** the baseline timings say solver cost tracks trains, not stations. Solving 20 / 50 / 100 /
200 / 300 trains on the whole corridor took 13 / 32 / 73 / 169 / 385 s — roughly `trains^1.25`.

**The measure.** For a station `s`, let `T(s)` be the set of distinct trains that visit it. For a
segment `e` made of stations `s₁…sₖ`:

```
C(e) = | T(s₁) ∪ T(s₂) ∪ … ∪ T(sₖ) |
```

A **union, not a sum** — a train that passes 20 stations in the segment is one train, not twenty.
The difference is enormous: on one 40-station segment the sum is 9,981 and the union is 422.

*Tiny example.* A = {1,2,3}, B = {2,3,4}, C = {3,4,5}. Sum = 9. Union = {1,2,3,4,5} = 5.

**The procedure** (`rmcp_decomposition.py`):

1. Find the corridor's two ends by double breadth-first search (farthest node from an arbitrary
   node, then farthest from that). Reconstruct the path between them — the "trunk".
2. Walk the trunk, adding stations one at a time, recomputing `C(e)`.
3. Close the segment when `C(e)` reaches the budget, with two refinements:
   - look up to 3 stations ahead for a **junction** to close on instead (cutting where the corridor
     already branches);
   - if adding the next station would push `C(e)` past **1.2 × budget**, close early instead of
     absorbing the jump.
4. Stations off the trunk ("spurs") are attached to the segment holding their junction.
5. The next segment starts from the station that closed the previous one, so neighbours share it.

**A hard floor.** BSL alone carries 376 trains, JL 374, BDI 370. BDI's train set is a strict subset
of BSL's and of JL's; SS's is a subset of JL's. So **no station-level cut can produce a segment
below ~376 trains** if it contains BSL or JL. That is a property of the real traffic, not of the
algorithm.

**How this differs from the paper.** Motional sums an abstract per-station complexity and caps each
cluster's boundary degree `Δ`. We use a set union and have **no Δ cap at all**, and no exact ILP
variant — only the greedy walk. Given 6 junctions in 318 stations, the missing Δ cap has not bitten
us, but it is an honest divergence.

**Budgets tried.** Budget 300 → 13 segments. Budget 100 → **251 segments**, almost all 2 stations
wide (two adjacent stations already carry 100–390 trains, so the budget cannot make them smaller).

**First big failure:** with budget 300, segment 0 (64 stations, 300 *real* trains) found **no
feasible solution in 2 h 24 min**. The 300-train baseline had solved in 385 s. The difference: the
baseline's 300 trains were an arbitrary sample spread across all 318 stations, so each station saw
thin traffic; a real segment holds *every* train through its stations. **Lesson: the baseline
numbers overstate what the solver can do on a real, dense sub-corridor.** We re-cut at budget 100.

## 6. Recombination — the hard part

The original mechanism: segment *k* fixes a train's entry time, exit time and line at the shared
station, and segment *k+1* must match exactly. One station, one direction, no feedback.

Each of the following was a real run that failed, and the fix it forced.

### Failure A — segment 2 infeasible (the line pin)

**Symptom:** third segment in the chain, infeasible in 1.6 s.

**Cause.** At every station a train's line must form a valid pair with the block line on *both*
sides. A segment's **last** station has only the incoming block in its model. The solver picks a
line that is valid coming in — possibly one with no valid exit onto the next block — and that line
is then pinned. Segment *k+1* has no legal choice and is infeasible.

*Concrete shape of it (illustrative numbers):* platform 4 at station C is reachable from the
incoming block but has no connection onto the outgoing block. Segment *k*, which cannot see the
outgoing block, is free to choose it.

**Evidence.** Four pin modes tested on that one segment: `entry+exit+line` INFEASIBLE,
`entry+line` INFEASIBLE, `entry` OPTIMAL (14.6 s), `entry+exit` OPTIMAL (10.2 s). The line pin is
the cause.

**Fix (interim):** stop pinning the line. Cost: the two segments then disagree about the line —
**63.5% of 3,145 crossings** — which is failure C.

### Failure B — segment 18 infeasible even with only the time pinned

**Symptom:** chain got to segment 18 of 251, infeasible in 4.6 s.

**Cause.** 174 trains cross that boundary: **109 enter** the segment there, **65 leave** it there.
For the 65, the boundary is the *end* of their route inside segment 18 — their arrival time was
fixed by segment 17, which never saw the track they traverse before reaching it. A train cannot
wait inside a block, so some of those fixed times are simply unreachable.

**Evidence.** `BTP_PIN_FILTER` test on that segment: pin all 174 → INFEASIBLE (4.6 s); pin only the
109 entering → **OPTIMAL (82 s)**; pin only the 65 leaving → INFEASIBLE (5.7 s).

**Fix: two directional passes.**
- **Pass A** solves only trains running *with* the chain, segments in order 0, 1, 2, …
- **Pass B** solves the opposite-direction trains, segments in **reverse** order, with pass A's
  trains held completely fixed as obstacles.

Each train is then always pinned at the end it *enters* from, so the segment can still adjust
everything downstream. Segment 18 went from infeasible to OPTIMAL in 50 s.

### Failure C — 63.5% line mismatch at boundaries

**Symptom:** with the line unpinned (fix A), both segments independently chose a line for the same
train at the shared station. They disagreed in 1,997 of 3,145 crossings.

**Why it matters.** Each segment's own model is conflict-free for its own choice, but the stitched
table has no rule for which wins, and the incoming/outgoing connection across the seam is never
checked. The timetable is not trustworthy.

**Fix: one-block overlap.** Extend every segment by the *next* segment's second station, so
neighbours share a **block**, not just a station:

```
corridor:   A — B — C — D — E — F
segment 1:  A   B   C   D
segment 2:          C   D   E   F
```

Now the handoff station C is **interior** to segment 1: it has block B–C coming in and block C–D
going out, both in the model. Its line is valid on both sides, so it is safe to pin again. We pin
**entry time + line** at C; segment 2 owns C's exit time and everything after.

Result: line mismatches **63.5% → 0**.

### Failure D — duplicate and inconsistent rows (found by the checker)

**Symptom:** the checker reported 66 disagreeing duplicate rows and 2 continuity breaks in the
stitched 0–19 table. Our earlier "0 mismatches" claim had only measured trains that *cross* the
handoff station.

**Cause.** With 2-station segments plus the overlap, one station can sit in **three** consecutive
segments. A train that starts or ends inside that zone, never crossing a handoff station, was
scheduled independently in each of the three, and the merge kept a mix of versions.

**Fix: the home-segment rule.** Every train has exactly one segment where it is scheduled:
- pass A: home = the lowest-numbered segment it touches;
- pass B: home = the highest-numbered segment owning one of its stations;
- a later segment includes the train only if it passes that segment's pin station — in which case
  it is pinned, not re-decided.

Validated independently before running: all 176 trains in 0–19 scheduled exactly once, segments
contiguous, all touched stations covered. After the fix: **0 duplicates, 0 continuity breaks**.

### Failure E — the decomposition came out *better* than optimal

**Symptom:** the stitched 0–19 timetable had a total journey time **3.66% below** the one-piece
solve — which had ended within 0.04% of its own proven lower bound. A decomposed solution of the
same problem cannot beat the optimum, so the two runs were not solving the same problem.

**Cause.** Each block's minimum traversal time includes an engineering + traffic allowance driven
by a running distance counter: it accumulates block lengths and, every 25 km, grants a larger flat
allowance and subtracts 25. **The counter restarts at the start of each train's modelled route** —
so every segment restarted it, giving each train roughly 170 s less mandatory time.

**Evidence it was this.** Predicted total effect 29,734 s vs observed gap 23,941 s; predicted
largest per-train effect 184 s, which exactly equals the largest observed per-train "improvement".

**Fix: carry the counter.** `DISTANCE_OFFSET` is computed per train per segment from the train's
whole route across the range and passed in. Verified: reconstructed block sequences match the
one-piece table for 176/176 trains, and carried-counter allowances equal full-route allowances for
176/176. After the fix the decomposition is **1.33% worse** than the one-piece solve, as it should
be.

**This one is worth dwelling on.** It is invisible to the solver (every segment was individually
optimal), invisible to the checker (the timetable is structurally valid), and only showed up
because we compared against a one-piece solve of the same instance. Any decomposition of this model
has this bug unless it carries the counter.

### Failure F — junction segments do not chain (resolved by failures I to N)

**Symptom:** the train-assignment validator fails for any segment range containing segment 40, 93,
232 or 233.

**Cause.** At those four boundaries the decomposition's trunk-walk appends spur stations, so a
segment's last station is **not** the next segment's first. At segment 93, many trains take a loop
(KMI → CABN → DCAB → DBEC → HCAB → BIA) that bypasses the trunk shortcut through CCAB and GCAB
(segments 94–95). The loop carries 166 trains; the shortcut carries 72. Those trains jump from
segment 93 straight to 96 with no shared station, so nothing stitches them.

**Status: resolved.** The explanation above (a loop against a shortcut) turned out to be the right area but not
the real mechanism. The real causes were found only when the four boundaries were actually run; they are
failures I to N below.

### Failure G — a pinned line can dead-end two blocks later (found 7 Oct, fixed)

**Symptom:** on the stretch 94–231, pass A solved segments 94–128, then segment 129 was proven
INFEASIBLE. Merging it with up to three earlier segments did not help.

**Cause.** The one-block overlap makes a pinned line valid on both sides of the handoff station, but
not completable further along the route. Train 13425 got line 2 at KNHN from segment 128 (whose
route for it ends at KP); from line 1 or 2 the chain cannot continue through KP into KP–KAV, only
lines 4–7 can.

**Evidence.** Segment 129 alone: no pins → feasible; entry pinned → feasible; entry + line pinned →
INFEASIBLE (presolve message `linear: never in domain`). Halving the pinned trains until one remained
isolated 13425; tracing the connection chain showed lines 1 and 2 dead-end.

**Fix: lookahead filter** (`line_lookahead.py`): per train, keep only the lines at each node that lie
on a complete chain of allowed pairs over its whole route in the range, and forbid the rest in every
segment. Validated first: it forbids none of the lines used by three verified timetables.

### Failure H — the filter itself had one orientation wrong (found 8 Oct, fixed)

**Symptom:** with the filter on, the first pass-B segment (231) was INFEASIBLE.

**Evidence.** The 159 fixed pass-A trains had 0 conflicts among themselves; filter off → feasible;
filter on → infeasible; widening the start window to 3600 s did not help. Comparing the feasible
solution to the filter's sets found 146 nodes (73 trains) at one block and its last station where the
solution used line pair (3, 1) and the filter allowed only (1, 3).

**Cause.** At a train's last station, when Line_Connections has no rule for that (station, block), the
original model keeps the pairs prepared from the block's first station and uses them un-flipped.
The filter had flipped them. Reproducing the model's behaviour exactly fixed it.

### Failure I — three pieces of track belonged to no segment

**Symptom.** A block-coverage test (does every block of every train's route lie inside some segment the
train is decided in?) reported **6 directional blocks, 288 trains** uncovered: HCAB–BIA, MBQ–KLVA and KCAB–ROU.
The older assignment check had passed, because it only checked that a train's segments were consecutive.

**Cause.** Where a side branch rejoins the main line, the segment builder attached the branch stations to one
segment and left the rejoining block between that segment and the next. No model ever scheduled it, so a
branch train's route had a hole in the middle.

**Fix.** A segment also takes every station adjacent to its branch stations, and a hole-filling rule adds
the segment that covers any otherwise uncovered block of a train's route. Whole corridor: 0 uncovered blocks,
0 unpinned handoffs. The three earlier verified stretches kept an identical train assignment.

### Failure J — the start window contradicted a mid-route pin

**Symptom.** Segment 96 was infeasible, and merging it with up to three neighbours did not help. With the same
inputs it was feasible with no pins, infeasible with pins, and infeasible with the track filter both on and off.

**Cause.** Every train must start within ±600 s of its schedule, and a pinned train is exempt because its pinned
time is mid-route. But the exemption named only the segment's boundary station. A branch train is pinned at a
different station, so it kept the window and the two constraints contradicted each other.

**Fix.** Exempt a train whenever any node it occupies was decided by an earlier segment. Segment 91, which had
needed 1 h 47 m and four merge attempts, then solved in 63 s. The same bug is latent in the original code, where
it could never fire because the original never ran a decomposition.

### Failure K — the BIA seam: route order against processing order

**Symptom.** The junction range ran six times faster with zero merges, and the checkers then reported 2
continuity breaks and 82 invalid connections, all at one seam (station BIA followed by block BIA–HCAB). The
earlier, slower, merge-based run of the same range had none.

**Two wrong attempts.** Removing memberships that own no block only moved the seam from segment 94 to 95, with
identical counts.

**Cause.** For a branch train the route runs from segment 95 into segment 96, but pass B solves 96 first.
Processing order and route order disagree, so a later segment re-decided a node whose continuation an earlier
segment had already fixed.

**Fix.** Where a train leaves a segment into territory an already-solved segment owns, that node is pinned
completely (entry, exit and line). It fired on exactly 82 trains, matching the 82 violations.

**Lesson.** The speed-up alone looked like success. Only the independent checkers showed that the fast run was
producing a worse timetable. The same pattern as failure E.

### Failure L — merging on a timeout makes it worse

**Symptom.** A segment ended with solver status UNKNOWN (nothing found in the time limit) and the recovery merged
it with its neighbours. Segment 91 timed out alone, with two neighbours and with three, and only succeeded with
four, taking 6,436 s in total.

**Cause.** Merging enlarges the model, so it can only help a contradiction (INFEASIBLE), never a timeout.

**Fix.** Merge only on INFEASIBLE; on UNKNOWN stop and ask for a longer time limit. That is what later happened
at segment 179: nothing in 30 minutes, a solution within 90.

### Failure M — a train that vanished from the timetable

**Symptom.** The pre-flight count gave 1,210 trains scheduled, not 1,211.

**Cause.** Train 58660 runs entirely on a branch. Station ownership gave it a home segment that holds none of its
blocks, so the "must own a block" filter removed it, and hole-filling skipped it because it had no memberships.

**Fix.** Seed such a train from block coverage. A simple total, checked before a 25-hour run, caught it.

### Failure N — station ROU decided by four segments

**Symptom.** On the complete corridor: 8 continuity breaks, 1 non-alternating route, 5 running-time violations
and 1 connection violation, all in six pass-B trains around ROU. Tracing one train through the saved states
showed segments 43, 42 and 41 agreeing on ROU and segment 40 overwriting it with a different entry time and line.

**Cause.** Segment 40 contains ROU only because of the fix for failure I. Its route for the train starts at ROU
but the pin is at the next station, so nothing held ROU and segment 40's value won the merge.

**Fix.** A segment may not re-decide a node that an earlier segment decided and that lies before the pin station on
the train's route. A test on segments 36–46 passed every check; pass B for segments 0–43 was then re-run.

## 7. The checker

`check_timetable.py` re-tests a final timetable **without trusting the solver**:

1. rows written by two segments must agree;
2. each train's nodes alternate station, block, station…;
3. each node's exit equals the next node's entry; no negative durations;
4. no two runs occupy the same line of the same station/block at once, on a repeating week
   (`A-B` and `B-A` are one physical block);
5. optionally, the ±600 s start window at each train's true origin.

**Minimum running/dwell times and line-connection validity** are checked separately by
`check_rules.py`, which re-derives the rules from the raw CSVs (not through the model's slow
preprocessing), so it stays independent. Result on both stretches: 0 violations.

**It earned its keep immediately** — it found failure D in our own recombination.

**One retraction.** Our first version of the checker treated every train as running only on day 0 and
reported hundreds of "conflicts" in the *original* baselines. That was our bug. Every train in these
tables is one run labelled `<number>_0`, a weekly pattern that the solver repeats at
`Entry + weekday × 86400` for each weekday the train runs. The checker's `weekly` calendar is
correct and is now the default; under it, every baseline and every stitched result has **0 overlaps**.

## 8. How the complete-corridor run went (process, not results)

- It ran in three stops: pass A and the first part of pass B; a resume with a longer time limit after segment 179
  timed out (UNKNOWN at 30 minutes, solved with 90); and a re-run of pass B for segments 0–43 after failure N.
- Four merge recoveries were needed in total (segments 231, 105, 102 and 40), each cleared the first time.
- The laptop slept several times, which added about eleven hours of wall-clock time. Compute time is what counts.
- 12 segments ended "feasible" (valid, but not proven close to their best) rather than optimal; they are the busiest
  places on the line (see `06_OPEN_ISSUES_AND_NEXT.md`).
