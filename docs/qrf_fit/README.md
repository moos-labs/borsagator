# QRF fit and coverage build (INS-IMPROVE-176)

Implements docs/round175_qrf_design_prereg.md. No return is read, nothing is scored, no verdict word.
- scripts/qrf_centre.py: pure-stdlib quantile regression forest (Meinshausen), feature build (d5, d21, r21, policy regime, sessions since decision, CPI YoY and 3-release change), walk-forward eligibility (s + h <= cutoff), coverage CLI.
- scripts/test_qrf_centre.py: fixed synthetic inputs.
- coverage_cells_1_90.txt / .json: counts per (cell, ticker, as_of) for cells 1-90. Cells >= 91 are never opened.
Stand-in session calendar: Sun-Thu with no holiday list (the price pack is not in the repo). A Fri/Sat as_of uses the last session before it.
Design choices to review: no package (stdlib forest), missing CPI is its own lowest level, regime is an ordinal code (hold 0, easing 1, tightening 2), min_leaf 5, max_depth 12, 100 trees, 16 candidate thresholds per feature (all unscored defaults, fixed here before any fit).
