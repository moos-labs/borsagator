# ewma94 day challenger: pre-registration (INS-IMPROVE-167 b)

Doc only. Written and committed BEFORE any scoring of this challenger on a 91+ cell or on the forward ledger. No 91+ capture and no ledger row was read for this note. Frozen v2, scripts/ensemble.py and every frozen value are untouched. Authority: the 167 dispatch relayed by the parent (Moos, Slack FX thread ts 1795879501.464689; relayed, not read by me).

## Why this challenger (descriptive, from the 166 screen)
Source: the long-history screen of benchmarks/screen_band_models.py on ohlcv/yahoo (archive commit 6381b0f4, 37 CSVs), windows ending on or before 2023-12-28, regimes split at 2021-09-05 and scored separately, 2000 bootstrap reps. The ewma94 day reading as relayed by Moos: post RangeSkill +0.0341, CI [0.0161, 0.0526], coverage 0.816, raw p 0.0005, Holm-adjusted 0.0150 over the 30 readings; pre +0.0200, CI [0.0025, 0.0369] (my rerun of the screen printed the same values at 3 dp: post 0.034 [0.016, 0.053] cov 0.816, pre 0.020 [0.002, 0.037] cov 0.794; Holm 0.015 post, 0.448 pre). Sensitivity (branch ins/improve-167a-ewma94-day-sensitivity, 1000 reps): no leave-one-ticker-out or leave-one-cutoff-out removal turns the day RangeSkill to zero or the CI lower bound to zero or below (post: 36 ticker removals, RangeSkill 0.029 to 0.038, lowest CI lower bound 0.011; pre: 35 removals, 0.018 to 0.024, lowest CI lower bound 0.001). Removing the 5% highest-contributing cutoff dates takes post to 0.015 and pre to -0.003, so the edge sits in a minority of cutoff dates. This is the reason for a forward test, not a result.

## Challenger (fixed, nothing fitted)
- Day horizon only (1 session). Week and month are not part of this challenger.
- Sigma: R.sigmas(...)["ewma94"] from benchmarks/replay_band_candidates.py as it stands (function _ewma): daily log returns of the closes up to and including the CUTOFF DATE (994k k-5: for ledger rows the cutoff is the row's own as_of date, the date the scoring screen applies, never a later sweep base_date; the loader benchmarks/replay_ewma94_day.py load_ledger_rows binds it so, and a row whose as_of is not a valid date falls back to the sweep's base_date; for capture rows it is the capture's base_date, as before), lambda 0.94, variance seeded with the mean of the first 20 squared returns, then the recursion over all later returns; None below 25 returns. Sigma sources, one per side (994l, Moos's decision k-4 option (b), recorded here as an APPROVED part of the registration, not an error): the ewma94 sigma comes from the OHLC history in the capture's indicator CSV via R.read_ohlc (pandas-ta, then talib); the frozen v2 sigma comes from the capture's digest/ensemble.json, field sigma60_daily, else sigma_daily (A._sigma60), as the frozen v2 band has always used it. The two sources are therefore NOT the same history, and the earlier wording that both use the same OHLC history source is withdrawn. Lambda is not tuned.
- Band: centre 0, half = 1.15 x sigma_ewma94 x sqrt(1) x 100 percent, with the frozen v2 day k = 1.15 (ens_mod.V2_BAND_K["day"]).
- RISK_MULT: my choice, not in the dispatch. The screen used no RISK_MULT (v2 and the challenger were both unscaled). For 91+ and the ledger the challenger band is multiplied by the same RISK_MULT as the v2 band on that row, so only the sigma differs from v2. Flagged for Moos to confirm or reverse before the first scoring.
- Comparison column: frozen v2 on the same rows. Naive band as in the existing scorers (benchmarks/replay_band_candidates.py row_is / naive_half).

## Scope
- Cells 91+ when they land (cutoffs after 2023-12-28 by the screening exclusion rule), and the forward ledger. Cells 1-90 are not used for this challenger's verdict.
- Rows: the same (capture, day) rows R.build_rows returns for v2; a row without a usable ewma94 sigma is dropped for v2 and the challenger together and listed.

## Ledger rows: information known at as_of (994o o-1)
For ledger rows the v2 and naive sigma60 come from the sweep's ensemble.json, which is computed over the closes up to that ensemble's base_date, while the ewma94 sigma is cut at the row's as_of. Choice (mine; the review left it open and I did not cut the v2 source): a ledger row whose ensemble base_date is LATER than its as_of is EXCLUDED, for the challenger and both baselines together, and listed with its identity (ticker, as_of) and the reason. A row whose base_date cannot be read is excluded the same way, since the cutoff cannot be verified. A base_date equal to or earlier than as_of is kept. The registered v2 sigma source is unchanged; no sigma is recomputed. The cost is rows: how many are excluded is printed in the exclusion list, not assumed here.

## Keep rule (Moos's wording, 167 dispatch)
On the day horizon, scored separately on the 91+ cells and on the forward ledger (never pooled):
1. RangeSkill (1 - mean Winkler(model) / mean Winkler(naive), bs.winkler_is default alpha) cutoff-clustered bootstrap CI lower bound > 0, AND
2. coverage cutoff-clustered CI overlaps [0.75, 0.85], AND
3. at least 10 cutoff clusters (cutoff dates, rows of a date carried together).
Bootstrap: 5000 reps, seed 20261125, resampling cutoff dates. Fewer than 10 clusters: print counts and reasons only, no coverage, skill or CI. One pre-registered reading per data source, so no multiplicity correction inside this challenger; it was the post-day reading that carried the Holm-adjusted 0.015 in the screen. A pass of this rule would justify only a forward-ledger test and no adoption by itself.

## Counts first, no over-reading
The scorer prints captures, rows, cutoff clusters and tickers per source before any statistic, lists every excluded row with its reason, and uses no verdict word in its output. No scoring is part of this PR.

## Choices that are mine
RISK_MULT applied as above; ewma history taken from the OHLC history in the capture's indicator CSV (R.read_ohlc, pandas-ta then talib), while v2's sigma comes from digest/ensemble.json (sigma60_daily, else sigma_daily), so the two sigmas do NOT share a source (the Sigma bullet records the approved deviation; 994m m-1); day horizon only; per-source separate readings.
