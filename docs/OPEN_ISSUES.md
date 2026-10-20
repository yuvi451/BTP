# What is not done, and what we would do next

## Needs a decision

**1. Turn the two 20 Oct fixes on by default?** Both are approach options, off by default so that the default
reproduces the 15 Oct behaviour; the variant `directional_v2` in `experiments/config.toml` has both on.
- `fix_valid_lines` — the line-numbering gap of the original model (22 of the 24 conflicts of the 15 Oct
  result). The no-overlap rule covered only lines `1 … N` (N a line-count column), but some lines are numbered
  above N (block SLOR–TGP: N = 2, lines 1 and 3; also SNI–TGP, TGP, SNI, KRI). The option also protects every
  line named in a connection pair. It changes the original formulation.
- `obstacles` — the seam (2 of the 24: BSL line 11, KGP line 7): a block-less train already decided by another
  segment is held as a fixed obstacle in the segment that dropped it.
With both on, the 20 Oct full run had 0 conflicts (16,258,757 s; the 1.19 % improvement over 15 Oct is not
explained yet: that run also gave the hard segments 90 minutes instead of 30).

**2. How to read a connection with no direct rule.** Where the data has no row for a (station, block) pair, the
original model keeps the first station's pairs and applies them un-flipped, at a train's last station. Which
orientation is physically right is unknown. `btp.tools.check_rules` reports these cases separately. The same
fallback pairs also feed `fix_valid_lines` (a station can get a line number from the block's first station).

**3. Which data file is canonical.** `data/` now holds the partner's all-India dump (10,005 trains; on it the
corridor has about 937 schedulable trains, not the documented 1,211). The documented results came from our own
corridor extract, which is not in the folder. See `docs/DATA.md`.

## Known limits

- **No optimality gap for the whole corridor.** No one-piece solve and no lower bound exist for it. Quality is
  argued from smaller stretches where a reference exists (0-19: 1.27 % above the one-piece optimum).
- **Twelve dense segments end "feasible", not near-optimal.** They sit around the busiest stations (BSL, BDI, JL,
  MMR, NI, NGP, GO …), place about 145 trains each (a typical segment about 70), and in neighbouring pairs.
  Segment 179 is the loosest, about 40 % above its own bound.
- **A train that revisits a station** (a reversal) cannot be represented: the model keys nodes by name. Such a
  train is now left out of any solve in which the revisit falls (the original crashed there); elsewhere it is
  scheduled as before. Train 18114 is such a case.
- **The start window is ±600 s** (the original value). The literature lab's file used ±900 s (`flex_window`).
- **The model's redundant structures** (halt indicators, a presence literal per running day, the pairwise
  `LineVars` block, see `btp/problem/model.py`) are kept so the models stay identical to the original; removing
  them should be a large speed-up but may change which optimal timetable CP-SAT returns.

## Speed

Measured on one laptop core before the refactor: about 18 hours for the whole corridor, of which about 11 hours
is the solver (73 % of that in 12 segments) and about 7.5 hours set-up repeated for every segment (median 35 s).
The refactor removed most of the set-up: the input files are read once, the per-train and per-pair DataFrame
scans are lookups, a slice is read once instead of six times, nothing is written per solve. It has not been
re-timed on the full corridor.

| Idea | Expected effect | Status |
|---|---|---|
| Stop each solve at 10 minutes | solver time 10.9 h → about 4.8 h, for about 0.2 % longer journeys | estimated from the solver logs, not run (`--time-limit 600`) |
| More solver workers (the code uses 1; the machine has 16) | helps mainly the 12 hard segments | not tested (`workers` in `[settings]`; not deterministic above 1) |
| Give the solver a starting solution | the hardest segment took 23 min to find its first solution | not tested |
| Drop the redundant model structures | smaller models | needs the decision above |

## Research directions

- **Longer overlap (2 and 3 blocks)** on segments 0–19, where a near-optimal one-piece answer exists to measure
  against. If the gap shrinks, that is a clean, quantified result.
- **Repair at the seams:** after stitching, free the trains near a seam and re-solve only those, keeping the
  change only if the total drops (large-neighbourhood search).
- **A master problem with feedback to earlier segments**, as in Leutwiler and Corman (2022) and Lamorgese and
  Mannino (2015). We built the "fix shared values and solve" half; the master that re-decides the boundary values
  and learns from infeasible subproblems is the principled version. It is also a lot of work.
- **Cutting by time windows** as well as by place, for the densest stretches (the worked example in
  `docs/ADDING_AN_APPROACH.md` is a first sketch).

Each of these is a new file in `btp/approaches/` (see `docs/ADDING_AN_APPROACH.md`).

## Things we would not do

- Relax the boundary pin to a ± window: the two segments would disagree about the same train and the stitched
  table becomes inconsistent.
- Quote the "nothing found in 100 minutes" result as "impossible". It means nothing was found in that time.
- Treat the small baseline table as a capacity estimate: those trains are spread thinly over 318 stations; a real
  300-train section is far harder.
