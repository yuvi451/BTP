# Decomposition strategies to compare (formulation and where each is in the code)

**Status of the code.** Everything below is implemented in this folder, and tested on the synthetic data; on the real
data only the cuts have been previewed (`python -m btp.tools.cut_report`, counts only), nothing has been solved yet.

| Item | In the code |
|---|---|
| M1 trains per line, stations | `btp/decomposition/cuts/metric_m1.py` |
| M2 trains per line, blocks | `btp/decomposition/cuts/metric_m2.py` |
| M3 weighted trains (occupation time) | `btp/decomposition/cuts/metric_m3.py` |
| S1 junctions | `btp/decomposition/cuts/junctions.py` |
| the cut in use (RMCP, distinct trains) | `btp/decomposition/cuts/current.py` |
| S2 two passes | `btp/decomposition/schemes/two_pass.py` |
| S3 single pass | `btp/decomposition/schemes/single_pass.py` (experimental) |
| S4 train priority | `btp/approaches/priority_groups.py` |
| mode feasible / time-bound | `mode` of a variant (`btp/pipeline/modes.py`) |
| the 10-run matrix and the baselines | `experiments/config.toml` (variants `single_*`, `twopass_*`, `priority_*`) |

Real-data preview of the cuts on the whole corridor (distinct trains a segment must schedule, both directions together):
the cut in use gives 251 segments (median 141, maximum 392 trains); the metric cuts with 60 segments give a median of
170 to 176 and a maximum of 392 to 396; the pure junction cut gives 7 segments of up to 861 trains, which is why
`junctions` has the `max_trains` split. The busiest stations carry about 380 to 400 trains, so no cut can make the
largest single-pass segment smaller than that.

---


The sections below are the formulation as first written, before the code; the status above is what holds now. Marked **[lit]** = supported by a paper whose abstract was read,
**[lit?]** = supported by a search summary only, **[ours]** = our own choice, to be defended or changed.

## 0. Common frame

A decomposition is an **ordered list of sub-problems**. Each sub-problem has: the trains it schedules, the stations and
blocks it contains, the runs held fixed (obstacles), and the values pinned at its boundary. Every strategy below is a
different way of producing that list; one engine solves any list (feasible-only or time-limited).

Notation. Stations s, blocks b, trains t. Lines: n_s (station), n_b (block, taken from the parent block as the model does).
d_t = number of days per week the train runs (Train_Master). h(t,s) = required halt of t at s
(MANCSTPGTIME, raised to 300/600/1200 s for reversal / crew / loco change, as in the model). δ = clearance time (parameter).

Fields used: train number, station, public arrival and departure, days of service (the fields the TA cleared) for counts and
halts; Station_Line, Blocksctn and Line_Connections only through code that prints aggregates.

Line counts: use the **set of line numbers that exist** (station lines, block lines, and lines named in connection pairs),
not their count, so a station numbered 2,3,4 has 3 lines and a block that connects to line 3 has at least 3.

## 1. The three congestion metrics

Per station s and per block b, over the corridor's trains:

- **M1, trains per line at stations.**  c1(s) = N(s) / n_s, N(s) = distinct trains at s.
- **M2, trains per line on blocks.**     c2(b) = N(b) / n_b.
- **M3, weighted trains (occupation time).**  o(t,s) = h(t,s) + δ (a passing train has h = 0, so it weighs δ;
  a stopping, starting or ending train weighs its halt plus δ); L(s) = Σ_t (d_t / 7) · o(t,s).
  Congestion version: u(s) = L(s) / (n_s · 86400), the share of a day that the lines of s are occupied on an average day.
  [lit?] This is the occupation-time idea of UIC 406 (blocking time as the measure of capacity use); it replaces made-up
  weights "passing 1, stopping 2, ending 3". δ and the treatment of start/end trains are our choice [ours].

Multi-frequency trains: the model schedules one pattern per train and repeats it on d_t days, so a daily train loads a
resource on 7 days and a one-day train on 1. Counting each train once overstates the weekly ones. We use d_t/7 (the expected
load on an average day) in M3, and report the busiest-day variant (trains running on that weekday) as a check. For M1 and M2
both counts (distinct trains, and day-weighted) can be tried.

Edge cases: spur stations (their load is attached to the segment of their junction, as now); a train that visits a station
twice (counted once; the model cannot represent the revisit anyway); blocks with 0 lines of their own (use the parent block,
as the model does); both directions of a block are one physical resource (canonical block name).

## 2. From a metric to cuts

Walk the trunk in order, stations 1..n (spur load attached to its junction). Let m(i) be the metric of station i (or of
the block between i and i+1) and W(i..j) the sum of m over a candidate segment.

- **Budget fill** (what we do now, with an additive metric): open a new segment when W would exceed the budget B.
- **Balanced cut:** choose K-1 cut points minimising the largest W(segment). Dynamic programme over positions, O(K·n²), or
  binary search on B with a greedy check.
- **Valley cut ("cut at low congestion"):** choose cut points minimising Σ_cuts c(cut station) subject to
  W(segment) ≤ B and a minimum segment size. Dynamic programme: f(j) = min over i<j with W(i..j) ≤ B of f(i) + c(j).
- Overlap: keep the one-block overlap between neighbours, and the pin station rule, unchanged, so only the cut changes.

[lit] Trepat Borecka et al. (2025): fewer, larger areas gave the lowest runtimes, so B should not be set small.
[lit?] Caimi et al. (2008): dense station areas and sparse lines are best treated separately.

## 3. S1: split at junctions

J = stations with more than two physical blocks (`likely_junction` of the network tables, reused by
`btp/decomposition/cuts/context.py`). Segments are the stretches between consecutive junctions.
Too big a stretch: split by the budget. Too small: merge with the neighbour. Edge cases: two junctions one block apart,
a junction cluster, a long stretch with no junction.
[lit] Geographic decompositions partition the network into areas, stations and junctions (Trepat Borecka et al. 2025).

## 4. S2 and S3: our cut, 2 passes and 1 pass

S2: as now (pass A forward trains with the sweep, pass B the others with pass A fixed).
S3: one sweep over segments 0..K-1 with the trains of both directions in each segment. Home segment = the first segment of
the sweep that the train touches. The difficulty: a train running against the sweep has its downstream part decided before
its upstream part, so the pin fixes a time at a boundary that the earlier segment never saw. Handling to compare:
implemented: (a) pin as pass A does, keep the start window at the train's true origin even when it is pinned, and recover
by merging with earlier segments on INFEASIBLE (default depth 6), counting the merges. (b) not pinning the exit of such
trains was not built: the partner's notes warn against relaxing pins.
Measure: infeasible segments, merges, and the delay of one direction against the other (direction bias).

## 5. S4: priority of trains

Rank trains by a key we may compute from cleared fields: route length (stations), number of stops (halt > 0), running days.
Form m groups (equal-size quantiles of the key). Solve group g over the corridor with groups 1..g-1 held fixed as obstacles;
m is the dial (m = 1 is the one-model solve). Option: inside each group keep the geographic cut.
[lit] Herrigel et al. (2013, 2018): add groups step by step, earlier trains fixed, with a setting between sequential and
simultaneous the best compromise. [lit?] Liu and Kozan (2011): build from a train order, then insert the rest.
Edge cases: multi-day trains, trains that share the same key, the first groups being large in stations.

## 6. Evaluation (same for all seven)

Modes: (i) **feasible only**: stop each segment at its first feasible solution (CP-SAT stop_after_first_solution);
(ii) **time limit**: fixed seconds per segment, value to be chosen. Run every strategy on stretch 0-19 (compare with the
one-piece optimum) and on the whole corridor.
Report: feasibility (`btp.tools.check` and the TA's validator `btp.tools.ta_validate` all at 0 violations), total journey time,
runtime, number of solves, number of segments, largest segment, merges, infeasible segments, direction bias.
Expected shape of the table: seven rows (3 metrics, S1, S2, S3, S4) by two modes.

## 7. Open decisions

1. Budget B and clearance δ; the weight of start/end trains. 2. The time limit for mode (ii). 3. How S3 handles trains
against the sweep. 4. The ranking key and m for S4. 5. Whether M1 to M3 are measured on stations only, blocks only, or both.

## 8. Literature to read in full (priority order)

Leutwiler and Corman 2023 (survey, EJTL 12:100107); Trepat Borecka et al. 2025 (Comput. Oper. Res. 184:107240);
Caimi et al. 2008 (Networks and Spatial Economics, dense services); Herrigel et al. 2013 and 2018; Liu and Kozan 2011
(Transportation Science); Lamorgese and Mannino 2015 (Operations Research); UIC Code 406; TU Delft report 19_017 (not opened).
