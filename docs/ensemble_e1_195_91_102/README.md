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
