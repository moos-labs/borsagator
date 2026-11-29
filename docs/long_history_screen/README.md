# Arm 1 long-history screen run (INS-IMPROVE-166), descriptive only

Command: `python3 benchmarks/screen_band_models.py --history <staged dir> --json arm1_screen_2000reps.json` (default 2000 bootstrap reps, no script change).
Data: ohlcv/yahoo on the archive branch (37 CSVs read here; the store has no Open column). The staged copy has Open = previous close (first bar Open = Close), because the script's loader drops bars without a positive Open. Only gk60 uses Open (exploratory arm); park60, s60, s20, ewma94 and blend2060 do not.
Screen end 2023-12-28, break 2021-09-05, step 21, min history 120. No verdict, no adoption.
