# Geographic decomposition of railway timetabling (HWH–CSMT)

For the trains of the Howrah–Mumbai CSMT corridor, choose every train's **time and track** at every station and
block so that no two trains share a track at the same time, every stop and run takes at least its minimum time,
and the **total journey time** is as small as possible. Solved as one CP-SAT model this does not finish for real
traffic, so the corridor is cut into 251 small segments that are solved one after another with the same model
and stitched together: the **directional decomposition** (`docs/HOW_IT_WORKS.md`).

Every approach runs through one pipeline: the same instances, solver settings, independent feasibility checks
and metrics, and one leaderboard.

## Install

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # Python >= 3.11
```
The six CRIS CSVs go in `data/` (or point `BTP_DATA_DIR` at them): `Train_Schedule_Visualisation_4.csv`,
`Train_Master.csv`, `Station_Line.csv`, `Line_Connections_4.csv`, `Blocksctn.csv`, `Blocksctn_Line.csv`.
`data/` holds the HWH–CSMT corridor extract (1,211 trains, 318 stations; `docs/DATA.md`). **The data is under
NDA**, and so is everything derived from it in `output/` and `results/` (all three folders are gitignored). The
tools print counts only.

## Layout

```
btp/                    the package
  problem/              one timetabling problem: data loading, rules, train filter, model inputs, the CP-SAT
                        model and its solver, the timetable format, independent feasibility checks
  decomposition/        network tables, cutting the corridor into segments, which train is solved where,
                        line lookahead
  approaches/           one file per approach (found automatically): monolithic, directional; _template.py
  pipeline/             instances, metrics, the runner, the leaderboard
  tools/                command-line tools: check, validate_data, analyze, segments, compare_with_railway,
                        export_original_format
  run.py, compare.py    the two main commands
experiments/            config.toml (approaches, instances, solver settings), segments_251.csv (the cut in use)
tests/                  pytest suite on synthetic data (tests/fixtures/tiny_data) with expected outputs
docs/                   how it works, the maths, the data, open issues, adding an approach
data/ output/ results/  input data / intermediate files / experiment runs (NDA, gitignored)
```

## Approaches

| Name | What it does |
|---|---|
| `directional` | the method: two passes over 251 overlapping segments, hand-over pins, obstacles, line lookahead, recovery by merging (`max_merge_back`), resumable with `tag` |
| `monolithic` | the whole instance as one CP-SAT model: the reference on stretches small enough to solve, and its proven lower bound |

## Run an experiment

```
python -m btp.run --approach directional --instance tiny                            # synthetic data, seconds
python -m btp.run --approach monolithic --approach directional --instance hwh_0_2   # real data, minutes
python -m btp.run                 # everything listed under [run] in experiments/config.toml
python -m btp.run --list          # approaches, variants and instances
```
Instances and the shared settings (time limit per solve, seed, workers, gap, start window) are in
`experiments/config.toml`; `--time-limit S` overrides the time limit for one command. Each run writes
`results/<approach>/<timestamp>/`: `config.json` (settings, parameters, git commit, hash of the approach file),
`run.log`, `summary.json`, and per instance `solution.csv` and `metrics.json` (+ `error.txt` if it failed). A
failure on one instance is recorded and the run continues.

A directional run on the whole corridor takes many hours: define a variant with `tag = "<name>"` in the config,
so each segment's answer is kept in `output/state/directional_<name>/` and rerunning the same command resumes.
Use a new tag after changing the code.

## Compare results

```
python -m btp.compare             # newest run of each approach per instance -> results/leaderboard.{md,csv}
python -m btp.compare --all       # every run
```
Columns: `feasible` (no rule violated, every expected train and node present), `objective` (total journey time,
recomputed from the table), `gap_to_best_pct` (against the best feasible run on that instance),
`gap_to_bound_pct` (one-model runs: against CP-SAT's proven bound), `objective_vs_wtt_pct` (against the railway's
own timetable on the same trains), `violations`, trains scheduled / expected, runtime, solves, merges.

## Add an approach

1. `cp btp/approaches/_template.py btp/approaches/my_idea.py`
2. Write `solve(instance, params)` returning `Solution(timetable)`; put tunable parameters in `DEFAULTS`.
3. `python -m btp.run --approach my_idea --instance tiny`, then a real instance; `python -m btp.compare`.

Nothing else needs editing. The contract and a worked example: `docs/ADDING_AN_APPROACH.md`.

## Tools (count-only output)

```
python -m btp.tools.check --input results/<…>/solution.csv --window     # every feasibility rule, from the raw data
python -m btp.tools.validate_data [--route HWH-CSMT]                     # the raw data against itself
python -m btp.tools.analyze --route HWH-CSMT                             # network tables -> output/analysis/
python -m btp.tools.segments --route HWH-CSMT --target 100               # the cut -> output/decomposition/
python -m btp.tools.compare_with_railway [--input …]                     # our times against the railway's
python -m btp.tools.export_original_format [--input …]                   # our timetable in the railway's layout
```
Without `--input`, the last two use the newest `results/directional*/…/solution.csv`. Reports go to
`output/reports/` under new, timestamped names.

## Tests

```
.venv/bin/python -m pytest -q                      # about a minute, synthetic data only
BTP_RECORD=1 .venv/bin/python -m pytest -q         # rewrite tests/fixtures/expected/ after a deliberate change
```
| File | Checks |
|---|---|
| `test_model.py` | the model's inputs; its proven optimum on every synthetic slice (the guard that the formulation is right); each approach's CP-SAT models (SHA-256), results and timetable, which must pass the independent checks |
| `test_decomposition.py` | network tables, the segment cut, the assignment of trains to segments, lookahead domains, allowance counters |
| `test_tools.py` | every tool's output |
| `test_pipeline.py` | a new approach file is found, run, scored and ranked; failures are recorded; feasibility is judged independently |
| `test_units.py` | the shared rules, checks and data handling on hand-built inputs |
| `test_docs.py` | the worked example of `docs/ADDING_AN_APPROACH.md`, run as written |

The synthetic data is generated by `tests/fixtures/make_tiny_data.py`.

## Documentation

| | |
|---|---|
| `docs/HOW_IT_WORKS.md` | the decomposition in plain words, step by step, and the code that does each step |
| `docs/MATHS.md` | the model and the decomposition as formulas |
| `docs/DATA.md` | the input files, how they name lines, what to watch out for |
| `docs/OPEN_ISSUES.md` | what is open and what to try next |
| `docs/ADDING_AN_APPROACH.md` | the approach contract with a worked example |
