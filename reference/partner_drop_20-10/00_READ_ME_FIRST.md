# Update since the 15 Oct folder (btp-15-10)

Everything in the 15 Oct folder is still valid except the points below. Nothing there was edited; drop the two files
in `code_changed/` over the ones in your `code/` folder, and add the scripts in `code_new/`.

## 1. What changed in the results

The 24 resource conflicts of the 15 Oct result are gone.

| | 15 Oct result | 20 Oct result (`results/directional_combined_0_250_20261020_231110.xlsx`) |
|---|---|---|
| overlaps | 14 | 0 |
| zero-length conflicts | 10 | 0 |
| continuity breaks | 0 | 0 |
| dwell / running / connection violations | 0 / 0 / 0 | 0 / 0 / 0 |
| trains scheduled | 1,211 | 1,211 |

`results/check_timetable_output.txt` and `results/check_rules_output.txt` are the full checker outputs.
`results/full_v2_run.log` is the log of the run (502 segment solves, 3 merges: 231-232, 213-214, 102-103).
Total journey time went from 16,454,166 s to 16,258,757 s (-1.19%). We have not explained this yet; the hard segments got a
90-minute solver limit this time instead of 30 minutes, which is the likely reason. Do not quote it as an effect of the fixes.

## 2. The two causes and the two fixes (both are switches, off by default)

**A. Line-numbering gap (22 of the 24 conflicts), `data_preprocessing.py`, switch `BTP_FIX_VALID_LINES=1`.**
The no-overlap rule (`add_constraints`, constraint 4) is built only for the lines in `valid_lines[node]`, which the original
code fills with 1..N: N = `MANNUMBLINES` (Blocksctn) for a block, and the number of distinct `MAVLINENUMB` in Station_Line for a station.
The solver can choose any line that appears in a Line_Connections pair, so a line above N had no no-overlap rule.
Example: block SLOR-TGP has N = 2 but Line_Connections has the rows (SLOR, station line 1, SLOR-TGP, block line 3) and
(TGP, station line 4, SLOR-TGP, block line 3). Station TGP has lines numbered 2, 3, 4: the count is 3, so valid_lines is [1, 2, 3] and line 4 is left out.
The fix keeps the old list and adds every line that appears in a connection pair for that node.

**B. Segment seam (2 of the 24: BSL line 11, KGP line 7), `run_directional_pipeline.py`, switch `BTP_OBSTACLES=1`.**
The "block-less" rule drops a train from a segment when it touches the segment only at the pin station and owns no block there.
That also hides the train from the segment's no-overlap check, so the later-solved segment could move another train onto it.
The fix keeps such a train in the model as a fixed obstacle (its values come from the segment that already decided it).
It is not rescheduled, so the BIA problem the rule was written for does not come back (tested on segments 88-100).

Run with both switches (same command as before, new tag):
```
set BTP_FIX_VALID_LINES=1
set BTP_OBSTACLES=1
set BTP_SOLVER_TIME=5400
python run_directional_pipeline.py --start-segment 0 --end-segment 250 --tag full_v2
```
Without the switches the code behaves exactly as in the 15 Oct folder.

## 3. New scripts (`code_new/`, all print counts only)
- `compare_with_railway.py`, `compare_anomalies.py`: compare our timetable with the railway's working timetable.
- `check_both_timetables.py`: tests both timetables against the model's own rules.
- `export_original_format.py`: writes our result in the railway's file layout.
- `diagnose_seam_pairs.py`: yes/no check of segment membership for the seam conflicts.

## 4. Things we saw in the data that may explain differences with your results
- Blocks such as AKT-KPNA, KPNA-NIA, R-WRC, JRMG-KTSH have `MANNUMBLINES = 0` and no rows of their own in Blocksctn_Line or Line_Connections,
  in your files and ours. The model does not use the block's own value: `data_preprocessing.py` (line 184) takes the parent block from the
  schedule file's `MAVCOABLCKSCTN` column, and takes N and the connection pairs from that parent (N = 2, 3 or 4 for these 24 blocks).
  If your code uses the block's own N, these blocks have no lines there.
- In your full dump KPNA-NIA and NIA-KPNA have two parents (AKT-NIA / IBH4-NIA and NIA-AKT / NIA-IBH4). The IBH4 ones are not in your Blocksctn.
  In our corridor extract there is only one parent each. Which parent your code picks matters.
- Your `Line_Connections_4.csv` has 97,922 rows and 7 columns (it has `MACRECVSENDFLAG`); ours has 99,611 rows and 5 columns.
  We do not know why ours has more rows.
- Your per-block train counts are close to ours but not equal (for example R-SRWN 157 against 166). AKT-KPNA is 4 in your table and 105 in our schedule.
  Please tell us how you count (distinct trains or runs, which train set).

## 5. Not done yet
- Railway-format and slim files from the new result (the old ones are from the 15 Oct result).
- A one-piece solve of a stretch containing SLOR, TGP and SNI, to confirm the original model shows the same clashes.
