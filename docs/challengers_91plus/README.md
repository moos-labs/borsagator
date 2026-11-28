# Merged challengers, cells 91-102 (INS-IMPROVE-180)

Descriptive. Each challenger scored once on cells 91-102 against frozen v2 on the same 30 (ticker, cutoff, horizon) rows
the 179 scoring used (`rows_179.json`: 5 tickers x 2 cutoffs x 3 horizons, NVDA dropped). 2 cutoff clusters per horizon is
under the 10-cluster bar, so no keep rule is applied and there is no verdict.

    python3 scripts/score_challengers_91plus.py --captures <archive worker-runs, all cells> --only NAME --json OUT

for NAME in vol_adaptive (#760, frozen_vol_adaptive_r3.json), centre_drift (#761), parkinson_width (#767),
log_har (#769, frozen_log_har_r6.json), aci_conformal (#770), garch_fhs (#771). Output: `score_challengers_91_102.txt` and
one json per challenger. Reps 5000, seed 20261125, cutoff-clustered bootstrap (same draw logic as 179).

No scorer was rebuilt: each uses its merged build_rows / score_rows and its frozen file. The only new code is the driver
(row filter to the 179 set, and RangeSkill vs v2 with its CI). Each scorer produced 36 rows on cells >= 91; the 6 outside the
179 set are NVDA. All 30 rows were scored by all six. Frozen v2 uses the stored `v2_sigma` of the capture (as in 179), and
its RangeSkill equals the 179 values on every horizon.

F pooled (`screen-pooled` in replay_garch_fhs.py) is a screen on pre-2024 pseudo-windows, not a scorer of cells 91-102, so it
does not run on this set and was not run.

RangeSkill is 1 - mean Winkler IS / mean naive IS. `delta` = challenger minus v2.
