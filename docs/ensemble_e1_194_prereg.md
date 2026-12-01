# E1 ensemble scorer: pre-registration (INS-IMPROVE-194)

Status: pre-registered before any scoring. This PR contains the scorer, its tests and this document. It contains no real-data run.

Source of the decisions: Slack thread 1795818091.610649, message ts 1795916037.797159 (Moos), which supersedes ts 1795915803.901869. Both were read by the implementing agent. The message reached the implementer through the cycle's relayed dispatch; Slack text cannot authenticate its author, so the cycle's merge decision is what makes this binding.

## Decisions carried

1. Selection caveat confirmed. The cells 91-102 score is descriptive only. KEEP is reachable only on future untouched cells with at least 10 clusters per horizon, with the ensemble frozen as scored.
2. Option 2 with bindings:
   a. No regeneration of the 91-102 centres. The stored pre-986c q50 stands.
   b. The 48-90 describe covers P and A only and is labelled PARTIAL.
   c. E2 (fitted weights) is HELD and not implemented. The scorer has no fit mode that runs: `fit` is always refused.
3. S stays. K=4, lambda 0.25, cap 0.25 fixed. No refit, no new shift term.

## Ensemble

E1 is the equal-weight mean of the lower edges and of the upper edges of four components: P (Parkinson band), A (asymmetric band), H (hybrid QRF plus Parkinson), S (shift plus asymmetric). The components' edges are read from the committed per-row score files for cells 91-102:

- docs/asymmetric_band_91plus/score_asym_91_102.json (A)
- docs/hybrid_qrf_parkinson_91plus/score_hybrid_qrf_park_91_102.json (H and P)
- docs/shift_plus_asymmetric_91plus/score_shift_asym_91_102.json (S)

A row is scored only if all three files carry it, agree on real, is_naive and is_v2, and the stored Winkler score of A, H and S matches the score recomputed from the edges. Every other row is listed with its reason.

## Comparators

Frozen v2 on the same rows, and each component on the same rows. Also four leave-one-out arms (E1-P, E1-A, E1-H, E1-S). The arms are descriptive. The keep rule applies to E1 only.

## Protocol

- Cutoff-clustered bootstrap, 5000 reps, seed 20261125. The scorer refuses any other reps or seed.
- Fit cells 1-47 only; the scorer refuses any other fit range, and refuses every fit while E2 is held.
- Score cells 91-102 only; the scorer refuses any other score range. Describe cells 48-90 (P and A only, PARTIAL).
- The 91-102 scoring run is a follow-up after this PR merges. It is not in this PR. It runs once.

## Keep rule (my reading of the loop bar; benchmarks/loop_bar.py is not in this branch's base, so it is not imported)

On every horizon: the cutoff-clustered CI lower bound of the arm's RangeSkill is above 0. Frozen v2's RangeSkill and the arm-minus-v2 difference with its CI are printed beside it on the same rows, but the implemented rule does not test the difference. If the loop bar requires the difference to clear 0, that is a one-line change to be settled before the run, the coverage CI overlaps [0.75, 0.85] with width at most 0.15, and there are at least 10 clusters. With fewer than 10 clusters on any horizon the output is COUNTS ONLY: counts and reasons, no KEEP or REJECT word. The 91-102 run has 2 clusters per horizon and is therefore COUNTS ONLY. The partial 48-90 describe is always COUNTS ONLY.

## Convexity

With equal weights, E1's RangeSkill is at least the mean component RangeSkill on any fixed row set, because the Winkler score is convex in the edges. The scorer prints the gap per horizon. This is a property check, not evidence of skill.

## Not measured here

No real data was scored in this PR. No performance number is stated.
