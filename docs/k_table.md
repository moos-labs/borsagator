# k table (frozen v2 band) and the Decision 4 ruling

Docs only. Pins the band k table as it stands under Decision 4 and cites its
two sources. Nothing here changes code, scoring or the pre-registration.

## The table

Half-width of the frozen v2 band: k x sigma60 x sqrt(ledger sessions).

| Horizon | k (frozen v2) |
|---|---|
| day | 1.15 |
| week | 1.28 |
| month | 1.20 |

Naive reference: the naive band (`naive_half` in
benchmarks/replay_band_candidates.py), zero-move centre, close-to-close
sigma60, at k = 1.2816 (the value the pre-registration names for the naive
band). The month challenger P uses the frozen v2 month k, 1.20.

## Decision 4 ruling

- The frozen k table stands (day 1.15, week 1.28, month 1.20). It is not
  re-fitted, re-tuned or replaced under this ruling.
- The naive reference is the genuinely naive band defined above, not the
  production v2 band and not a re-parametrisation of it.
- The gate baseline is NOT changed to a same-k baseline (pre-registration
  section 6a).

## Citations

- Code: scripts/ensemble.py line 94, `V2_BAND_K = {"day": 1.15, "week": 1.28,
  "month": 1.20}`.
- Pre-registration: docs/parkinson_month_challenger_prereg.md, section 1
  (v2 k 1.15/1.28/1.20 against the naive 1.2816) and section 6(a) (the
  baseline clause). It reached main in PR #1077. This file does not edit it.
