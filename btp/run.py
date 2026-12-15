"""Run approaches on instances, score them independently and store everything (python -m btp.run).

    python -m btp.run --approach directional --instance tiny
    python -m btp.run --suite meeting --instance hwh_stretch_0_30   # every variant of a [suites] list
    python -m btp.run                                               # every approach and instance listed in [run]
    python -m btp.run --list

Settings (time limit, seed, start window, ...) come from the config's [settings] and are the same for every
approach. Each run writes results/<approach>/<timestamp>/
    config.json                 approach, module, parameters, shared settings, instance definitions, git commit
    run.log                     count-only log of the run
    summary.json                one entry per instance (status, runtime, metrics)
    <instance>/solution.csv     the timetable (data-derived: results/ is gitignored)
    <instance>/metrics.json     status, runtime, the approach's own info, independent metrics
    <instance>/ta/              the standard validator's checks: MIP_Output_BTP.xlsx (the standard layout), the week table, its listings
    <instance>/error.txt        traceback, if the approach failed on this instance
Then python -m btp.compare builds the leaderboard.
"""
import argparse
import copy
import hashlib
import json
import logging
import os
import subprocess
import time
import traceback
from dataclasses import asdict
try:
    import tomllib
except ModuleNotFoundError:          # Python 3.10 (the lab image): the same parser as a package
    import tomli as tomllib

from btp import approaches, config
from btp.pipeline import failure, insights
from btp.pipeline import instances as inst_mod
from btp.pipeline.metrics import evaluate, validate_table
from btp.problem.solver import SolverSettings

log = logging.getLogger(__name__)


def git_state():
    """Commit hash of the code and whether the working tree has uncommitted changes."""
    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=config.PROJECT_DIR, capture_output=True, text=True,
                                  timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"commit": git("rev-parse", "HEAD") or None,
            "dirty": bool(git("status", "--porcelain", "--untracked-files=no"))}


def new_run_dir(results_dir, approach):
    """A new folder results/<approach>/<timestamp>[_n]; safe when several jobs start in the same second."""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(config.guard_not_data_dir(os.path.join(results_dir, approach)), exist_ok=True)
    for n in range(1000):
        path = os.path.join(results_dir, approach, stamp if n == 0 else f"{stamp}_{n}")
        try:
            os.mkdir(path)              # atomic: exactly one job gets each name
            return path
        except FileExistsError:
            continue
    raise RuntimeError(f"no free run folder name under {os.path.join(results_dir, approach)}")


def _json(path, obj):
    """JSON with numpy scalars as plain numbers (anything else unknown as text)."""
    with open(path, "w") as fh:
        json.dump(obj, fh, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o))


def run_one(module, params, instance, workdir=None):
    """Solve and score one instance; never raises (a failure becomes a 'failed' record). The standard validator's files go to
    workdir/ta if workdir is given."""
    record = {"instance": instance.name, "status": "ok", "error": None}
    t0 = time.time()
    try:
        solution = module.solve(instance, copy.deepcopy(params))
        record["runtime_s"] = round(time.time() - t0, 3)
        validate_table(solution.timetable)
        if workdir:                     # saved before scoring, so a failure there cannot lose the timetable
            solution.timetable.to_csv(os.path.join(workdir, "solution.csv"), index=False)
    except approaches.NotApplicable as err:
        record.update(status="n/a", runtime_s=0.0, error=str(err))
        return record, None
    except Exception as err:            # one approach failing on one instance must not stop the run
        details = dict(getattr(err, "details", None) or {})
        record.update(status="failed", runtime_s=round(time.time() - t0, 3), error=f"{type(err).__name__}: {err}",
                      traceback=traceback.format_exc(), failure=details,
                      failure_reason=failure.describe(details, f"{type(err).__name__}: {err}"))
        return record, None
    record["info"] = solution.info
    try:
        record["metrics"] = evaluate(instance, solution.timetable, solution.info,
                                     os.path.join(workdir, "ta") if workdir else None)
    except Exception as err:
        record.update(status="failed", error=f"evaluation failed: {type(err).__name__}: {err}",
                      traceback=traceback.format_exc())
        return record, solution
    try:                                    # explanatory metrics must never turn a good run into a failed one
        record["insights"] = insights.for_solution(instance, solution.timetable, solution.info)
    except Exception as err:
        record["insights_error"] = f"{type(err).__name__}: {err}"
        log.warning("insights failed: %s", record["insights_error"])
    return record, solution


def run(approach_names, instance_names, cfg, results_dir=None):
    """Run every approach on every instance under the same settings. Returns the list of run folders."""
    results_dir = results_dir or config.RESULTS_DIR
    settings = cfg["settings"]
    variants = cfg.get("approaches", {})
    resolved = {name: approaches.resolve(name, variants) for name in approach_names}   # fail early on a typo
    cache, built, run_dirs = {}, {}, []
    for name in instance_names:
        if name not in cfg.get("instances", {}):
            raise KeyError(f"unknown instance '{name}' (config has: {', '.join(cfg.get('instances', {}))})")
        built[name] = inst_mod.build(name, cfg["instances"][name], settings, cache)
    for name, (module, params) in resolved.items():
        run_dir = new_run_dir(results_dir, name)
        run_dirs.append(run_dir)
        handler = logging.FileHandler(os.path.join(run_dir, "run.log"))
        handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
        logging.getLogger().addHandler(handler)
        try:
            _json(os.path.join(run_dir, "config.json"),
                  {"approach": name, "module": module.__name__,
                   "module_sha256": hashlib.sha256(open(module.__file__, "rb").read()).hexdigest(),
                   "params": params, "settings": asdict(settings),
                   "instances": {n: cfg["instances"][n] for n in instance_names}, "git": git_state(),
                   "started": time.strftime("%Y-%m-%d %H:%M:%S")})
            summary = []
            for inst_name, instance in built.items():
                log.info("%s on %s ...", name, inst_name)
                out = os.path.join(run_dir, inst_name)
                os.makedirs(out)
                record, solution = run_one(module, params, instance, out)
                if record.get("traceback"):
                    with open(os.path.join(out, "error.txt"), "w") as fh:
                        fh.write(record.pop("traceback"))
                record.update(approach=name, run=os.path.basename(run_dir))
                _json(os.path.join(out, "metrics.json"), record)
                summary.append(record)
                log.info("%s", one_line(record))
            _json(os.path.join(run_dir, "summary.json"), summary)
        finally:
            logging.getLogger().removeHandler(handler)
            handler.close()
    return run_dirs


def one_line(record):
    """Count-only summary of one record."""
    head = f"{record['approach']} / {record['instance']}: {record['status']} in {record['runtime_s']:.1f} s"
    if record["status"] != "ok":
        return f"{head} -- {record['error'][:200]}"
    m = record["metrics"]
    return (f"{head}; objective {m['objective']:,.0f}; {'FEASIBLE' if m['feasible'] else 'NOT feasible'} "
            f"({m['violations']} violations, {m['trains_scheduled']}/{m['trains_expected']} trains; standard checks: "
            f"{m['ta_block_overlaps']} block / {m['ta_station_overlaps']} station overlaps)")


def load_config(path):
    """The experiment config with [settings] turned into SolverSettings."""
    with open(path, "rb") as fh:
        cfg = tomllib.load(fh)
    try:
        cfg["settings"] = SolverSettings(**cfg.get("settings", {}))
    except TypeError as err:
        raise SystemExit(f"{path}: bad [settings]: {err}") from err
    cfg.setdefault("run", {})
    cfg.setdefault("suites", {})
    for suite, names in cfg["suites"].items():
        unknown = [n for n in names if n not in cfg.get("approaches", {})]
        if unknown:
            raise SystemExit(f"{path}: suite '{suite}' names unknown variant(s) {unknown}")
    return cfg


def suite(cfg, name):
    """The variants of one [suites] entry."""
    if name not in cfg["suites"]:
        raise SystemExit(f"unknown suite '{name}' (config has: {', '.join(cfg['suites']) or '-'})")
    return list(cfg["suites"][name])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--approach", action="append", help="approach or variant name (repeatable)")
    parser.add_argument("--suite", action="append", help="every variant of a [suites] list of the config (repeatable)")
    parser.add_argument("--instance", action="append", help="instance name from the config (repeatable)")
    parser.add_argument("--config", default=config.DEFAULT_CONFIG)
    parser.add_argument("--results", default=config.RESULTS_DIR, help="where run folders are written")
    parser.add_argument("--time-limit", type=float, default=None, help="override [settings] time_limit (s per solve)")
    parser.add_argument("--list", action="store_true", help="list approaches, variants and instances, then stop")
    parser.add_argument("--verbose", action="store_true", help="debug log (contains train numbers: do not share)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    logging.getLogger("ortools").setLevel(logging.WARNING)
    cfg = load_config(args.config)
    if args.time_limit is not None:
        cfg["settings"].time_limit = args.time_limit
    if args.list:
        print("approach modules:", ", ".join(approaches.available()))
        print("variants:", ", ".join(cfg.get("approaches", {})) or "-")
        print("instances:", ", ".join(cfg.get("instances", {})) or "-")
        for name, members in cfg["suites"].items():
            print(f"suite {name}:", ", ".join(members))
        return []
    names = (args.approach or []) + [n for s in args.suite or [] for n in suite(cfg, s)]
    names = list(dict.fromkeys(names)) or cfg["run"].get("approaches") or []
    instances = args.instance or cfg["run"].get("instances") or []
    if not names or not instances:
        raise SystemExit("nothing to run: give --approach and --instance, or list them under [run] in the config")
    return run(names, instances, cfg, args.results)


if __name__ == "__main__":
    main()
