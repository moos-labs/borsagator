# Arm 1 long-history screen run (INS-IMPROVE-166), descriptive only

Command: `python3 benchmarks/screen_band_models.py --history <staged dir> --json arm1_screen_2000reps.json` (default 2000 bootstrap reps, no script change).
Data: ohlcv/yahoo on the archive branch (37 CSVs read here; the store has no Open column). The staged copy has Open = previous close (first bar Open = Close), because the script's loader drops bars without a positive Open. Only gk60 uses Open (exploratory arm); park60, s60, s20, ewma94 and blend2060 do not.
Screen end 2023-12-28, break 2021-09-05, step 21, min history 120. No verdict, no adoption.

## Long-history screen: 166 deviations closed (INS-IMPROVE-167 c)

- Missing Open: the pinned store (ohlcv/yahoo) has no Open column. The loader now accepts such files with Open set to the close as an inert placeholder, and gk60 (the only estimator that reads the open) is dropped from the run; the Holm family size follows: 4 models x 3 horizons x 2 regimes = 24 (30 when every file has an Open column). Arm 1 park60 and the other three models never read the open.
- Dropout table: the screen prints and writes one row per CSV (raw rows, bars used, first/last bar, day windows per regime, scored day windows per regime, reason). Result on the pinned store: 37 files read, 35 enter the pre regime and 36 the post regime; EFIH.CA (history starts 2021-10-20) and ORAS.CA (starts 2021-08-10) have no pre-regime window; ORAS.CA has post-regime windows but a zero 60-session sigma in every one (flat prices), so none is scored.
- Pin: ohlcv_yahoo_6381b0f4.sha256 lists sha256 of each CSV as stored at archive commit 6381b0f4b2b8764c290621c66ad27b2aa341ec34 (commit date 2026-11-26, "#768 item 2: Yahoo OHLCV store backfill (37 tickers, 107,244 rows)", 37 CSVs plus README); `--manifest` refuses the run on any mismatch or extra CSV. The CSVs at origin/archive HEAD were checked identical to that commit (empty git diff).
- Rerun: arm1_screen_rerun_no_gk60.txt/.json, default 2000 reps, `python3 benchmarks/screen_band_models.py --history <ohlcv/yahoo> --manifest docs/long_history_screen/ohlcv_yahoo_6381b0f4.sha256 --json ...`. Descriptive only.
