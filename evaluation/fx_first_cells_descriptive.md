# FX first descriptive cell set (numbers only)

> STALENESS CAVEAT (INS-FIX-990y): the numbers below are NOT regenerated with the current scorer. Cells end last_cutoff 2025-12-30 and clusters 81/18 are stale; pending regeneration from the pinned FX store snapshot, which is not in the repo and was not reachable when this caveat was added.

Training block only (sessions 2019-01-01 to before 2026-01-01; EGP from 2024-03-07, 2024-03-06 excluded). Cutoffs every h sessions (non-overlapping), cluster = calendar month of the cutoff. Bands are +/- k x sigma60 x sqrt(h) on the h-session log close-to-close move (pp); v2 k = frozen EGX values {'day': 1.15, 'week': 1.28, 'month': 1.2}, not refit; naive k = 1.2816. Bootstrap: 5000 reps, seed 20261125, whole-cluster resampling.

| Cell | Horizon / rows | n | clusters | v2 IS | naive IS | RangeSkill v2 vs naive [95% CI] | cov v2 [CI] | cov naive [CI] | RW mean abs move pp | share up |
|---|---|---|---|---|---|---|---|---|---|---|
| EURUSD | day/all_rows | 1528 | 81 | 1.7049 | 1.7055 | 0.0003 [-0.0087, 0.0103] | 0.771 [0.746, 0.797] | 0.820 [0.797, 0.843] | 0.3646 | 0.491 |
| EURUSD | week/all_rows | 306 | 81 | 3.6923 | 3.6929 | 0.0002 [-0.0000, 0.0004] | 0.827 [0.777, 0.873] | 0.827 [0.777, 0.873] | 0.7910 | 0.480 |
| EURUSD | month/all_rows | 73 | 70 | 7.1286 | 7.1062 | -0.0032 [-0.0250, 0.0214] | 0.781 [0.681, 0.873] | 0.795 [0.699, 0.880] | 1.6877 | 0.534 |
| USDJPY | day/all_rows | 1528 | 81 | 2.1377 | 2.1458 | 0.0038 [-0.0060, 0.0143] | 0.777 [0.746, 0.807] | 0.817 [0.790, 0.845] | 0.4320 | 0.531 |
| USDJPY | week/all_rows | 306 | 81 | 4.7547 | 4.7550 | 0.0001 [-0.0001, 0.0003] | 0.797 [0.746, 0.846] | 0.797 [0.746, 0.846] | 0.9813 | 0.556 |
| USDJPY | month/all_rows | 73 | 70 | 9.8545 | 9.8569 | 0.0002 [-0.0196, 0.0232] | 0.781 [0.676, 0.873] | 0.795 [0.694, 0.882] | 1.9671 | 0.562 |
| USDEGP | day/all_rows | 330 | 18 | 1.1521 | 1.1758 | 0.0202 [0.0004, 0.0438] | 0.836 [0.780, 0.887] | 0.855 [0.793, 0.910] | 0.1972 | 0.458 |
| USDEGP | day/jump_days_excluded | 96 | 7 | counts only: 6 mature clusters, under 10, no statistic | | | | | | |
| USDEGP | week/all_rows | 66 | 18 | 2.3614 | 2.3629 | 0.0006 [0.0003, 0.0010] | 0.909 [0.851, 0.968] | 0.909 [0.851, 0.968] | 0.4506 | 0.409 |
| USDEGP | week/jump_days_excluded | 18 | 6 | counts only: 5 mature clusters, under 10, no statistic | | | | | | |
| USDEGP | month/all_rows | 16 | 16 | 4.5597 | 4.5772 | 0.0038 [-0.0461, 0.0637] | 0.812 [0.625, 1.000] | 0.812 [0.625, 1.000] | 1.0798 | 0.500 |
| USDEGP | month/jump_days_excluded | 3 | 3 | counts only: 3 mature clusters, under 10, no statistic | | | | | | |
