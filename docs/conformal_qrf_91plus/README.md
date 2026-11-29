# Conformal-QRF (ACI on the QRF centre), cells 91-102, descriptive only

**Status of the output files in this directory:** kept as committed. They were produced under the old leaf rule and were not regenerated at the current head. Moos decision (relayed, not read): labels only, because cells 91-102 are outside the decided 1-90 window. No number in them was re-measured, and a regeneration at the current head may give different numbers for captures that have no base_date.

Source: Moos dispatch (relayed, not read). Status of the output files: kept as committed, produced by an earlier scorer version, not regenerated at the current head; no number in them was re-measured. Output `score_conformal_91_102.txt` / `.json`; script `scripts/score_conformal_qrf_91plus.py`; tests `scripts/test_score_conformal_qrf_91plus.py`.

Arm (a): band = QRF q50 centre c +/- q x half_v2, q from the existing ACI code (benchmarks/replay_aci_conformal.py: ALPHA 0.20, GAMMA 0.05, clip 0.02-0.50, 35-day guard, MIN_HIST 12, pooled tickers) run on the QRF residual score |real - c_P| / half_v2.
Reference arm (r), mine: the unchanged ACI over v2 (centre 0) on the same history and the same 30 rows.
Both scored once on the 179 row set (30 rows, NVDA dropped) vs frozen v2.

Design choices that are mine (not specified):
- History = rows of cells <= 90 only. No cell 91-102 row feeds q or alpha.
- Each history row's centre is the QRF median fitted at that row's own cutoff (training rows with maturity <= that cutoff, 100 trees, seed 20261125): walk-forward, not in-sample. 51 (cutoff, horizon) fits in total.
- 85 exclusions as committed in the files, all listed: 40 captures with a rebuilt 21-session realised window (R.build_rows gaps) and 45 NVDA history rows (no disclosure file, no EDGAR route per Moos). This is the wording of the committed files. The current scorer records the 40 rebuilt windows under `repairs`, not `excluded`; the files were NOT regenerated (Moos decision, relayed, not read), so they are not a current-head result and the 85 / `excluded` count is the older bookkeeping.
- Reference arm (r) is an addition for context, not requested.

Caveat: 2 cutoff clusters (< 10), so cutoff-clustered CIs are coarse. 10 rows per horizon. No verdict word, no keep rule.
