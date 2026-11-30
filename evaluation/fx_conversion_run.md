# Conversion-profit scoring on the FX hold-out (INS-IMPROVE-158)

Numbers only. Rule: evaluation/pre_registration_fx_metals.md section 12 (written before scoring). Hold-out 2026-01-01 to last matured session (asof 2026-11-28). 5000 reps, seed 20261125. Costs are unverified working assumptions: majors 0.07% and EGP 0.2% round trip; section 6 grid 0.1/0.5/1/2 also shown. Section 6 gate: a cell or grid value acts only when |training mean| exceeds the cost, otherwise it abstains (counted).

> STALE (INS-FIX-990ad): counts_only was added to the 16 default-cost-abstaining cells under the maturity gates from their recorded n and clusters. The bootstrap is now a month-cluster block bootstrap, base means and the three registered benchmarks were added, so every edge, long_base_mean_pct and skill field here predates the current scorer. Regenerate from the pinned FX store snapshot, which is not in the repo.

Cells: 247 total, 2 scored (n>=30 and >=10 clusters), 21 counts only, 224 abstain (train_n_under_30 161, training_mean_not_above_cost 63).
Scored cells with conservative edge > registered cost: 0. By grid value: 0.1: 0, 0.5: 0, 1: 0, 2: 0.
Grid-eligible cells where the grid value abstains (|training mean| not above it): 0.1: 63, 0.5: 65, 1: 65, 2: 65.

## Highest conservative edges (%, gain after direction fitted on training; cost in last column)

| cell | n | clusters | training mean | mean gain | conservative edge | cost |
|---|---|---|---|---|---|---|
| USDJPY\|week\|all | 46 | 10 | 0.124 | 0.098 | -0.263 | 0.07 |
| EURJPY\|week\|all | 46 | 10 | 0.116 | -0.038 | -0.345 | 0.07 |

## Triangular cycles (identity residual, hold-out, direction fitted on training)

| direct leg | n | clusters | training mean % | mean residual gain % | conservative edge % | cycle cost % |
|---|---|---|---|---|---|---|
| EUREGP | 206 | 11 | 0.0073 | abstain: training_mean_not_above_cycle_cost | | 0.300 |
| EURGBP | 206 | 11 | -0.0123 | abstain: training_mean_not_above_cycle_cost | | 0.105 |
| EURJPY | 206 | 11 | -0.0109 | abstain: training_mean_not_above_cycle_cost | | 0.105 |
| GBPEGP | 206 | 11 | 0.0051 | abstain: training_mean_not_above_cycle_cost | | 0.300 |

Caveats: Friday sessions are thin in the hold-out data (Yahoo dates many Friday bars as Sunday; the registered session rule merges Sunday into Monday), so Friday cells are mostly abstentions that carry counts (train_n_under_30 or training_mean_not_above_cost). Month-start and month-of-year buckets are counts only or abstain (training rows under 30). The triangular residual is a close-timing difference between separately quoted series, not a tradable gain. Per-cell numbers: evaluation/fx_conversion_run.json.
