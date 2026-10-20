# What changed against the original code (before the refactor)

This records how `code/` differed from the professor's four files in `original_code/` on 15 Oct (both folders
are gone; the originals are at git tag `original-code`, the 15 Oct + 20 Oct state at `baseline-captured`). Those
files now live in `btp/problem/` (filtering, preprocessing, model, solver) with the same behaviour; what the
refactor changed is in `docs/CHANGELOG.md`. The 20 Oct drop added the switches `BTP_FIX_VALID_LINES` (now the
`fix_valid_lines` option) and `BTP_OBSTACLES` (`obstacles`) and five analysis scripts (`btp/tools/`).

To see the original files: `git show original-code:original_code/<file>`.
**The formulation is untouched.** Same variables, same constraints, same objective, same solver settings.
Re-running the 20-train baseline after all the changes gives the same objective as before them (250,138).

## The four original files

| File | Lines | Changed | Nature |
|---|---|---|---|
| `filtering_trains.py` | 135 | **nothing** | identical |
| `data_preprocessing.py` | 336 | +5 / −3 | one bug fix, one file-location fix |
| `incremental_heuristic_decomposition_CP_SAT_latest.py` (the model) | 1,173 | +39 / −4 | a few hooks (below) |
| `sequential_timetab_temporal_CP_SAT_latest.py` (solves one segment) | 693 | +214 / −80 | paths, output, bug fixes, pinning |

### `data_preprocessing.py`
1. **Bug fix.** The class took a `train_master_filepath` parameter and then ignored it, using a hard-coded path
   from the original author's laptop. It now uses its own parameter.
2. `Connections.csv` is written to `BTP_TEMP_DIR` instead of the working directory (it holds data-derived rows).

### `incremental_heuristic_decomposition_CP_SAT_latest.py` (the model)
1. `_normalize_train_id()`: the retry path produced a mix of `(number, day)` tuples and `"number_day"` strings;
   they are normalised once at the class boundary.
2. `FIXED_TRAINS` (empty by default): trains that skip the start window. Used for trains held fixed from pass A.
3. `DISTANCE_OFFSET` (empty by default): the starting value of the extra-time counter, so a segment continues the
   count from where the train's whole route had reached. This one matters (failure E).
4. The start-window exemption now applies to **any train that has a node decided by an earlier segment**, not only
   to trains having the boundary station (failure J).

### `sequential_timetab_temporal_CP_SAT_latest.py`
**Plumbing**
1. All hard-coded data paths replaced by `config.py` lookups (defaults: `data/` and `output/` in the project folder).
2. Per-segment temp schedules go to `BTP_TEMP_DIR`. The original wrote them to the working directory and read them
   back from a different hard-coded folder (a real bug).
3. Results go through `export_results.py` with timestamped names; the original overwrote one file every batch.

**Repairs to the retry path** (it had never run). The release/retry block sat inside a loop over a list that is
never filled, so it never executed and fell through to an unbound-variable crash. It is de-indented; the
string/tuple conversions are made idempotent; with nothing to release it now raises immediately, naming the solver
status (UNKNOWN is not the same as proven infeasible).

**Hooks for the decomposition** (inert unless the pipeline uses them)
- `fixed_result`, `distance_offset` passed through `timetabling()` → `scheduling()`
- pass-A trains held completely fixed
- `LINE_DOMAIN`: the per-train allowed tracks (`line_lookahead.py`)
- pinning: entry (+ line) at the pin station; a per-train fallback station for branch trains; full pinning of nodes
  before the pin station and of the train's last node when an earlier segment decided them
- `BTP_SOLVER_TIME`, `BTP_TRAIN_CAP`, `BTP_PIN_MODE`, `BTP_PIN_FILTER`

## The 12 files we added

| File | Lines | Job |
|---|---|---|
| `rmcp_decomposition.py` | 383 | cut the corridor into segments |
| `run_directional_pipeline.py` | 512 | assign trains, run both passes, recover, stitch |
| `line_lookahead.py` | 106 | forbid track choices that dead-end later |
| `check_timetable.py` | 225 | independent checker: structure, gaps, conflicts, start window |
| `check_rules.py` | 224 | independent checker: stop times, running times, track connections |
| `config.py` | 29 | every path: `data/` for input, `output/...` for everything written; environment variables override |
| `export_results.py` | 44 | timestamped saving |
| `analyze_data.py` | 229 | station tables the cutting program starts from |
| `run_monolithic_stretch.py` | 63 | solve a stretch as one model (the reference) |
| `compare_stretch.py` | 57 | decomposed against one-piece |
| `run_rmcp_pipeline.py` | 121 | the first one-way version; reference only, fails by design |
| `validate_data.py` | 675 | checks the raw data and its working timetable for consistency, every problem with a reason |

## In one sentence

> We kept the original model and its four files, extended the solver script to pin values and recover, and added
> about two thousand lines of our own to cut the corridor, join the answers and check the result.
