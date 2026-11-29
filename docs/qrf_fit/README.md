# QRF fit and coverage build (INS-IMPROVE-176)

Implements docs/round175_qrf_design_prereg.md. No return is read, nothing is scored, no verdict word.
- scripts/qrf_centre.py: pure-stdlib quantile regression forest (Meinshausen), feature build (d5, d21, r21, policy regime, sessions since decision, CPI YoY and its change vs the observation 3 calendar months earlier), walk-forward eligibility (s + h <= cutoff), coverage CLI.
- scripts/test_qrf_centre.py: fixed synthetic inputs.
- coverage_cells_1_90.txt / .json: counts per (cell, ticker, as_of) for cells 1-90. Cells >= 91 are never opened.
Stand-in session calendar: Sun-Thu with no holiday list (the price pack is not in the repo). A Fri/Sat as_of uses the last session before it.
Design choices to review: no package (stdlib forest), missing CPI is its own lowest level, regime is an ordinal code (hold 0, easing 1, tightening 2), min_leaf 5, max_depth 12, 100 trees, 16 candidate thresholds per feature (all unscored defaults, fixed here before any fit).

Regenerated (1005d F3/F4) with the committed code and the calendar-month CPI rule (1005a-5), reading the harvest directory `docs/disclosure_harvest/full/ann2` (for example cell 1 COMI.CA has `COMI.jsonl` there, so has_harvest is true), cells 1-90 only, no fit, no scoring:
`python3 scripts/qrf_centre.py --cells backtest/cells --harvest docs/disclosure_harvest/full/ann2 --decisions evaluation/macro_series/cbe_decisions.json --cpi evaluation/macro_series/cpi_annual_urban_headline.csv --json docs/qrf_fit/coverage_cells_1_90.json > docs/qrf_fit/coverage_cells_1_90.txt`
Result: 70 of 85 cell rows have a harvest file (the earlier committed output said 29, built on a partial harvest), 70 with a usable feature vector, and `defined[cpi_chg]` is 59 of 70 (the earlier output said 29 of 29 under the old release-count rule).


## STALE after 1005i i-2 (r21 denominator)

The files in this directory were produced with the earlier r21 denominator (21 x the mean daily count over the preceding 250 sessions). The registration (docs/round175_qrf_design_prereg.md, line 20) defines it as the ticker's mean 21-session count over the preceding 250 sessions, and the code now computes that (`qrf_centre.mean_21_session_count`, also used by `score_qrf_centre_91plus.dense_features`). The two differ whenever daily counts are not uniform. These artefacts are NOT regenerated in this change and are marked stale: do not read their numbers as results of the current code. Regeneration needs the harvest and capture inputs and a dated amendment decision, and is not part of this commit.
