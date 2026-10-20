# Running the code

## Setup (macOS)

**Install** (in Terminal): `pip3 install pandas numpy ortools openpyxl gurobipy`. Gurobi is imported at the top
of two files but is **never used to solve** (CP-SAT does all of it); it only has to be importable, and no licence
is needed. This Mac does not have `ortools` yet, so install before the first solve.

**Keep `code/` flat.** The files import each other by name, so all 16 must sit in one folder, and you run
from inside it: `cd /Users/yuvraj/Downloads/BTP/code`.

**Where the data goes.** Put the six CRIS CSVs, with exactly these names, in

```
/Users/yuvraj/Downloads/BTP/data/
    Train_Schedule_Visualisation_4.csv
    Train_Master.csv
    Station_Line.csv
    Line_Connections_4.csv
    Blocksctn.csv
    Blocksctn_Line.csv
```

**Where the output goes.** Everything the code writes lands under `/Users/yuvraj/Downloads/BTP/output/`
(created on first use). The finished timetable shipped with the project stays in `results/`, untouched.

| Folder (default) | Holds | Environment variable to move it |
|---|---|---|
| `data/` | the six CRIS CSVs (input, never written to) | `BTP_DATA_DIR` |
| `output/temp/` | per-segment schedule slices | `BTP_TEMP_DIR` |
| `output/results/` | timetables, saved segment states, data-validation reports | `BTP_RESULTS_DIR` |
| `output/analysis/` | station tables written by `analyze_data.py` (steps 1–2) | `BTP_ANALYSIS_DIR` |
| `output/decomposition/` | `segments.csv` (steps 2–3) | `BTP_DECOMPOSITION_DIR` |

All defaults are set in `code/config.py`. You need no environment variables at all. To keep the data
elsewhere, e.g. `export BTP_DATA_DIR="/Users/yuvraj/RailwayData"`; add the line to `~/.zshrc` to make it
permanent and open a new Terminal window.

**Never point an output folder at the data folder.** An early version of a deleted script used the data folder as
both source and destination and overwrote the real schedule. Nothing in the current code writes to `data/`
(`validate_data.py` refuses to run if the results folder is the data folder); keep it that way.

**`data/` and `output/` hold confidential, data-derived files:** check before sharing the project folder.

## Switches (all optional; the defaults reproduce the original behaviour)

| Variable | Default | Effect |
|---|---|---|
| `BTP_TRAIN_CAP` | 700 | the `[0:N]` train slice of the original code, used for baselines |
| `BTP_SOLVER_TIME` | 9000 | CP-SAT time limit per solve, in seconds |
| `BTP_PIN_MODE` | `entry_exit_line` | what is pinned at a handoff (the pipeline sets `entry_line` for itself) |
| `BTP_PIN_FILTER` | `all` | diagnostic only: `first` / `last` / `none` |

## Step 0: a baseline with the original method

```
BTP_TRAIN_CAP=20 python3 sequential_timetab_temporal_CP_SAT_latest.py
```
Solves the whole corridor with the first 20 trains (about 13 s). Use 50 / 100 / 200 / 300 for the others.
With nothing set, this is the original method.

## Step 0b: validate the data first

```
python3 validate_data.py                 # about 30 s on the full all-India file
```
Re-checks the working timetable and the infrastructure files against each other: block codes vs stations,
line numbers vs line counts and connections, the booked lines (`MAVSTTNLINE`, `MAVBLCKSCTNLINE`), dwell and
running times vs their recorded components and minima (and vs the model's own allowances), distances, Train_Master
days, and occupancy against line counts on the repeating week. Every problem is one row with its reason in
`output/results/data_validation_<time>_issues.csv` (severity `ERROR` = the data contradicts itself, `MODEL` =
consistent but the model mishandles it, `INFO`); `..._summary.csv` counts each check. Only counts are printed.
`--no-booked-lines` skips the booked-line checks. `--route HWH-CSMT` checks only the corridor (its stations
traced from trains 12261/12262 as in step 1, only those stations' rows kept, as the solver sees them); its files
are named `data_validation_HWH-CSMT_<time>_*.csv`. With `--route`, only the trains the decomposition would
schedule are checked: numeric number not starting 3/4/9 and ≤ 99999, in Train_Master, no repeated corridor station
(all from `filtering_trains.py`), and at least one block with both ends in the corridor (`build_assignment`). Every
other train is listed as `train_not_in_model` with its reason; `--all-trains` turns this off, `--no-suburban` also
leaves out types SUB/EMU/MEMU/DMU. This is the logic behind the documented **1,211 trains**, which came from an
older data version: 248 of those trains no longer exist in the current schedule. On the current data it gives
1,175 trains (1,077 with `--no-suburban`), and the corridor traces to 320 stations, not 318.

How the files name lines (measured on this data, aggregates only):
- a station line's **number** is `Station_Line.MANSEQNUMB` (what `Line_Connections.MANSTTNLINENUMB` uses, 100%);
  `MAVLINENUMB` is its **name** (37% contain letters);
- a block line's **number** is `Blocksctn_Line.MANSEQNUMB` (what `MANBSLINENUMB` uses, 99.7%);
- the schedule books lines by **name**: `MAVSTTNLINE` against the station (97.4% resolve), `MAVBLCKSCTNLINE`
  against the **super block** `MAVCOABLCKSCTN` (98.9% resolve; only 7% of rows are booked);
- times are cumulative seconds from the start day (`MANWTTDAYOFRUN = MANWTTARVL // 86400 + 1` in every row);
- the WTT run equals `MANRUNTIME + MANACCTIME + MANDECTIME + MANTRFCALWC + MANENGGALWC + MANCONSTRAINTTIME`
  in all but 15 rows, and the dwell equals `MANSTPGTIME` in every row.

## Step 1: station tables (once)

```
python3 analyze_data.py --route HWH-CSMT
```
Reads `data/` and writes `station_stats_*`, `edges_*` and `station_trains_*` to `output/analysis/`. The decomposition needs the
list of actual train numbers per station, because counts cannot be unioned.

## Step 2: cut the corridor

```
python3 rmcp_decomposition.py --complexity-metric trains --target 100
```
Reads the three `*_HWH-CSMT.csv` tables from `output/analysis/` (`--station-stats`, `--edges`,
`--station-trains` override) and writes `segments.csv` and `segment_summary.csv` to `output/decomposition/`. You should get **251 segments**.
`reference/segments_251_current.csv` is the list we used; compare against it to confirm your set-up matches.
(`reference/segments_251_v1_before_junction_fix.csv` is the list before the junction fix: they differ in
segments 40, 96, 232 and 233.)

## Step 3: solve (decomposed)

A stretch:
```
python3 run_directional_pipeline.py --start-segment 0 --end-segment 19 --tag mytag
```
The whole corridor:
```
BTP_SOLVER_TIME=1800 python3 run_directional_pipeline.py --start-segment 0 --end-segment 250 --tag full
```

- It runs pass A (0→end), then pass B (end→0), then writes `directional_combined_<start>_<end>_<time>.xlsx`
  to `output/results/` and prints the handoff consistency.
- **Every segment's answer is saved** under `output/results/directional_state_<tag>`. If the run stops, repeat
  the identical command and it resumes from the last finished segment.
- **Use a new `--tag` for a new experiment**, or it silently loads old answers and looks instant.
- If a segment is INFEASIBLE it is merged with up to three neighbours (logged in `merges.txt`). If it times
  out (UNKNOWN), the run stops and tells you to raise `BTP_SOLVER_TIME`; repeat the command with a larger value.
- `--no-lookahead` switches off the track filter.

**Timing (one laptop core).** A typical segment takes about 9 s to solve plus about 35 s of set-up; a dozen
dense segments take 25–90 minutes each. A stretch of 20 segments takes about 35 minutes; the whole corridor
about 18 hours. **Do not let the laptop sleep.**

## Step 4: compare with a one-piece solve (only possible for small stretches)

```
BTP_SOLVER_TIME=6000 python3 run_monolithic_stretch.py --start-segment 0 --end-segment 19
python3 compare_stretch.py --decomposed <directional_combined…xlsx> --monolithic <monolithic…xlsx>
```
It checks first that both tables cover the same trains and nodes; a difference means nothing otherwise.

## Step 5: check a timetable

```
python3 check_timetable.py --input <timetable.xlsx> --window
python3 check_rules.py     --input <timetable.xlsx>
```
Both are independent of the solver, read the raw data from `data/` (through `config.py`), and print
counts only. Violation details go to a CSV beside the input.

- `check_timetable.py` tests: duplicates agree, routes alternate, no time gaps, no two trains on one track at
  once (on the repeating week), and the ±600 s start window (`--flex 900` for the other convention).
- `check_rules.py` tests: minimum stop time, minimum running time with the extra-time rule, valid track
  connections. At a train's last station, where the data has no direct rule, the original model uses the first
  station's pairs un-flipped; the checker reports those separately.

## Things that will trip you up

- An `export` added to `~/.zshrc` only reaches new Terminal windows (and VS Code after a restart).
- Result files carry a timestamp, so nothing is overwritten, but `output/results/` grows quickly.
- `run_rmcp_pipeline.py` is the first, one-way version, kept for reference. It fails by design; do not use it.
- The retry code of the original has never worked; it is repaired but untested in practice. Our own recovery
  (merging) is what actually runs.
