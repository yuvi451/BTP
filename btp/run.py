"""Run approaches on instances and store the results (python -m btp.run).

    python -m btp.run --approach my_idea                 # on the instances listed in the config
    python -m btp.run --approach directional --instance hwh_0_19
    python -m btp.run --suite meeting --instance hwh_stretch_0_30   # every variant of a [suites] list
    python -m btp.run                                    # every approach and instance listed in [run]

Settings (time limit, seed, start window, ...) come from the config's [settings] and are the same for every
approach. Results go to results/<approach>/<timestamp>/ (see btp/pipeline/runner.py); then python -m btp.compare.
"""
import argparse
import logging
try:
    import tomllib
except ModuleNotFoundError:          # Python 3.10 (the lab image): the same parser as a package
    import tomli as tomllib

from btp import approaches, config
from btp.pipeline.runner import run
from btp.problem.solver import SolverSettings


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
