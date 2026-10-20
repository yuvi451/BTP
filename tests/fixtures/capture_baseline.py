"""
Capture reference outputs of the ORIGINAL code (commit 723aa3e) on the synthetic data set, before any refactor.

    git worktree add /tmp/btp_orig 723aa3e
    python tests/fixtures/make_tiny_data.py
    python tests/fixtures/capture_baseline.py --code /tmp/btp_orig/code [--stub-dir DIR_WITH_gurobipy_STUB]

Every scenario runs in its own process (the original code keeps state in module globals and environment
variables), with PYTHONHASHSEED=0. For every CP-SAT solve the SHA-256 of the model proto is recorded together
with the status and objective, so a refactor can prove it builds the identical model. Tables are written as CSV,
printed summaries as text, under tests/fixtures/baseline/.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "tiny_data")
OUT = os.path.join(HERE, "baseline")
TARGET = 6          # distinct-train budget per segment for the tiny corridor

HOOK = r'''
import atexit, hashlib, json, os, sys
from ortools.sat.python import cp_model
_SOLVES = []
_orig = cp_model.CpSolver.Solve
def _solve(self, model, *a, **k):
    h = hashlib.sha256(str(model.Proto()).encode()).hexdigest()
    st = _orig(self, model, *a, **k)
    ok = st in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    _SOLVES.append({"model_sha256": h, "status": self.StatusName(st),
                    "objective": self.ObjectiveValue() if ok else None,
                    "bound": self.BestObjectiveBound() if ok else None})
    return st
cp_model.CpSolver.Solve = _solve
atexit.register(lambda: json.dump(_SOLVES, open(os.environ["BTP_SOLVES_OUT"], "w"), indent=1))
'''


def run(code_dir, env_extra, body, name, stub_dir, workdir):
    """Run `body` (python source) in code_dir with the hook installed; return (returncode, stdout)."""
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("BTP_"):
            del env[k]
    env.update({"PYTHONHASHSEED": "0", "BTP_DATA_DIR": DATA,
                "BTP_TEMP_DIR": os.path.join(workdir, "temp"), "BTP_RESULTS_DIR": os.path.join(workdir, "results"),
                "BTP_ANALYSIS_DIR": os.path.join(workdir, "analysis"),
                "BTP_DECOMPOSITION_DIR": os.path.join(workdir, "decomposition"),
                "BTP_SOLVES_OUT": os.path.join(OUT, f"{name}.solves.json")})
    env.update(env_extra)
    if stub_dir:
        env["PYTHONPATH"] = stub_dir
    proc = subprocess.run([sys.executable, "-c", HOOK + body], cwd=code_dir, env=env, capture_output=True, text=True)
    with open(os.path.join(workdir, f"{name}.log"), "w") as fh:
        fh.write(proc.stdout + proc.stderr)
    if os.path.exists(env["BTP_SOLVES_OUT"]) and json.load(open(env["BTP_SOLVES_OUT"])) == []:
        os.remove(env["BTP_SOLVES_OUT"])
    return proc.returncode, proc.stdout, proc.stderr


def newest(pattern):
    files = sorted(glob.glob(pattern), key=os.path.getmtime)
    return files[-1] if files else None


def summary_lines(stdout, keep):
    """Only the lines matching `keep` (regex), with file names / timestamps stripped."""
    out = []
    for line in stdout.splitlines():
        if re.search(keep, line):
            out.append(re.sub(r"_\d{8}_\d{6}", "_<ts>", line))
    return "\n".join(out) + "\n"


def to_csv(xlsx, name):
    pd.read_excel(xlsx).to_csv(os.path.join(OUT, f"{name}.csv"), index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True, help="the original code/ folder (commit 723aa3e)")
    ap.add_argument("--stub-dir", default=None, help="folder holding a stub gurobipy.py if gurobipy is missing")
    args = ap.parse_args()
    code = os.path.abspath(args.code)
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT)
    work = tempfile.mkdtemp(prefix="btp_baseline_")
    print("work dir:", work)

    def step(name, body, env=None, keep=None):
        wd = os.path.join(work, name)
        os.makedirs(wd)
        rc, out, err = run(code, env or {}, body, name, args.stub_dir, wd)
        print(f"{name}: exit {rc}")
        if rc != 0:
            print(err[-2000:])
        if keep:
            with open(os.path.join(OUT, f"{name}.stdout.txt"), "w") as fh:
                fh.write(summary_lines(out, keep))
        return wd, rc, out

    # ---- 1. original main(): whole corridor as one model, default cap (700) and cap 5
    for name, cap in (("original_main", None), ("original_main_cap5", "5")):
        wd, rc, _ = step(name, "import sequential_timetab_temporal_CP_SAT_latest as s\n"
                               "try:\n    s.main()\nexcept SystemExit:\n    pass\n",
                         env={"BTP_TRAIN_CAP": cap} if cap else None)
        to_csv(newest(os.path.join(wd, "results", "segment_98765_*.xlsx")), name)

    # ---- 2. Filtering / Data_Preparation / MIP_Heuristic internals on the corridor slice
    dump = r'''
import json, os, numpy as np, pandas as pd
from config import *
from filtering_trains import Filtering
from data_preprocessing import Data_Preparation
from analyze_data import stations_for_route
import incremental_heuristic_decomposition_CP_SAT_latest as ihd
sched = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False)
stations = stations_for_route(sched, "HWH-CSMT")
os.makedirs(TEMP_DIR, exist_ok=True)
path = os.path.join(TEMP_DIR, "slice.csv")
sched[sched["MAVSTTNCODE"].isin(stations)].to_csv(path)
def conv(o):
    if isinstance(o, dict):
        return {str(k): conv(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [conv(v) for v in o]
    if hasattr(o, "tolist") and not isinstance(o, str):
        return conv(o.tolist())
    if isinstance(o, (np.floating, float)):
        return None if o != o else float(o)
    return o
f = Filtering([], TRAIN_MASTER_PATH, path)
out = {"filtering": {k: conv(getattr(f, k)) for k in ("final_train_list", "daywise_train_list", "days",
       "day_Entry_time", "Entry_time", "travel_time", "daywise_list")}}
trains = [(t, 0) for t, _ in f.final_train_list]
dp = Data_Preparation(trains, path, STATION_LINE_PATH, LINE_CONNECTIONS_PATH, BLOCK_SECTION_PATH, TRAIN_MASTER_PATH,
                      BLOCK_SECTION_LINE_PATH)
out["data_preparation"] = {k: conv(getattr(dp, k)) for k in ("list_of_trains", "route", "block_route", "starting_time",
       "stopping_time", "stopping_time_new", "block_length", "min_travel_time", "super_block_section", "valid",
       "valid_lines", "day_movement")}
m = ihd.MIP_Heuristic(trains, [], {"Entry_Timings": {}}, trains, None, path, STATION_LINE_PATH, LINE_CONNECTIONS_PATH,
                      BLOCK_SECTION_PATH, TRAIN_MASTER_PATH, BLOCK_SECTION_LINE_PATH, None, [], "98765", 600)
out["valid_connections"] = {f"{a}|{b}": conv(v) for (a, b), v in m.valid_connections.items()}
json.dump(out, open(os.environ["DUMP_OUT"], "w"), indent=1, sort_keys=True)
'''
    for name, fix in (("internals", None), ("internals_fix_valid_lines", "1")):
        env = {"DUMP_OUT": os.path.join(OUT, f"{name}.json")}
        if fix:
            env["BTP_FIX_VALID_LINES"] = fix
        step(name, dump, env=env)

    # ---- 3. analysis tables and segments
    wd, _, _ = step("analysis", "import sys, runpy\nsys.argv=['analyze_data.py']\n"
                                "runpy.run_path('analyze_data.py', run_name='__main__')\n"
                                "sys.argv=['analyze_data.py','--route','HWH-CSMT']\n"
                                "runpy.run_path('analyze_data.py', run_name='__main__')\n",
                    keep=r"Stations:|Single-track|Likely-junction|Route length")
    for f in sorted(glob.glob(os.path.join(wd, "analysis", "*.csv"))):
        shutil.copy(f, os.path.join(OUT, "analysis_" + os.path.basename(f)))
    ana = os.path.join(wd, "analysis")
    wd, _, _ = step("segments", "import sys, runpy\nsys.argv=['rmcp_decomposition.py','--complexity-metric','trains',"
                                f"'--target','{TARGET}','--station-stats','{ana}/station_stats_all.csv','--edges',"
                                f"'{ana}/edges_all.csv','--station-trains','{ana}/station_trains_all.csv']\n"
                                "runpy.run_path('rmcp_decomposition.py', run_name='__main__')\n",
                    keep=r"Trunk endpoints|segments produced|added")
    shutil.copy(os.path.join(wd, "decomposition", "segments.csv"), os.path.join(OUT, "segments.csv"))
    shutil.copy(os.path.join(wd, "decomposition", "segment_summary.csv"), os.path.join(OUT, "segment_summary.csv"))
    segs = os.path.join(OUT, "segments.csv")
    n_seg = pd.read_csv(segs)["segment_index"].nunique()
    end = n_seg - 1
    print("segments:", n_seg)

    # ---- 4. assignment and lookahead domains over the whole range
    body = rf'''
import json, os, pandas as pd
import run_directional_pipeline as rdp
from config import TRAIN_SCHEDULE_PATH
from line_lookahead import build_line_domains
sched = pd.read_csv(TRAIN_SCHEDULE_PATH, low_memory=False)
seg = pd.read_csv(r"{segs}").sort_values("segment_index", kind="stable")
orig = seg.groupby("segment_index")["station"].apply(list).to_list()
ext = rdp.extend_segments(orig)
ia, ib, fa, nf, nb = rdp.build_assignment(sched, orig, ext, 0, {end})
stations = {{s for k in range(0, {end} + 1) for s in ext[k]}}
dom, stats = build_line_domains(sched, stations)
length = rdp.load_block_lengths()
counters = rdp.chunk_counters(sched, stations, length)
json.dump({{"extended": ext, "include_a": {{str(k): v for k, v in ia.items()}},
           "include_b": {{str(k): v for k, v in ib.items()}}, "fixed_a": {{str(k): v for k, v in fa.items()}},
           "n_fwd": nf, "n_bwd": nb,
           "blockless": {{p: {{str(k): sorted(v) for k, v in d.items()}} for p, d in rdp.BLOCKLESS.items()}},
           "domains": {{str(t): {{n: [sorted(int(x) for x in v[0]), v[1], v[2]] for n, v in d.items()}} for t, d in dom.items()}},
           "domain_stats": stats,
           "counters": {{str(t): [b, s] for t, (b, s) in counters.items()}}}},
          open(os.environ["DUMP_OUT"], "w"), indent=1, sort_keys=True)
'''
    step("assignment", body, env={"DUMP_OUT": os.path.join(OUT, "assignment.json")})

    # ---- 5. approaches
    mono = "import sys, runpy\nsys.argv=['run_monolithic_stretch.py','--segments',r'%s','--end-segment','%d']\n" \
           "runpy.run_path('run_monolithic_stretch.py', run_name='__main__')\n" % (segs, end)
    wd, rc, _ = step("monolithic", mono, keep=r"Monolithic stretch")
    to_csv(newest(os.path.join(wd, "results", "monolithic_*.xlsx")), "monolithic")
    mono_xlsx = newest(os.path.join(wd, "results", "monolithic_*.xlsx"))

    chain = r'''
import json, os, sys
import run_rmcp_pipeline as rr
results = []
_t = rr.timetabling
def rec(*a, **k):
    r = _t(*a, **k)
    results.append(r)
    return r
rr.timetabling = rec
err = None
try:
    rr.main_rmcp(r"%s", 600, 0, None)
except Exception as e:
    err = f"{type(e).__name__}: {str(e)[:200]}"
json.dump({"results": results, "error": err}, open(os.environ["DUMP_OUT"], "w"), indent=1, sort_keys=True)
''' % segs
    step("one_way_chain", chain, env={"DUMP_OUT": os.path.join(OUT, "one_way_chain.json")})

    directional_variants = {
        "directional": ({}, []),
        "directional_no_lookahead": ({}, ["--no-lookahead"]),
        "directional_v2": ({"BTP_OBSTACLES": "1", "BTP_FIX_VALID_LINES": "1"}, []),
    }
    dir_xlsx = None
    for name, (env, extra) in directional_variants.items():
        argv = ["run_directional_pipeline.py", "--segments", segs, "--tag", name, "--end-segment", str(end)] + extra
        wd, rc, _ = step(name, f"import sys, runpy\nsys.argv={argv!r}\n"
                               "runpy.run_path('run_directional_pipeline.py', run_name='__main__')\n",
                         env=env, keep=r"Trains touching|Trains scheduled per segment|Handoff consistency|Combined table|"
                                       r"hole filling|block-less trains held|Merging|merged")
        x = newest(os.path.join(wd, "results", "directional_combined_*.xlsx"))
        to_csv(x, name)
        if name == "directional":
            dir_xlsx = x

    # ---- 6. checkers and analysis scripts on the directional result (and the monolithic one)
    for label, x in (("directional", dir_xlsx), ("monolithic", mono_xlsx)):
        body = ("import sys, runpy\n"
                f"sys.argv=['check_timetable.py','--input',r'{x}','--window','--calendar','both']\n"
                "runpy.run_path('check_timetable.py', run_name='__main__')\n"
                f"sys.argv=['check_rules.py','--input',r'{x}']\n"
                "runpy.run_path('check_rules.py', run_name='__main__')\n")
        step(f"checks_{label}", body, keep=r".")
    shutil.copy(dir_xlsx, os.path.join(work, "directional_combined_0_250_20000101_000000.xlsx"))
    res_env = {"BTP_RESULTS_DIR": work}
    for script, argv in (("compare_with_railway.py", ["--input", dir_xlsx]),
                         ("compare_anomalies.py", ["--input", dir_xlsx]),
                         ("check_both_timetables.py", []),
                         ("export_original_format.py", ["--input", dir_xlsx]),
                         ("compare_stretch.py", ["--decomposed", dir_xlsx, "--monolithic", mono_xlsx])):
        name = "tool_" + script[:-3]
        body = f"import sys, runpy\nsys.argv={[script] + argv!r}\nrunpy.run_path('{script}', run_name='__main__')\n"
        step(name, body, env=res_env, keep=r".")
    for f in glob.glob(os.path.join(work, "*_per_train_*.csv")) + glob.glob(os.path.join(work, "timetable_original_format_*.csv")):
        base = re.sub(r"_\d{8}_\d{6}", "", os.path.basename(f))
        shutil.copy(f, os.path.join(OUT, "tool_" + base))
    os.makedirs(os.path.join(work, "dec"), exist_ok=True)
    shutil.copy(segs, os.path.join(work, "dec", "segments.csv"))
    step("tool_diagnose_seam_pairs", "import sys, runpy\nsys.argv=['diagnose_seam_pairs.py','--pair','12261:0,12262:%d']\n"
                                     "runpy.run_path('diagnose_seam_pairs.py', run_name='__main__')\n" % end,
         env={"BTP_DECOMPOSITION_DIR": os.path.join(work, "dec")}, keep=r".")
    wd, _, _ = step("tool_validate_data", "import sys, runpy\nsys.argv=['validate_data.py']\n"
                                          "runpy.run_path('validate_data.py', run_name='__main__')\n"
                                          "sys.argv=['validate_data.py','--route','HWH-CSMT']\n"
                                          "runpy.run_path('validate_data.py', run_name='__main__')\n", keep=r".")
    for f in glob.glob(os.path.join(wd, "results", "data_validation_*_issues.csv")):
        base = re.sub(r"_\d{8}_\d{6}", "", os.path.basename(f))
        shutil.copy(f, os.path.join(OUT, "tool_" + base))
    print("baseline written to", OUT)


if __name__ == "__main__":
    main()
