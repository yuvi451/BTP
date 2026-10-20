# Changelog

Reference point: commit `723aa3e` (tag `baseline-captured`): the 15 Oct repo with the 20 Oct partner drop applied.
The professor's original four files are at tag `original-code` (`17db285`, folder `original_code/`); what was
changed in them before this refactor is in `docs/ORIGINAL_CODE_CHANGES.md`.

**Results are unchanged.** For every approach on the synthetic test data the refactored code builds the
**identical CP-SAT model** (SHA-256 of the model proto, every solve) and returns the identical timetable
(`tests/test_characterization.py`). No fixture had to be updated. The fixes below only change behaviour in cases
where the old code crashed, silently dropped data, or produced misleading output.

## Bug fixes

| # | Where (old) | Bug | Fix | Before → after |
|---|---|---|---|---|
| 1 | `filtering_trains.py:31,49`; pipeline `isin(ints)` | With a text train-number column (the current all-India `data/`: 104 non-numeric ids) every train was silently dropped (`train<=99999` raised inside a bare `except`) and `schedule['MAVTRAINNUMBER'].isin(<ints>)` matched nothing | `problem/data.py` reads the schedule once and makes the column integer, dropping only the rows of non-numeric trains (counted in the log); the filter dropped those trains anyway | current data: 0 trains → every numeric train; numeric-only data: unchanged |
| 2 | `filtering_trains.py:9`, `data_preprocessing.py:22`, `check_timetable.running_days` | `Train_Master.csv` read without `encoding_errors`: the current file is not UTF-8, every reader crashed | read once with `encoding_errors="replace"` and the train column as text | crash → runs |
| 3 | `filtering_trains.py` (master read with inferred types) | an all-numeric `Train_Master` gives an integer column and `== str(train)` never matches: every train dropped | the train column is always read as text | latent; unchanged on the current files |
| 4 | `filtering_trains.py:82-101` | trains revisiting a station were computed (`reverse_trains`) and then put back (`final_train_list` rebuilt from the unfiltered list); the model then crashed with `IndexError` (`incremental…:436`) whenever a revisit fell inside one solve | the documented filter is applied: such a train is left out of that solve | crash → solves (`tests/test_units.py::test_revisiting_train_is_left_out_instead_of_crashing`); no change where it did not crash |
| 5 | `incremental…:507` via `data_preprocessing.py` | one blank cell in `MANRUNTIME`/`MANCSTPGTIME`/times of a slice made the column float and CP-SAT rejected every constraint (`TypeError: … only accept integer values`) | whole-second floats are converted to int; a blank or fractional value is a clear `ValueError` naming the column | crash → identical timetable (`test_blank_run_time_no_longer_crashes`) |
| 6 | `data_preprocessing.py:162` | a blank `MANINTRDIST` gave a NaN block length and `int(NaN·480/100)` crashed; the pipeline and checkers already treated it as 0 | 0, consistently everywhere (`rules.block_length_lookup`) | crash → length 0 |
| 7 | `scheduling:288-290` | a solve that got no trains after filtering looped forever (`while … continue` without advancing) | returns an empty result | hang → empty result (`test_empty_slice_returns_an_empty_result`) |
| 8 | `export_results.py:12` | "unique, non-overwriting" file names had a 1-second timestamp: two saves in one second overwrote each other | run folders and report files get a counter suffix when the name exists | overwrite → never |
| 9 | `rmcp_decomposition.py` (BFS over sets of station names) | the trunk / spur order depended on Python's per-process string hashing, so two runs could cut differently on ties | neighbours visited in sorted order | nondeterministic → deterministic; the tiny-data segments equal the original's (captured with `PYTHONHASHSEED=0`) |
| 10 | `check_both_timetables.py:126` | crashed (`nanmax` of an empty array) when no block was 10 min shorter than the railway's | section 3 prints its count and skips the empty statistics | crash → completes |
| 11 | `check_timetable.running_days` | took the LAST Train_Master row of a train, the model the FIRST | first row everywhere (`rules.running_days`) | only differs for duplicated master rows (`validate_data` reports them) |
| 12 | `run_directional_pipeline.py:43-46` | importing the module changed `BTP_PIN_MODE` and `BTP_TRAIN_CAP` for the whole process (`run_monolithic_stretch.py` relied on it) | no environment variables: pin mode and train cap are explicit parameters / settings | same values, no hidden coupling |
| 13 | `run_directional_pipeline.py:389,473` | recovery decided by matching exception text (`"No solution"`, `"status UNKNOWN"`) | `NoSolution` exception with a `status` | same decisions |
| 14 | `diagnose_seam_pairs.py:20` | `--tag` accepted and ignored | removed | – |
| 15 | `run_directional_pipeline.build_assignment:141-156` | a train's direction came from its first / last station in the **whole file**; stations outside the corridor defaulted to position 0, so on a file with full routes (the current all-India `data/`) a train entering and leaving outside the corridor was always "with the chain" (pass A) and pinned at the wrong end | direction from the train's first / last **corridor** station | identical on a corridor-only extract and on the test data; on the current `data/`, segments 0-2: pass A/B 724/78 → 629/173, whole corridor 2,017/571 → 1,778/810 |

## Found by the independent review (in code added by the refactor), fixed

- `btp/pipeline/metrics.py`: the score did not check that each train's route is complete, so a table missing
  the last nodes of every train (or keeping one node per train, objective 0) scored as feasible and best. Now
  every (train, node) a one-model solve of the instance has must be present (`missing_nodes`, `extra_nodes`
  count as violations); `tests/test_pipeline.py::test_incomplete_routes_are_infeasible`.
- `btp/tools/common.latest_solution` looked one folder level too high and never found a run, so the tools'
  default `--input` always failed; fixed and tested.
- With `train_cap` set, the expected trains are the runs the cap keeps (they were all trains, so a capped
  one-model run was reported as missing trains).
- `config.json` records the SHA-256 of the approach file (a new approach is usually not committed yet, so the
  git commit alone does not identify its code); `validate_data` report names never overwrite; an unknown
  parameter of an approach without `DEFAULTS` is an error; `start` of an instance is cast to int.

## Behaviour changes that are not bug fixes

- **Speed (same models).** The per-train and per-pair DataFrame scans in `Data_Preparation`, `Filtering` and the
  model's connection re-check are replaced by lookups built once; the slice is read once per solve instead of
  six times, `Filtering` runs once instead of three times, the input CSVs are read once per instance instead of
  once per solve. The `LineVars` pair loop builds each train's route dictionaries once instead of once per pair.
- **Nothing is written per solve.** The original wrote two Excel files per solve into the results folder
  (`batch_day0_pos0_*`, `segment_*`; about 1,000 on a full run) and `Connections.csv` / `train_schedule_temp_*`
  into the temp folder. Results now go only to `results/<approach>/<timestamp>/`; directional states (with
  `tag`) to `output/state/directional_<tag>/`.
- **Quiet by default.** The CP-SAT search log (`log_search_progress`) is off (`log_search = true` in the config to
  turn it on); per-train messages are DEBUG-level log lines (`--verbose`) because they contain train numbers.
  `analyze` no longer prints the top-10 station / block tables (station codes); the tables are in the CSVs.
- **Configuration.** The `BTP_SOLVER_TIME`, `BTP_TRAIN_CAP`, `BTP_PIN_MODE`, `BTP_PIN_FILTER`,
  `BTP_FIX_VALID_LINES`, `BTP_OBSTACLES` environment variables are replaced by `[settings]` and approach
  parameters in `experiments/config.toml`; paths by `BTP_DATA_DIR`, `BTP_OUTPUT_DIR`, `BTP_RESULTS_DIR`.
- **Removed dead code.** `main()`'s route list / `sys.exit()` / `common_stations` / `flex_window` growth, the
  `range(0,4,7)` day-window loops, the batching and release-and-retry branch of `scheduling()` (unreachable
  with one batch; it now raises `NoSolution`, which is what it actually did), the `__main__` copy in the model
  file, unused imports (`gurobipy` is no longer needed), unused preprocessing outputs, `run_rmcp_pipeline`'s
  resume-from-Excel.
- `check_both_timetables` computes the required halt with the model's rule; the old script floored a negative
  booked stop time at 0 (only differs for invalid data).
- `one_way_chain` uses the shared `train_cap` setting (default: no cap); the old `run_rmcp_pipeline.py`
  applied the original 700-run cap to every segment solve. No difference on real segments (about 100-150 trains
  each); set `train_cap = 700` to reproduce it exactly. CHANGELOG #12's "same values" refers to the directional
  pipeline and the one-model stretch.
- `compare_stretch`: its closing note now says a decomposed total *more than the solver's gap* below the
  monolithic one signals a different problem (the old text said any total below).
- `check_both_timetables` sections 4-6 have no reference output (the original crashed in section 3 on the test
  data); they are the same code as before, only section 3 was guarded.
- `compare_anomalies`: the 12 hard segments, the 502 solves and the ±600 s edge are options (`--hard`,
  `--solves`, `--flex`) with the old values as defaults.
