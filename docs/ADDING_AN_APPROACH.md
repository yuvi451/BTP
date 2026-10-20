# Adding an approach

An approach is **one file** in `btp/approaches/`. The pipeline finds it by its file name, runs it on the
configured instances with the shared solver settings, checks the timetable it returns with code the approach
cannot influence, and puts it on the leaderboard next to every other approach.

## The contract

```python
# btp/approaches/<name>.py          (a name starting with "_" is ignored)
from btp.approaches import Solution

DEFAULTS = {"some_parameter": 3}      # optional; the config may override per named variant

def solve(instance, params) -> Solution:
    ...
```

**`instance`** (`btp.pipeline.instances.Instance`) — what to solve:

| attribute | meaning |
|---|---|
| `name` | instance name from the config |
| `data` | `ProblemData`: the six input tables (`schedule`, `master`, `station_lines`, `connections`, `blocks`, `block_lines`), loaded once; treat as read-only |
| `stations` | stations in scope |
| `trains` | train numbers in scope (`None` on a `route` instance = every train at those stations) |
| `schedule_rows(stations=None, trains=None)` | the schedule rows of those stations / trains (defaults: the instance's) |
| `segments`, `extended`, `start`, `end`, `assignment` | the decomposition (segment instances only; `None` on route instances) |
| `settings` | `SolverSettings`: `time_limit` per solve, `seed`, `workers`, `relative_gap`, `flex_window`, `train_cap`. Pass it on unchanged so the comparison stays fair |

**`params`** — `DEFAULTS` updated with the values of the variant in the config (a copy; changing it is harmless).

**Return** `Solution(timetable, info={})`:
- `timetable`: a DataFrame with one row per (run, node) and the columns `Train` (`"<number>_0"`), `Node`
  (station `"BSL"` or block `"BSL-BDI"`), `Entry_Time`, `Exit_Time` (seconds from the start day),
  `Line_Assigned`. Extra columns (e.g. `Segment`, `Direction`) are kept in `solution.csv` but not scored.
- `info`: anything worth recording (solves, statuses, merges). It is stored but never trusted. The one entry
  the pipeline uses is `best_bound`, for `gap_to_bound_pct`, and only if every expected train is present.

**Raise** `btp.approaches.NotApplicable` when the approach does not apply to an instance (e.g. it needs segments);
any other exception is recorded as a failure of that instance, and the run continues.

## What the pipeline does for you

For every (approach, instance): times `solve`; checks the table has the columns; recomputes the objective (total
journey time); checks structure, continuity, line conflicts on the repeating week, the start window, dwell and
running times, and line connections from the raw data (`btp/problem/checks.py`); checks that every train the
model's filter keeps is present; compares with the railway's own timetable; saves `solution.csv`,
`metrics.json`, the config and the git commit under `results/<approach>/<timestamp>/`.

## Building blocks you can reuse

| | |
|---|---|
| `btp.problem.solver.solve_slice(rows, data, settings, pinned=, fixed=, pin_station=, distance_offset=, line_domain=, pin_mode=, fix_valid_lines=)` | the original model on any set of schedule rows; returns `(result dict, stats)`; raises `NoSolution` (`.status` is `INFEASIBLE` or `UNKNOWN` = time limit) |
| `btp.problem.timetable` | `result_to_frame`, `frame_to_result`, `subset`, `empty_result`, `objective`, `journeys` |
| `btp.decomposition.assignment` | `extend_segments`, `build_assignment`, `merge_last_wins`, `chunk_counters`, `segment_offsets` |
| `btp.decomposition.lookahead.build_line_domains` | per-train lines that can still complete the route |
| `btp.problem.checks` | the checkers, if your approach wants to test its own intermediate results |
| `btp/approaches/directional.py` | the full two-pass decomposition, to copy from |

## Worked example: split the trains by start time

An idea from `docs/OPEN_ISSUES.md` ("cutting by time windows as well as by place"): solve the trains that start
earliest first, then the next group around them (already-solved trains held fixed as obstacles), and so on.

1. Create `btp/approaches/time_split.py`:

```python
"""Time split: solve the trains in groups by start time of day, each group around the groups before it."""
from btp.approaches import Solution
from btp.problem.solver import solve_slice
from btp.problem.rules import train_number
from btp.problem.timetable import empty_result, result_to_frame, subset

DEFAULTS = {"groups": 2, "fix_valid_lines": True}


def solve(instance, params):
    rows = instance.schedule_rows()
    start = rows.drop_duplicates("MAVTRAINNUMBER").set_index("MAVTRAINNUMBER")["MANWTTARVL"] % 86400
    order = start.sort_values(kind="stable").index.tolist()
    size = -(-len(order) // params["groups"])                  # ceiling division
    done, solves = empty_result(), 0
    for g in range(params["groups"]):
        group = set(order[g * size:(g + 1) * size])
        if not group:
            continue
        decided = {train_number(t) for t in done["Entry_Timings"]}
        part = rows[rows["MAVTRAINNUMBER"].isin(group | decided)]
        result, _ = solve_slice(part, instance.data, instance.settings, fixed=done if decided else None,
                                fix_valid_lines=params["fix_valid_lines"])
        solves += 1
        new = subset(result, lambda n: n in group)
        for key in done:
            done[key].update(new[key])
    return Solution(result_to_frame(done), info={"solves": solves})
```

2. Run it on the synthetic instance (seconds), then compare:

```
python -m btp.run --approach time_split --approach monolithic --instance tiny
python -m btp.compare
```

3. Try other parameter values without touching the code, by adding variants to `experiments/config.toml`:

```toml
[approaches.time_split_4]
module = "time_split"
groups = 4

[approaches.time_split_4_nofix]
module = "time_split"
groups = 4
fix_valid_lines = false
```
and `python -m btp.run --approach time_split_4 --approach time_split_4_nofix --instance tiny`.

What you will see on `tiny`: every group count gives a feasible timetable, within about 1 % of the monolithic
one — sometimes below it, because the monolithic solve stops within 3 % of its bound (`relative_gap`), so it is
not a proven optimum; `gap_to_bound_pct` is the reliable yardstick. `time_split_4_nofix` is marked **infeasible** (1 overlap): a later group puts a train on block
line 3 of E-F, a line numbered above the block's line count that the original model never protects (the
line-numbering gap, `docs/OPEN_ISSUES.md`). The approach's own solver could not see it; the pipeline's
independent check did. (`tests/test_docs.py` runs exactly this code, so the guide stays true.)

Add `--results /some/scratch/folder` to both commands while experimenting, so trial runs do not mix into
`results/` and its leaderboard.

## Checklist

- The file name is the approach name; do not start it with `_`.
- Use `instance.settings` unchanged for every solve; put your own knobs in `DEFAULTS`.
- Return every train you can; missing trains make the run infeasible in the leaderboard.
- Do not write into `data/`; write scratch files under `btp.config.OUTPUT_DIR` if you need any.
- Add a test if the idea has logic of its own (see `tests/test_pipeline.py` for how to run an approach on `tiny`).
