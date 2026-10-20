# Start here

This folder holds **everything** for our BTP on geographic decomposition of railway timetabling
(HWH–CSMT corridor): the code, the explanation, the maths, the history of every problem we hit,
and what is still open. It is written so you can follow it without having been in any
of the conversations that produced it.

## What we built, in one paragraph

The original code solves the whole corridor as one optimisation model, which does not finish for real
traffic. We cut the corridor into **251 segments** (2 to 3 stations each, about 100 different trains
each), solve them one after another with the **original model unchanged**, and hand each segment's
decisions to the next. The result is a **complete timetable for all 1,211 trains**, checked by a
separate program that does not use the solver.

## Reading order

| # | File | Read it for |
|---|---|---|
| 1 | `01_HOW_IT_WORKS.md` | The idea in plain words, the whole pipeline, and the code step by step |
| 2 | `02_MATHS.md` | The exact maths of the model and of the decomposition |
| 3 | `03_HISTORY_OF_PROBLEMS.md` | Every problem we hit (A to N): what the output showed, the cause, the fix |
| 4 | `04_RUNNING_THE_CODE.md` | How to set up and run it |
| 5 | `05_CODE_CHANGES.md` | Exactly what we changed in the four original files, and the files we added |
| 6 | `06_OPEN_ISSUES_AND_NEXT.md` | What is not done, and what we would do next |

## Folders

```
code/            the 16 programs (they must stay together in one folder)
data/            put the six CRIS CSVs here (empty as shipped)
output/          everything the code writes (created on first use)
original_code/   the four original files, for comparing against code/
reference/       PROGRESS_NOTES.md (the full running log), Code_Instructions.txt,
                 the 251-segment lists (before and after the junction fix)
results/         the finished timetable (one Excel file) and its checks
```

## Three things to know before you start

1. **No data is shipped in this folder.** Put the six CRIS CSVs in `data/`
   (`/Users/yuvraj/Downloads/BTP/data/`); every path is set in `code/config.py` (see `04_RUNNING_THE_CODE.md`). The files in `results/` are derived from the data (train numbers,
   station codes, times), so check that you may share them before passing them on.
2. **Keep `code/` flat** and run from inside it, because the files import each other by name.
3. **The laptop must not sleep during a long run.** It cost us about 11 hours. A stopped run can be
   resumed by repeating the same command.
