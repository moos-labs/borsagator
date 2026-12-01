# E1 scored record, cells 91-102 (INS-IMPROVE-195)

Run once, exactly as pre-registered in docs/ensemble_e1_194_prereg.md. Commit used: f8beb4c14f32 (PR #1009 merge). Scorer, inputs and registry are byte-identical on main 76b7a82d.
Command: python3 scripts/score_ensemble_e1_194.py score --min-cell 91 --max-cell 102 --json docs/ensemble_e1_195_91_102/score_e1_91_102.json
Full output: run_output.txt. Machine record: score_e1_91_102.json.

COUNTS ONLY. 2 cutoff clusters per horizon (need 10). No verdict. Descriptive, selection caveat applies.

| horizon | n | clusters | tickers | E1 coverage | E1 RangeSkill | frozen v2 coverage | frozen v2 RangeSkill |
|---|---|---|---|---|---|---|---|
| day | 10 | 2 | 5 | 0.400 | -0.019 | 0.700 | -0.008 |
| week | 10 | 2 | 5 | 0.700 | 0.043 | 0.600 | -0.001 |
| month | 10 | 2 | 5 | 0.800 | 0.113 | 0.800 | 0.013 |

Rows scored 30, not scored 0, excluded upstream 6 (NVDA 2025-08-15 and 2025-11-14, all horizons; listed in run_output.txt).
Cluster bootstrap CIs (5000 reps, seed 20261125) are in run_output.txt.

## Re-pin to main 6eae6bbd (INS-E1-REPIN, issue #1092)

Docs only. No number in this record, in score_e1_91_102.json or in run_output.txt changed.

The first paragraph names main 76b7a82d as the byte-identity reference. Main is now 6eae6bbd91af427018aecf46f4fdc9e38ba6037d. The files below were hashed on that commit (sha256 of the committed bytes); the three inputs match the sha256 and byte counts this record lists and the registry registers, and the three inputs, the registry and the scorer are byte-identical on f8beb4c14f32, 76b7a82d and 6eae6bbd (compared with git show).

| file | bytes | sha256 |
|---|---|---|
| docs/asymmetric_band_91plus/score_asym_91_102.json | 15546 | ed2a9bb7d87784723ca6328bfa4a775e0c00b911f2bb3a858d246e511c6a44fe |
| docs/hybrid_qrf_parkinson_91plus/score_hybrid_qrf_park_91_102.json | 11327 | 368613dfcae3297450c7dcb97ba6ffadad0a2a95f1cbf05743372bd2216f90b4 |
| docs/shift_plus_asymmetric_91plus/score_shift_asym_91_102.json | 16434 | fa4ca93c3c56b5df68fd5dc6105011662a3ca1a5477610587df09a308d8c9c02 |
| docs/ensemble_e1_194_input_registry.json | 804 | 6e5c9ec94e91e9c0cfc0c695a7ed643c8ff20841eb860660798af68c48e31a18 |
| scripts/score_ensemble_e1_194.py | 20896 | a80e371aed5b136fa0995ff3e6965f728f5a7d0e0b4c8b161180bfe7cbf7162b |
| docs/ensemble_e1_195_91_102/score_e1_91_102.json | 92345 | 00c8b691882b5e218e90a4aeaa72397966059253433008119520a738c67dda6e |
| docs/ensemble_e1_195_91_102/run_output.txt | 8438 | af36ced3f8a0a6d074104dcf88fd3e1ddd157c02ecb4342c0c5122b517413a2e |

Scope of this record: cells 91-102 only. That is outside the decided 1-90 loop window, so it moves no frozen scoreboard number and is not a scored iteration. It stays counts only (2 cutoff clusters per horizon, the loop bar needs 10), with no verdict.

Wording: "outside the 179 row set" in score_e1_91_102.json and run_output.txt refers to the 30-row INS-IMPROVE-179 set (5 tickers x 2 cutoffs x 3 horizons), not to 179 rows. Those machine files are left as produced.
