"""Print one `python -m btp.run` command per variant, to start each as its own job on a server.

    python scripts/job_list.py --instance hwh_corridor --suite meeting
    python scripts/job_list.py --instance hwh_corridor --suite meeting --slurm      # sbatch lines for the lab cluster
    python scripts/job_list.py --instance hwh_corridor --only m3 --prefix "sbatch --wrap="

--suite keeps the variants of a [suites] list, --only those whose name contains the text (both repeatable; neither =
every variant); --slurm prints one `sbatch ... scripts/slurm_job.sh` line per job instead; --prefix is put in front of
every command, which is then quoted. Variants are read from experiments/config.toml.
"""
import argparse
import os
import shlex
import sys
try:
    import tomllib
except ModuleNotFoundError:          # Python 3.10 (the lab image): the same parser as a package
    import tomli as tomllib

HERE = os.path.dirname(os.path.abspath(__file__))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--instance", action="append", required=True)
    parser.add_argument("--config", default=os.path.join(HERE, "..", "experiments", "config.toml"))
    parser.add_argument("--suite", action="append", help="keep the variants of this [suites] list")
    parser.add_argument("--only", action="append", help="keep variants whose name contains this text")
    parser.add_argument("--prefix", default="", help="put in front of each command (the command is then quoted)")
    parser.add_argument("--slurm", action="store_true", help="sbatch lines for scripts/slurm_job.sh")
    parser.add_argument("--python", default="python")
    args = parser.parse_args(argv)
    with open(args.config, "rb") as fh:
        cfg = tomllib.load(fh)
    unknown = [i for i in args.instance if i not in cfg.get("instances", {})]
    if unknown:
        sys.exit(f"unknown instance(s) {unknown}; config has {sorted(cfg.get('instances', {}))}")
    in_suites = {n for s in args.suite or [] for n in cfg.get("suites", {}).get(s, [])}
    for name in cfg.get("approaches", {}):
        if args.only and not any(text in name for text in args.only):
            continue
        if args.suite and name not in in_suites:
            continue
        for instance in args.instance:
            if args.slurm:
                print(f"sbatch --job-name={name}__{instance} "
                      f"--export=ALL,ARGS={shlex.quote(f'--approach {name} --instance {instance}')} scripts/slurm_job.sh")
                continue
            command = f"{args.python} -m btp.run --approach {name} --instance {instance}"
            print(f"{args.prefix}{shlex.quote(command)}" if args.prefix else command)


if __name__ == "__main__":
    main()
