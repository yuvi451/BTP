import os

#Every path the code uses is defined here. Defaults are folders inside the project:
#   <project>/data/      the six input CSVs (put your data files here)
#   <project>/output/    everything the code writes (temp, analysis, decomposition, results)
#where <project> is the folder that holds code/ (on this Mac: /Users/yuvraj/Downloads/BTP).
#Any of them can be moved by setting the environment variable named next to it, e.g. in Terminal:
#   export BTP_DATA_DIR="/Users/yuvraj/RailwayData"
#(add the line to ~/.zshrc to make it permanent, then open a new Terminal window).
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIR = os.path.join(PROJECT_DIR, "output")

DATA_DIR = os.environ.get("BTP_DATA_DIR", os.path.join(PROJECT_DIR, "data"))

TRAIN_SCHEDULE_PATH = os.path.join(DATA_DIR, "Train_Schedule_Visualisation_4.csv")
TRAIN_MASTER_PATH = os.path.join(DATA_DIR, "Train_Master.csv")
STATION_LINE_PATH = os.path.join(DATA_DIR, "Station_Line.csv")
LINE_CONNECTIONS_PATH = os.path.join(DATA_DIR, "Line_Connections_4.csv")
BLOCK_SECTION_PATH = os.path.join(DATA_DIR, "Blocksctn.csv")
BLOCK_SECTION_LINE_PATH = os.path.join(DATA_DIR, "Blocksctn_Line.csv")

#Per-segment schedule slices (they contain real data rows too).
TEMP_DIR = os.environ.get("BTP_TEMP_DIR", os.path.join(OUTPUT_DIR, "temp"))
#Solved timetables, saved segment states, checker and validation reports.
RESULTS_DIR = os.environ.get("BTP_RESULTS_DIR", os.path.join(OUTPUT_DIR, "results"))
#Station tables written by analyze_data.py.
ANALYSIS_DIR = os.environ.get("BTP_ANALYSIS_DIR", os.path.join(OUTPUT_DIR, "analysis"))
#segments.csv written by rmcp_decomposition.py.
DECOMPOSITION_DIR = os.environ.get("BTP_DECOMPOSITION_DIR", os.path.join(OUTPUT_DIR, "decomposition"))
