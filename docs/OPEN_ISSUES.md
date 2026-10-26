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

## What not to do

- Relax the boundary pin to a ± window: the two segments would disagree about the same train and the stitched
  table would be inconsistent.
- Read a solve that found nothing within its time limit (status UNKNOWN) as "impossible".

## Added with the modular cuts and schemes (not yet checked on the real data)

- **Single pass is experimental.** It has been run on the synthetic corridor only (every cut x scheme combination is
  feasible there, some after merging). A train running against the sweep is pinned downstream before the segment with
  its origin is solved; the segment may then be infeasible and is merged with up to `max_merge_back` (default 6)
  earlier segments. On the real data a merged segment can have several hundred trains: the number of merges and of
  infeasible segments is the first thing to read from the run.
- **Segment size.** The distinct trains that touch a segment (both directions together) are a median 141 and up to
  about 390 on this corridor whatever the cut, because the busiest stations carry that many; `python -m
  btp.tools.cut_report` prints it for any cut. This is why `first_feasible` mode exists.
- **`first_feasible`** gives a valid but rough timetable (trains may wait unnecessarily); compare feasibility, runtime
  and the number of segments solved, not the total journey time.
- **Priority groups** can find no room for a later group (the start window of +/- 600 s is a hard constraint and the
  earlier groups are obstacles); `max_merge_back` re-solves that group together with the previous one.
- **Budgets, weights and delta are choices**, not data: the metric cuts take `n_segments` or `budget`; M3 takes `delta`
  (the clearance time, 60 s by default; 30 to 120 s moved the cuts by a median of 2 to 10 stations without changing the
  segment sizes much).
- **Tests.** Checked after the merge into this folder (2026-10-26, Python 3.14, OR-Tools 9.15): `python -m pytest -q`
  gives 80 passed, including the one-model cases of `test_model.py` that failed on the partner's machine, and
  `python -m btp.tools.smoke` gives 0 problems on all 14 variants. With another OR-Tools version the recorded one-model
  timetables can differ by equally good optima (same objective).
