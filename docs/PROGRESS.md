# Progress log

Resume rule: read this file, `docs/REFACTOR_PLAN.md` and `git log` before continuing.
Environment: `.venv/` (Python 3.14, ortools 9.15, pandas 3.0). Run tests with `.venv/bin/python -m pytest -q`.
Never open `data/`, `output/` or `results/` contents; real-data scripts must print counts only.

| Step | What changed | Tests | Notes |
|---|---|---|---|
| 0 | `git init` in `~/Downloads/BTP` (it was only inside an accidental home-directory repo); original state committed `17db285`; 20 Oct partner drop applied `723aa3e`; branch `refactor/research-pipeline`; `data/ output/ results/ .venv/` gitignored | – | `data/` now holds the partner's all-India dump (text train numbers, non-UTF-8 master): the original code cannot run on it |
| 1 | `docs/UNDERSTANDING.md` | – | |
| 2 | `docs/REFACTOR_PLAN.md` | – | |
| 3 | Synthetic data generator `tests/fixtures/make_tiny_data.py`; baseline captured from the original code with `tests/fixtures/capture_baseline.py` (every entry point, every CP-SAT model hashed); tags `original-code` (17db285), `baseline-captured` (723aa3e) | – | The original crashes on a train that revisits a station inside a slice (IndexError) and on float run times (ortools TypeError): both kept out of the baseline data, both handled later. `check_both_timetables.py` crashes when no block qualifies in section 3. |
| 4 | `btp/problem/`: data, rules, timetable, filtering, preprocessing, model, solver | 4 passed | Identical model protos for the original main() (cap 700 and cap 5) |
| 5 | `btp/decomposition/` (analysis, segments, assignment, lookahead) and `btp/approaches/` (monolithic, one_way_chain, directional, `_template`) | 13 passed | All approach models identical to the original (hash per solve), tables identical; BFS neighbours now sorted (the original depended on string hashing) and still match |
| 6 | `btp/problem/checks.py` + `btp/tools/` (check_timetable, check_rules, compare_with_railway, compare_anomalies, check_both_timetables, export_original_format, diagnose_seam_pairs, compare_stretch, validate_data, analyze, segments) | 22 passed | Printed reports identical to the original's except: lines the original printed from `build_assignment` are now log messages; check_both no longer crashes on an empty section 3 |
| 7 | `btp/pipeline/` (instances, metrics, runner, leaderboard), `btp.run`, `btp.compare`, `experiments/config.toml`; end-to-end tests (template copy, crash isolation, independent feasibility, n/a, unknown names) | 27 passed | numpy bools leaked into JSON as strings: fixed |
| 8 | `code/`, `original_code/`, top-level `0x_*.md` removed / moved to `docs/` (one codebase) | 44 passed | tags keep the old code |
| 9 | improvement pass: revisit filter honoured, whole-second times, LineVars pair loop, type hints, leaderboard newest-row bug, direction from corridor stations (real all-India data misclassified trains: 724/78 → 629/173 on 0-2) | 50 passed | models still identical (hash tests) |
| 10 | docs rewritten: README, ADDING_AN_APPROACH (example tested), HOW_IT_WORKS, MATHS, OPEN_ISSUES, DATA, HISTORY note, CHANGELOG, requirements.txt; 20 Oct results copied to `results/20261020_full_v2/` | 51 passed | real-data check: new checkers = old checkers on the same (cleaned) data; on today's `data/` the 20 Oct table shows violations because `data/` is a different file than the run used |
| 11 | leaderboard run on `hwh_0_2` (real data, 900 s per solve) running; next: independent review subagent, fixes, final report | | |
| 11 | the real-data leaderboard run was stopped on the user's request (expensive); only synthetic instances are run. Partial run folders it left: `results/{monolithic,directional,directional_v2,directional_no_lookahead,one_way_chain}/20261021_0200*` (left in place) | | |
| 12 | independent review (subagent): 2 bugs in new code (route completeness not scored; latest_solution path), cap note, doc slips, minors — all fixed; final leaderboard on tiny in `results/final_leaderboard_tiny/` | 54 passed | |
