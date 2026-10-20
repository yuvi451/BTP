"""Independent rule checker for a timetable: dwell, running time with the allowance rule, line connections
(counts only; rows go to a CSV beside the input). Rules are re-derived from the raw CSVs, not from the model.

Usage: python -m btp.tools.check_rules --input TIMETABLE
"""
import argparse
import os

import pandas as pd

from btp.problem.checks import RuleTables, check_rules
from btp.problem.rules import train_number
from btp.problem.timetable import read_table
from btp.tools import common

SCHEDULE_COLUMNS = ["MAVSTTNCODE", "MAVBLCKSCTN", "MAVCOABLCKSCTN", "MANRUNTIME", "MANCSTPGTIME", "MACRVSLSTTN",
                    "MACCREWCHNG", "MACLOCOCHANGE"]


def rule_tables(trains, data_dir=None):
    return RuleTables(common.schedule_columns(SCHEDULE_COLUMNS, data_dir), common.table("connections", data_dir),
                      common.table("blocks", data_dir), common.table("block_lines", data_dir), trains)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True)
    parser.add_argument("--data", default=None, help="data folder (default: BTP_DATA_DIR / data/)")
    args = parser.parse_args(argv)
    df = read_table(args.input)
    trains = {train_number(t) for t in df.dropna(subset=["Line_Assigned"])["Train"].unique()}
    r = check_rules(df, rule_tables(trains, args.data))
    print(f"Rows: {r['rows']}   runs: {r['runs']}   distinct trains: {r['trains']}")
    print(f"[A] dwell:       {r['station_visits']} station visits tested, {r['no_halt']} without a schedule entry; "
          f"VIOLATIONS: {r['dwell']}")
    print(f"[B] running:     {r['blocks']} blocks tested, {r['no_runtime']} without a run time; VIOLATIONS: {r['running']}")
    print(f"[C] connections: {r['pairs']} node pairs tested, {r['no_rule']} with no rule found; VIOLATIONS: {r['connection']}")
    if r["connection_model_fallback"]:
        print(f"    of the pairs that fail the physical reading, "
              f"{r['connection_model_fallback'] - r['connection_fallback_still_bad']} are accepted by the original "
              f"model's convention (no direct Line_Connections rule: it keeps the first station's pairs unflipped) and "
              f"are NOT counted as violations above; {r['connection_fallback_still_bad']} fail both readings")
    if r["violation_rows"]:
        stem = os.path.splitext(os.path.basename(args.input))[0]
        out = os.path.join(os.path.dirname(os.path.abspath(args.input)), f"rules_{stem}_violations.csv")
        pd.DataFrame(r["violation_rows"]).to_csv(out, index=False)
        print(f"    violation rows written beside the input ({os.path.basename(out)})")
    print("\nVERDICT:", "rules OK" if r["violations"] == 0 else f"{r['violations']} rule violation(s)")
    return r


if __name__ == "__main__":
    main()
