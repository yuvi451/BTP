"""Project folders. Defaults sit inside the project; each can be moved with an environment variable.

    BTP_DATA_DIR     the six CRIS CSVs (input, never written to)         default <project>/data
    BTP_OUTPUT_DIR   intermediate files: analysis tables, segments,       default <project>/output
                     resumable solver states, tool reports
    BTP_RESULTS_DIR  experiment runs and the leaderboard                  default <project>/results
"""
import os

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("BTP_DATA_DIR", os.path.join(PROJECT_DIR, "data"))
OUTPUT_DIR = os.environ.get("BTP_OUTPUT_DIR", os.path.join(PROJECT_DIR, "output"))
RESULTS_DIR = os.environ.get("BTP_RESULTS_DIR", os.path.join(PROJECT_DIR, "results"))

ANALYSIS_DIR = os.path.join(OUTPUT_DIR, "analysis")            # station tables (btp.tools.analyze)
DECOMPOSITION_DIR = os.path.join(OUTPUT_DIR, "decomposition")  # segments.csv (btp.tools.segments)
STATE_DIR = os.path.join(OUTPUT_DIR, "state")                  # resumable per-segment solver states
REPORTS_DIR = os.path.join(OUTPUT_DIR, "reports")              # per-train tables and validation reports
DEFAULT_CONFIG = os.path.join(PROJECT_DIR, "experiments", "config.toml")


def guard_not_data_dir(path):
    """Refuse to write into the data folder (an early script once overwrote the real schedule)."""
    if os.path.abspath(path).startswith(os.path.abspath(DATA_DIR) + os.sep) or \
            os.path.abspath(path) == os.path.abspath(DATA_DIR):
        raise SystemExit(f"Refusing to write into the data folder: {path}")
    return path
