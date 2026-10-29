# Open issues and next steps

## Needs a decision

**How to read a connection with no direct rule.** Where Line_Connections has no row for a (station, block) pair,
the model uses the pairs of the block's first station, un-flipped, at a train's last station. Which orientation
is physically right is unknown. `python -m btp.tools.check` reports pairs accepted only under this reading
separately. The same fallback pairs also decide which lines the no-overlap rule covers at that station.

## Needs a run on the real data

The current code has been verified on the synthetic data only. Run, in this order:
1. `python -m btp.run --approach monolithic --approach directional --instance hwh_0_2` (minutes): the first
   real-data check of the current code.
2. `--instance hwh_0_19` (about 1 h per approach): decomposition against the one-model optimum on a stretch where
   both finish, and the solve times of the current model.
3. `--instance hwh_full` with a `tag` (many hours): the reference total for the whole corridor.
4. The decomposition comparison: `docs/RUNNING_ON_A_SERVER.md`, "Suggested order" (`hwh_stretch_0_30` first).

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

The last whole-corridor runs took on the order of 18 hours on one laptop core, most of it in a dozen dense
segments. The current model is about 3× smaller in variables and 2× in constraints than the one those runs used;
its real-data solve times are not measured yet (step 2 above).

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

## The decomposition comparison (not yet run on the real data)

The 14 variants of suite `meeting` (docs/DECOMPOSITION_STRATEGIES.md) are ready; only their cuts have been previewed
on the real data (counts). What to watch when they run:

- **Single pass is experimental.** On 29 Oct the first full-route runs failed with INFEASIBLE segments: counter-flow
  trains anchored at their booked time downstream could not then start inside their own window (the model's minimum
  times exceed the booked ones). Fixed by the counter-flow windows (docs/DECOMPOSITION_STRATEGIES.md, section 1), with
  window relaxation as the last resort. Read `merges`, `relaxed` and `window_violations` of every single-pass run.
- **Segment size.** The distinct trains touching a segment are a median 141 (current cut) to 176 (metric cuts at
  threshold 7) and up to about 392 whatever the cut: the busiest station alone carries that many. The basic division
  has a median of 230 and a maximum of 422; priority groups have about 400 trains over the whole corridor each, so
  their `timed` variants may stop on the time limit (UNKNOWN, recorded as a failure).
- **Timed segments that find nothing** within 600 s go on to their first feasible solution (`FEASIBLE_AFTER_TIMEOUT`
  in `statuses`); many of them mean the time limit is too short for that cut.
- **`first_feasible`** gives a valid but rough timetable (trains may wait); compare feasibility, runtime and the
  number of segments solved, not the total journey time against `timed`.
- **Priority groups** can find no room for a later group (the start window of +/- 600 s is a hard constraint);
  `max_merge_back` re-solves it together with the previous group.
- **Thresholds and weights are choices**, not data: threshold 7, weights (1, 2, 3), delta 60 s. `cut_report` previews
  any value in seconds.
- **Running days.** 44 % of the corridor's trains run one day a week. The model and the checks handle frequencies
  exactly; the cuts count a train once unless `day_weighted = true` (`m1_daily_first` in suite `extras`).
- **Tests.** 2026-10-26 (Python 3.14, OR-Tools 9.15): `python -m pytest -q` gives all passed, and
  `python -m btp.tools.smoke` 0 problems on all 18 variants. With another OR-Tools version the recorded one-model
  timetables can differ by equally good optima (same objective).
