# Pooled horizon-bucket scale: design and pre-registration (INS-IMPROVE-196)

Status: design and pre-registration only. This PR contains this document and nothing else: no code, no data read, no fit run, no scoring, no number from a run. Every number below is copied from a committed file named next to it, or marked "relayed, not read".

## Source of the item

- Dispatch: Slack channel C0C8EBZEF9U, ts 1795955285.899249 (relayed by the cycle, the original text was not reachable by the implementing agent). Its three open inputs were answered by Moos in thread 1795957429.136529, message ts 1795957769.812269, which the implementing agent read.
- Plan reference (relayed, not read): section 8 "Final merged plan" of the goal file panel-plans-20261128.md, Phase 5 line "pooled horizon-bucket scale (A3, confirmed allowed, proceed)". The file is not in this repository and was not reachable; the line is quoted from the Slack message above. It also appears, per that message, in Slack thread 1795858029.067639 and in hidden_files/fx-metals-plan-inputs.md (neither read).
- Slack text cannot authenticate its author. The cycle's merge decision is what makes this document binding.
- Pattern followed: docs/ensemble_of_challengers_193_design.md (branch ins/improve-193-ensemble-design, 87404127e), docs/ensemble_e1_194_prereg.md (branch ins/improve-194-ensemble-e1, c77ea76cd), and docs/round104_week_lower_edge_prereg.md for a pooled fit on cells 1-47.

## 1. What is replaced

Frozen v2 band (scripts/ensemble.py): `V2_BAND_K = {"day": 1.15, "week": 1.28, "month": 1.20}` (line 94). The half-width is `half = V2_BAND_K[h] * vol60_h * RISK_MULT[risk level]` (line 1542), where `vol60_h` is sigma60 scaled to the horizon (the comment at line 91 states k x sigma60 x sqrt(sessions_h); V2_SESSIONS = day 1, week 5, month 21). RISK_MULT is `none 1.0, elevated 1.2, shock 1.5, unknown 1.3` (line 288). The comment at line 92 says k was calibrated on "the 41 cells".

Challenger P (pooled scale): one scalar `s` replaces the three per-horizon k. For every horizon:

    half_h = s * vol60_h * RISK_MULT[risk level]      (centre unchanged: 0)

Nothing else in v2 changes: centre, sigma60, sessions, RISK_MULT, rounding. "Horizon bucket" is the three horizons day, week, month (Moos, ts 1795957769.812269). No finer buckets. One `s` is shared by the three buckets.

## 2. Fit protocol

- Fit rows: cells 1-47 only (the frozen v2 training set; 123 rows relayed by Moos, not read here). The scorer prints the actual row count per horizon and refuses any other fit range. This agrees with the comment in scripts/ensemble.py ("41 cells", 41 x 3 horizons = 123), but the implementing run must print the number, not rely on this sentence.
- Rows come from the repo's own `R.build_rows` (benchmarks/replay_band_candidates.py); a row enters the fit only if `v2_sigma` is present and positive and the realised close exists. Every excluded row is listed individually with cutoff, ticker, horizon and reason.
- Objective **(mine)**: pooled mean Winkler interval score, `bs.winkler_is(real, -half, +half)` with alpha 0.2 (scripts/backtest_score.py), over all pooled rows of the three horizons, the same score RangeSkill uses. This mirrors `fit_k` (replay_band_candidates.py) and round104.
- Grid **(mine)**: `K_GRID = 0.50, 0.51, ..., 2.50` (replay_band_candidates.py, 201 values). Ties go to the SMALLER s (the `fit_k` rule: strict improvement by more than 1e-12 is needed to replace the incumbent). A fit at the grid edge is reported as such and is not extended.
- Gate **(mine)**: at least 100 pooled fit rows, as in round104. Fewer: no fit, counts only.
- The fitted `s` is written to a frozen file with the fit row count, the grid, the objective and the commit of the fit rows source. That file is committed BEFORE any cell 48 or later row is loaded by the scorer. After that, `s` is not edited, refit or tuned.

Open reading for Moos (not decided by me): "fit the pooled scale against the v2 k x sigma60 widths" can mean (1) minimise the interval score on realised moves of cells 1-47, which is what this document implements, or (2) fit `s` to reproduce the v2 widths themselves (for example a width-weighted mean of the three k), which uses no realised move and is not a data fit. If Moos means (2), section 2 changes to that rule before any run; nothing else does.

Known weighting effect **(mine, flagged)**: raw interval scores grow with sqrt(sessions), so a pooled raw mean weights month about 4.6 times day by scale alone. This is the same pooling round104 used and is kept so the fit is comparable. A horizon-normalised objective is an alternative and is not run.

## 3. Scoring protocol on cells 48-102 (descriptive only)

- Cells 48-90 (the descriptive window): per-horizon RangeSkill of P and of frozen v2 on the same rows, the P-minus-v2 difference with its CI, P coverage with its CI, row counts and cutoff-cluster counts.
- Cells 91-102: the same statistics, labelled descriptive. The 194 pre-registration states that the 91-102 run has 2 cutoff clusters per horizon, so it is COUNTS ONLY under the loop bar (fewer than 10 clusters). Nothing from 91-102 is a verdict.
- Statistics (as 194 and round104): cutoff-clustered percentile bootstrap, 5000 reps, seed 20261125; the scorer refuses any other reps or seed.
- Frozen v2 and P are scored on identical rows. Rows missing a realised close or `v2_sigma` are dropped from both and listed individually.
- Arm-minus-v2 is descriptive. No KEEP is an adoption by itself.

## 4. Keep rule (unchanged)

benchmarks/loop_bar.py, unchanged, on untouched cells (91 and above) only. Per horizon, all of: the cutoff-clustered RangeSkill 95% CI lower bound is above 0; the cutoff-clustered coverage 95% CI overlaps [0.75, 0.85] with width at most 0.15 (`coverage_ci_ok`); at least 10 cutoff clusters. Fewer than 10 clusters on any horizon: COUNTS ONLY, no KEEP and no REJECT word. KEEP needs all three horizons. The scorer calls `loop_bar_verdict`; it does not reimplement it.

## 5. Leakage guards

1. The scorer refuses a fit range other than cells 1-47 and a score range other than 48-102 for the descriptive run; it refuses a verdict run until the frozen `s` file exists at a recorded commit.
2. `s` is frozen before any cell 48+ row is loaded. The fit and describe modes never load a hold-out cell (91+). Hold-out rows are loaded only in a separate, explicitly dispatched run.
3. One scalar, no per-ticker, per-horizon, per-regime or per-cell parameter, no second fit after seeing a descriptive result.
4. sigma60 and RISK_MULT are the values stored with each row by the frozen v2 path; the scorer does not recompute them with data after the row's as-of date.
5. The fit uses the realised moves of cells 1-47 only; no 48+ realised move enters the objective, the grid choice or the tie rule.
6. A fitted `s` at the grid edge or with fewer than 100 rows is a counts-only result, not a reason to widen the grid or relax the gate after the fact.

## 6. Falsification, stated up front

- If the clean 91+ run (when it exists, with at least 10 clusters per horizon) fails the loop bar on any horizon, the pooled scale is not kept. A descriptive 48-102 improvement does not change that.
- A descriptive P-minus-v2 gain on 48-90 is a selection-affected number (the cells were seen by earlier rounds) and is not evidence for KEEP.
- Because the pooled `s` has one parameter against v2's three, a worse in-sample interval score than v2 on cells 1-47 is possible and is reported as such.

## 7. Not done and not measured here

- No code, no scorer, no test, no fit, no score, no performance number in this PR.
- The fit row count, the fitted `s`, the 48-102 row and cluster counts are not stated because none was measured. The 123-row figure is relayed.
- panel-plans-20261128.md and hidden_files/fx-metals-plan-inputs.md were not reachable from this checkout and were not read.
- Follow-up after this document is merged: the scorer and its tests (a separate PR), then one fit run, then the descriptive run.
