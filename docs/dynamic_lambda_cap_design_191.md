# INS-IMPROVE-191: dynamic lambda/cap adaptation for the asymmetric band (design)

Status: design only. Nothing here is fitted, computed or scored. This branch adds this file and nothing else: no script, no test, no number produced by a run, no change to frozen v2. Branch base is `main`, which is a deliberate choice for a text-only doc (the 188/190 code sits on their own branches, and a design doc does not need it checked out).

## 0. Scope

The band under discussion is the 188 construction:

- centre = stored QRF q50 of the 181 arm (a), read per row, plus the 187 range-location shift;
- shift = lambda x M x sigma_P x sqrt(sessions) x 100 (pp), M = mean over the last 20 valid bars of (2C - H - L)/(H - L), sigma_P = the 60-bar Parkinson sigma; |shift| <= cap x sigma_P x sqrt(sessions) x 100;
- width = the 186 asymmetric Parkinson halves (60-bar window, k = frozen v2 `V2_BAND_K` = {day 1.15, week 1.28, month 1.20}, symmetric fallback under 10 days per side);
- sessions per horizon = {day 1, week 5, month 21}; naive half-width k = 1.2816.

In 188 the two shift parameters are fixed a priori: lambda = 0.25, cap = 0.25, lookback 20, nothing fitted. This round asks whether lambda and cap should instead be set per cell by an observable, and defines that rule before any number of it exists.

Out of scope, permanently for this round: the width k (frozen v2's, not adapted), the centre construction beyond the bounded shift, the q50 read, the row set, the bootstrap, and frozen v2 itself.

## 1. Where the family stands (evidence carried in)

| item | result | source |
| --- | --- | --- |
| 188 shift + asymmetric, month | RangeSkill +0.107, CI cutoff [0.066, 0.162]; coverage 0.800 [0.600, 1.000]; n=10, 2 clusters; arm minus v2 +0.094 [0.073, 0.122] | `docs/shift_plus_asymmetric_91plus/score_shift_asym_91_102.txt` on branch `ins/improve-188-shift-plus-asymmetric` |
| 188, day | RangeSkill -0.039 [-0.235, -0.006]; coverage 0.400 [0.200, 0.600]; arm minus v2 -0.031 [-0.339, 0.021] | same file |
| 188, week | RangeSkill +0.017 [-0.165, 0.100]; coverage 0.700 [0.600, 0.800] | same file |
| 190 D1 day-k, fit on cells 1-47 | m_day 0.85, mean Winkler 7.519788, interior minimum over 0.80 to 1.60; 46 day rows, 8 cutoffs, 6 tickers, 0 exclusions | `docs/day_k_calibration_190/fit_cells_1_47.txt` on branch `ins/improve-190-day-range-d1` |
| 190 D1, scored once on 91-102 | coverage 0.300 [0.200, 0.400]; RangeSkill -0.072 [-0.184, -0.053]; v2 on the same rows 0.700 / -0.008; arm minus v2 -0.064 [-0.288, -0.026]; n=10, 2 clusters | `docs/day_k_calibration_190/score_d1_91_102.txt` |
| 189 Variant B | VOID. Centre drift stays CLOSED. Nothing here builds on it or reopens it | loop record |
| adoption, n=68 | DO NOT ADOPT: RangeSkill -0.013 / -0.001 / -0.010; coverage 0.706 / 0.735 / 0.691 | loop record |

Two readings shape the design. First, the only horizon with a positive shift result is month, on 10 rows and 2 clusters, which is a descriptive signal, not a proven one. Second, 190's day fit found a real interior optimum on 46 rows and it still transferred as a loss out of sample, so "the fit cells improved" is not evidence about the score cells. The adaptation rule therefore has to be small, bounded, and collapse to the 188 constant when the data cannot justify movement.

## 2. (1) The adaptation signal

### 2.1 Primary: trailing Parkinson/GK ratio

Definition, per row (ticker, as_of, horizon) at cell c:

- read the same OHLC bars the 184/186 width path reads, `read_ohlc(cap, base_date)` with the capture's own ensemble `base_date`, so no bar after the cutoff can enter;
- `park60` = Parkinson sigma over the last 60 valid bars; `gk60` = Garman-Klass sigma over the same 60 bars. Both estimators already exist in the repo as candidate sigmas (`benchmarks/replay_band_candidates.py`, `CANDIDATES = ("s60", "s20", "ewma94", "blend2060", "park60", "gk60")`), so this needs no new data path;
- valid bar rule is the 187 one: min(O, H, L, C) > 0 and H > L; fewer than 60 valid bars and the fallback in 2.2 fires;
- `r_c = park60 / gk60`, dimensionless, scale free;
- `z_c = clip((r_c - r_ref) / r_spread, -1, +1)`, where `r_ref` and `r_spread` are the median and the 1.4826 x MAD of `r` over cells 1-47 pooled across horizons, fitted once and frozen.

Why this signal:

- It is a shape statistic, not a level statistic. The k already carries the volatility level, and the loop's width and volatility routes have failed for 85 rounds. A level signal (vol percentile, ATR state) re-derives what k already does.
- The shift's information is about where the close sits inside the bar's range. park/gk separates range-driven bars (close near the edges, park well above gk) from body- or gap-driven bars (park close to gk). When recent bars are range-driven, the location mean M carries information and the shift is worth its cap. When the body drives the variance, M is noise and lambda should shrink.
- It is causal and cheap: same read, same 60-bar window as the width, one division.
- It is not a coverage feedback loop. It reacts to market shape, not to the band's own past errors.

Main theoretical risk, stated now: the shift is already multiplied by sigma_P, so this ratio must move the multiplier, not re-scale the level. If the fit finds a slope that mostly re-scales sigma_P, the arm is a volatility variant wearing a new name and should be rejected on that ground alone.

### 2.2 Fallback: recent coverage error

Definition, per horizon h at cell c:

- `e_h,c` = (share of matured rows at horizon h whose |realised| exceeds the band half-width, over the last 20 matured rows available strictly before cell c) minus 0.20, the target miscoverage;
- `lambda_c = clip(lambda_0 x (1 - g x clip(e_h,c / 0.20, -1, +1)), 0, 0.25)`, with g fitted on cells 1-47, `cap_c = cap_0`;
- it fires only when the OHLC window is under 60 valid bars, so that lambda always has a defined value. It is never the driver when the primary signal is available.

Why fallback and not primary:

- it lags by one maturity and has 10 to 30 rows per horizon, so its per-cell value is noisy;
- the loop already ran a coverage controller (round 85, adaptive conformal with a coverage lever) and the finding was that it tunes coverage, not skill. Using it as the primary would repeat that result with extra steps;
- it is still the right fallback because it is defined when history is thin and because it cannot run away: the bounds below cap it.

### 2.3 Considered and rejected

- Regime proxy (volatility percentile, macro state): re-derives the k's own volatility scaling, needs a threshold that 46 rows cannot support, and the macro regime route is its own merged design waiting on the CBE bulletin series. Not this round.
- Signal strength of M itself (mean |M| or coherence of M over the 20 bars): attractive, but it is the same statistic the shift already uses, so adapting lambda on it risks amplifying noise exactly when the sample is thin. Kept as a candidate for a later round if the primary signal fails.

## 3. (2) Update frequency and bounds

### 3.1 Frequency

- Recompute per cell, at each capture, from the trailing window only. No state carried across cells, no smoothing beyond the 20-bar lookback and the 60-bar sigma window.
- Parameters (`r_ref`, `r_spread`, `lambda_0`, `cap_0`, `a`, `b`, `g`) are fitted once on cells 1-47, written to JSON, and frozen. Nothing is re-estimated at scoring time, and no parameter reads a scored cell.
- Implied per-cell step limit: with `z` in [-1, +1] and `a`, `b` <= 0.10, lambda moves by at most 0.20 and cap by at most 0.20 across the full signal range. There is no separate step cap because there is no online update.

### 3.2 Bounds

- `lambda` in [0.00, 0.25]. The upper bound is the 188 value: it is the only value ever carried descriptively, and a lambda above it is a new centre family, which is the closed door. The lower bound lets the rule switch the shift off entirely.
- `cap` in [0.10, 0.25]. The cap is what keeps the recentring bounded at `cap x sigma_P x sqrt(sessions) x 100` pp. Above 0.25 the shift stops being a location adjustment and becomes a centre move.
- Both bounds bind after clipping, so no fitted combination can exceed them even at the edge of the grid.

### 3.3 Per horizon or pooled

- Intercepts `lambda_0` and `cap_0` are per horizon. The shift unit differs by horizon (sessions 1, 5, 21) and so does k (1.15, 1.28, 1.20), so one lambda would mean three different shift sizes in sigma terms.
- Slopes `a`, `b`, `g` are shared across horizons. With 46 fit rows in total, six free parameters per horizon would fit noise; one shared slope with three intercepts is the most the data can carry.
- `r_ref` and `r_spread` are pooled across horizons, because the ratio is dimensionless and its median is stable across horizons; per-horizon centring would add three more parameters for no clear gain.

## 4. (3) Fit protocol

1. Cells 1-47 only. Captures found with a range-limited search: only run directories whose own cell number is in range are scanned before the dedup, the 969b G1 fix. No cell above 47 is opened during the fit.
2. Rows: every row built from cells 1-47 with a defined sigma, using the same build path as 190 (`R.build_rows`, `side_sigmas`, `half_pct`). The 179-row set is the score set, not the fit set.
3. Objective: mean Winkler interval score, pooled over the rows of the horizon, exactly as 190's `mean_is` (`bs.winkler_is(real, -down, up)`), with the same asymmetric halves so the arm differs from 190 only in lambda and cap.
4. Grid: `lambda_0` in {0.15, 0.20, 0.25}, `cap_0` in {0.15, 0.20, 0.25}, shared `a` in {0.00, 0.05, 0.10}, shared `b` in {0.00, 0.05, 0.10}, `g` in {0.25, 0.50} for the fallback only. 81 combinations per horizon. Every cell of the table is printed, not just the minimum.
5. Ties within 1e-12 go to the smaller lambda, then the smaller cap. The conservative direction is deliberate: centre movement is the closed door.
6. Null collapse, declared before the fit runs: if the best combination has `a = b = 0`, or its mean Winkler is not at least 0.5 percent below the constant 188 arm (lambda 0.25, cap 0.25) on the same fit rows, the round reports "adaptation does not earn its keep on the fit cells", degenerates to the 188 constant, and does not spend a score on 91-102.
7. Fit output: chosen parameters, the full table, row, cutoff and ticker counts, and every exclusion listed one by one, to `docs/dynamic_lambda_cap_191/` on the round's implementation branch.
8. Describe on cells 48-90: numbers only per horizon (coverage, RangeSkill, cutoff-clustered CIs, n, clusters, exclusions). No verdict word, no KEEP, no REJECT. These cells never enter the fit and never enter the KEEP.
9. Score once on cells 91-102: 5000 reps, seed 20261125, cutoff-clustered bootstrap, the 179-row set as the row filter, against frozen v2 on the same rows. One run only. Any change to the rule after that run is a new round on a new branch; 91-102 is spent.

## 5. (4) KEEP rule, which is the loop bar

Untouched cells only (91 and above). Per horizon, all of:

- RangeSkill versus naive, cutoff-clustered 95 percent CI lower bound > 0;
- the cutoff-clustered 95 percent coverage CI overlaps [0.75, 0.85] and is at most 0.15 wide;
- at least 10 cutoff clusters on that horizon.

KEEP needs every horizon to pass. Any horizon short of 10 clusters means COUNTS ONLY: no KEEP and no REJECT. KEEP is not adoption: adoption is measured against frozen v2 on the same rows, and the n=68 ledger stays DO NOT ADOPT until it moves on its own.

A structural note the round has to face: on cells 91-102 there are 2 cutoff clusters per horizon (188 and 190 both report 2), against a bar of 10. The cluster leg cannot pass on this window however good the numbers look, so the expected outcome of scoring this design is COUNTS ONLY. That is a finding about the window, not about the rule, and it belongs in the report either way.

## 6. (5) What it must NOT do

- No centre drift. The centre stays the stored QRF q50 plus the bounded range-location shift, `|shift| <= cap x sigma_P x sqrt(sessions) x 100` with cap <= 0.25. No q50 re-centring, no drift term, no revival of 189 Variant B, which is VOID.
- No fitting on 91-102, no re-fit after scoring, no reading 48-90 for constants. 48-90 is described, never fitted.
- No change to frozen v2: `V2_BAND_K`, `V2_SESSIONS`, the naive k 1.2816, the 179-row set, the 5000 reps and the seed 20261125 all stay as they are.
- No new data source. No order flow (a known dead end), no sentiment beyond the forward ledger, no macro series.
- No widening past 188's parameters: lambda > 0.25 or cap > 0.25 is a different family and needs its own round and its own pre-registration.
- No adaptation of the width k. This is a lambda/cap round, not a width or volatility round.
- No verdict word, no adoption claim, no PR, no merge, no review request from the agent's side.

## 7. Failure modes

- Ten rows and two clusters per horizon. Any CI on 91-102 is wide enough to contain both a win and a loss, so a single score cannot settle the question. The design's only defence is that it is defined and bounded in advance, not that it will be conclusive.
- Fit-to-score transfer. 190 is the worked example: a clean interior optimum on 46 rows scored as a loss. A better fit here is not a better band.
- Shared window with the width. The ratio and sigma_P come from the same 60 bars, so a slope that merely re-scales the level will look like an improvement on the fit cells and be a volatility variant in disguise. Check the fitted shift sizes in pp, not just the objective.
- Degenerate ratios. When H approaches L the ratio is unstable; the valid-bar rule and the 60-bar minimum are the only guards, and the fallback covers thin history, not thin ranges.
- Signal flipping sign across tickers. If park/gk means one thing for EGX names and another for the US names in the panel, a pooled slope will average to zero and the null collapse rule will fire. That is a legitimate outcome and should be reported as one.

## 8. Implementation sketch for the next round (not this branch)

One script, `scripts/score_dynamic_lambda_cap_191.py`, modes `fit` and `score`, plus one test file, following the 190 layout: registered reps and seed, refusals outside the cell windows, counts printed before any statistic, every exclusion listed, the 188 constant arm computed on the same rows as a comparator, and a check that lambda = 0.25 with `a = b = 0` reproduces 188 row for row.

## 9. Decisions for Moos

1. Branch base: this doc sits on `main`, not on 188, because it is text only. Say if the loop wants it based on the 188 branch instead.
2. Primary signal: park/gk ratio over recent coverage error. Coverage error becomes the fallback only.
3. Bounds: lambda [0, 0.25], cap [0.10, 0.25], both clipped, per-horizon intercepts with shared slopes.
4. Null collapse: the rule must beat the constant 188 arm by at least 0.5 percent on the fit cells or the round stops before scoring.
5. The cluster leg cannot pass on 91-102 today (2 clusters against 10). Confirm the round proceeds knowing the outcome is COUNTS ONLY, or rule on how clusters are counted for this family.
