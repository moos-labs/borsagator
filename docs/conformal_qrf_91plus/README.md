# Conformal-QRF (ACI on the QRF centre), cells 91-102, descriptive only

Source: Moos dispatch (relayed, not read). Output `score_conformal_91_102.txt` / `.json`; script `scripts/score_conformal_qrf_91plus.py`; tests `scripts/test_score_conformal_qrf_91plus.py`.

Arm (a): band = QRF q50 centre c +/- q x half_v2, q from the existing ACI code (benchmarks/replay_aci_conformal.py: ALPHA 0.20, GAMMA 0.05, clip 0.02-0.50, 35-day guard, MIN_HIST 12, pooled tickers) run on the QRF residual score |real - c_P| / half_v2.
Reference arm (r), mine: the unchanged ACI over v2 (centre 0) on the same history and the same 30 rows.
Both scored once on the 179 row set (30 rows, NVDA dropped) vs frozen v2.

Design choices that are mine (not specified):
- History = rows of cells <= 90 only. No cell 91-102 row feeds q or alpha.
- Each history row's centre is the QRF median fitted at that row's own cutoff (training rows with maturity <= that cutoff, 100 trees, seed 20261125): walk-forward, not in-sample. 51 (cutoff, horizon) fits in total.
- 45 exclusions, all listed (the NVDA history rows: no disclosure file, no EDGAR route per Moos), and 40 repairs: captures whose realised window was rebuilt to 21 sessions from price.csv are kept and scored (split_gaps classifies them as repairs, not exclusions). The committed score_conformal_91_102.txt/.json predate this split and still print exclusions=85 with no repairs key; regenerating them needs the captures and the price store, which were not available to this fix (1005d F2 open).
- Reference arm (r) is an addition for context, not requested.

Caveat: 2 cutoff clusters (< 10), so cutoff-clustered CIs are coarse. 10 rows per horizon. No verdict word, no keep rule.


## STALE after 1005i i-2 (r21 denominator)

The files in this directory were produced with the earlier r21 denominator (21 x the mean daily count over the preceding 250 sessions). The registration (docs/round175_qrf_design_prereg.md, line 20) defines it as the ticker's mean 21-session count over the preceding 250 sessions, and the code now computes that (`qrf_centre.mean_21_session_count`, also used by `score_qrf_centre_91plus.dense_features`). The two differ whenever daily counts are not uniform. These artefacts are NOT regenerated in this change and are marked stale: do not read their numbers as results of the current code. Regeneration needs the harvest and capture inputs and a dated amendment decision, and is not part of this commit.
