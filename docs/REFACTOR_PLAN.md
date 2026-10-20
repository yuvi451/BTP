# Refactor plan

Goal: one codebase (no `code/` + `original_code/` split), where a new approach is **one file + one command**, and
every approach is run, validated and scored by the same shared code. The formulation, the solver settings and
every algorithm stay as they are; results must match the baseline fixtures bit for bit unless a documented
bug fix says otherwise.

## 1. Target structure

```
btp/                       the package (replaces code/ and original_code/)
  config.py                project paths; BTP_DATA_DIR / BTP_OUTPUT_DIR / BTP_RESULTS_DIR overrides
  run.py                   python -m btp.run       (run approaches on instances)
  compare.py               python -m btp.compare   (leaderboard)
  problem/                 everything about ONE timetabling problem
    data.py                read the six CSVs once (encoding, train numbers), ProblemData
    rules.py               shared rule definitions: canonical block, allowance counter, required halt,
                           block length, allowed line pairs (+ the model's fallback), running days
    filtering.py           Filtering (which trains a model keeps)          <- filtering_trains.py
    preprocessing.py       Data_Preparation (per-train dictionaries)        <- data_preprocessing.py
    model.py               the CP-SAT model, built in the original order    <- incremental_heuristic_…py
    solver.py              solve one slice: filter, build, pin, solve       <- sequential_timetab_…py
    timetable.py           result dict <-> table, objective (journey time), save/load
    checks.py              independent feasibility checks, returning counts <- check_timetable/check_rules
  decomposition/           cutting the corridor and sharing work between segments
    analysis.py            station tables, corridor station walk          <- analyze_data.py
    segments.py            distinct-train-budget cutting                   <- rmcp_decomposition.py
    assignment.py          overlap, home segments, counters, merging       <- run_directional_pipeline.py
    lookahead.py           per-train allowed lines                         <- line_lookahead.py
  approaches/              ONE FILE PER APPROACH, auto-discovered
    __init__.py            Solution, discovery
    _template.py           copy this to add an approach
    monolithic.py          A1/A2: one model on the instance                <- main(), run_monolithic_stretch.py
    one_way_chain.py       A3: segments in order, one-way pins           <- run_rmcp_pipeline.py
    directional.py         A4: two-pass directional decomposition        <- run_directional_pipeline.py
  pipeline/                shared experiment machinery (never edited to add an approach)
    instances.py           build instances from the config
    metrics.py             validate + score a solution independently of the approach
    runner.py              run, time, catch failures, store results/<approach>/<timestamp>/
    leaderboard.py         collect runs into a table (+ plots)
  tools/                   analysis CLIs (count-only output), python -m btp.tools.<name>
experiments/config.toml    which approaches / instances / settings to run
tests/                     pytest; synthetic fixtures in tests/fixtures/
docs/                      UNDERSTANDING, REFACTOR_PLAN, PROGRESS, CHANGELOG, ADDING_AN_APPROACH, explanations
data/  output/  results/   untouched, gitignored (confidential / generated)
reference/                 progress notes, segment lists, partner drop README
```

## 2. File mapping

| Old file | New home |
|---|---|
| `code/config.py` | `btp/config.py` (paths) + settings move to `experiments/config.toml` |
| `code/export_results.py` | `btp/problem/timetable.py` (save/load), `btp/pipeline/runner.py` (run folders) |
| `code/filtering_trains.py` | `btp/problem/filtering.py` |
| `code/data_preprocessing.py` | `btp/problem/preprocessing.py` (+ valid-lines fix as an option) |
| `code/incremental_heuristic_decomposition_CP_SAT_latest.py` | `btp/problem/model.py` (`__main__` copy dropped) |
| `code/sequential_timetab_temporal_CP_SAT_latest.py` | `btp/problem/solver.py` (`timetabling`/`scheduling`); `main()` → `approaches/monolithic.py` on a `route` instance |
| `code/run_monolithic_stretch.py` | `btp/approaches/monolithic.py` |
| `code/run_rmcp_pipeline.py` | `btp/approaches/one_way_chain.py` |
| `code/run_directional_pipeline.py` | split: `btp/decomposition/assignment.py` + `btp/approaches/directional.py` |
| `code/line_lookahead.py` | `btp/decomposition/lookahead.py` (pair rules from `problem/rules.py`) |
| `code/rmcp_decomposition.py` | `btp/decomposition/segments.py` + CLI `btp.tools.segments` |
| `code/analyze_data.py` | `btp/decomposition/analysis.py` + CLI `btp.tools.analyze` |
| `code/check_timetable.py`, `code/check_rules.py` | logic `btp/problem/checks.py`; CLIs `btp.tools.check_timetable`, `btp.tools.check_rules` |
| `code/compare_stretch.py` | merged into `btp.compare` (+ CLI `btp.tools.compare_stretch`) |
| `code/validate_data.py` | `btp/tools/validate_data.py` (rules from `problem/rules.py`) |
| `code/compare_with_railway.py`, `compare_anomalies.py`, `check_both_timetables.py`, `export_original_format.py`, `diagnose_seam_pairs.py` | `btp/tools/…` sharing `btp/tools/common.py` |
| `original_code/*` | removed (one codebase); recoverable from git tag `original-code` (commit `17db285`) |
| `00_…06_*.md` (top level) | rewritten into `README.md` + `docs/`; history kept in `docs/HISTORY.md` and `docs/MATHS.md` |
| `reference/*` | kept as is (+ the partner drop README) |
| `results/`, `output/`, `data/` | untouched |

## 3. The approach interface

```python
# btp/approaches/<name>.py
DEFAULTS = {...}                       # approach parameters (overridable in the config)
def solve(instance: Instance, params: dict) -> Solution: ...
```
- `Instance` (built by the pipeline): `name`, `data` (the loaded CSVs), `stations` (in scope), `trains` (in scope,
  or `None` = every train the filter keeps), `segments`/`start`/`end` (for decomposition approaches),
  `assignment` (home segments, computed once), `settings` (solver time, seed, start window, train cap).
- `Solution`: `timetable` — a DataFrame with one row per (train, node): `Train` (`"<number>_0"`), `Node`,
  `Entry_Time`, `Exit_Time`, `Line_Assigned` (+ optional `Segment`, `Direction`); `info` — a dict of anything
  the approach wants to report (solver statuses, bounds, merges, solve counts). The pipeline never trusts
  `info` for feasibility or objective.
- Discovery: every module in `btp/approaches/` not starting with `_` that defines `solve`. Named variants with
  different parameters are declared in the config (`[approaches.directional_v2] module = "directional"`).

## 4. Pipeline

`python -m btp.run --approach NAME [--instance NAME] [--config experiments/config.toml]`
1. read the config; build each instance once (data loaded once);
2. for each (approach, instance): create `results/<approach>/<timestamp>/`, write `config.json`
   (resolved settings + params + git commit), run `solve` with the shared settings (same seed, same per-solve
   time limit, same start window for everyone), time it, catch any exception (traceback saved, run continues);
3. evaluate the returned table with `pipeline/metrics.py` (independent checks + objective from the table);
4. write `solution.csv`, `metrics.json`; print one count-only line.

`python -m btp.compare [--plots]` reads every `metrics.json` and writes `results/leaderboard.{md,csv}` (latest
run per approach × instance; `--all` for every run) and optional PNG plots of objective and runtime.

## 5. Metrics (per approach × instance)
- `status` (`ok` / `failed` + error), `runtime_s`
- `objective` = Σ (last entry − first entry), recomputed from the table (the solver objective)
- `trains_expected`, `trains_scheduled` (coverage)
- feasibility counts from the independent checks: disagreeing duplicates, non-alternating routes, continuity
  breaks, negative durations, weekly-calendar overlaps, zero-length conflicts, start-window violations, dwell,
  running-time and connection violations; `violations` = their sum; `feasible` = (violations == 0 and full
  coverage)
- `wtt_objective` (the railway's own timetable scored the same way on the same trains/nodes) and
  `vs_wtt_pct`
- `best_bound` / `gap_to_bound_pct` when the approach reports a valid global bound (monolithic)
- in the leaderboard: `gap_to_best_pct` against the best feasible objective on that instance
- from `info`: solves, merges, solver statuses

## 6. Testing strategy
- **Synthetic data** (`tests/fixtures/tiny_data/`, generated by a committed script): a 7-station corridor
  named HWH…CSMT with a spur, combined sections (super blocks), a last-station connection fallback, a
  line-numbering gap, multi-day trains, filtered trains (prefix 3, revisits, not in master). No real data.
- **Baseline fixtures** captured from the ORIGINAL code (`723aa3e`) before any change: Filtering and
  Data_Preparation outputs, the original `main()` with a train cap, the one-piece stretch, the one-way chain,
  the directional pipeline (default switches, and both 20 Oct switches on), segments, lookahead domains,
  assignment, checker and analysis-script outputs.
- **Characterization tests** compare the refactored code with these fixtures (tables exactly; CP-SAT with 1 worker
  and a fixed seed is deterministic for an identical model).
- **Unit tests**: loading (encoding, text train numbers, missing files), rules (allowance counter, pairs,
  halt), checks (hand-built tables with known conflicts), objective, segments, assignment, storage.
- **End-to-end**: the runner + compare on the tiny instance with a trivial dummy approach and with a crashing one.
- Whole suite under a minute.

## 7. Ordered steps (each: change → full tests → commit → PROGRESS.md entry)
1. Synthetic data generator + baseline capture from the original code; characterization tests (they import
   the old `code/` modules for now).
2. Create `btp/` with `config.py`, `problem/data.py`, `problem/rules.py`, `problem/timetable.py` + unit tests.
3. Move `filtering`, `preprocessing`, `model`, `solver` into `btp/problem/` (identical behaviour; explicit
   parameters instead of env vars/globals); characterization green.
4. Move decomposition (`analysis`, `segments`, `assignment`, `lookahead`); characterization green.
5. Approaches `monolithic`, `one_way_chain`, `directional` + `_template.py`; characterization green.
6. `problem/checks.py` + tools CLIs; characterization of checker and analysis-script output.
7. Pipeline: instances, metrics, runner, leaderboard, `btp.run`, `btp.compare`, `experiments/config.toml`;
   end-to-end tests.
8. Delete `code/`, `original_code/`, top-level `0x_*.md`; tag the original commit.
9. Code-improvement pass over every file (efficiency, edge cases, bug fixes → CHANGELOG).
10. Documentation rewrite (README, ADDING_AN_APPROACH, UNDERSTANDING update, CHANGELOG, requirements).
11. Leaderboard run on the available instances; independent review; fixes.
