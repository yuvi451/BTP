# Adding a cut or a scheme, and running the comparison

A run is the combination of three independent choices. Only the first two are code; the third is a setting.

| Choice | Where it lives | What it decides |
|---|---|---|
| **cut** | one file in `btp/decomposition/cuts/` | where the segment boundaries go |
| **scheme** | one file in `btp/decomposition/schemes/` | in what order the segments are solved, which trains each solve schedules, what is pinned or held fixed between solves, how a failed solve is recovered |
| **mode** | `mode = ...` in the config | `timed`: optimise each segment and stop at the time limit; `first_feasible`: stop each segment at its first feasible solution (the time limit is then only a safety cap) |

The generic approach `btp/approaches/segmented.py` combines them; nothing in it changes when you add a cut or a
scheme. The solving machinery (model, pins, merging, checks, leaderboard) is shared, so a failure shows up in the
leaderboard of the decomposition that caused it and cannot be patched into the engine for one decomposition only.

## What you change for each kind of experiment

| You want | You edit |
|---|---|
| the same decomposition with other settings (threshold, parts, weights, time limit, mode) | one entry in `experiments/config.toml` |
| a new way of cutting | one new file in `cuts/` + one config entry |
| a new handover / ordering rule | one new file in `schemes/` + one config entry |
| a different decomposition axis (not a cut), like train priority | one new file in `btp/approaches/` (see `priority_groups.py`) |
| a different part of the corridor | `trunk_range = [first, last]` of an instance |
| a fix to the model or the checks | the shared code, once; every decomposition gets it |

## Worked example: a cut that places a boundary every `n` trunk stations

1. `cp btp/decomposition/cuts/_template.py btp/decomposition/cuts/every_n.py` and write

```python
from btp.decomposition.cuts.common import clean, segments_from_cuts

DEFAULTS = {"n": 10}

def cut(ctx, params):
    positions = range(params["n"], len(ctx.trunk) - 1, params["n"])
    return segments_from_cuts(ctx, clean(positions, len(ctx.trunk)))
```

2. add to `experiments/config.toml`

```toml
[approaches.every10_first]
module = "segmented"
cut = "every_n"
cut_params = { n = 10 }
scheme = "single_pass"
mode = "first_feasible"
time_limit = 3600
```

3. preview it on the real data without solving, then run it and compare

```
python -m btp.tools.cut_report --approach every10_first --instance hwh_stretch_0_60
python -m btp.run --approach every10_first --instance hwh_stretch_0_60
python -m btp.compare
```

`validate_segments` refuses a cut that misses a station, repeats one, has a one-station segment, or whose neighbours do
not share their boundary station, so a mistake in a new cut stops the run with a clear message.

## The contract of a cut

`cut(ctx, params) -> list of segments`, each a list of station codes, in trunk order; the first station of segment k+1
is also in segment k; spur stations sit in the segment of the trunk station they hang off. `ctx`
(`btp/decomposition/cuts/context.py`) offers the trunk, the spurs and junctions, the trains at each station, and the
congestion tables: `ctx.station_metric("trains_per_line" | "occupation", day_weighted=, delta=)`,
`ctx.block_metric(day_weighted=)`, `ctx.station_arrays(series)`, `ctx.block_arrays(series)`. The helpers in
`cuts/common.py` turn a load along the trunk into cut positions (`greedy_cuts`, `min_budget`, `valley_cuts`,
`metric_cuts`, `split_by_distinct_trains`) and positions into segments (`segments_from_cuts`).

## The contract of a scheme

`run(instance, params) -> Solution`, with `ALL_FORWARD` (True = every train is treated as running with the sweep, so
there is no second pass). `instance` already carries the cut (`segments`, `extended`, `start`, `end`) and the train
assignment. `two_pass.py` and `single_pass.py` are each one call to `btp.approaches.directional.Directional`
(`single_pass=True`: pass A only, start window kept at the true origin), which holds the building blocks (`solve_a`,
`solve_b`, `_segment`, `StateStore`); start a new scheme from it.

## The cuts and schemes that exist

| File | Meaning |
|---|---|
| `cuts/equal_parts.py` | the basic division: `parts` stretches with the same number of trunk stations |
| `cuts/current.py` | the RMCP cut: grow a segment along the trunk to a `budget` of distinct trains (or reuse the instance's segment file) |
| `cuts/metric_m1.py` | congestion on stations: trains per station line (`day_weighted`: d/7 per train) |
| `cuts/metric_m2.py` | congestion on block lines: trains per block line |
| `cuts/metric_m3.py` | train weights by visit: passing / stopping / starting-ending (`weights`), or occupation time (`weighting = "occupation"`) |
| `cuts/junctions.py` | cut at the junctions; `max_trains` splits stretches that are too big |
| `schemes/two_pass.py` | pass A (trains with the sweep), then pass B (the others, pass A fixed) |
| `schemes/single_pass.py` | one sweep with both directions; **experimental**, see its docstring |

Metric cuts take `threshold` (close a segment when its load would exceed threshold x the median station load; 7 by
default) or `n_segments` instead, and `rule = "greedy"` or `"valley"` (the same number of segments, boundaries at the
quietest stations, each segment at most `slack` times the threshold load). The reasoning and the measured effect of
the threshold: `docs/DECOMPOSITION_STRATEGIES.md`.

## Things to know before trusting a number

* **Single pass.** A train running against the sweep is decided downstream-first; the segment holding its origin is
  solved after the segments downstream of it, so its start window is applied at the true origin even when it is pinned
  (`true_origins` in `solve_slice`). A segment that then has no feasible solution is merged with up to `max_merge_back`
  earlier segments (default 6). Every merge and every infeasible segment is in the run's info; they are the measure of
  how well a cut suits a single pass.
* **`first_feasible`** returns a valid but not an optimised timetable and the solver may leave trains waiting; its total
  journey time is not comparable with `timed`. Compare feasibility, runtime and number of segments solved.
* **Resuming.** Give a long run a `tag`; a stopped run resumes when started again. Use a new tag after any change of
  code or settings, or old states are reused.
* **Shared settings.** Time limit, gap, seed, workers and start window come from `[settings]`, so approaches are
  compared under the same conditions. `mode` and `time_limit` of a variant override only the mode and the limit.
* **Tests** for a new cut: add it to the parametrised list in `tests/test_cuts.py`.
