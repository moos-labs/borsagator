# QRF fit and coverage build (INS-IMPROVE-176)

Implements docs/round175_qrf_design_prereg.md. No return is read, nothing is scored, no verdict word.
- scripts/qrf_centre.py: pure-stdlib quantile regression forest (Meinshausen), feature build (d5, d21, r21, policy regime, sessions since decision, CPI YoY and its change vs the observation month 3 calendar months earlier (986k k-1)), walk-forward eligibility (s + h <= cutoff), coverage CLI.
- scripts/test_qrf_centre.py: fixed synthetic inputs.
- coverage_cells_1_90.txt / .json: counts per (cell, ticker, as_of) for cells 1-90. Cells >= 91 are never opened.
Regenerated (986b F1) against the full harvest, with the command (run from the repo root, cells 1-90 forecast files in backtest/cells):
`python3 scripts/qrf_centre.py --cells backtest/cells --harvest docs/disclosure_harvest/full/ann2 --decisions evaluation/macro_series/cbe_decisions.json --cpi evaluation/macro_series/cpi_annual_urban_headline.csv --json docs/qrf_fit/coverage_cells_1_90.json > docs/qrf_fit/coverage_cells_1_90.txt`
Result: 70 of 85 cell rows have a harvest file (the earlier committed output, 29 of 85, was built on a partial harvest), all 70 with a usable feature vector; 15 rows have no harvest file. scripts/test_qrf_centre.py checks the committed JSON against the files in docs/disclosure_harvest/full/ann2.
Stand-in session calendar: Sun-Thu with no holiday list (the price pack is not in the repo). A Fri/Sat as_of uses the last session before it.
Design choices to review: no package (stdlib forest), missing CPI is its own lowest level, regime is an ordinal code (hold 0, easing 1, tightening 2), min_leaf 5, max_depth 12, 100 trees, 16 candidate thresholds per feature (all unscored defaults, fixed here before any fit).
