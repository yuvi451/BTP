# What is not done, and what we would do next

## Needs a decision

**1. The line-numbering gap in the original model (22 of the 24 remaining track conflicts).**
The model prevents two trains sharing a track by building a no-overlap rule for lines `1 … N`, where N is a
line-count column. For some blocks the real line numbers go above N. Block SLOR–TGP is recorded with 2 lines,
but they are numbered 1 and 3, so line 3 is never checked. The same happens at SNI–TGP, TGP, SNI and KRI.
- *Option A:* report it as a finding and leave the formulation untouched.
- *Option B:* build the rule for every line number named in the connection table. This changes the original
  formulation and would need the affected stretch re-solved.

**2. How to read a connection with no direct rule.** Where the data has no row for a (station, block) pair, the
original model keeps the first station's pairs and applies them un-flipped, at a train's last station. Which
orientation is physically right is unknown. `check_rules.py` reports these cases separately.

## Known limits

- **Two conflicts between trains of adjacent segments** (BSL line 11, 68 s; KGP line 7, zero-length). A train that
  ends at the shared station exists only in the earlier-solved segment, so the later segment re-decides the
  departure of a train passing through without seeing it.
  *Candidate fix:* hold the earlier-solved neighbour's trains on the shared block as fixed obstacles.
- **No optimality gap for the whole corridor.** No one-piece solve and no lower bound exist for it. Quality is
  argued from smaller stretches where a reference exists.
- **Twelve dense segments end "feasible", not near-optimal.** They sit around the busiest stations (BSL, BDI, JL,
  MMR, NI, NGP, GO …), place about 145 trains each (a typical segment about 70), and in neighbouring pairs.
  Segment 179 is the loosest, about 40% above its own bound.
- **A train that revisits a station** (a reversal) cannot be represented: the model keys nodes by name.
  Train 18114 is such a case.
- **The retry logic of the original has never succeeded in practice.** Our merging recovery is what runs.
- **The start window is ±600 s** (the original value). The literature lab's file used ±900 s.

## Speed

Measured on one laptop core: about 18 hours for the whole corridor, of which about 11 hours is the solver (73% of
that in 12 segments) and about 7.5 hours is set-up repeated for every segment (median 35 s per segment).

| Idea | Expected effect | Status |
|---|---|---|
| Stop each solve at 10 minutes | solver time 10.9 h → about 4.8 h, for about 0.2% longer journeys | estimated from the solver logs, not run |
| Prepare the data once and reuse it | saves roughly 4–5 h | not built; needs a test that the timetable is identical |
| More solver workers (the code uses 1; the machine has 16) | helps mainly the 12 hard segments | not tested |
| Give the solver a starting solution | the hardest segment took 23 min to find its first solution | not tested |

## Research directions

- **Longer overlap (2 and 3 blocks)** on segments 0–19, where a near-optimal one-piece answer exists to measure
  against. If the gap shrinks, that is a clean, quantified result.
- **Repair at the seams:** after stitching, free the trains near a seam and re-solve only those, keeping the
  change only if the total drops (large-neighbourhood search).
- **A master problem with feedback to earlier segments**, as in Leutwiler and Corman (2022) and Lamorgese and
  Mannino (2015). We built the "fix shared values and solve" half; the master that re-decides the boundary values
  and learns from infeasible subproblems is the principled version. It is also a lot of work.
- **Cutting by time windows** as well as by place, for the densest stretches.

## Things we would not do

- Relax the boundary pin to a ± window: the two segments would disagree about the same train and the stitched
  table becomes inconsistent.
- Quote the "nothing found in 100 minutes" result as "impossible". It means nothing was found in that time.
- Treat the small baseline table as a capacity estimate: those trains are spread thinly over 318 stations; a real
  300-train section is far harder.
