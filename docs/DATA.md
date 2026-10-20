# The input data

Six CRIS CSVs, in `data/` (or wherever `BTP_DATA_DIR` points). **Confidential**: so is everything derived from
them (`output/`, `results/`, solution tables, per-train reports). All three folders are gitignored; the tools and
the pipeline log print counts only (`--verbose` adds per-train lines: do not share those logs). Nothing in the code
writes into the data folder (`btp.config.guard_not_data_dir`).

| File | Used for |
|---|---|
| `Train_Schedule_Visualisation_4.csv` | the working timetable (WTT): one row per (train, station) with the block to the next station (`MAVBLCKSCTN`), its combined section (`MAVCOABLCKSCTN`), times, run / stop times, flags |
| `Train_Master.csv` | running days (`MAVDAYSOFSRVC`), type, distance |
| `Station_Line.csv` | station lines; the model's line count is the number of distinct `MAVLINENUMB` |
| `Line_Connections_4.csv` | allowed (station line, block line) pairs |
| `Blocksctn.csv` | block length `MANINTRDIST`, line count `MANNUMBLINES`, signalling `MAVSGNLTYPE` |
| `Blocksctn_Line.csv` | per-line length (fallback block length), line numbering |

## How the files behave (measured on the data, aggregates only)

- Times are cumulative seconds from the start day (`MANWTTDAYOFRUN = MANWTTARVL // 86400 + 1` in every row).
- The WTT run equals `MANRUNTIME + MANACCTIME + MANDECTIME + MANTRFCALWC + MANENGGALWC + MANCONSTRAINTTIME` in
  all but 15 rows, and the dwell equals `MANSTPGTIME` in every row.
- A station line's **number** is `Station_Line.MANSEQNUMB` (what `Line_Connections.MANSTTNLINENUMB` uses, 100 %);
  `MAVLINENUMB` is its **name** (37 % contain letters).
- A block line's **number** is `Blocksctn_Line.MANSEQNUMB` (what `MANBSLINENUMB` uses, 99.7 %).
- The schedule books lines by **name**: `MAVSTTNLINE` against the station (97.4 % resolve), `MAVBLCKSCTNLINE`
  against the **super block** `MAVCOABLCKSCTN` (98.9 % resolve; only 7 % of rows are booked).
- Some blocks (AKT-KPNA, KPNA-NIA, R-WRC, JRMG-KTSH, …) have `MANNUMBLINES = 0` and no rows of their own in
  `Blocksctn_Line` or `Line_Connections`. The model does not use the block's own value: it takes the parent from
  the schedule's `MAVCOABLCKSCTN` and N and the connection pairs from that parent.

## Handled on reading (`btp/problem/data.py`)

- **Non-numeric train numbers** in the schedule (104 in the all-India file): their rows are dropped and the column
  becomes integer. The model's filter drops such trains anyway; without this, a text column made it drop all.
- **`Train_Master.csv` not valid UTF-8**: undecodable bytes are replaced; its train column is always text.
- Times that are whole numbers but stored as floats (one blank cell in a column does that) become integers; a
  blank or fractional minimum time is an error naming the column.

## Which trains a model keeps (`btp/problem/filtering.py`)

A train is scheduled if `Train_Master` has readable running days for it, its number does not start with 3, 4 or
9, it is at most 99999, and it does not visit a station of the slice twice. Each run is labelled `<number>_0`:
a weekly pattern that the model repeats on every weekday the train runs (`Entry + weekday × 86400`).

## What is in `data/` now

Since 18 Oct `data/` holds the partner's **all-India dump**: 751,704 schedule rows, 10,005 trains, 9,012 stations;
`Line_Connections_4.csv` has 97,922 rows and 7 columns (with `MACRECVSENDFLAG`). The documented results (1,211
trains, the 15 Oct and 20 Oct timetables in `results/`) came from **our corridor extract** (99,611 connection
rows, 5 columns), which is not in the folder. On the current file the corridor of
`reference/segments_251_current.csv` has 1,556 trains touching it, of which 937 pass the filter.

Differences the partner should know about (from the 20 Oct README, `reference/partner_drop_20-10/`):
- in the full dump KPNA-NIA and NIA-KPNA have two parents (AKT-NIA / IBH4-NIA and NIA-AKT / NIA-IBH4); the IBH4
  ones are not in Blocksctn; our extract has one parent each — which parent a code picks matters;
- per-block train counts are close but not equal (e.g. R-SRWN 157 against 166); the counting rule (distinct
  trains or runs, which train set) has to be agreed.

`python -m btp.tools.validate_data [--route HWH-CSMT]` re-checks any data file against itself (every problem one
row, with its reason, in `output/reports/`).
