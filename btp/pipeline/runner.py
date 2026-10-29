"""Run approaches on instances under identical settings, score them, and store everything.

results/<approach>/<timestamp>/
    config.json                 approach, module, parameters, shared settings, instance definitions, git commit
    run.log                     count-only log of the run
    summary.json                one entry per instance (status, runtime, metrics)
    <instance>/solution.csv     the timetable (data-derived: results/ is gitignored)
    <instance>/metrics.json     status, runtime, the approach's own info, independent metrics
    <instance>/ta/              the TA's checks: MIP_Output_BTP.xlsx (his input layout), the week table, his listings
    <instance>/error.txt        traceback, if the approach failed on this instance
"""
import copy
import hashlib
import json
import logging
import os
import subprocess
import time
import traceback
from dataclasses import asdict

from btp import approaches, config
from btp.pipeline import instances as inst_mod
from btp.pipeline.metrics import evaluate, validate_table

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
    """Solve and score one instance; never raises (a failure becomes a 'failed' record). The TA's files go to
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
        record.update(status="failed", runtime_s=round(time.time() - t0, 3), error=f"{type(err).__name__}: {err}",
                      traceback=traceback.format_exc())
        return record, None
    record["info"] = solution.info
    try:
        record["metrics"] = evaluate(instance, solution.timetable, solution.info,
                                     os.path.join(workdir, "ta") if workdir else None)
    except Exception as err:
        record.update(status="failed", error=f"evaluation failed: {type(err).__name__}: {err}",
                      traceback=traceback.format_exc())
    return record, solution


def run(approach_names, instance_names, cfg, results_dir=None):
    """Run every approach on every instance. Returns the list of run folders."""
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
            f"({m['violations']} violations, {m['trains_scheduled']}/{m['trains_expected']} trains; TA checks: "
            f"{m['ta_block_overlaps']} block / {m['ta_station_overlaps']} station overlaps)")
