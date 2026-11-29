# INS-IMPROVE-193: ensemble-of-challengers design (docs only)

Status: design only. No code, no scoring, no cell loaded. Every number below is copied
from a committed result file named next to it, or is marked "relayed, not read".
Spec: Slack C0C8EBZEF9U thread 1795818091.610649, ts 1795914341.667329.
Design choices that are mine, not the dispatch's, are marked **(mine)**.

## 1. What is combined

Four month-positive challengers, each an edge pair (lo, hi) in pp per row, all with the frozen
v2 k per horizon (day 1.15, week 1.28, month 1.20) and nothing refitted:

| id | band | centre | width | source (branch, head) |
|---|---|---|---|---|
| P | symmetric Parkinson-60 | 0 | k x sigma_park60 x sqrt(sessions) x RISK_MULT | ins/improve-006-a-parkinson-width (11b06ad0); its month +0.114 is relayed, not read |
| A | asymmetric Parkinson-60 (up and down day sigmas) | 0 | per-side, symmetric fallback under 10 days a side | ins/improve-184-asymmetric-band (d4b07814) |
| H | hybrid QRF-Parkinson | stored QRF q50 (181 arm a) | symmetric Parkinson-60 | ins/improve-185-hybrid-qrf-parkinson (753f9168) |
| S | shift + asymmetric | stored QRF q50 + range-location shift (lambda 0.25, cap 0.25, lookback 20, fixed a priori) | asymmetric Parkinson-60 | ins/improve-187-range-location-shift (81386174) and 188 (0ef9f29e); 187 variant A and 188 are the same band, 188 only reports more, so they are ONE component |

Committed descriptive RangeSkill vs naive, cells 91-102, 10 rows and 2 cutoff clusters per
horizon (read from docs/asymmetric_band_91plus/score_asym_91_102.txt,
docs/hybrid_qrf_parkinson_91plus/score_hybrid_qrf_park_91_102.txt,
docs/shift_plus_asymmetric_91plus/score_shift_asym_91_102.txt on the branches above):

| arm | day | week | month |
|---|---|---|---|
| A (184) | -0.003 | 0.019 | 0.109 |
| H (185) | -0.033 | 0.070 | 0.113 |
| S (188) | -0.039 | 0.017 | 0.107 |
| frozen v2 | -0.008 | -0.001 | 0.013 |

Day is negative for every component read. No verdict is drawn from 2 clusters.

Facts about the inputs that shape the design (from the code docstrings on those branches):
- The components are nested, not independent: S = H's centre + a shift + A's width; A is P with
  the sigma split by up and down days. Their edges are close to each other by construction.
- The QRF q50 centres are stored only for cells 91-102 (docs/dynamic_lambda_cap_191/README.md on
  ins/improve-192-dynamic-lambda-cap: "cells 1-47 have no stored QRF q50"). H and S therefore have
  no stored edges on cells 1-47 or 48-90. See section 4 for what that does to the fit.

## 2. Combination rule

**Primary (E1): edge-wise equal-weight mean.** For every row, ensemble lo = mean of the four lo
edges and hi = mean of the four hi edges. No parameter is fitted. **(mine)**

Why this and not the alternatives:
- Median of edges: with 4 nested components it is the mean of the middle two, so it throws away
  half the information and is not smoother. Not chosen.
- Winkler-optimal weights (E2, section 3): they have free parameters per horizon, and the only
  fit sample is small. The 192 fit on cells 1-47 had 46 captures, 132 rows, 8 cutoffs and 6
  tickers (numbers from the 02:59 dispatch text, relayed by the cycle) and collapsed to its null.
  Weights fitted on 8 cutoffs are more likely to track the sample than the process.
- Averaging edges (not averaging bands as sets, not averaging coverage decisions) keeps the
  ensemble one band with a defined lo and hi, so the same scorers apply unchanged.
- The interval score is convex in (lo, hi) for a fixed realised move: width plus a penalty
  that is max(0, lo - y, y - hi) times a positive constant (backtest_score.winkler_is, alpha 0.2).
  RangeSkill is 1 minus the ratio of summed scores to the naive summed score, so it is linear in the
  summed score. Therefore, on any fixed row set, for equal weights:
  `RangeSkill(E1) >= mean over components of RangeSkill(component)`, exactly.
  The gap `RangeSkill(E1) - mean(component RangeSkill)` is the only thing equal-weight edge
  averaging can add, and it is non-negative by construction. It is large only when the component
  edges disagree. Coverage has no such bound: it is a step function of the edges.

## 3. Weights per horizon

- E1 (primary): weight 1/4 on each of P, A, H, S for day, week and month. Same weights on every
  horizon. Nothing to fit.
- E2 (secondary, only if the cycle wants a fitted arm): per-horizon weights on the 4-simplex,
  grid step 0.25 (35 points), ties go to the point nearest equal weights, then lexicographic.
  **(mine)** Objective: mean Winkler interval score (alpha 0.2) on cells 1-47 rows of that
  horizon, as in 190 and 192. Null collapse, as in 192: if the fitted per-horizon best is not below
  the E1 Winkler mean by more than the 192 margin (ratio of fitted to equal-weight mean above
  0.995), E2 is set equal to E1 for that horizon and reported as collapsed.
- Leave-one-out arms (descriptive, no fit): E1 without P, without A, without H, without S. They
  answer "what does each part add" and cost nothing.
- Frozen v2 and each of the four components are always reported on the same rows as comparators.

## 4. Fit protocol

1. Fit (E2 only): cells 1-47 ONLY. Cells 48-90 and 91+ are never loaded in the fit run.
2. Describe: cells 48-90, the fitted (or E1) weights fixed, counts first.
3. Score: cells 91-102, once, 5000 reps, seed 20261125, cutoff-clustered bootstrap, one run, no
   refit, no second pass after seeing the output.
4. Refuse reps other than 5000, a seed other than 20261125, any fit outside 1-47, any score outside
   91-102, as 190 and 192 do.

Open dependency the cycle must settle before any implementation (I do not settle it): the QRF
centres for H and S do not exist for cells 1-47 or 48-90 as stored files.
- Option 1: regenerate walk-forward q50 for those cells with scripts/qrf_centre.py. This is the
  same code PR #986 review finding P2 changes (r21 feature). The 91-102 stored q50 was made with
  the old feature, so H and S numbers already scored on 91-102 would not match a regenerated
  centre. This is the scored-once question already flagged in 986c.
- Option 2: E1 needs no fit, so only the describe run (48-90) needs those centres; the score run
  uses the stored 91-102 q50 as 185 and 188 did.
- Option 3: drop H and S (K = 2 centre-0 components) and keep a design with no QRF dependency.
My pick: Option 2 with E1 as the primary arm, and E2 only after the cycle decides Option 1.

## 5. Keep rule

The loop bar, as written in benchmarks/loop_bar.py (read, not changed): untouched cells
(91 and above) only; per horizon, RangeSkill vs naive cutoff-clustered 95% CI lower bound above 0
AND the cutoff-clustered coverage CI overlaps [0.75, 0.85] with width at most 0.15; at least 10
cutoff clusters on EVERY horizon, otherwise COUNTS ONLY with no KEEP and no REJECT. KEEP needs all
three horizons to pass. **(mine, reading)** I read "keep rule = loop bar" as that function unchanged,
including the width limit and the all-horizons requirement, which the dispatch summary omits.
Consequences stated now:
- Cells 91-102 have 2 clusters per horizon, so a score there can only be COUNTS ONLY. No KEEP is
  reachable on 91-102.
- A KEEP is reachable only on future untouched cells with at least 10 clusters per horizon, with
  the ensemble frozen exactly as scored here.
- The ensemble minus frozen v2 RangeSkill with its CI is reported next to it as a descriptive line,
  because no KEEP is an adoption by itself.

## 6. Hard exclusions

- No fitting, weight choice, component choice or threshold choice on 91-102.
- No centre drift beyond what the listed components already contain. Variant B / 189 is void and
  is not a component. **(mine, reading)** Component S contains the fixed range-location shift
  (187 variant A, lambda 0.25, cap 0.25). The dispatch lists 187/188 as a component, so I keep S as
  scored, frozen, with no refit of lambda or cap and no new shift term. If "no centre drift" was
  meant to exclude S too, the design becomes P, A, H (K = 3): confirm.
- No component added after any result is seen. No component with a parameter refitted here.
- No QRF, 48-90 or 91+ row in the E2 fit. No re-score of 91-102 for any reason.
- Closed routes stay closed (conformal, dynamic lambda/cap 192, day-k calibration is not a
  component here).

## 7. Falsification, up front

Every component is day-negative (table above). The design's stated expectation is that the
ensemble stays day-negative:
- By section 2, E1 day RangeSkill is at least the mean of its four components' day RangeSkill, and
  the three components read have day -0.003, -0.033 and -0.039. The ensemble can beat that mean
  only by the convexity gap, and the gap is small when the components nearly coincide, as nested
  bands do.
- The ensemble does not move any centre or any day-k scale, so it does not address the day
  under-coverage the components show (coverage 0.400 for each arm read) either; the weights
  cannot fix a bias every part shares.
- What the ensemble adds that the parts lack: only (a) the non-negative convexity gap, reported per
  horizon, and (b) averaging out component-specific estimation noise in the edges (the 60-bar
  sigma, the QRF centre). Both are small by design, and (b) is not measurable at 2 clusters.
- The design is wrong about the ensemble if day is NOT negative at the descriptive score, or if the
  convexity gap per horizon is large relative to the components' spread. Either is reported as
  found, descriptive, with no rescue: no day-only weights, no extra component, no rescoring.
- A day-negative ensemble is the expected outcome, not a failure of the process, and cannot be
  KEEP (the loop bar needs day to pass).

## 8. Selection caveat (read this before using any 91-102 number)

The four components were chosen because they were month-positive on cells 91-102. That
selection used the hold-out. An ensemble of them scored on the same 91-102 rows is therefore
descriptive only; its month number is expected to look good by construction, and it carries no
evidence about future cells. Only a forward run on cells beyond 102, frozen as above, is evidence.

## 9. Not done / not measured

No row of any cell was loaded, no band was computed, no ensemble number exists. The Parkinson (P)
numbers are relayed, not read. Component scripts were read from their branches for definitions only.
