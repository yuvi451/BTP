"""Read the six CRIS CSVs once per instance.

Two properties of the real files are handled here, once, instead of crashing (or silently dropping every train)
deeper down:
  * the schedule's train column may hold non-numeric ids (the all-India file does). Rows of such trains are
    dropped and the column becomes integer, which is what every other part of the code assumes. (The original
    filter dropped those trains anyway; with a text column it dropped all of them.)
  * Train_Master may not be valid UTF-8; undecodable bytes are replaced. Its train column is always text,
    because the model looks trains up there by str(number).
"""
import logging
import os
from dataclasses import dataclass

import pandas as pd

log = logging.getLogger(__name__)

FILES = {
    "schedule": "Train_Schedule_Visualisation_4.csv",
    "master": "Train_Master.csv",
    "station_lines": "Station_Line.csv",
    "connections": "Line_Connections_4.csv",
    "blocks": "Blocksctn.csv",
    "block_lines": "Blocksctn_Line.csv",
}


@dataclass
class ProblemData:
    """The six input tables of one data folder, loaded once and shared read-only by everything else."""
    directory: str
    schedule: pd.DataFrame
    master: pd.DataFrame
    station_lines: pd.DataFrame
    connections: pd.DataFrame
    blocks: pd.DataFrame
    block_lines: pd.DataFrame

    @classmethod
    def load(cls, directory):
        """Read every file in `directory`; raises FileNotFoundError naming the missing files."""
        missing = [name for name in FILES.values() if not os.path.exists(os.path.join(directory, name))]
        if missing:
            raise FileNotFoundError(f"{directory} is missing {missing} (expected the six CRIS files {list(FILES.values())})")
        path = {key: os.path.join(directory, name) for key, name in FILES.items()}
        return cls(directory=directory,
                   schedule=read_schedule(path["schedule"]),
                   master=read_master(path["master"]),
                   station_lines=pd.read_csv(path["station_lines"], low_memory=False),
                   connections=pd.read_csv(path["connections"], low_memory=False),
                   blocks=pd.read_csv(path["blocks"], low_memory=False),
                   block_lines=pd.read_csv(path["block_lines"], low_memory=False))


def read_schedule(path):
    """The working timetable with an integer MAVTRAINNUMBER column (rows of non-numeric trains dropped)."""
    df = pd.read_csv(path, low_memory=False)
    return numeric_train_numbers(df)


def numeric_train_numbers(df):
    """Return df with MAVTRAINNUMBER as int64; rows whose train id is not a whole number are dropped (counted)."""
    col = df["MAVTRAINNUMBER"]
    if pd.api.types.is_integer_dtype(col):
        return df
    numbers = pd.to_numeric(col, errors="coerce")
    keep = numbers.notna() & (numbers == numbers.round())
    dropped = int((~keep).sum())
    if dropped:
        log.info("schedule: %d rows of %d non-numeric trains dropped", dropped, col[~keep].nunique())
    df = df[keep].copy()
    df["MAVTRAINNUMBER"] = numbers[keep].astype("int64")
    return df


def read_master(path):
    """Train_Master with MAVTRAINNUMBER as text; undecodable bytes replaced."""
    return pd.read_csv(path, low_memory=False, encoding_errors="replace",
                       dtype={"MAVTRAINNUMBER": str, "MAVDAYSOFSRVC": str})
