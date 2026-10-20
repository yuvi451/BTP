# Progress log

Resume rule: read this file, `docs/REFACTOR_PLAN.md` and `git log` before continuing.
Environment: `.venv/` (Python 3.14, ortools 9.15, pandas 3.0). Run tests with `.venv/bin/python -m pytest -q`.
Never open `data/`, `output/` or `results/` contents; real-data scripts must print counts only.

| Step | What changed | Tests | Notes |
|---|---|---|---|
| 0 | `git init` in `~/Downloads/BTP` (it was only inside an accidental home-directory repo); original state committed `17db285`; 20 Oct partner drop applied `723aa3e`; branch `refactor/research-pipeline`; `data/ output/ results/ .venv/` gitignored | – | `data/` now holds the partner's all-India dump (text train numbers, non-UTF-8 master): the original code cannot run on it |
| 1 | `docs/UNDERSTANDING.md` | – | |
| 2 | `docs/REFACTOR_PLAN.md` | – | |
