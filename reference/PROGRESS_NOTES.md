# BTP Progress Notes — Geographical Decomposition for Railway Timetabling

Session summary, written for continuity if the chat session is lost. Covers what was done, what was found, what tools exist, and what's next.

## 1. Project context

Addition to professor's ongoing railway timetabling optimization project. Existing pipeline generates precision timetables for Indian Railways (CRIS data) on the Howrah–Chhatrapati Shivaji Maharaj Terminus (HWH–CSMT) corridor, using CP-SAT (Google OR-Tools) as the solver. The BTP contribution is **geographical decomposition**: splitting the corridor into smaller pieces to make large-scale timetabling tractable. Professor's two focus questions:
1. How to decompose the network given data (mathematical/heuristic way)?
2. How to combine/stitch decomposed parts back together?

## 2. Existing codebase (in original `btp_local` folder)

- **`filtering_trains.py`** — `Filtering` class: keeps valid trains (no duplicate stations, excludes certain train-number prefixes), expands each train into `(train, day)` pairs for every day-of-week it runs.
- **`data_preprocessing.py`** — `Data_Preparation` class: builds per-train dictionaries (route, block route, travel times, halt times, valid line connections, etc.) from the raw CSVs.
- **`incremental_heuristic_decomposition_CP_SAT_latest.py`** — `MIP_Heuristic` class: builds the actual CP-SAT model (decision variables for entry/exit times, line choice; constraints for route continuity, dwell/travel time, no-overlap via `AddNoOverlap` on optional intervals per (node, line) resource).
- **`sequential_timetab_temporal_CP_SAT_latest.py`** — **main file**. `main()` defines geographic segments and splits stations into them; `timetabling()` loops over day-windows; `scheduling()` does incremental batching + CP-SAT solve + infeasibility-release retry loop.

### Data flow
`Filtering → Data_Preparation → DataLoader/MIP_Heuristic (builds CP-SAT model) → sequential_timetab (orchestration: geographic split, day-windowing, batching, solve, output)`

### Required data files (not present locally — must be obtained from server/professor)
`Train_Schedule_Visualisation_4.csv`, `Train_Master.csv`, `Station_Line.csv`, `Line_Connections_4.csv`, `Blocksctn.csv`, `Blocksctn_Line.csv`

## 3. Key findings about the codebase

- **MD file (`Railway_Timetabling__Copy_.md`) vs code**: MD describes a **Gurobi callback-based** (lazy constraint / `cbLazy`) solution strategy. Code is **entirely OR-Tools CP-SAT** with static `AddNoOverlap` on optional intervals — no callback mechanism exists anywhere (confirmed via grep, zero matches for `cbLazy`/`MIPSOL`/`Callback` in any `.py` file). This is a real documentation/code mismatch, not just wording.
- **`main()` only processes the first geographic segment (HWH-CSMT)** — confirmed intentional per user, since that's the only route currently in scope; other entries in the `routes` list are inactive placeholders.
- **Real bug (fixed)**: `Data_Preparation.__init__` ignored its own `train_master_filepath` parameter, using a hardcoded path instead. Fixed to use the parameter.
- **Dead/unwired code found via grep** (not yet fixed — orthogonal to the research question, planned as "known limitations"):
  - `overlapping_train_pairs` — initialized empty, **never populated anywhere**. The infeasibility-release heuristic in `scheduling()` reads it to decide which trains to release, but since it's always empty, releases fall back to "release trains with the longest routes" instead of real conflict data.
  - `common_stations` — computed carefully in `main()` (stations shared between adjacent segments), threaded all the way into `scheduling()`, but **never referenced** in any active code — the only place it's used is in a fully commented-out block. Segment stitching currently only pins **one** station (`start_station`) per boundary, not the full shared set.
  - `border_blocks`/`junction_blocks` — `main()` defines a real list (`['AJNI-NGP', 'IB-JSG', ...]`) meant to relax travel-time constraints at boundary blocks, but it's **never passed** into `timetabling()`/`scheduling()`. A local `border_blocks=[]` inside `scheduling()`'s loop shadows it, so `junction_blocks` inside the model is always empty — this relaxation mechanism is effectively dead.
- **Objective function**: minimizes `Entry_Timings[last_node] − Entry_Timings[first_node]` per train (not exit-time-minus-scheduled-start as the MD states) — user confirmed this is fine as-is.

## 4. How geographic decomposition currently works (before our changes)

1. `routes` list in `main()` names segments as `"Start-End"` strings (only `HWH-CSMT` active).
2. Station membership per segment is determined by **tracing two hardcoded reference trains (12261, 12262)'s real routes** — walking their station sequence and bracketing stations between the segment's two named endpoints.
3. Schedule filtered to that segment's stations, solved via existing pipeline (day-windowed, batched).
4. Segment-to-segment continuity: previous segment's solved entry/exit/line at **one shared border station** gets hard-fixed as a constraint for the next segment. That's the entire stitching mechanism.

## 5. Tools built this session (in `btp_local`, copied by user into their own working folder — location not shared with the assistant)

- **`export_results.py`** — `save_dataframe()` / `save_timetable_dict()`: saves results to a `results/` folder with unique timestamped filenames, since the original code overwrote the same output file every batch/run.
- **`config.py`** — centralizes all 6 data file paths (`DATA_DIR`-relative) instead of hardcoded absolute paths scattered across files. Also fixed a write/read path mismatch bug for per-segment temp schedule files.
- **`build_subset.py`** — builds a small local test dataset. `--trains` for explicit train numbers, or `--count N` to auto-pick N trains (always includes 12261/12262, since `main()`'s geographic split needs them). Picks trains in **file first-appearance order** (deterministic, and subsets naturally nest: 50 ⊂ 100 ⊂ 200).
- **`analyze_data.py`** — structural/traffic analysis of the network from raw schedule data: per-station traffic, line count, block-degree (junction detection), per-block traffic/line count, station↔block adjacency graph, route-length distribution. Has `--route HWH-CSMT` to scope analysis to one corridor (reuses the same reference-train-walk logic as `main()`). **Important fix applied**: block sections are stored **directionally** (e.g. `BDI-JL` and `JL-BDI` are separate codes for the same physical track) — this was inflating junction detection to 312/318 stations before being fixed by canonicalizing block direction (sorting station pairs, matching `data_preprocessing.py`'s own existing convention).
- **`run_baseline.py`** — runs the **unmodified** pipeline for one or more train counts, times each run, parses console output for objective value and retry-round count, logs to `comparison_log.csv`. Meant to give a fair "before" baseline to compare a future improved method against (same harness, different `--label`).

## 6. Data exploration findings (HWH-CSMT corridor, real data)

- 318 stations, 1,211 trains, 368 physical blocks (682 directional codes before merging).
- Only 6/368 physical blocks are single-track (~1.6%) — corridor is overwhelmingly multi-track.
- **Only 6 real junction stations** (canonical block-degree > 2): **DIVA, TNA, BIA, KMI, ROU, BNDE** — all at exactly degree 3 (simple 3-way splits, not big hubs). DIVA and TNA are known real Mumbai-area junctions — validates the metric. Traffic tiers: DIVA/TNA at 298 trains, BIA/KMI at 166, ROU at 122, BNDE at 110 (station codes for BIA/KMI/ROU/BNDE not independently verified — worth checking against a real reference).
- Route length per train: min=2, median=22, max=314 stations.
- **Implication**: HWH-CSMT graph is mostly one long path with 6 small branch-offs — good news for RMCP-style clustering (see below), since there aren't many junction candidates to reason about.

## 7. Literature review — 4 papers read (via parallel forked sub-agents), synthesized

| Paper | What it is |
|---|---|
| `btp_resource.pdf` | 2025 journal paper (ETH Zürich/TU Dresden), geographic decomposition for railway timetabling on real SBB (Swiss) data — independent prior work, NOT about this codebase |
| `2503.19535.pdf` | Union Pacific's real-time freight dispatcher (AMP) — same disjunctive-graph model as ours |
| `2509.11470v1.pdf` | TU Delft survey on partitioning for distributed MPC — general, not railway-specific |
| `MOTIONAL_D6_space_decompose.pdf` | EU rail-research deliverable, §7.5 specifically "spatial decomposition for train timetabling" — closest domain match |

**Converged findings across all 4 papers:**
- **Decomposition**: don't decompose by arbitrary geography/convenient train-tracing (what we currently do) — decompose using a real quantitative signal. Most actionable: **RMCP from the Motional paper (§7.5.3)** — cluster the station graph into "extended stations" bounded by a complexity budget `Q` and boundary-degree cap `Δ`, with both an exact ILP and a fast/near-instant greedy heuristic (BFS-grow, trim to degree cap).
- **Recombination**: single hard-pinned boundary station (what we do now) is the weakest possible approach across all 4 papers. Stronger pattern: **iterative master/subproblem loop** (Benders cuts / no-good cuts / consensus reconciliation) using the **full shared boundary station set**, not just one — directly maps onto our already-computed-but-dead `common_stations` variable.
- Also explains two of our dead-code findings: `overlapping_train_pairs` maps to the "naive rolling horizon, no backtracking" failure mode named explicitly in the Union Pacific paper; `junction_blocks` maps to the "relax boundary constraint, tighten from real feasibility data" pattern common to all 4.

## 8. Suggested phased plan

1. **Data exploration** (done — §6 above).
2. **Baseline runs** with the current, unmodified pipeline — in progress (§9).
3. **Implement RMCP-style decomposition** (replaces reference-train-walk station bucketing) **+ multi-station iterative recombination** (wires in `common_stations`, ideally with feedback loop) — not yet started.
4. **Rerun baseline harness with `--label rmcp`** on the exact same subset files as the baseline (not regenerated — important for fair comparison, since `build_subset.py --count` selection is file-order-biased, not random) for direct comparison.

## 9. Baseline results so far (`comparison_log.csv`, `--label baseline`)

| Trains | Wall time | Objective | Retries | Status |
|---|---|---|---|---|
| 50 | 401.4s | 915,258 | 0 | ok |
| 100 | 625.9s | 1,650,089 | 0 | ok |
| 200 | 1,043.4s | 2,631,001 | 0 | ok |
| **300** | **4,242.1s** | **4,065,082** | 0 | ok |
| 400 | — | — | — | **failed** (cause not diagnosed — most likely just needed much more time given the 300-train jump below, rather than a code bug; not yet confirmed either way) |

**Important finding: sharp scaling wall between 200 and 300 trains.** Wall time ratio per step: 50→100 (2x trains) = 1.56x time; 100→200 (2x trains) = 1.67x time; **200→300 (1.5x trains) = 4.07x time**. The sub-linear trend from the first three points completely breaks at 300 — this is a genuine, useful finding: the current undecomposed approach scales fine to ~200 trains then degrades sharply, becoming impractical by 300-400. This is strong, concrete motivation for the whole decomposition project and a good "before" data point for the eventual baseline-vs-RMCP comparison story.

Note: average time-per-train (18,305 → 16,501 → 13,155 → 13,550 for 50/100/200/300) leveled off at 300 close to the 200 value, consistent with the earlier decline being a `build_subset.py` file-order composition artifact (see below) rather than a continuing real trend.

No retries observed at any size so far (50/100/200/300), meaning the known-broken release heuristic (releases by route length, not real conflict data) still hasn't actually been observed triggering — all runs found a feasible solution in the single initial batch.

## 9b. Major bug found and fixed: infeasibility-retry logic never actually ran

While running the first-ever multi-segment RMCP solve (`run_rmcp_pipeline.py`), segment 3 hit `cp_model` status "No optimal soln." for the first time anywhere in this project, and crashed with `UnboundLocalError: cannot access local variable 'temp'` in `scheduling()`.

**Root cause**: in the infeasible (`else:`) branch of `scheduling()` (`sequential_timetab_temporal_CP_SAT_latest.py`), the entire release/retry logic — including the `continue` statement meant to skip the success-path code — was indented as the BODY of `for pair in obj.overlapping_train_pairs:`, not as a sibling of that loop. Since `overlapping_train_pairs` is always empty (see §3's dead-code findings), that for-loop always ran zero times, so **none of the release logic, and not the `continue`, ever executed** — execution fell through to code expecting `temp` (only defined in the success branch) and crashed.

**Implication**: the infeasibility-recovery mechanism has never worked in the history of this code — any batch that failed to solve on the first attempt would crash immediately rather than retry. This almost certainly explains the earlier unexplained "400-train baseline failure" (§9) — very likely the same crash, not a timeout.

**Fix applied**: dedented the release/retry block (previously lines ~508-593) to be a sibling of the `for pair in ...` loop rather than nested inside it, so it runs unconditionally in the infeasible branch. Since `overlap_frequency` will still be empty (no real conflict data — the underlying dead-`overlapping_train_pairs` issue is unfixed), it correctly falls into the documented fallback: release trains by longest route (`len(obj.blocks[train_temp])`). Verified with `py_compile` — no syntax errors.

**Two more bugs found immediately after, once this path actually ran for the first time ever:**

1. **String/tuple format mismatch in `all_trains` rebuild.** Right before solving, `batches[batch_pos]` gets converted from `(train_num, day)` tuples to `"train_day"` strings (needed to match solver variable dict keys). But the (now-reachable) retry logic rebuilds `all_trains` straight from `batches`, propagating the string form into `Data_Preparation`, which expects tuples (`train,_=train` at `data_preprocessing.py` line 85) — crashed with `ValueError: too many values to unpack`. **Fixed**: parse the string back into a `(int, int)` tuple when rebuilding `all_trains`.

2. **Release mechanism can't make progress when `blocked_trains` is empty.** With `num_batches=1` (current hardcoded default), if the single batch is infeasible on its very first attempt, `blocked_trains` (trains fixed from an earlier *successful* batch) is still empty — the release-candidate selection (`for train_temp in blocked_trains: ...`) has nothing to select from, `freq_overlapping_trains` stays empty, nothing gets released, and the loop would keep re-solving the identical infeasible problem forever. **Fixed**: fall back to selecting release candidates from the current batch itself (`batches[batch_pos]`) when `blocked_trains` is empty, and guarantee at least 1 train is always released (`max(1, ...)`) so the loop always makes progress. Also fixed a related indexing bug this exposed: `obj.blocks` is keyed by plain train number, but candidates may be in `"train_day"` string form — now parses the number out before indexing.

All three fixes verified with `py_compile` (no syntax errors) but **none confirmed to run successfully end-to-end yet** — this is code that has never executed before in the project's history, so further latent bugs surfacing on the next attempt would not be surprising.

**4th bug found on the next attempt** (`incremental_heuristic_decomposition_CP_SAT_latest.py`, `add_decision_variable()`, `train, day=train`): the earlier `all_trains` fix in `scheduling()` was only a partial patch — `batches[batch_pos]` (which becomes `current_batch_trains`) also stays in string form across retries (goes through a filter-and-reappend cycle in the retry logic that preserves whatever format it already had), and `MIP_Heuristic` never guarded against receiving either format itself. **Fix**: added a `_normalize_train_id()` helper and applied it to `all_trains`, `blocked_trains`, and `current_batch_trains` at the very top of `MIP_Heuristic.__init__`, before `DataLoader`/`Data_Preparation` or anything else touches them — a structural fix (defend the class boundary once) rather than another one-off patch. Verified with `py_compile`. Still not confirmed end-to-end.

**5th bug found on the next attempt** (`scheduling()`, line ~387: `batches[batch_pos]=[str(train_no)+"_"+str(day_no) for (train_no, day_no) in batches[batch_pos]]`): this line converts `batches[batch_pos]` from tuples to `"train_day"` strings **in place**, but nothing ever converts it back afterward. The `MIP_Heuristic` fix (4th bug) only normalizes the *copy* it receives internally — it can't reach back and fix `scheduling()`'s own `batches[batch_pos]` list. So on a retry, this line runs again on a list that's *already* string-formatted from the previous failed attempt, and crashes trying to unpack strings as 2-tuples. **Fix**: made the line idempotent — skip re-converting entries that are already strings, only convert ones still in tuple form. Verified with `py_compile`. Still not confirmed end-to-end.

## 9c. Fresh baseline run via the ORIGINAL method (2026-10-02) — supersedes §9's numbers

Re-ran the baseline, this time via the **documented original method** (`Code_Instructions.txt`: directly editing the `[0:N]` slice at `sequential_timetab_temporal_CP_SAT_latest.py` line ~190 and running the main file directly), not `build_subset.py`/`run_baseline.py`. This matters because `build_subset.py`'s file-first-appearance-order train selection is not the same selection the original method's in-memory filtering produces, so the two tables' numbers aren't directly comparable (different trains → different objectives).

Also corrected a mistake made earlier in this session: cited "~300 trains touch HWH-CSMT" from a stale `analyze_data.py` run against data that was, at that point, reduced. Re-checked against the correct, restored full data: **1,211 trains actually touch HWH-CSMT** (matches §6's figure, and matches `Count of trains after slicing` printed by every run below).

| Trains | Status | Objective | Solver wall time |
|---|---|---|---|
| 20 | OPTIMAL | 250,138 | ~13s |
| 50 | OPTIMAL | 564,710 | ~32s |
| 100 | OPTIMAL | 1,091,244 | ~73s |
| 200 | OPTIMAL | 2,129,640 | ~169s |
| 300 | OPTIMAL | 3,753,186 | ~385s |
| 400 | **never reached the solver** | — | killed after 30 min, stuck in **pre-solver preprocessing** (360/400 trains done when killed) |

**New finding on the 400-train failure**: unlike the crash chain documented in §9b (which was a real bug, since fixed), this run never even reached `cp_model`/`MIP_Heuristic` — it was still inside the per-train "Stations inside Prepoc" loop (likely in `data_preprocessing.py`'s per-train route/block dictionary construction) when the 30-minute background limit hit. Up to 300 trains, this preprocessing step is fast and solver time dominates; at 400 it appears to blow up on its own, independent of the solver. Not yet diagnosed further (e.g. whether it's O(n²) pairwise work, or something that only triggers once the route-length/station-overlap stats cross some threshold at ~350-400 trains).

## 9d. RMCP decomposition + first sequential run (2026-10-02)

**Decomposition (`rmcp_decomposition.py`, metric `trains`, target 300).** New complexity metric = distinct trains touching the segment (running union, needs `station_trains.csv` from `analyze_data.py`). 13 segments for HWH-CSMT, 158-392 trains each (sum 4,173; dry run through the real `Filtering` confirmed no train dropped and every boundary station is shared with the previous segment). BSL/JL/BDI individually carry 370-376 trains (BDI and SS are strict subsets of BSL/JL), so no station-level split can go below ~376 for segments containing them; BSCN-BSL (392) is the only one with removable padding (16 trains).

**What the code actually does (verified).** Original main() solves HWH-CSMT as ONE CP-SAT model (all stations, `[0:N]` train cap); `sys.exit()` at ~line 105 stops before route index 1, so no decomposition ever ran. The "geographic decomposition" scaffolding (routes list, common_stations, `flex_window = 600 + 1200*ind`, boundary pin at `start_station`) is dead past ind=0. Conflicts are prevented in-model by `AddNoOverlap` on optional intervals per (node, line); infeasibility recovery (batch "release" loop) never ran with `num_batches=1`.

**Recombination literature (read in full):** Leutwiler & Corman 2022 (EJOR 303:525-540) and Lamorgese & Mannino 2015 (OR 63:48-64). Our boundary pin = their coordination constraints (L&C Eq. 7) but with no master and no iteration. Both use a master over the whole network + cuts, not backward re-solving of neighbours. L&C subproblems are feasibility-only (objective in master); ours (last-minus-first entry time) telescopes across pinned boundary times, so optimality cuts would be needed. L&C could not solve their full 361-train case in 12 h. Relaxing the pin to a +/- window would leave the stitched timetable inconsistent (do not do it).

**Fixes made before the run:** train cap `[0:1211]` (cap is per segment, after filtering to segment stations); stable sort + boundary-in-previous-segment check in `run_rmcp_pipeline.py`; constant `--flex-window 600` (same as baseline; origin window only applies to trains NOT pinned from the previous segment; objective is run time so a wider window is free slack); `train_schedule_temp_day_*.csv` and `Connections.csv` now written to `BTP_TEMP_DIR` instead of the project folder (old copies still in btp_local - user to move/delete); `--start-segment N` resume option (rebuilds previous segment from its saved results xlsx; not yet exercised).

**Result of the first sequential run (option A, target 300): segment 0 (64 stations, 300 trains) did NOT finish.** Preprocessing ~17 min, CP-SAT presolve ~9.5 min (baseline 300-train whole-corridor model: 268 s), model size after presolve similar to baseline (63.5k vs 65.4k Booleans), then ~2 h 24 min of search with NO feasible solution (baseline reached OPTIMAL within ~2 min of search). Process was alive and using a full core throughout; killed by the tool time limit. Nothing saved.

**Hypothesis (unverified):** the earlier 20-300 train baseline used an arbitrary subset of the corridor's trains (thin traffic per station), whereas a real segment holds ALL trains through its stations, so congestion per station is much higher. If true, distinct-train count is the wrong difficulty measure and the "300 is safe" target does not transfer. Suggested test: re-cut with a much smaller budget (100-150) and time one segment alone; consider a congestion-aware metric (trains per station / trains x lines).

### 9d-ii. Second run: target 100 -> 251 segments; where the sequential pin breaks (2026-10-02)

Re-cut with budget 100: 251 segments, almost all 2 stations wide (any two adjacent stations already carry 100-390 distinct trains, so the budget can't shrink segments below 2 stations). Deleted the two stray data-derived files from btp_local.

Chain results (resume via `--start-segment/--end-segment`, fail-fast on infeasible instead of the endless "release" loop):
- Segments 0-17 solved OPTIMAL (about 1 min each).
- **Segment 2 infeasible under the original pin (entry + exit + line).** Isolation test: entry+exit+line INFEASIBLE, entry+line INFEASIBLE, entry OPTIMAL, entry+exit OPTIMAL -> the **line pin** is the cause (the line chosen at a segment's last stop never saw the outgoing block). Default `BTP_PIN_MODE` is now `entry_exit`; `entry_exit_line` restores the original.
- **Segment 18 (MCA-NDGJ, 174 trains) infeasible even with entry pinned only.** `BTP_PIN_FILTER` test: of 174 pinned trains, 109 ENTER the segment at the boundary and 65 LEAVE it there. Pin all -> INFEASIBLE (4.6 s); pin only entering -> OPTIMAL (82 s); pin only leaving -> INFEASIBLE (5.7 s).
- Reading: counter-flow trains (running against chain order) have their boundary time decided by the previous segment without seeing the block in this segment, then this segment must hit that time exactly. A one-way sequential pin cannot handle bidirectional traffic through a boundary; this is a concrete case for a coordinating master/cuts (Leutwiler & Corman, Lamorgese & Mannino), and a measurable result for the report.

Options not yet chosen: (1) forward/backward two-pass sweep with direction-aware pins; (2) run the chain pinning only entering trains and MEASURE the boundary mismatch for counter-flow trains as the recombination gap; (3) use the original unused batching (`num_batches>1`, frozen earlier trains as obstacles) on the whole corridor; (4) coarse master over boundary variables (option B).

### 9d-iii. Two-pass directional solve (`run_directional_pipeline.py`), segments 0-19 of 251 (2026-10-02)

Idea (user's): solve one travel direction completely, then the other. Pass A = trains whose route runs in increasing trunk order (628 trains), solved in segment order, pinned from the previous segment. Pass B = the other 583 trains, solved in REVERSE segment order so they also flow with the chain, with that segment's pass-A trains held fixed (all entry/exit/line values) as obstacles. Per-segment state is pickled under `BTP_RESULTS_DIR/directional_state`; re-running the same command resumes. Core-code additions (all default-off/neutral): `fixed_result` argument through `timetabling()`/`scheduling()`, `FIXED_TRAINS` set in the incremental module that exempts fixed trains from the origin-time window, `BTP_PIN_MODE` (default now `entry` = pin arrival time only) and `BTP_PIN_FILTER` (diagnostic).

Results on segments 0-19 (includes old failure at segment 18): **all 40 solves OPTIMAL.** Segment 18 (infeasible in the one-way chain) now solves in 50 s in pass B. Pass B segment 17 was infeasible with the exit time pinned (counter-flow trains cannot wait for fixed pass-A trains); pinning arrival only fixed it. Timing: pass A about 15-45 s per segment, pass B about 40-60 s (avg 62 s over 17). Extrapolated full run (251 segments, 2 passes): roughly 6 h.

Boundary consistency over 0-19 (3,145 train-boundary crossings): **entry-time mismatches 0, exit-time mismatches 27 (0.9%), line mismatches 1,997 (63.5%).** Times agree at boundaries; the LINE recorded for a train at the boundary station disagrees in about two thirds of crossings because lines are deliberately not pinned (pinning them made segment 2 infeasible: the line chosen at a segment's last stop is never checked against the outgoing block's valid connections). Each segment's own model is conflict-free at the boundary station for its own line choice, but the stitched timetable has no rule yet for which segment's line wins, and incoming/outgoing connection validity across segments is NOT checked. This is the main open recombination gap (candidate fix: restrict the line at the boundary to lines valid for BOTH the incoming block line and the outgoing block, or a master/cut scheme per Leutwiler & Corman).

Other caveats: pass A has priority (pass B fits around it); direction is classified by first vs last station in trunk order; objective is not optimal overall (heuristic sweep).

### 9d-iv. Overlapping segments close the track (line) gap (2026-10-03)

Cause of the line mismatch (model rule, read from the code): for every train a chain of valid (line, line) pairs links each station's track to the block track on BOTH sides. A segment's LAST station has only the incoming side in its model, so (a) pinning its line made the next segment infeasible (no valid outgoing pair) and (b) leaving it unpinned made neighbours disagree (63.5% of crossings in the first directional test). The original multi-route code never hit this because the pinned station was interior to a bigger previous solve.

Fix (`run_directional_pipeline.py`, tag `overlap`): extend every segment by the NEXT segment's second station so neighbours share a block (two stations b, c): [..a,b,c] and [b,c,d,..]. The handoff station b is interior in the earlier segment, so its entry/line/exit are valid on both sides. Pin ENTRY + LINE at b (`BTP_PIN_MODE=entry_line`); the later segment decides b's exit time and everything after b. Pass A pin station = segment's first station; pass B pin station = second station of the segment processed just before. Pass-A trains held fixed in pass B use their FINAL values (nodes after the handoff taken from the later segment). Result ownership: a segment owns nodes up to and including its handoff station; exit of the handoff station comes from the later segment.

Result on segments 0-19 (fresh state): all 40 solves OPTIMAL, no infeasibility (including old trouble spots 2, 17, 18). Over 3,164 train handoffs: **entry mismatches 0, line mismatches 0 (was 63.5%), exit time changed by the later segment 18 (0.6%)**. Timing: pass A avg 42 s, pass B avg 84 s per segment -> about 42 min per 20 segments; full 251 segments both passes roughly 8-9 h.

NOT yet verified: zero mismatch at handoffs is by construction (pinned), not proof the stitched timetable is conflict-free; there is still no independent whole-timetable checker (must be week-aware: only trains sharing a running weekday conflict) and no comparison against the undecomposed solve on a stretch small enough for the original to solve. Heuristic caveats unchanged (pass A has priority; direction guessed from trunk order; not an optimum).

## 9e. Folder cleanup and layout (2026-10-06)

Deleted (superseded, nothing imported them): `build_subset.py` and `run_baseline.py` (sections 5 and 9 above describe them historically; they are gone). Also removed generated/junk items: `__pycache__`, the empty project-level `results/`, and `__MACOSX` (7,966 `._*` files from unzipping). Original-method rule stays: baselines come from editing the `[0:N]` slice in `sequential_timetab_temporal_CP_SAT_latest.py`; origin window stays at the original code's 600 s (the partner's rewrite uses 900 s, so numbers are not directly comparable with theirs).

Layout now: code stays flat at the top level (imports are flat): `config.py`, `export_results.py`, `filtering_trains.py`, `data_preprocessing.py`, `incremental_heuristic_decomposition_CP_SAT_latest.py`, `sequential_timetab_temporal_CP_SAT_latest.py`, `analyze_data.py`, `rmcp_decomposition.py`, `run_rmcp_pipeline.py`, `run_directional_pipeline.py`. `papers/` = the six PDFs read for the literature review (SBB geographic decomposition `btp_resource.pdf`, Union Pacific `2503.19535.pdf`, TU Delft MPC partitioning survey `2509.11470v1.pdf`, Motional D6.1, Lamorgese & Mannino 2015, Leutwiler & Corman 2022 `1-s2.0-S0377221722001643-main.pdf`). `midterm/` = report (docx, pdf, merged pdf), slides, template, AI usage report, content drafts, meeting notes, figure. `docs/` = `Railway_Timetabling__Copy_.md`. Left untouched: partner folders `BTP Code/`, `btpcode-share/`, `or-litlab/`, and `Code_Instructions.txt`.

### 9d-v. Checker, home-segment rule, allowance carry-over, and the first like-for-like comparison (2026-10-06)

**How the model represents weekdays (verified in results):** every train appears ONCE, labelled `<number>_0`, as a weekly pattern; the solver repeats it at Entry + weekday*86400 for each weekday the train runs (Train_Master `MAVDAYSOFSRVC`). This is correct. My first checker wrongly treated every run as running only on day 0 and reported hundreds of false "conflicts"; that claim (and the idea of a calendar quirk in the original model) is RETRACTED. Checker default is now the `weekly` calendar.

**`check_timetable.py`** (independent of the solver, prints counts only): duplicate rows agree; stations/blocks alternate; exit == next entry; no two runs on one line of one station/block on the repeating week (block A-B and B-A are one block); optional `--window` start window at the true origin. NOT checked: minimum running/dwell times and line-connection validity (need the heavy per-train preprocessing). Self-tested on a hand-built table. All five undecomposed baselines (20-300 trains) and all stitched results pass the weekly-calendar overlap check with 0 overlaps.

**Defect found by the checker in my own recombination, fixed:** with 2-station segments plus the one-block overlap a station can lie in three segments; trains that do not cross the handoff station were scheduled independently in each, giving 66 disagreeing duplicate rows and 2 continuity breaks. Fix = home-segment rule in `run_directional_pipeline.py` (each train scheduled once: pass A home = lowest segment touched, pass B home = highest segment owning a station of it, later segments include it only if it passes their pin station; pass-B models hold the merged final pass-A table fixed). After the fix: 0 duplicates, 0 continuity breaks.

**Second defect found by comparing with the one-piece solve, fixed:** the first decomposed run had a total journey time 3.66% BELOW the monolithic one, which is impossible for the same problem (monolithic ended within 0.04% of its proven bound). Cause: the model's engineering+traffic allowance per block depends on a running 25 km counter (`distance_covered`) that restarts at the start of every train's modelled route, so each segment restarted it, giving about 170 s less mandatory time per train. Predicted effect 29,734 s vs observed gap 23,941 s; largest per-train effect 184 s equals the largest observed per-train improvement. Fix: `DISTANCE_OFFSET` in the incremental module, `distance_offset` argument through `timetabling()`/`scheduling()`, offsets computed per train and segment from the train's whole route in the range (`chunk_counters`/`segment_offsets` in the pipeline; verified: rebuilt block sequences equal the monolithic table for 176/176 trains and carried-counter allowances equal full-route allowances for 176/176).

**First like-for-like comparison, segments 0-19 (24 stations, 176 trains = 110 with the chain + 66 against; same trains, same stations, same +/-600 s window; state tag `carry`):**
- Monolithic (`run_monolithic_stretch.py`, one model): OPTIMAL, objective 654,916 s, best bound 654,682 (gap 0.04%), 3,781 s wall (63 min).
- Decomposed (two directional passes, one-block overlap, home rule, entry+line pins, allowance counter carried): 663,607 s = **+1.33% (+8,691 s)**; 0 trains better, 142 identical, 34 worse (largest worsening 1,860 s); mean journey 3,770 s vs 3,721 s. Sequential time 2,079 s (34.6 min): pass A 705 s, pass B 1,374 s. Checker: structure OK, 0 weekly overlaps, 0 start-window violations (111 runs at their true origin; largest deviation exactly 600 s). Handoff consistency over 3,164 train handoffs: 0 entry mismatches, 0 line mismatches, 10 exit times changed by the later segment (by design).
- Sanity: no train is better in the decomposed result and the total is above the proven bound, as it must be.
- Honest scope: this stretch is small enough that the one-piece solve finishes (an hour), so decomposition is 1.8x faster but 1.3% worse here. Its purpose is sizes where the one-piece solve cannot finish (the 300-real-train, 64-station segment found no feasible solution in 2.4 h). Full 251-segment run estimate: roughly 7+ hours sequential, not yet run; no comparison is possible there since the monolithic model cannot be solved.

New files: `check_timetable.py`, `run_monolithic_stretch.py`, `compare_stretch.py`; env vars `BTP_PIN_MODE` (default `entry_line` in the directional pipeline), `BTP_PIN_FILTER` (diagnostic), `BTP_SOLVER_TIME` (seconds, default 9000). Saved states live under `BTP_RESULTS_DIR/directional_state_{overlap,home,carry}` (only `carry` is valid; the others used earlier rules).

### 9d-vi. Second, larger stretch: segments 60-92 (2026-10-06)

Stretch: 35 stations, 212 trains (109 run with the chain, 103 against), at most 187 trains in a segment; chosen to avoid the four junction segments (see below). Size is 1.8x the first stretch in stations x trains.

**Decomposed (state tag `r60_92`):** all 66 solves feasible; 4,361 train handoffs with 0 entry and 0 line mismatches (83 exit times changed by the later segment, by design); checker: 0 duplicates, 0 continuity breaks, 0 weekly-calendar overlaps, 0 start-window violations (85 runs at their true origin). Total journey time 1,465,276 s (mean 6,912 s per train). Sequential time 6,688 s (111.5 min): pass A 2,773 s, pass B 3,915 s. Heavy tail: four solves (B segment 64: 2,073 s; A segment 75: 1,419 s of which ~1,370 s was CP-SAT presolve; A segment 77: 523 s; B segment 68: 268 s) took 4,283 s = 64% of the time; the other 62 solves averaged about 39 s.

**One model (original method, same trains, same stations, same +/-600 s window, `BTP_SOLVER_TIME=6000`):** status UNKNOWN after 6,000.9 s: NO feasible timetable found in 100 minutes of solving (59,807 Booleans, 56,977 conflicts). This is not a proof of infeasibility (UNKNOWN = none found within the limit); the error message that said "infeasible" was misleading and is fixed. The solver's best lower bound stayed at 1,429,462 s, which is the trivial bound (every train alone at minimum times) from the start of the search.

**Provable quality of the decomposed timetable:** 1,465,276 s versus the bound 1,429,462 s = at most **2.5% above the optimum** of the one-piece problem (the true optimum lies between the two; assumes the two models are identical, which the allowance carry-over and the same window/trains are meant to ensure). For the first stretch the same figure is 1.36% (663,607 vs bound 654,682) and 1.33% against the near-optimal one-piece solution.

**So the picture across the two stretches:** on the small stretch (24 stations, 176 trains) the one-piece solve finishes in 63 min and decomposition is 1.3% worse but 1.8x faster; on the larger stretch (35 stations, 212 trains) the one-piece solve finds nothing in 100 min while decomposition delivers a verified timetable within 2.5% of optimal in 111 min. That is the scaling argument for decomposition. Caveat: only one run per stretch (single-threaded CP-SAT, 1 worker), and the one-piece cap was 100 min, so say "found none within 100 minutes", not "impossible".

**Pipeline limit found while choosing the stretch (open, blocks a full-corridor run):** at 4 of the 250 boundaries (segments 40, 93, 232, 233) the RMCP decomposition appends "spur" stations to a junction segment, so the segment's last station is not the next segment's first station. At segment 93 many trains take a loop (KMI, CABN, DCAB, DBEC, HCAB, BIA) that bypasses the trunk shortcut (CCAB, GCAB, segments 94 and 95), which carries only 72 trains versus 166 on the loop. Those trains jump from segment 93 straight to 96 with no overlap or pin, so their route is not stitched. The validity test for the train assignment (every train in exactly one pass, contiguous segments, all touched stations covered) fails for any range containing a junction segment (range 60-99: 94 trains non-contiguous) and passes for 0-19, 41-92, 50-92, 60-92. Fix needed before running all 251 segments: build the segment chain from actual train routes (or treat loops as one segment), not from the BFS trunk.

## 9f. Exact diff against the original code (2026-10-07)

Originals were copied to `original_code/` (data_preprocessing.py, filtering_trains.py, incremental_heuristic_decomposition_CP_SAT_latest.py, sequential_timetab_temporal_CP_SAT_latest.py) and diffed with `diff -u --strip-trailing-cr`.

- `filtering_trains.py`: IDENTICAL to the original.
- `data_preprocessing.py` (+5/-3): the hardcoded Train_Master path replaced by its own `train_master_filepath` parameter (bug fix); `Connections.csv` is written to `BTP_TEMP_DIR` instead of the working folder (it contained data rows).
- `incremental_heuristic_decomposition_CP_SAT_latest.py` (+33/-4): (1) `_normalize_train_id()` applied to all_trains/blocked_trains/current_batch_trains (guards the string/tuple mix-up in the retry path); (2) module-level `FIXED_TRAINS` (skip the origin-time window for trains fixed from an earlier pass) and `DISTANCE_OFFSET` (initial value of the 25 km allowance counter; both empty/zero by default = original behaviour); one cosmetic whitespace change.
- `sequential_timetab_temporal_CP_SAT_latest.py` (+159/-78 lines in 17 regions once line endings are ignored): (1) all hardcoded `C:\Users\Asus\...` data paths replaced by `config.py` paths; (2) per-segment temp schedules written to `BTP_TEMP_DIR` (the original wrote them to the working folder but read them back from a different hardcoded folder, a path mismatch); (3) results saved through `export_results.py` (`save_timetable_dict`, `save_dataframe` replacing the single overwritten `MIP_Intermediate_Output_latest.xlsx`); (4) retry/release block de-indented out of the never-executing `for pair in overlapping_train_pairs` loop, string/tuple fixes, fallback to releasing from the current batch, `max(1, ...)`; (5) fail-fast `RuntimeError` naming the solver status when a solve finds nothing and there is nothing to release; (6) `fixed_result` and `distance_offset` arguments through `timetabling()`/`scheduling()`; fixed-train constraints; (7) `BTP_PIN_MODE` / `BTP_PIN_FILTER` and boundary-role debug prints; (8) `BTP_SOLVER_TIME` (default 9000 s as original); (9) the train cap read from `BTP_TRAIN_CAP`.
- UNCHANGED (verified in the diff): the `routes` list, the `sys.exit()` after route 0, `flex_window = 600 + 1200*ind`, the objective, the allowance rule itself, the 600 s window, `num_batches = 1`, solver settings (1 worker, 3% gap).
- Two defaults had drifted from the original and are restored: the train slice is `[0:700]` by default (was left at 1211); `BTP_PIN_MODE` defaults to `entry_exit_line` (was `entry`). The directional pipeline sets `BTP_PIN_MODE=entry_line` and `BTP_TRAIN_CAP=100000` itself, so its behaviour is unchanged. A plain run of the main file with nothing set is now the original method; the baseline runs (slice edited to N) were already faithful to it because routes, window and solver are unchanged, and the pin mode is not used for route 0.

## 9g. Partner's literature-lab report (`reports/`, received 2026-10-07)

`reports/final_report.md` (+ `shortlist.csv/json`, `lenses.md`, `pipeline_log.md`) is the finished output of the or-litlab run (the earlier stalled run reached harvest round 2 only). 11 lenses, 6,255 papers pooled, 80 read, 15 shortlisted. TRUST LEVEL: AI-generated leads, not verified claims. Only 4 of 15 shortlisted papers were read in full (the rest abstract-only, one title-only); harvest used OpenAlex only (arXiv 429); about 10 distinct ideas, not 15; the "nobody has combined X" claims rest on 2-3 lookups per card. Problem file in the lab uses +/-15 min start window (our code: 600 s) and mentions FIFO headway; no data in the folder.

Useful for our work (ranked):
1. **Seam overlap length (the report's gap 5):** the lab found no paper measuring how far a boundary perturbation travels in a discrete timetable; a Schwarz-decomposition result (IEEE TAC 2022, smooth control only) says the loss decays exponentially with overlap length. Our overlap is one block and costs +1.3% / <=2.5% above the bound. Experiment: vary the lookahead (1, 2, 3+ blocks) on segments 0-19 and watch the gap against the one-piece solve. The SBB paper we already hold (`papers/btp_resource.pdf` = Trepat Borecka, Leutwiler, Corman, Besinovic, "Geographic decompositions in railway timetable planning", Computers & OR 2025) mentions "overlap" once, so it does not answer this.
2. **LNS-style seam repair (D2: Li et al., Flatland ICAPS 2021 and Anytime MAPF via LNS IJCAI 2021, both read in full by the lab):** after stitching, free the trains near each seam and re-solve with the rest fixed, accept only if total journey time drops; reported within 1.35% of optimal where checkable. Candidate way to close our remaining 1.3-2.5%.
3. **Scale and baseline references:** Fischer and Helmberg 2010 (ATMOS, full text): 3,400 real German trains, Lagrangian plus rolling horizon, but 44-85 conflicts left unresolved and 1.5-7.5 h. Peng, Zhao, Wen 2013 (Int. J. Rail Transp., abstract only): line-by-line decomposition with boundary detection, the closest home-field relative of ours; get the full text. Handling conflicts in microscopic timetabling at scale (JRTPM 2026, lazy conflict discovery) and Liu and Kozan 2010 (Trans. Sci., blocking parallel-machine job shop for trains) are also worth a look.
4. **Grouping and repair ideas, longer term:** conflict-aware batching (TSN iterated ILP, abstract only; claims completion rate 47% to 90% vs random batches) and a deadlock-safety gate (Doshi et al., IJCAI 2024, tested on Indian Railways sections with 52 stations and 444 trains; needs capacity >= 2 per resource). These bear on infeasibility handling and on grouping, not on the geographic cut itself.
Not useful (per the report): statistical physics, databases, air traffic, numerical domain decomposition, FPGA routing.

## 9h. Rule checker: minimum times and valid line connections (2026-10-07)

New `check_rules.py` (separate from `check_timetable.py`). It re-derives, in one vectorised pass over the raw CSVs (config.py env vars only, counts printed only), the same three rules the model enforces: (A) station dwell >= halt (MANCSTPGTIME raised to 300/600/1200 for reversal/crew/loco change); (B) block running >= MANRUNTIME + engineering + traffic allowance (int(len*480/100) each, 60 once the 25 km counter trips, counter starts at 0 at the train's first block in the table); (C) each consecutive (line, line) pair is an allowed Line_Connections pair under the model's super-block rules. It does NOT reuse Data_Preparation (~17 min at 300 trains, and reusing it would only test the table against itself), so a fault in the model's own data prep would show as a disagreement.
Validation: one-piece solve 0-19 gives 0/0/0 violations with no unresolved rules (the re-derivation matches what the solver enforced); a deliberately broken copy gives 1 dwell + 6 connection violations (test file deleted). Results on the stitched timetables: decomposed 0-19 (3,766 station visits, 3,590 blocks, 7,180 pairs) 0 violations; decomposed 60-92 (4,671 / 4,459 / 8,918) 0 violations. So the seams are clean on all three rules. Caveat: the allowance counter assumes the stretch convention (counter from the first block in the range); a table built from full routes would need the full-route counter.
UNRESOLVED (to revisit): the counter start value. The model, the decomposition and check_rules.py all start the 25 km counter at 0 at the train's first block inside the stretch, not at its true origin, so allowances for a train that enters the stretch mid-route differ from a full-route solve. Fine for like-for-like comparison on a stretch; needs a decision before a full-corridor run.

## 9i. First run on segments 94-231 and a new failure: the line pin can doom a train (2026-10-07)

Run (tag `r94_231`, 15 min cap per solve): pass A solved segments 94-128 at ~20 s each, then segment 129 (KNHN-KP, 57 trains) was proven INFEASIBLE. Added merge-and-resolve recovery to pass A of `run_directional_pipeline.py` (re-solve the failing segment together with up to 3 earlier ones; old states kept as `.pre_merge`; log in `merges.txt`). All three merges (128-129, 127-129, 126-129) were also INFEASIBLE, so the handoff was not the cause.
Diagnosis (counts and one train id only): segment 129 is feasible with no pins and with entry-only pins; infeasible only with the LINE pin. Halving the pinned trains isolates one train (13425). Its line 2 at KNHN (chosen by segment 128, whose route for it ends at KP) leads through block KNHN-KP and KP but cannot continue into KP-KAV: tracing Line_Connections, only lines 4-7 at KNHN can complete KNHN-KP-KAV; lines 1 and 2 dead-end. Segment 128 cannot see this because KP is its last node. So a one-block overlap makes the pinned line valid on both sides of the handoff station but does not guarantee it can be completed further along the route. Merging back fails because the train's earlier forced lines carry the dead end with them.
Options: (a) lookahead filter: from Line_Connections, compute per train the lines at each node that can still be completed along the rest of its route in the range, and forbid the rest in every segment (cheap, principled); (b) overlap of 2+ blocks (the overlap-length experiment); (c) unpin line for dead-end trains (leaves a line mismatch at the seam, not acceptable).
Nothing else in 94-128 failed. Recommended: (a).

## 9j. Lookahead filter built; pass A on 94-231 completes; first pass-B failure traced to a model quirk (2026-10-07/08)

Built `line_lookahead.py` (per-train line sets D_i = forward-reachable AND completable-to-end over the whole-range route, from Line_Connections) and a hook `LINE_DOMAIN` in `scheduling()`; the pipeline turns it on (`--no-lookahead` to disable). Validated before use: 0 forbidden lines used in the three trusted solved tables. With it, segment 129 solves and pass A completed all 138 segments of 94-231 (4 h, no merges; ~7 segments hit the 15 min cap; merge-and-resolve in pass A was never needed after the filter).
Pass B segment 231 (first pass-B solve, 159 pass-A trains fixed, 147 free) was INFEASIBLE. Experiments: the 159 fixed trains have 0 conflicts among themselves; lookahead OFF is feasible, lookahead ON infeasible; widening the start window to 3600 s does not help. Comparing the feasible solution to the filter: 146 nodes (73 trains) on the block TNA-KLVA and last station DIVA used line (3,1) while the filter allowed only (1,3). Cause: at a train's LAST station, when Line_Connections has no rule for (that station, that block), the model keeps pairs prepared from the block's FIRST station in (station line, block line) order and applies them to the (block, station) pair WITHOUT flipping. My filter flipped them. Fixed by reproducing the model's behaviour exactly. After the fix: 0 lines outside the filter in the feasible solution, segments 231 (B) and 129 (A) both feasible, 0 of 9,710 saved pass-A nodes outside the corrected sets (pass A did not need redoing).
Implication for the rule checker: `check_rules.py` uses the physically correct orientation (flip), so a timetable that uses the model's unflipped fallback at a last station would be reported there as a connection violation. Not yet seen in the three tables checked; to be decided (report separately, or mirror the model).
Also tried: apply a node's set only where the segment's neighbours match the whole-range ones (kept as a safeguard; it was NOT the cause).
Run: tag `r94_231_la`, pass B resumed on 8 Oct.

## 9k. Stretch 3, segments 94-231, completed and checked (2026-10-08)

Run (tag `r94_231_la`, 15 min cap per solve, lookahead on): 138 segments, 861 trains, 418 nodes. Pass A 248 min of solve time, pass B 336 min (about 9.7 h of solving in total); 16 solves hit the cap (10 in A, 6 in B). Presolve is not covered by the cap, so a few ran far over (pass B segment 214: 39 min). Total journey time 10,705,345 s over 861 trains (mean 12,434 s). No one-piece comparison or lower bound exists for this stretch, so no optimality gap can be quoted.
Handoffs: 25,132 compared, 0 entry mismatches, 0 line mismatches, 298 exit times changed by the later segment (by design).
Pass B failed twice on the way; both traced to line pins (see 9j for the first):
 - Pass B segment 231: the filter's orientation bug (fixed in 9j).
 - Pass B segment 101: INFEASIBLE with the line pin, feasible with no pins or entry-only pins, filter on or off. One train (12129_0) pinned on line 1 at PMS; downstream the connection pairs from line 1 are all (1,1), so the whole route is forced onto line 1, where fixed pass-A trains sit at the same time. Not a structural dead end (the lookahead filter had no restriction for it), but congestion on a forced line (explanation consistent with the data, not fully proven; the train count I used to support it may double-count across weekdays). Merge-and-resolve was added to pass B: 101+102 failed, 101..103 succeeded (the only merge in the run; log in `merges.txt`). The line choice is locked from further up, so the window had to reach 3 segments above.
Checker results on the stitched table:
 - `check_timetable.py --window`: structure OK (0 duplicates, 0 continuity breaks, 0 start-window violations), but 16 weekly-calendar OVERLAPS (+2 zero-length point conflicts), all between two pass-B trains, 9 train pairs, 16 trains, at SLOR-TGP and SNI-TGP (line 3) and SNI (line 8), 0 to 230 s. Same 16 on a straight (non-wrapping) week, so not a week-boundary artefact. Every one of segments 136-139 solved OPTIMAL.
   CAUSE (inherited from the original model, not from the decomposition): the model creates no-overlap intervals only for lines 1..N where N = MANNUMBLINES (blocks) or the number of distinct lines in Station_Line (stations). For SLOR-TGP N=2 but the two lines are numbered 1 and 3 in Line_Connections (TGP-SLOR: 2 and 4; SNI-TGP: 1, 2, 4; TGP-SNI: 1 and 3); at SNI Station_Line has lines 1-5 but Line_Connections names up to 8. Trains on a line above N are never checked against one another, so the model allows overlaps there. This would affect a one-piece solve of the same trains equally. Previous stretches had 0 because no train used such lines. Not fixed (it would change the original formulation); decision needed.
 - `check_rules.py`: dwell 0 and running 0 violations; connections: 139 pairs fail the physical reading at two node pairs (TNA-KLVA>DIVA, DIVA-MBQ>TNA), all accepted by the original model's convention at a (station, block) pair with no direct Line_Connections rule (first station's pairs, unflipped). The checker now reports these separately (`check_rules.py` counts them as accepted-by-model-convention and prints the number); 0 fail both readings. Open question: which orientation is physically right.
Also: the same checker run on 0-19 and 60-92 is unchanged (0).

## 9l. Junction segments fixed; first clean junction-range result (2026-10-13)

The "junction segments don't chain" item (9i / failure F) is resolved. The defect was NOT what I had described (loop vs shortcut train counts). Measured cause: **6 directional blocks (3 pieces of track) were inside no segment at all** -- HCAB-BIA, MBQ-KLVA, KCAB-ROU -- affecting 288 trains. These are where a spur chain rejoins the trunk: the walk attaches spur stations to a segment but leaves the rejoining block between that segment and the next, so a spur train's route is cut in two with a hole. Also corrected: a range containing segments 232/233 does NOT fail the old assignment validator (range 230-240 passes); only the block-coverage test catches it, which the old validator did not perform. The three completed stretches (0-19, 60-92, 94-231) never included segments 40, 93 or 232, so their results are unaffected.

Four changes, all additive:
1. `rmcp_decomposition.py`: a segment also takes every station adjacent to its spur stations, so the rejoining block is inside it. Changes 4 of 251 segments (40, 96, 232, 233); old list archived as `segments_v1_pre_spurfix.csv` in BTP_DECOMPOSITION_DIR.
2. `run_directional_pipeline.py` hole filling in `build_assignment`: if a block of a train's route is covered by no segment the train is scheduled in, add the segment that covers it. Adds 91 memberships over 0-250, all pass B; adds 0 for 0-19, 60-92, 94-231 (verified byte-identical assignment, so no regression).
3. Per-train pin (`scheduling()`): when the segment's boundary station has no value for a train (a spur train never passes it), pin at the station where that train actually enters the segment. Plus `merged_so_far()`: pin against the merged result of ALL earlier segments of the pass, not just the previous one.
4. **Second bug, found by this work:** the origin-window exemption in `incremental_heuristic...py` tested only `self.border_station`. A train pinned at any other station kept its +/-600 s origin window, which contradicted its pinned mid-route time -> segment 96 INFEASIBLE in pass A, segment 93 in pass B. Now exempt whenever any node the train occupies here was decided earlier (equivalent to the old test for trunk trains). After the fix segment 96 solves with pins and lookahead on. This bug is latent in the original code too, but could never fire there because the original never ran a decomposition.
5. Recovery now merges only on INFEASIBLE. On UNKNOWN (timed out) it raises and suggests a larger BTP_SOLVER_TIME, because merging enlarges the model and can only make a timeout worse. Evidence: pass B segment 91 timed out at 91, 91..92, 91..93 and only finished at 91..94, taking 6,436 s in total.

Validation over all 251 segments (new list + new code vs old list + old code):
 - blocks in no segment at all: 288 trains -> **0**
 - unpinned handoffs, pass A / B: 70 / 91 -> **0 / 0**
 - route blocks with no scheduling segment, A / B: 151 / 167 -> **0 / 0**
 - assignment for 0-19, 60-92, 94-231: **identical** (no regression)

First result on a junction range: segments 88-100 (contains 93 and 96), 197 trains, 54 nodes, 4,977 rows. Pass A 13/13 (segment 93 solved alone in 30 s). 1,810 handoffs compared: 0 entry mismatches, 0 line mismatches, 36 exit times changed by the later segment. **`check_timetable.py --window`: structure OK, 0 overlaps, 0 duplicates, 0 continuity breaks, 0 start-window violations. `check_rules.py`: 0 dwell, 0 running, 0 connection violations.** That run predated fixes 4 and 5, so it needed 6 merges; a clean re-run with a fresh tag is in progress to confirm the merges are no longer needed.

## 9m. The 25 km counter start: closed, no change needed (2026-10-13)

`chunk_counters` computes the counter over each train's route restricted to the stations of the range being solved. For a full-corridor (0-250) run that is the train's whole route, so the counter starts at its true origin and matches a one-piece full-corridor solve. It differs only for a partial stretch, where starting at the stretch's first block is the correct choice anyway, because that is what the one-piece solve of the same stretch does (the comparison is like-for-like). No code change; 9h's caveat is resolved.

## 9n. The BIA seam: three attempts, and the rule that finally held (2026-10-13)

After 9l the junction range 88-100 ran 6x faster with 0 merges, but the checkers found **2 continuity breaks and 82 invalid connections** that the earlier merge-based run of the same range did NOT have -- i.e. my own fixes introduced them. All 84 defects sat at ONE seam: station BIA followed by block BIA-HCAB, pass B.

Attempt 1 (wrong): drop "block-less" memberships -- a segment may only schedule a train if it owns at least one BLOCK of that train's route (segment 94 held only BIA for a spur train, no block). Result: the seam MOVED from segment 94 to segment 95, same 84 defects. Segment 95 = [GCAB, BIA, BPHB] does own the block BIA-BPHB of that train, so the filter did not apply. Kept anyway (it is correct and removes pointless re-deciding), but it was not the cause.

Attempt 2 (the mechanism): for a spur train in pass B the route runs FROM segment 95 INTO segment 96, while pass B solves 96 first. Processing order (high->low index) matches route order for trunk trains but is REVERSED for a spur train whose chain is attached to a higher-numbered segment. So segment 96 fixed BIA and the block beyond it; segment 95 was then solved, was pinned at BPHB (= ext[96][1]), and freely re-decided BIA's exit and line -> 56 s gap and an invalid (station line, block line) pair against BIA-HCAB.

Fix that held: a segment normally owns the whole continuation past its pin station, so only the ENTRY is pinned (deliberate, from failure C). But when a train LEAVES this segment into territory an already-solved segment owns, that node must be pinned COMPLETELY (entry, exit and line). Implemented in `scheduling()` as: if the train's LAST node in this segment already has values in obj_1, pin all three. For a trunk train the continuation is inside the segment being solved, so nothing changes. The pin fired on exactly 82 trains in the offending segment, matching the 82 violations.

Result on 88-100 (segments 93 and 96 included), all fixes in place: 4,977 rows, 197 trains; **0 continuity breaks, 0 invalid connections, 0 overlaps, 0 duplicates, 0 start-window violations, 0 dwell/running violations**; 1,571 handoffs with 0 entry and 0 line mismatches; **0 merges**; ~32 min (the merge-based run of the same range took 131 min, and pass B segment 91 alone took 6,436 s there versus 63 s now).

Lesson worth keeping: the speed-up alone looked like success. Only the independent checkers showed that the fast run was producing a worse timetable, and only the earlier slow run gave something to compare against. Same pattern as failure E.

Regression check done (0-19, the range with a known one-piece optimum of 654,916 s / proven bound 654,682 s):
 - intermediate code (block-less filter only, 21 memberships dropped): total journey **663,607 s -- identical to the verified 6 Oct result**, all checks clean. So the dropped memberships were genuinely redundant.
 - final code (also the full exit-node pin, which fires once on this range): **663,235 s**, i.e. 372 s / 0.06% BETTER than before, still well above the one-piece optimum, so no contradiction. Gap vs optimum 1.27% (was 1.33%); above the proven bound 1.31%. All checks clean: 0 overlaps, 0 duplicates, 0 continuity breaks, 0 start-window violations, 0 dwell/running/connection violations. 3,143 handoffs, 0 entry and 0 line mismatches.
Conclusion: the four changes are validated on a range with a known answer. 94-231 should still be re-run under the new rules (its membership changes most: 756 dropped), ~10 h.

## 9o. THE COMPLETE HWH-CSMT TIMETABLE (13-15 Oct 2026)

First full-corridor decomposed timetable: all 251 segments, all 1,211 trains, 318 stations, 952 nodes, 93,475 rows. File: `directional_combined_0_250_20261015_022421.xlsx` in BTP_RESULTS_DIR; state tag `full_v1`.

Run history: pass A (251 segments) took 8.5 h of compute (a laptop sleep of 6.7 h inside segment 232 inflated the logged time to 24,220 s; its true solve time was 31 s). Pass B stopped at segment 179 (UNKNOWN: nothing found in 30 min; merging would only have enlarged it, so the new rule stopped the run); re-run with BTP_SOLVER_TIME=5400 it finished FEASIBLE in 94 min at 849,647 against a bound of 604,978 (40% gap) -- the loosest piece of the timetable. Three INFEASIBLE segments (231, 105, 102) were each cleared by merge-and-resolve, one per case, none needing more than a 2-segment window. Total laptop sleep during the run about 11 h (power settings not changed).

Solver outcomes over the final 502 segment solves: 486 OPTIMAL (within the 3% gap target), 12 FEASIBLE (valid, not proven near-optimal), 4 segments with no trains to place. Solver time 10.9 h. Per-segment data preparation is repeated from scratch each time: median 23 s, mean 31 s, and 2.2 h in total across 262 ordinary segments; caching it is the obvious speed-up.

Result: total journey time **16,454,166 s** over 1,211 trains (mean 13,587 s, median 6,672 s, longest 117,270 s). 628 trains run with the chain (pass A), 583 against it (pass B). 40,525 handoffs compared: 0 entry mismatches, 0 line mismatches, 456 exit times changed by the later segment (by design). NO optimality gap can be quoted: there is no one-piece solve and no lower bound for the whole corridor. Quality evidence is the smaller stretches (0-19: 1.27% above the proven optimum; 60-92: within 2.5% of the bound) plus the checkers.

Independent checks on the final timetable:
 - `check_timetable.py --window`: duplicates 0, non-alternating routes 0, continuity breaks 0, start-window violations 0, 1,211 of 1,211 runs start within +/-600 s. Resource overlaps: **14 overlaps and 10 zero-length conflicts** (see below).
 - `check_rules.py`: dwell 0, running 0, connections 0 violations (47,343 station visits, 46,132 blocks, 92,264 connection pairs).

The 24 resource conflicts (14 overlaps + 10 points), all at 7 nodes:
 - **22 are the inherited line-numbering gap**: the conflict is on a line above the number of lines the original model builds its no-overlap rule for (SLOR-TGP line 3, SNI-TGP line 3, SNI line 8, TGP line 4, KRI line 9; N = 2, 2, 5, 3, 7). Verified by comparing each conflict's line with MANNUMBLINES / the station line count. Would affect a one-piece solve equally. Not fixed (it would change the original formulation).
 - **2 are a genuine limitation of the overlap design**: BSL line 11 (68 s; trains 1140 in segment 177 and 1668 in segment 178) and KGP line 7 (zero-length point; trains 68014 in segment 31 and 18034 in segment 30). Two trains homed in ADJACENT segments meet on the block those segments share; neither is in the other's model (pass B solves 178 before 177, and 1140 is not in 178's model), so neither sees the other. Candidate fix: also hold as fixed obstacles, in each segment, the trains the neighbouring segment has already scheduled on the shared block. Not built.

Two defects of mine found on the complete timetable and fixed during this run: (a) a train living entirely on a branch (58660) was dropped by the block-less filter -> 1,210 of 1,211 trains scheduled until the pre-flight count caught it; (b) six pass-B trains around ROU were re-decided by segment 40 (which contains ROU only because of the 9l junction fix), giving 8 continuity breaks, 1 non-alternating route, 5 running-time violations, 1 connection violation and 1 start-window violation (758 s). Fix: a segment may not re-decide a node that an earlier segment decided and that lies before the pin station on the train's route. Validated on segments 36-46 (all checks clean), then pass B for segments 0-43 was re-run (old states kept in `backup_B_0_43_before_rou_fix`); the re-run needed 1 merge (40..41) and all six trains now agree across segments 43..40 (66 nodes checked, 0 differences). Train 18114 revisits ROU and PPO (a reversal); the model keys nodes by name and cannot represent a station visited twice, so it is inherently approximate (inherited limitation).

Merges in the final run (merges.txt): pass B 231..232, 105..106, 102..103; plus 40..41 in the pass-B re-run.

## 10. Open threads / pending

- **400-train run failure (re-diagnosed, see §9c)** — confirmed NOT a repeat of the §9b crash chain (that's fixed and 300 trains proves the solve path works end-to-end). Instead, something in the per-train preprocessing loop itself scales badly past ~300-400 trains, well before the CP-SAT solver is even invoked. Next useful probe: try 350 to narrow the cliff further, or profile the preprocessing loop directly.
- **NDA / AI-tool-usage permission** — user is messaging the professor's PhD student/TA to ask whether it's safe to share actual CRIS data files with an AI tool (currently only aggregate/summary numbers have been shared, kept deliberately non-sensitive). A message was drafted and refined during this session. Separately, TA confirmed the existing `[0:700]` slice line in `timetabling()` as "the line for changing number of trains" — confirmed as a different, less-efficient-for-local-testing mechanism than `build_subset.py`.
- **RMCP implementation** — not started yet. Next concrete coding task once baseline is settled.
- **Recombination fix** (`common_stations` wiring + iterative feedback) — not started yet.

## 11. Important constraints to remember

- Local test folder (`btp_trial`, now moved by the user to an undisclosed location) is **not accessible** to the assistant — explicit user instruction not to read it. All file edits happen on reference copies in `btp_local`, which the user then manually copies over.
- Real CRIS data files are **not** in `btp_local` or accessible to the assistant — only aggregate/summary numbers the user has explicitly chosen to paste into the conversation.
- `gurobipy` is imported in two files but never actually used for solving (CP-SAT/OR-Tools does all the solving) — still needs to be `pip install`-able for the import not to fail.
