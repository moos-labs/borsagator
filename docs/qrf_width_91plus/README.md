# QRF width on cells 91-102 (INS-IMPROVE-181, descriptive only)

**Status of the output files in this directory:** kept as committed. They were produced under the old leaf rule and were not regenerated at the current head. Moos decision (relayed, not read): labels only, because cells 91-102 are outside the decided 1-90 window. No number in them was re-measured, and a regeneration at the current head may give different numbers for captures that have no base_date.

Source: Moos dispatch INS-IMPROVE-181 (relayed, not read). Output: `score_width_91_102.txt` / `.json`, script `scripts/score_qrf_width_91plus.py`, tests `scripts/test_score_qrf_width_91plus.py`.

Two arms on the 179 row set (30 rows, NVDA dropped), scored once, cells 91-102, against frozen v2 on the same rows:
- (a) QRF q50 centre + QRF width.
- (b) frozen v2 centre (0) + QRF width.

Design choices that are mine (not Moos's):
- Quantile pair q10/q90 (nominal 0.80); half-width = (q90 - q10) / 2, symmetric around the arm's centre. The pair is not tuned; no other pair was run.
- Same QRF as 179: one fit per (cutoff, horizon), 100 trees, seed from 179, training rows with maturity <= cutoff only. No re-fit on scored cells.
- Bootstrap: cutoff-clustered, 5000 reps, seed 20261125.

Caveats: 2 cutoff clusters (< 10), so the CIs are coarse (a cutoff-clustered CI with 2 clusters can only resample between two values). 10 rows per horizon, 5 tickers. Coverage on 10 rows moves in 0.1 steps. No verdict word and no keep rule are applied. Not an adoption.

## STALE after 1005i i-2 (r21 denominator)

The files in this directory were produced with the earlier r21 denominator (21 x the mean daily count over the preceding 250 sessions). The registration (docs/round175_qrf_design_prereg.md, line 20) defines it as the ticker's mean 21-session count over the preceding 250 sessions, and the code now computes that (`qrf_centre.mean_21_session_count`, also used by `score_qrf_centre_91plus.dense_features`). The two differ whenever daily counts are not uniform. These artefacts are NOT regenerated in this change and are marked stale: do not read their numbers as results of the current code. Regeneration needs the harvest and capture inputs and a dated amendment decision, and is not part of this commit.
