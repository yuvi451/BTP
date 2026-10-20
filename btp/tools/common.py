"""Helpers shared by the command-line tools: reading only the columns a tool needs, finding the latest result,
percentiles, timestamped report files that never overwrite each other."""
import glob
import os
import time

import numpy as np
import pandas as pd

from btp import config
from btp.problem.data import FILES, numeric_train_numbers, read_master
from btp.problem.timetable import read_table, station_rows


def data_path(key, data_dir=None):
    return os.path.join(data_dir or config.DATA_DIR, FILES[key])


def schedule_columns(columns, data_dir=None):
    """Only these columns of the schedule (faster than the whole file), train numbers made numeric."""
    cols = list(dict.fromkeys(["MAVTRAINNUMBER"] + list(columns)))
    return numeric_train_numbers(pd.read_csv(data_path("schedule", data_dir), low_memory=False, usecols=cols))


def master(data_dir=None):
    return read_master(data_path("master", data_dir))


def table(name, data_dir=None):
    return pd.read_csv(data_path(name, data_dir), low_memory=False)


def latest_solution(approach="directional", instance="*"):
    """The newest results/<approach…>/<run>/<instance>/solution.csv (approach names starting with `approach`)."""
    files = glob.glob(os.path.join(config.RESULTS_DIR, f"{approach}*", "*", instance, "solution.csv"))
    if not files:
        raise SystemExit(f"no results/{approach}*/<run>/{instance}/solution.csv found; pass --input")
    return max(files, key=os.path.getmtime)


def ours(path):
    """(whole table, station rows with a 'number' column) of a timetable file."""
    df = read_table(path)
    df["number"] = df["Train"].astype(str).str.split("_").str[0].astype(int)
    return df, station_rows(df)


def pct(x, qs=(1, 5, 25, 50, 75, 95, 99)):
    x = np.asarray(x, dtype=float)
    return "  ".join(f"p{q}={np.percentile(x, q):,.0f}" for q in qs) if len(x) else "(none)"


def report_path(name, ext="csv", folder=None):
    """A new file <folder>/<name>_<timestamp>.<ext> (never an existing one; folder defaults to output/reports)."""
    folder = config.guard_not_data_dir(folder or config.REPORTS_DIR)
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path, n = os.path.join(folder, f"{name}_{stamp}.{ext}"), 1
    while os.path.exists(path):
        path, n = os.path.join(folder, f"{name}_{stamp}_{n}.{ext}"), n + 1
    return path
