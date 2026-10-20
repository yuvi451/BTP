import os
from datetime import datetime
import pandas as pd

#Folder where all result files get written (created automatically); set in config.py.
from config import RESULTS_DIR


def save_dataframe(df, label):
    """Save a DataFrame to the results folder with a unique, non-overwriting filename."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = os.path.join(RESULTS_DIR, f"{label}_{timestamp}.xlsx")
    df.to_excel(filepath, index=False)
    print(f"Saved results to {filepath}")
    return filepath


def save_timetable_dict(obj_dict, label):
    """Save a combined result dict (with 'Entry_Timings', 'Exit_Timings', 'Line_Assigned',
    each keyed as train -> node -> value) as one long-format table: one row per (train, node)."""
    if obj_dict is None:
        return None

    rows = []
    for train, entry_by_node in obj_dict['Entry_Timings'].items():
        exit_by_node = obj_dict['Exit_Timings'].get(train, {})
        line_by_node = obj_dict['Line_Assigned'].get(train, {})
        for node, entry_time in entry_by_node.items():
            rows.append({
                'Train': train,
                'Node': node,
                'Entry_Time': entry_time,
                'Exit_Time': exit_by_node.get(node),
                'Line_Assigned': line_by_node.get(node),
            })

    df = pd.DataFrame(rows, columns=['Train', 'Node', 'Entry_Time', 'Exit_Time', 'Line_Assigned'])
    return save_dataframe(df, label)
