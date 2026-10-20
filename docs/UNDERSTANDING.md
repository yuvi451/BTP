# Understanding the codebase

> **Final state (after the refactor).** Everything below was written before any change and describes the old
> `code/` layout; it is kept as the record of what was found. Where each piece lives now: `docs/REFACTOR_PLAN.md`
> §2. The approaches of §4 are `btp/approaches/monolithic.py` (A1 on a `route` instance, A2 on a `segments`
> instance), `one_way_chain.py` (A3) and `directional.py` (A4, with `obstacles` / `fix_valid_lines` /
> `lookahead` as parameters); the incremental batching heuristic was removed (unreachable). Configuration is
> `experiments/config.toml`, not environment variables. Status of the suspected bugs of §7: B1, B2, B3, B4, B5,
> B6, B7, B8, B11, B12 fixed, plus the revisit filter, float times, rmcp determinism, the direction rule (B9) and
> the leaderboard / checker issues found later — all in `docs/CHANGELOG.md`; B10 (formulation limits) is listed
> in `docs/OPEN_ISSUES.md` under "Known limits".

## Phase 1 record (before any change)

Written from a full read of every file at commit `723aa3e` (the 15 Oct repo plus the 20 Oct partner drop):
the seven top-level docs, `reference/PROGRESS_NOTES.md`, `reference/Code_Instructions.txt`, the 21 files in
`code/`, the four files in `original_code/`, and the two checker outputs of the 20 Oct result. `data/`, `output/`
and the result tables were **not** opened. The only data access was through count-only scripts (row/train counts,
column headers, dtypes). File/line references are to `code/` at `723aa3e`.

Where the docs and the code disagree, the code is taken as the truth and the disagreement is listed in §8.

---

## 1. The problem in plain words

For the trains of the Howrah–Mumbai CSMT (HWH–CSMT) corridor of Indian Railways (about 1,211 trains, 318
stations), choose for every train, at every station and every block section (the track between two stations),
**when it enters, when it leaves, and which line (track) it uses**, so that

- no two trains use the same line of the same station or block at the same time (on a repeating week),
- every stop lasts at least its required halt and every block takes at least its minimum running time plus
  allowances,
- consecutive line choices are physically connected (a valid pair in `Line_Connections`),
- each train starts within ±600 s of its booked start,

and the **total journey time** (sum over trains of last-node entry minus first-node entry) is as small as
possible.

The original code builds this as one CP-SAT model of the whole corridor. It does not finish for real traffic
(a 300-real-train, 64-station piece found nothing in 2 h 24 min). The BTP contribution is a **geographic
decomposition**: cut the corridor into 251 small segments, solve them one after another with the original
model, and stitch the answers.

## 2. Mathematical formulation (reconstructed from `incremental_heuristic_decomposition_CP_SAT_latest.py`)

Matches `02_MATHS.md`; checked line by line against the code.

**Sets.** Trains `t` (each a weekly pattern labelled `<number>_0`), route of `t` = nodes
`v0, v1, …, vn` alternating station, block, station, … (blocks named `A-B`, directional), running weekdays
`D_t ⊆ {0..6}` from `Train_Master.MAVDAYSOFSRVC`.

**Variables** (per train, per node): entry `E`, exit `X` ∈ [0, 21·86400]; duration `Dur` ∈ [0, 14400];
line `ℓ` ∈ [1, 100]; for every consecutive node pair a one-hot choice `y` over the allowed line pairs
`P(u, v)`; for every (node, candidate line, running weekday) a presence literal and two optional intervals.

**Constraints**
1. Continuity: `X_{v_i} = E_{v_{i+1}}`, `X = E + Dur`.
2. Line connections: exactly one allowed pair per consecutive node pair; `ℓ` at the first node = first line of
   the chosen pair; the second line of pair i = the first line of pair i+1; `ℓ` at the last node = second line of
   the last pair (lines 391-443).
3. Stops: `X_s ≥ E_s + h_s` and `E_next ≥ E_s + h_s`, with `h_s = MANCSTPGTIME` raised to 300/600/1200 s for
   reversal / crew change / loco change flags `== 'Y'` (`data_preprocessing.py:132-142`).
4. Blocks: `E_{s'} ≥ E_b + MANRUNTIME + α_eng + α_traf`. Allowance: `⌊480·L/100⌋` s each, except that a
   counter `c` (starting at `DISTANCE_OFFSET[t]`, 0 by default) accumulates block length and, whenever
   `c ≥ 25`, the allowances become 60 s each and `c ← c − 25` (lines 472-507).
5. Start window: `o_t − w ≤ E_{t,v0} ≤ o_t + w` (w = 600 s), skipped for trains pinned by an earlier segment
   or in `FIXED_TRAINS` (lines 513-543).
6. No overlap: for each canonical node (A-B ≡ B-A), each line in `valid_lines[node]`, the optional intervals
   `[E + 86400·d, X + 86400·d)` and the same shifted by one week, over all trains and running days, are
   pairwise disjoint (lines 546-654). `valid_lines[node]` = `1..N` with N = `MANNUMBLINES` (block, via its
   super block) or the number of distinct `MAVLINENUMB` (station). With `BTP_FIX_VALID_LINES=1` it is widened
   with every line named in a connection pair (20 Oct fix).
7. Redundant structures with no effect on the feasible set but present in the model: halt-indicator Booleans
   `z_halt` (lines 489-500; they force `h ≤ 20000`), per-day duplicate presence literals (line 573), and the
   pairwise `LineVars` block (lines 658-743, O(T²)).

**Objective.** `min Σ_t (E_{t,last} − E_{t,first})` (`sequential_timetab…:529-532`).

**Solver.** CP-SAT, 1 worker, relative gap 3 %, time limit `BTP_SOLVER_TIME` (default 9000 s).

**Feasible solution** = all constraints above hold. The independent checkers (`check_timetable.py`,
`check_rules.py`) re-test 1, 2, 3, 4, 5, 6 from the raw CSVs, and check 6 on **every** line actually used
(not only `valid_lines`), which is how the 24 conflicts of the 15 Oct result were found.

## 3. Instances and data

| File (in `data/`, confidential) | Used for |
|---|---|
| `Train_Schedule_Visualisation_4.csv` | the working timetable (WTT): one row per (train, station) with the block to the next station, times, run/stop times, flags |
| `Train_Master.csv` | running days, train type, distance |
| `Station_Line.csv` | station lines (count = distinct `MAVLINENUMB`) |
| `Line_Connections_4.csv` | allowed (station line, block line) pairs |
| `Blocksctn.csv` | block length `MANINTRDIST`, line count `MANNUMBLINES`, signalling |
| `Blocksctn_Line.csv` | per-line length (fallback block length), line numbering |

Times are cumulative seconds from the start day. Node keys are station codes and `A-B` block codes.

**What is in `data/` now (counts only):** 751,704 schedule rows, 10,005 trains, 9,012 stations, so this is the
**all-India** file. 104 train ids are not numeric, so pandas reads the train column as text. `Train_Master.csv`
is not valid UTF-8. `Line_Connections_4.csv` has 97,922 rows and 7 columns. The partner README describes that
file as *"your files"*, not *"ours"*, so `data/` was replaced on 18 Oct by the partner's full dump. The
documented runs used a corridor extract with numeric train numbers.

**Instances used so far** (all on the user's earlier extract): stretches of the 251-segment list
(`reference/segments_251_current.csv`): 0-19 (24 stations, 176 trains, one-piece optimum 654,916 s),
60-92, 88-100, 94-231, and the whole corridor 0-250 (1,211 trains). Baselines: whole corridor with the first
N = 20/50/100/200/300 trains (`BTP_TRAIN_CAP`).

## 4. Approaches tried, and where they live

| # | Approach | Code | Status in the docs |
|---|---|---|---|
| A1 | **Original one-model method**: whole HWH–CSMT corridor (stations traced from trains 12261/12262) as one CP-SAT model, first `BTP_TRAIN_CAP` trains | `sequential_timetab…:main()` | baseline; does not scale past ~300 trains |
| A2 | **One-piece stretch**: the same model on a segment range, with exactly the trains the decomposition schedules there | `run_monolithic_stretch.py` | reference for the decomposition (0-19: optimum within 0.04 %) |
| A3 | **One-way sequential chain**: segments solved in order, each pinned at the previous segment's boundary station | `run_rmcp_pipeline.py` | first version, fails by design (segment 2/18 infeasible) |
| A4 | **Two-pass directional decomposition**: one-block overlap, home-segment rule, entry+line pins, allowance-counter carry, line lookahead, merge-on-infeasible recovery; 20 Oct switches `BTP_OBSTACLES` and `BTP_FIX_VALID_LINES` | `run_directional_pipeline.py` + `line_lookahead.py` + hooks in the solver | the main result (16,258,757 s on 0-250, 0 conflicts with both switches) |
| — | Incremental batching with "release and retry" (the professor's heuristic inside `scheduling()`) | `sequential_timetab…:236-834` | never ran: with `num_batches = 1` the retry branch is unreachable (see §7, dead code) |

Supporting pieces: `rmcp_decomposition.py` (cuts the corridor into segments with a distinct-train budget),
`analyze_data.py` (station tables it needs), `filtering_trains.py` (which trains a model keeps),
`data_preprocessing.py` (per-train dictionaries), `line_lookahead.py` (per-train allowed lines).

## 5. Data flow and entry points (what is actually run)

```
analyze_data.py --route HWH-CSMT          -> output/analysis/{station_stats,edges,station_trains}_HWH-CSMT.csv
rmcp_decomposition.py --target 100        -> output/decomposition/segments.csv  (251 segments)
run_directional_pipeline.py --start-segment a --end-segment b --tag T
    build_assignment -> for each segment: write_segment_csv -> timetabling()
       timetabling(): Filtering (x2) -> scheduling(): MIP_Heuristic(Data_Preparation (+ Filtering again))
                      -> add_decision_variable/add_constraints -> lookahead domains -> pins -> solve
    state pickles in output/results/directional_state_T/, merged -> directional_combined_a_b_<ts>.xlsx
check_timetable.py --input X --window ; check_rules.py --input X      (counts only)
compare_stretch.py, compare_with_railway.py, compare_anomalies.py, check_both_timetables.py,
export_original_format.py, diagnose_seam_pairs.py, validate_data.py   (analysis, counts only)
```
Configuration is entirely environment variables: `BTP_DATA_DIR`, `BTP_TEMP_DIR`, `BTP_RESULTS_DIR`,
`BTP_ANALYSIS_DIR`, `BTP_DECOMPOSITION_DIR` (`config.py`), and `BTP_SOLVER_TIME`, `BTP_TRAIN_CAP`,
`BTP_PIN_MODE`, `BTP_PIN_FILTER`, `BTP_FIX_VALID_LINES`, `BTP_OBSTACLES`. Importing
`run_directional_pipeline` **changes** `BTP_PIN_MODE` and `BTP_TRAIN_CAP` for the whole process (line 43-46), and
`run_monolithic_stretch.py` relies on that side effect.

## 6. How results are evaluated today

- **Objective**: Σ per train (last entry − first entry), recomputed from the table (`compare_stretch.journeys`).
- **Feasibility**: `check_timetable.py` (duplicates agree, alternation, continuity, weekly-calendar overlaps on
  every used line, ±600 s start window) and `check_rules.py` (dwell, running time with the allowance counter,
  line connections with the model's fallback convention). Both read the raw CSVs and print counts only.
- **Quality**: gap to a one-piece solve or its proven bound on small stretches (0-19: +1.27 % / +1.31 %).
- **Against the WTT**: `compare_with_railway.py` (journey time vs the railway's, −1.19 % on the 20 Oct result).
- **Process**: handoff consistency (entry/line mismatches), merges, solver statuses, wall time.

## 7. Duplication, dead code, inconsistencies, suspected bugs

### Duplicated logic
| What | Where |
|---|---|
| allowance counter (25 km, ⌊4.8·L⌋ / 60 s) | model `incremental…:472-488`, `run_directional_pipeline.counter_states:254`, `check_rules.run_rule_checks:390-408`, `check_both_timetables.py:58-72`, `validate_data.check_trains:512-517` |
| allowed line pairs incl. the un-flipped fallback | `line_lookahead._allowed:23` ≡ `check_rules.allowed_pairs(model_fallback=True):321`; the model's own version `incremental…:208-259` |
| `pairs`/`blines`/`super_of` tables from the CSVs | `line_lookahead.py:58-64`, `check_rules.read_rules:283-306`, `validate_data.py:294-352` |
| block length (Blocksctn, else Blocksctn_Line, else 0) | `data_preprocessing.py:155-171`, `run_directional_pipeline.load_block_lengths:234`, `check_rules.py:285-298`, `validate_data.model_length:228` |
| required halt (stop time raised by flags) | `data_preprocessing.py:132-142`, `check_rules.py:273-277`, `check_both_timetables.py:46-48`, `validate_data.py:464-467` |
| corridor station walk (12261/12262) | `sequential_timetab…:main:43-100` ≡ `analyze_data.stations_for_route:449` |
| reading a result table, `latest_result`, `pct`, station rows | `compare_with_railway.py`, `compare_anomalies.py`, `check_both_timetables.py`, `export_original_format.py` |
| per-solve setup | `Filtering` runs **three times** per solve (`timetabling:139,176`, `Data_Preparation:43`), each reading the slice CSV twice |

### Dead code
- `sequential_timetab…:main()`: route list reassigned four times (43-46), `sys.exit()` before the second route
  (115-116), `common_stations`, `border_blocks`, `flex_window = 600+1200*ind` all unused past route 0.
- `timetabling`: `for d in range(0,4,7)` runs once (151, 175); the first loop only writes an unread
  `train_schedule_temp_day_0.csv`; the `d>0` branch (202-206) is unreachable and references an undefined `solver`.
- `scheduling`: batching scaffolding with `num_batches=1`; the release/retry branch (591-742) is unreachable
  because `blocked_trains` is always empty and `len(batches)==1`, so the guard at 593 always raises first; even
  with more batches it would `return` after the first (829). The multi-day equality loops (462-490) never
  fire: every train is relabelled day 0 (196). `df_trainmaster` (275), `blocked_trains_timetable` (282),
  `model._entry_vars/_exit_vars/_connection_vars` (504-523) are only for that dead path.
- `incremental…`: the whole `__main__` block (748-1212) is an older copy of `scheduling()` with server paths;
  unused imports (`gurobipy` 7, `math`, `sys`, `traceback`, `numpy`); `junction_blocks` always empty (506);
  `self.platform_lines`, `self.stops`, `self.super_blocks`, `self.engg_allowance`, `self.traffic_allowance`
  unused in constraints; `overlapping_train_pairs` never filled.
- `data_preprocessing.py`: Train_Master read twice (22-24, the second into an unused local), three CSVs read a
  second time (201-206); duplicate `traffic_allowance` (70/72); `platform_route` assigned twice (187-188);
  `block_route_pairs` a generator of meaningless pairs (127); `max_speed`, the three allowance dicts and
  `data_printing()` (347) unused; `Connections.csv` debug dump (345) built with row-by-row `.loc` appends.
- `filtering_trains.py`: `import random`, `trains_daily_count` (only 4 days), `self.df_temp` (51-53), the
  entry-time sort immediately overwritten (60-62), `p_left/p_right` no-ops, `trains_excluded` empty.
- `export_original_format.py:58` (`key`), `diagnose_seam_pairs.py:20` (`--tag` never used),
  `run_rmcp_pipeline.py` (superseded, documented as failing by design).

### Suspected bugs and fragile spots
| ID | Where | What |
|---|---|---|
| B1 | `scheduling:288-290` | `while … if len(batches[batch_pos])==0: continue` — an infinite loop if a solve gets no trains after filtering (e.g. every train in a slice revisits a station). The pipeline only guards the empty-CSV case. |
| B2 | `filtering_trains.py:31,49` + `config` data | With a text train column (the current all-India data) `train<=99999` raises inside a bare `except` and **every train is silently dropped**; `schedule['MAVTRAINNUMBER'].isin(<ints>)` in the pipeline matches nothing. The original code cannot run on the current `data/`. |
| B3 | `filtering_trains.py:9`, `data_preprocessing.py:22` | `Train_Master.csv` is read without `encoding_errors`; the current file is not UTF-8, so every reader crashes (`validate_data` already handles it). |
| B4 | `export_results.py:12` | "unique, non-overwriting" names use a 1-second timestamp: two saves of one label within a second overwrite each other. |
| B5 | `data_preprocessing.py:162` | a blank `MANINTRDIST` gives a NaN length and the allowance `int(NaN·480/100)` crashes; the pipeline and checkers treat it as 0. |
| B6 | `run_directional_pipeline.py:43-46,61-63` | import-time `os.environ.setdefault` and module globals `STATE_DIR`, `BLOCKLESS`, plus `LINE_DOMAIN`, `FIXED_TRAINS`, `DISTANCE_OFFSET` set on other modules: hidden coupling (e.g. `run_monolithic_stretch` gets `BTP_TRAIN_CAP=100000` only because it imports the pipeline). |
| B7 | `run_directional_pipeline.py:389,473` | recovery decisions match substrings of exception messages (`"No solution"`, `"status UNKNOWN"`). |
| B8 | `incremental…:208-259` | the connection re-check filters the whole slice DataFrame per (train, node) — O(trains · nodes · rows); likewise `Data_Preparation` per-train filters. This is the "400-train preprocessing blow-up". |
| B9 | `run_directional_pipeline.build_assignment:141-156` | travel direction uses the train's first/last station in the **whole schedule file**; with the all-India file a train whose ends are both outside the corridor gets position 0 for both and is classified "with the chain". Not proven wrong on the corridor extract; flagged. |
| B10 | `incremental…:494-500` | `z_halt` forces the WTT dwell ≤ 20000 s (a longer booked dwell makes the model infeasible); `Duration ≤ 14400` caps any node. Formulation limits, documented by `validate_data`. |
| B11 | `sequential_timetab…:538` | `log_search_progress=True` always (the 20 Oct log is 15 MB). |
| B12 | `scheduling:777-828` | every solve writes two Excel files (`batch_day0_pos0_*`, `segment_*`) into the results folder, row by row with `.loc` (slow); ~1,000 files on a full run. Nothing reads them. |

## 8. Docs vs code disagreements
- `00_START_HERE.md` says 16 programs; there are 21 (the five 20 Oct analysis scripts).
- `05_CODE_CHANGES.md` (+5/−3 in `data_preprocessing.py`) predates the `BTP_FIX_VALID_LINES` switch;
  `06_OPEN_ISSUES` lists the line-numbering gap and the seam conflicts as open, but both have switches now.
- `rmcp_decomposition.py` docstring says segments sum `train_count` and output a boundary degree; the code
  defaults to the distinct-train union and writes no boundary degree.
- `Code_Instructions.txt` line numbers (36, 105, 189) no longer match.
- `PROGRESS_NOTES.md` §9d says the default pin mode is `entry_exit`; §9f restored `entry_exit_line` (code agrees
  with §9f).

## 9. Open questions and the assumption made for each
| Question | Assumption |
|---|---|
| Which data is canonical? `data/` holds the partner's all-India dump, not the extract behind the documented results. | Leave `data/` untouched. Make the loader handle text train numbers and the non-UTF-8 master (B2/B3) so the code runs on either file; regression-test on synthetic data; real-data runs are done only through count-only output. |
| Should the 20 Oct switches be on by default? | Keep them **off** by default (the partner README: "without the switches the code behaves exactly as in the 15 Oct folder"); expose them as approach options, and register the "both switches on" configuration as its own named variant so it is compared too. |
| Keep the never-run release/retry heuristic? | It is unreachable (§7, dead code); remove it and keep the fail-fast error it actually produces. Recorded as a decision for the user. |
| Is the redundant model structure (z_halt, per-day presence literals, LineVars) safe to remove? | No: removing it changes the CP-SAT model and can change which optimal solution is returned. Keep it bit-for-bit; list as an efficiency opportunity needing a decision. |
| Direction classification on the all-India file (B9)? | Keep the current rule; measure and report. |
