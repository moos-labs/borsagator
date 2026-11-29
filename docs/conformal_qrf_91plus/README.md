# Conformal-QRF (ACI on the QRF centre), cells 91-102, descriptive only

Source: Moos dispatch (relayed, not read). Output `score_conformal_91_102.txt` / `.json`; script `scripts/score_conformal_qrf_91plus.py`; tests `scripts/test_score_conformal_qrf_91plus.py`.

Arm (a): band = QRF q50 centre c +/- q x half_v2, q from the existing ACI code (benchmarks/replay_aci_conformal.py: ALPHA 0.20, GAMMA 0.05, clip 0.02-0.50, 35-day guard, MIN_HIST 12, pooled tickers) run on the QRF residual score |real - c_P| / half_v2.
Reference arm (r), mine: the unchanged ACI over v2 (centre 0) on the same history and the same 30 rows.
Both scored once on the 179 row set (30 rows, NVDA dropped) vs frozen v2.

Design choices that are mine (not specified):
- History = rows of cells <= 90 only. No cell 91-102 row feeds q or alpha.
- Each history row's centre is the QRF median fitted at that row's own cutoff (training rows with maturity <= that cutoff, 100 trees, seed 20261125): walk-forward, not in-sample. 51 (cutoff, horizon) fits in total.
- 45 exclusions, all listed (rows or captures actually removed): the 45 NVDA history rows (no disclosure file, no EDGAR route per Moos). 40 captures had their realised window rebuilt to 21 sessions (R.build_rows notes, type R.RebuildNote); they are completed rebuilds whose rows remain subject to the eligibility checks (not calibration inclusions), are listed separately under REBUILT CAPTURES, and are not exclusions (986a G1).
- Reference arm (r) is an addition for context, not requested. It calibrates on the same 222 centred history rows as arm (a) (986a G6; before the fix it also used the 45 history rows with no QRF centre). Its numbers in the .txt/.json changed accordingly; arm (a) and the frozen v2 comparison are unchanged (regenerated after the cache-identity fix, arm (a) identical to the earlier output).

Caveat: 2 cutoff clusters (< 10), so cutoff-clustered CIs are coarse. 10 rows per horizon. No verdict word, no keep rule.
