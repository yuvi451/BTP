"""The timetable as data: the solver's result dict, the long table every approach returns, and the objective.

Result dict (what one solve returns, what segments hand to each other):
    {'Entry_Timings': {run: {node: s}}, 'Exit_Timings': {...}, 'Line_Assigned': {...}}
Table (what approaches return and the pipeline checks): one row per (run, node) with
    Train ('<number>_0'), Node (station 'BSL' or block 'BSL-BDI'), Entry_Time, Exit_Time, Line_Assigned
"""
import os

import pandas as pd

from btp.problem.rules import is_block, train_number

KEYS = ("Entry_Timings", "Exit_Timings", "Line_Assigned")
COLUMNS = ["Train", "Node", "Entry_Time", "Exit_Time", "Line_Assigned"]


def empty_result():
    return {key: {} for key in KEYS}


def result_to_frame(result):
    """Long table (COLUMNS) of a result dict; runs and nodes in dict order."""
    rows = []
    for train, entries in result["Entry_Timings"].items():
        exits = result["Exit_Timings"].get(train, {})
        lines = result["Line_Assigned"].get(train, {})
        for node, entry in entries.items():
            rows.append((train, node, entry, exits.get(node), lines.get(node)))
    return pd.DataFrame(rows, columns=COLUMNS)


def frame_to_result(df):
    """Inverse of result_to_frame (the first row wins for a repeated (train, node))."""
    result = empty_result()
    for train, node, entry, exit_, line in df[COLUMNS].itertuples(index=False):
        train = str(train)
        if node in result["Entry_Timings"].get(train, {}):
            continue
        result["Entry_Timings"].setdefault(train, {})[node] = int(entry)
        result["Exit_Timings"].setdefault(train, {})[node] = int(exit_)
        result["Line_Assigned"].setdefault(train, {})[node] = int(line)
    return result


def subset(result, keep):
    """The runs of `result` whose train number satisfies keep(number)."""
    return {key: {t: v for t, v in result[key].items() if keep(train_number(t))} for key in result}


def journeys(df):
    """run -> journey time (last entry - first entry, nodes ordered by (entry, exit)); duplicate rows dropped."""
    df = df.drop_duplicates(["Train", "Node"], keep="first")
    df = df.sort_values(["Train", "Entry_Time", "Exit_Time"], kind="stable")
    g = df.groupby("Train", sort=False)["Entry_Time"]
    return (g.last() - g.first()).astype(float).to_dict()


def objective(df):
    """The solver's objective recomputed from a table: total journey time in seconds."""
    return float(sum(journeys(df).values()))


def read_table(path):
    """A timetable from .xlsx or .csv, with Train and Node as text."""
    df = pd.read_excel(path) if path.endswith((".xlsx", ".xls")) else pd.read_csv(path)
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"{os.path.basename(path)} is missing columns {missing}")
    df["Train"] = df["Train"].astype(str)
    df["Node"] = df["Node"].astype(str)
    return df


def station_rows(df):
    """Rows at stations only, one per (train number, station), with a 'number' column."""
    df = df.copy()
    df["number"] = df["Train"].map(train_number)
    return df[~df["Node"].map(is_block)].drop_duplicates(["number", "Node"]).copy()
