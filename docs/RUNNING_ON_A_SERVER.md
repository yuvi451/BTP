# Running the comparison on a server

Everything is controlled by environment variables and the config file; no path is written in the code.

## Set up once

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt                 # Python >= 3.11
export BTP_DATA_DIR=/path/to/the/six/CRIS/csv/files         # read only; the data is under NDA
export BTP_OUTPUT_DIR=/path/to/scratch/output               # analysis tables, segment lists, resumable states, reports
export BTP_RESULTS_DIR=/path/to/results                     # one folder per run + the leaderboard
.venv/bin/python -m btp.tools.smoke                         # every variant on the synthetic corridor: must print 0 problems
```

* **Pin the solver version.** `requirements.txt` names the OR-Tools version the tests were recorded with; another
  version can give a different (equally good) timetable on the recorded cases, so keep it fixed across a comparison.
* **Workers.** `workers = 1` in `[settings]` keeps CP-SAT deterministic. More workers speed up the dense segments but
  make results non-reproducible: change it only as a labelled, separate experiment, for every variant alike.
* **The data stays where it is allowed to be.** Nothing prints train numbers except `--verbose` (do not share that
  log); `results/`, `output/` and `data/` are derived from the NDA data and must not be committed or sent.

## One job per variant

Each variant on each instance is an independent run: start them as separate jobs.

```
.venv/bin/python scripts/job_list.py --instance hwh_corridor --suite meeting # one command per variant, to copy or pipe
.venv/bin/python scripts/job_list.py --instance hwh_corridor --prefix "sbatch --wrap="    # wrap each for a scheduler
```

Give every long run its own state folder so that a stopped job resumes: add `tag = "<name>"` to its variant in
`experiments/config.toml` (the instance name is appended). After changing code or settings, use a new tag.

A Slurm-style job (adapt to the cluster; one core and enough memory for the whole corridor, a few GB):

```
#!/bin/bash
#SBATCH --job-name=btp_m3_first
#SBATCH --cpus-per-task=1
#SBATCH --mem=16G
#SBATCH --time=48:00:00
source .venv/bin/activate
python -m btp.run --approach m3_first --instance hwh_corridor
```

## Reading the results

```
python -m btp.compare            # newest run of each approach per instance -> results/leaderboard.{md,csv}
python -m btp.tools.check --input results/<approach>/<run>/<instance>/solution.csv --window     # every feasibility rule
python -m btp.tools.ta_validate --input results/<approach>/<run>/<instance>/solution.csv         # the TA's overlap checks
```

Per run, `results/<approach>/<run>/<instance>/metrics.json` holds feasibility, objective, violations and, from the
approach itself, the number of segments, the largest segment (distinct trains), merges, solver statuses and the delay
of each direction against the railway's timetable.

## Suggested order

1. `python -m btp.tools.smoke --suite meeting` on the server (synthetic data, seconds): 0 problems.
2. `python -m btp.tools.cut_report --suite meeting --instance hwh_corridor` (counts only, no solving): the segment
   counts and sizes of docs/DECOMPOSITION_STRATEGIES.md section 10.
3. The `*_first` variants of the suite on `hwh_stretch_0_30` (minutes): does each find a feasible timetable?
4. The `*_timed` variants there, then both on `hwh_stretch_0_60`, then on `hwh_corridor` (with a `tag` each).
5. `python -m btp.compare`. The TA's checks are already in every result (`ta_overlaps`; files in `<instance>/ta/`).
