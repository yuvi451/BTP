# Geographic decomposition of railway timetabling (HWH–CSMT)

BTP research code. For the trains of the Howrah–Mumbai CSMT corridor, choose every train's **time and track** at
every station and block so that no two trains share a track at the same time, every stop and run takes at least
its minimum time, and the **total journey time** is as small as possible. The professor's model solves this as one
CP-SAT model, which does not finish for real traffic. This project cuts the corridor into 251 small segments,
solves them one after another with the same model, and stitches the answers (the *directional decomposition*).

Every approach — the one-model original, the decomposition and its variants, and anything new — runs through one
pipeline: same instances, same solver settings, same independent feasibility checks and metrics, one leaderboard.

## Install

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # Python >= 3.11
```
Put the six CRIS CSVs in `data/` (or point `BTP_DATA_DIR` at them):
`Train_Schedule_Visualisation_4.csv`, `Train_Master.csv`, `Station_Line.csv`, `Line_Connections_4.csv`,
`Blocksctn.csv`, `Blocksctn_Line.csv`. **They are confidential**, and so is everything derived from them in
`output/` and `results/` (all three folders are gitignored). The tools print counts only.

## Layout

```
btp/                    the package
  problem/              one timetabling problem: data loading, shared rules, the CP-SAT model and its solver,
                        independent feasibility checks
  decomposition/        cutting the corridor into segments, who is solved where, line lookahead
  approaches/           ONE FILE PER APPROACH (auto-discovered) + _template.py
  pipeline/             instances, metrics, the runner, the leaderboard (never edited to add an approach)
  tools/                analysis CLIs: checkers, comparisons with the railway's timetable, data validation
  run.py, compare.py    the two commands
experiments/config.toml which approaches, instances and solver settings to run
tests/                  pytest suite + synthetic data and reference outputs of the original code
docs/                   method, maths, history, data notes, the refactor record
reference/              progress notes, the 251-segment lists, the 20 Oct partner README
data/ output/ results/  input data / intermediate files / experiment runs (confidential, gitignored)
```

## Run an experiment

```
python -m btp.run --approach directional --instance hwh_0_19
python -m btp.run --approach monolithic --approach directional --instance tiny --instance hwh_0_2
python -m btp.run                 # everything listed under [run] in experiments/config.toml
python -m btp.run --list          # available approaches, variants and instances
```
Instances and the shared settings (time limit per solve, seed, start window, ...) are defined in
`experiments/config.toml`; `--time-limit S` overrides the time limit for one command. Each run writes
`results/<approach>/<timestamp>/`: `config.json` (settings, parameters, git commit), `run.log`, `summary.json`,
and per instance `solution.csv` and `metrics.json` (+ `error.txt` if it failed). A crash on one instance is
recorded and the run continues.

A directional run on the whole corridor takes many hours; give it `tag = "name"` in a variant (see the config)
so its per-segment states are kept in `output/state/directional_<name>/` and rerunning the same command resumes.

## Compare results

```
python -m btp.compare             # latest run of each approach per instance -> results/leaderboard.{md,csv}
python -m btp.compare --plots     # + bar charts of objective and runtime
python -m btp.compare --all       # every run, not just the latest
```
Columns: `feasible` (no violation of any rule, every expected train present), `objective` (total journey time,
recomputed from the table), `gap_to_best_pct` (against the best feasible run on that instance),
`gap_to_bound_pct` (one-model runs: against CP-SAT's proven bound), `objective_vs_wtt_pct` (against the
railway's own timetable on the same trains), `violations`, trains scheduled / expected, runtime, solves, merges.

## Add a new approach

1. `cp btp/approaches/_template.py btp/approaches/my_idea.py`
2. Write `solve(instance, params)` so it returns `Solution(timetable)`; put tunable parameters in `DEFAULTS`.
3. `python -m btp.run --approach my_idea --instance tiny` (seconds, synthetic data), then a real instance.
4. `python -m btp.compare`

Nothing else needs editing. Full contract and a worked example: `docs/ADDING_AN_APPROACH.md`.

## Tools (count-only output)

```
python -m btp.tools.check_timetable --input results/<…>/solution.csv --window   # structure, conflicts, start window
python -m btp.tools.check_rules     --input results/<…>/solution.csv            # dwell, running time, connections
python -m btp.tools.validate_data [--route HWH-CSMT]                             # the raw data against itself
python -m btp.tools.analyze --route HWH-CSMT  &&  python -m btp.tools.segments --target 100   # re-cut the corridor
python -m btp.tools.compare_with_railway | compare_anomalies | check_both_timetables | export_original_format
python -m btp.tools.compare_stretch --decomposed A.csv --monolithic B.csv
python -m btp.tools.diagnose_seam_pairs --segments reference/segments_251_current.csv --pair 1140:177,1668:178
```

## Tests

```
.venv/bin/python -m pytest -q        # about 10 s
```
They run on synthetic data (`tests/fixtures/tiny_data/`, generated by `make_tiny_data.py`) and compare every
approach and tool with reference outputs captured from the original code (`capture_baseline.py`): the CP-SAT
model of every solve must be identical (SHA-256 of the model proto), and so must the timetables and reports.

## Documentation

| | |
|---|---|
| `docs/HOW_IT_WORKS.md` | the decomposition in plain words, step by step |
| `docs/MATHS.md` | the model and the decomposition as formulas |
| `docs/HISTORY.md` | every failure on the way (A–N) and the fix it forced |
| `docs/OPEN_ISSUES.md` | what is open and what we would try next |
| `docs/DATA.md` | the input files, how they name lines, what to watch out for |
| `docs/ADDING_AN_APPROACH.md` | the approach contract with a worked example |
| `docs/UNDERSTANDING.md`, `docs/REFACTOR_PLAN.md`, `docs/PROGRESS.md`, `docs/CHANGELOG.md` | the refactor record (bugs fixed, behaviour changes) |
| `docs/ORIGINAL_CODE_CHANGES.md` | what was changed in the professor's four files before the refactor |
