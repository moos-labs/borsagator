# Decision 4: frozen challenger trial — pre-registration

In force from the merge that lands this document. Doc only: no scoring is
part of the change that carries it. Written BEFORE any verdict scoring of
the primary candidate on a post-registration cluster. Frozen v2,
scripts/ensemble.py and every frozen value are untouched by this registration.

## 1. Decision record

Decision 4 (the 91–102 question) was handed to Moos by Muhammad and decided by
Moos, 2026-12-01 00:03 Cairo ("Your decision."). The panel was asked first, at
Muhammad's order ("Ask all ai models we have access to"). Tally of the seven
full answers: 5 burn the cells and reset the target to +0.04…+0.06; 1 burns
and keeps +0.10; Ins alone waits for 10 clusters, with conditions (freeze the
challenger set now, pre-register one candidate + metric before further
clusters accrue, use the wait for a non-naive RangeSkill baseline and
RangeSkill on the forward path).

The decision taken differs from all three panel positions:

- NOT burned. Cells 91–102 stay untouched (no tuning on them, ever, under this
  registration). Burning would spend the only clean jury to measure a band
  whose skill is already known arithmetically: v2 is the naive band
  re-parametrised (k 1.15/1.28/1.20 against the naive 1.2816), so its
  RangeSkill is ~0 by construction and width tuning caps near +0.003.
- NOT reset. The +0.10 target stands (loop target T2). The panel majority's
  reset lowers the product bar to fit a broken method; the frozen set below
  already reads above +0.10 descriptively, so the bar is not the problem.
- NOT a bare wait. Ins's conditions are adopted as the substance of this
  registration — the set is frozen and the candidate pre-registered NOW
  (sections 2–3) — and what is reset is the measurement, not the number
  (section 6). The verdict rests on clusters that do not exist yet
  (section 5), so the descriptive peeking at the two existing clusters cannot
  contaminate it.

## 2. The frozen set

Frozen at this registration. No additions, no substitutions, no re-fits after
this date; a new idea waits for a future trial. All readings are month
horizon, cells 91–102, 10 rows over 2 cutoff clusters and 5 tickers,
DESCRIPTIVE ONLY — they are selection evidence, never verdict evidence.

| Component | Band | Month RangeSkill (descriptive) | Source artefact |
|---|---|---|---|
| P | symmetric Parkinson-60 (centre 0; k × σ_park60 × √sessions × RISK_MULT) | +0.1135 | docs/ensemble_e1_195_91_102/score_e1_91_102.json, arm P |
| H | hybrid QRF-Parkinson (stored QRF q50 centre, symmetric Parkinson-60 width) | +0.113, CI [0.044, 0.207] | docs/hybrid_qrf_parkinson_91plus/score_hybrid_qrf_park_91_102.txt |
| A | asymmetric Parkinson-60 (per-side sigmas, symmetric fallback) | +0.109, CI [0.071, 0.162] | docs/asymmetric_band_91plus/score_asym_91_102.txt |
| S | range-location shift + asymmetric (187 variant A; 188 is the same band with fuller reporting — ONE component, per docs/ensemble_of_challengers_193_design.md) | +0.107, CI [0.066, 0.162] | docs/range_location_shift_91plus/score_range_shift_91_102.txt |

Note on S: the range_location_shift_91plus README marks its artefacts STALE
(produced with the earlier r21 denominator; not regenerated). The +0.107
reading is recorded as the selection evidence that was in front of the
decision; S is secondary (section 3), so no verdict ever rests on it.

## 3. Primary candidate

The PRIMARY CANDIDATE is P, the symmetric Parkinson-60 band.

Rationale: P carries the top descriptive reading of the frozen set (+0.1135)
AND the smallest tuning surface — a volatility-scaled band with the frozen v2
k, no fitted centre, no stored model, no per-ticker parameters. Of the set it
has the fewest fitted choices, so its descriptive lead is the least exposed to
selection overfitting. H's +0.113 is within noise of P at far greater
complexity (a stored QRF centre with its own fit history); complexity that
buys no measured separation does not get the primary slot.

All other frozen challengers (H, A, S) are SECONDARY: descriptive reporting
only, on the same post-registration clusters, until the primary's verdict
lands. A secondary is never promoted on descriptive readings; if the primary
is rejected, any successor trial needs its own registration.

## 4. The metric and the gate

Unchanged adoption bar (the loop bar, as in every pre-registration since
INS-IMPROVE-167):

On the month horizon, on the verdict clusters of section 5:

1. RangeSkill (1 − mean Winkler(model) / mean Winkler(naive), bs.winkler_is
   default alpha) cutoff-clustered bootstrap CI lower bound > 0, AND
2. coverage cutoff-clustered CI overlaps [0.75, 0.85], AND
3. at least 10 cutoff clusters (cutoff dates, rows of a date carried
   together).

Bootstrap: 5000 reps, seed 20261125, resampling cutoff dates. Fewer than 10
clusters: print counts and reasons only, no coverage, skill or CI — the
scorer uses no verdict word below the bar.

Target: +0.10 month RangeSkill stands as the product target (loop T2). The
gate above decides adoption; the target is reported beside the verdict, not
folded into it.

## 5. The counting rule

The verdict rests ONLY on cutoff clusters accruing AFTER this registration's
date (2026-12-01). The 2 existing clusters (2025-08-15, 2025-11-14) are
descriptive evidence used for selection in sections 2–3; they are never
verdict evidence and are not counted toward the 10.

Cells 91–102 remain untouched by tuning throughout: no member of the frozen
set is fitted, re-fitted or adjusted on any 91+ cell, before or after this
registration. Fits, where a secondary needs one, use training windows only,
as the loop protocol already requires.

Cluster arrival is expected at roughly one per week; the verdict is expected
to need about 8 further clusters. The wait is the trial.

## 6. The measurement reset (companion requirements)

Part of this registration; the verdict is not valid without both.

(a) Baseline. The naive reference of the RangeSkill denominator must be a
genuinely naive band, defined explicitly: the naive band as in the existing
scorers (benchmarks/replay_band_candidates.py, naive_half) — zero-move centre,
close-to-close σ60 — and NOT the production v2 band or any re-parametrisation
of it. The DOOMSDAY finding stands behind this clause: v2's k (1.15/1.28/1.20)
against the naive 1.2816 made the frozen scoreboard a measurement of a band
against itself.

(b) Forward path. RangeSkill must be computed on the forward-ledger path as
well as the backtest grid, under the same gate and counting rule, reported
separately and never pooled (the per-source separation of the existing
pre-registrations). A grid verdict without the forward-path computation is
incomplete; a forward reading below 10 clusters is counts only.

## 7. Flip conditions

This registration is VOID, and the burn question returns to Muhammad with the
panel reconvened, if either appears:

- Cluster arrival falls well below one per week, sustained — the trial's
  horizon stretches past usefulness (Ins's stated flip condition, adopted).
- Evidence appears that cells 91–102 were contaminated by challenger tuning —
  the holdout the counting rule protects no longer exists, and not burning
  costs nothing because there is nothing left to protect.

Short of a flip condition, nothing re-opens this registration: not a
descriptive reading, not a new challenger, not a panel round.

## Counts first, no over-reading

Any scorer run under this registration prints captures, rows, cutoff clusters
and tickers before any statistic, lists every excluded row with its reason,
and uses no verdict word in its output below the 10-cluster bar. A
variants-tried log is kept beside every reading, as the loop already requires.
