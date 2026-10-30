# Geographic decomposition of railway timetabling (HWH–CSMT)

For the trains of the Howrah–Mumbai CSMT corridor, choose every train's **time and track** at every station and
block so that no two trains share a track at the same time, every stop and run takes at least its minimum time,
and the **total journey time** is as small as possible. Solved as one CP-SAT model this does not finish for real
traffic, so the corridor is cut into 251 small segments that are solved one after another with the same model
and stitched together: the **directional decomposition** (`docs/HOW_IT_WORKS.md`).

Every approach runs through one pipeline: the same instances, solver settings, independent feasibility checks
and metrics, and one leaderboard. On the whole corridor (1,211 trains) the two-pass decomposition gives a valid
timetable, clean under the TA's checks, with 8.5 % less total journey time than the railway's own (3.3 h on one core);
the other decomposition strategies did not (`docs/RESULTS.md`).

## Install

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt          # Python >= 3.10 (the lab cluster: docs/RUNNING_ON_A_SERVER.md)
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
    cuts/               one file per way of cutting (found automatically): current, metric_m1/m2/m3, junctions
    schemes/            one file per way of solving a cut (found automatically): two_pass, single_pass
  approaches/           one file per approach (found automatically): monolithic, directional, segmented
                        (any cut x scheme x mode), priority_groups; _template.py
  pipeline/             instances, metrics, the runner, the leaderboard
  tools/                command-line tools: check, ta_validate, cut_report, smoke, validate_data, analyze, segments,
                        compare_with_railway, export_original_format
  run.py, compare.py    the two main commands; plugins.py finds the approach / cut / scheme files
experiments/            config.toml (approaches, instances, solver settings), segments_251.csv (the cut in use)
tests/                  pytest suite on synthetic data (tests/fixtures/tiny_data) with expected outputs
docs/                   how it works, the maths, the data, open issues, adding an approach / a cut / a scheme,
                        the decomposition strategies, running on a server
reference/              the TA's overlap validator (block_overlap.py), unchanged (a test pins its hash)
scripts/                job_list.py: one command per variant, for a server
data/ output/ results/  input data / intermediate files / experiment runs (NDA, gitignored)
archive/                earlier results and partner hand-overs, as received (NDA, gitignored)
```

## Approaches

| Name | What it does |
|---|---|
| `directional` | the method: two passes over 251 overlapping segments, hand-over pins, obstacles, line lookahead, recovery by merging (`max_merge_back`), resumable with `tag` |
| `monolithic` | the whole instance as one CP-SAT model: the reference on stretches small enough to solve, and its proven lower bound |
| `segmented` | any **cut** x any **scheme** x either **mode**, chosen in the config: the way to compare decompositions (`docs/ADDING_A_CUT_OR_SCHEME.md`) |
| `priority_groups` | train-priority decomposition: trains in groups by importance, each group around the earlier ones (fixed obstacles) |

Cuts: `equal_parts` (the basic division into 6 to 8 parts), `current` (distinct-train budget, as in use), `metric_m1`
(congestion on stations), `metric_m2` (congestion on block lines), `metric_m3` (train weights by passing / stopping /
starting-ending), `junctions`; a metric cut closes a segment when its load exceeds `threshold` x the median station
load. Schemes: `two_pass`, `single_pass` (no pass by direction). Modes: `first_feasible` (every segment stops at its
first solution) and `timed` (every segment optimises until its time limit).

## The comparison of the 26 Oct meeting

Seven strategies x two run types = the 14 variants of suite `meeting` in `experiments/config.toml`:

| Strategy | first feasible | time-bound |
|---|---|---|
| basic division into 7 parts | `parts7_first` | `parts7_timed` |
| current decomposition, 2 passes (baseline) | `current2p_first` | `current2p_timed` |
| current decomposition, single pass | `current1p_first` | `current1p_timed` |
| priority of trains | `priority_first` | `priority_timed` |
| congestion on stations | `m1_first` | `m1_timed` |
| congestion on block lines | `m2_first` | `m2_timed` |
| train weights (pass 1, stop 2, start/end 3) | `m3_first` | `m3_timed` |

```
python -m btp.tools.smoke --suite meeting                               # all 14 on the synthetic corridor: 0 problems
python -m btp.tools.cut_report --suite meeting --instance hwh_corridor  # the cuts on the real data, counts only
python -m btp.run --suite meeting --instance hwh_stretch_0_30           # the real runs, a short stretch first
python scripts/job_list.py --suite meeting --instance hwh_corridor      # or one job per variant on a server
python -m btp.compare
```
The formulas, a worked example, the edge cases, running frequencies and the data trends behind the thresholds:
`docs/DECOMPOSITION_STRATEGIES.md`.

## Run an experiment

```
python -m btp.run --approach directional --instance tiny                            # synthetic data, seconds
python -m btp.run --approach monolithic --approach directional --instance hwh_0_2   # real data, minutes
python -m btp.run --suite meeting --instance hwh_stretch_0_30   # every variant of a [suites] list
python -m btp.run                 # everything listed under [run] in experiments/config.toml
python -m btp.run --list          # approaches, variants, instances and suites
```
Instances and the shared settings (time limit per solve, seed, workers, gap, start window) are in
`experiments/config.toml`; `--time-limit S` overrides the time limit for one command. Each run writes
`results/<approach>/<timestamp>/`: `config.json` (settings, parameters, git commit, hash of the approach file),
`run.log`, `summary.json`, and per instance `solution.csv`, `metrics.json` (+ `error.txt` if it failed) and `ta/`
(the TA's checks: `MIP_Output_BTP.xlsx` in his input layout, the week table, his listings). A failure on one
instance is recorded and the run continues.

**Every timetable is validated with the TA's `reference/block_overlap.py`.** The scoring of every run, `smoke` and
`btp.tools.check` run his `overlap()` and `station_overlap()` (unchanged) on it, and a timetable is `feasible` only
if they find no overlap, besides our own checks.

A directional run on the whole corridor takes many hours: define a variant with `tag = "<name>"` in the config,
so each segment's answer is kept in `output/state/directional_<name>/` and rerunning the same command resumes.
Use a new tag after changing the code.

## Try a new decomposition

```
python -m btp.tools.smoke                                    # every variant on the synthetic corridor (seconds): 0 problems
python -m btp.tools.cut_report --approach m3_timed --instance hwh_stretch_0_60   # the cut on real data, counts only
python -m btp.run --approach m3_first --instance hwh_stretch_0_30
```
A new way of cutting is one file in `btp/decomposition/cuts/` plus one entry in the config; nothing else changes.

## Compare results

```
python -m btp.compare             # newest run of each approach per instance -> results/leaderboard.{md,csv}
python -m btp.compare --all       # every run
```
Columns: `feasible` (no rule violated, the TA's checks clean, every expected train and node present), `objective` (total journey time,
recomputed from the table), `gap_to_best_pct` (against the best feasible run on that instance),
`gap_to_bound_pct` (one-model runs: against CP-SAT's proven bound), `objective_vs_wtt_pct` (against the railway's
own timetable on the same trains), `violations`, `ta_overlaps` (the TA's block + station overlap rows), trains scheduled / expected, runtime, solves, merges.

## Add an approach

1. `cp btp/approaches/_template.py btp/approaches/my_idea.py`
2. Write `solve(instance, params)` returning `Solution(timetable)`; put tunable parameters in `DEFAULTS`.
3. `python -m btp.run --approach my_idea --instance tiny`, then a real instance; `python -m btp.compare`.

Nothing else needs editing. The contract and a worked example: `docs/ADDING_AN_APPROACH.md`.

## Tools (count-only output)

```
python -m btp.tools.check --input results/<…>/solution.csv --window     # every feasibility rule, from the raw data
python -m btp.tools.ta_validate --input results/<…>/solution.csv         # the TA's block / station overlap checks
python -m btp.tools.cut_report --approach <variant> --instance <name>    # preview a cut without solving
python -m btp.tools.validate_data [--route HWH-CSMT]                     # the raw data against itself
python -m btp.tools.analyze --route HWH-CSMT                             # network tables -> output/analysis/
python -m btp.tools.segments --route HWH-CSMT --target 100               # the cut -> output/decomposition/
python -m btp.tools.compare_with_railway [--input …]                     # our times against the railway's
python -m btp.tools.export_original_format [--input …]                   # our timetable in the railway's layout
```
Without `--input`, `ta_validate` and the last two use the newest `results/directional*/…/solution.csv`. Reports go
to `output/reports/` under new, timestamped names.

`ta_validate` writes our timetable as `MIP_Output_BTP.xlsx`, in exactly the layout the TA's `day_to_week` reads
(his script's input file; data-derived, so NDA like the rest of `output/`), expands it to the week and runs his `overlap()` and `station_overlap()` as written.
`--ta-week` uses his own `day_to_week` for the expansion (row by row: hours on the corridor); the default is a
vectorised copy that the tests check gives the same table.

## Tests

```
.venv/bin/python -m pytest -q                      # about a minute, synthetic data only
BTP_RECORD=1 .venv/bin/python -m pytest -q         # rewrite tests/fixtures/expected/ after a deliberate change
```
| File | Checks |
|---|---|
| `test_model.py` | the model's inputs; its proven optimum on every synthetic slice (the guard that the formulation is right); each approach's CP-SAT models (SHA-256), results and timetable, which must pass the independent checks |
| `test_decomposition.py` | network tables, the segment cut, the assignment of trains to segments, lookahead domains, allowance counters |
| `test_tools.py` | every tool's output; the TA's file unchanged, our files read by his code, his checks passed (and failed on a timetable with planted overlaps) |
| `test_pipeline.py` | a new approach file is found, run, scored and ranked; suites run; failures are recorded; feasibility is judged independently |
| `test_units.py` | the shared rules, checks and data handling on hand-built inputs; running days decide conflicts in the model |
| `test_docs.py` | the worked example of `docs/ADDING_AN_APPROACH.md`, run as written |
| `test_cuts.py` | every cut gives a valid cut of the synthetic corridor, thresholds and parts behave as described, visit kinds and weights are right, bad cuts are refused, a new cut file is found |
| `test_schemes.py` | every cut x scheme combination is feasible, the modes behave as described, priority groups recover |

The synthetic data is generated by `tests/fixtures/make_tiny_data.py`.

## Documentation

| | |
|---|---|
| `docs/HOW_IT_WORKS.md` | the decomposition in plain words, step by step, and the code that does each step |
| `docs/MATHS.md` | the model and the decomposition as formulas |
| `docs/DATA.md` | the input files, how they name lines, what to watch out for |
| `docs/OPEN_ISSUES.md` | what is open and what to try next |
| `docs/ADDING_AN_APPROACH.md` | the approach contract with a worked example |
| `docs/ADDING_A_CUT_OR_SCHEME.md` | the cut and scheme contracts, what to edit for each kind of experiment, a worked example |
| `docs/RESULTS.md` | the comparison on the full HWH–CSMT route (29–30 Oct): what each strategy gave, and why |
| `docs/DECOMPOSITION_STRATEGIES.md` | the strategies of the meeting: formulas, a worked example, edge cases, running frequencies, data trends and thresholds |
| `docs/RUNNING_ON_A_SERVER.md` | environment, one job per variant, reading the results |
