# Open issues and next steps

## Needs a decision

**How to read a connection with no direct rule.** Where Line_Connections has no row for a (station, block) pair,
the model uses the pairs of the block's first station, un-flipped, at a train's last station. Which orientation
is physically right is unknown. `python -m btp.tools.check` reports pairs accepted only under this reading
separately. The same fallback pairs also decide which lines the no-overlap rule covers at that station.

## Run on the real data (29–30 Oct, docs/RESULTS.md)

The whole corridor (1,211 trains) was run with all 18 variants on the lab cluster. Only the two-pass decomposition
produced a timetable: valid, TA's checks clean, 5.9 % (first feasible) and 8.5 % (time-bound) below the WTT, in
2.2 h and 3.3 h. Every single pass stopped at an infeasible segment; the basic division and priority groups did
not solve their first piece. Not run yet: the one-model reference on a stretch (`--instance hwh_0_19`, about 1 h per
approach), which gives the optimality gap of the decomposition where both finish.

## Known limits

- **No optimality gap for the whole corridor.** No one-model solve and no lower bound exist for it. Quality is
  measured on stretches where the monolithic solve finishes (`gap_to_best_pct` on `hwh_0_19`).
- **The densest segments** (around BSL, BDI, JL, MMR, NI, NGP, GO; about 145 trains against a typical 70) are
  where solves end "feasible" rather than near-optimal within the time limit.
- **A train that revisits a station** (a reversal) cannot be represented: the model keys nodes by station name.
  It is left out of any solve in which the revisit falls.
- **The start window is ±600 s** (`flex_window`).
- **Several optimal timetables.** A segment often has more than one optimal answer; which one CP-SAT returns
  depends on the exact model, and in the directional method it changes what the following segments are pinned
  to. Any change to the model can therefore move the corridor total in either direction even though every single
  solve is as good as before.

## Speed

The two-pass decomposition of the whole corridor takes 2.2 h (first feasible) and 3.3 h (time-bound, 600 s per
segment) on one core of the lab cluster; most segments solve to optimality in seconds.

| Idea | Expected effect | How |
|---|---|---|
| Stop each solve at 10 minutes | most of the solver time goes; journeys about 0.2 % longer (estimated) | `--time-limit 600` |
| More CP-SAT workers | helps mainly the dense segments; results no longer deterministic | `workers` in `[settings]` |
| Start each solve from the railway's own timetable as a hint | faster first solutions in the dense segments | a new approach |

## Research directions

- **Longer overlap (2 and 3 blocks)** on `hwh_0_19`, measured against the monolithic optimum.
- **Repair at the seams:** after stitching, free the trains near each seam and re-solve only those, keeping the
  change only if the total drops (large-neighbourhood search).
- **A master problem with feedback to earlier segments**, as in Leutwiler and Corman (2022) and Lamorgese and
  Mannino (2015): re-decide the boundary values and learn from infeasible subproblems.
- **Cutting by time windows** as well as by place, for the densest stretches (the worked example in
  `docs/ADDING_AN_APPROACH.md` is a first sketch).

Each of these is a new file in `btp/approaches/`.

## The TA's validator

- `reference/block_overlap.py` is used unchanged. Two things in it to know when reading its result:
  - his `day_to_week` matches a train by comparing Train_Master's train column with text. When every value in
    that column is numeric, pandas reads it as numbers, no train matches, the week table is empty, and both checks
    print nothing, which looks like a pass. `btp.tools.ta_validate --ta-week` warns when that happens; without
    `--ta-week` the same expansion is done with the train numbers read as text.
  - his checks compare each row only with the one just before it on the same line, so a long occupation that
    contains two later short ones can go unseen. `btp.tools.check` (and the pipeline's own scoring) compares every
    pair.

## What not to do

- Relax the boundary pin to a ± window: the two segments would disagree about the same train and the stitched
  table would be inconsistent.
- Read a solve that found nothing within its time limit (status UNKNOWN) as "impossible".

## The decomposition comparison: what is open (docs/RESULTS.md)

- **Single pass does not stay feasible on the real corridor**, whatever the cut. A counter-flow train is decided
  destination-first, and in the dense first third of the corridor the times fixed from both sides of a window clash.
  Tried and kept in the code: counter-flow windows reachable from the origin, merging (6 back), widened start
  windows up to ±7200 s, the timeout fallback. Next: an infeasibility core (which pins clash) in one failing window;
  then possibly a hand-over that does not fix a counter-flow train's times before the sweep reaches its origin, or a
  repair step on the clashing stretch.
- **Basic division and priority groups** did not solve their first piece (230 trains over 46 stations; about 400 over
  the whole corridor). Possible: more parts / groups, several CP-SAT workers, a geographic cut inside each group.
- **Two passes**: the forward trains gain more than the backward ones (pass A places them first); the time-bound
  run narrows the gap. The optimality gap on a stretch (`hwh_0_19` against `monolithic`) is not measured yet.
- **`first_feasible`** gives a valid but rough timetable (trains may wait); compare it with `timed` on feasibility
  and runtime, not only on journey time.
- **Thresholds and weights are choices**, not data: threshold 7, weights (1, 2, 3), delta 60 s.
- **Running days.** 44 % of the corridor's trains run one day a week. The model and the checks handle frequencies
  exactly; the cuts count a train once unless `day_weighted = true`.
- **Tests.** 2026-10-30: `python -m pytest -q` gives 102 passed on Python 3.14 (Apple ARM) and Python 3.10 (the lab
  cluster, Intel), and `python -m btp.tools.smoke` 0 problems on all 18 variants. CP-SAT can return another equally
  good timetable on another CPU architecture, so the tests compare model hashes, statuses, objectives within the
  gap and (train, node) pairs rather than exact times.
