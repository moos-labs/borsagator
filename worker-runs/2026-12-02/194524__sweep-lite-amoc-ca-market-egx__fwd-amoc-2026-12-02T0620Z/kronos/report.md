# Kronos-small forecast — AMOC.CA

- Model: `NeoQuasar/Kronos-small` with tokenizer `NeoQuasar/Kronos-Tokenizer-base` (CPU inference, seed 42, T=1.0, top_p=0.9, samples=32 draws aggregated per step by median; forecast.csv also carries close_p10/close_p90 across draws)
- Data source: yahooquery (yfinance is never used for Cairo tickers — Africa/Cairo DST crash; rows before 2019-01-01 dropped as corrupted)
- Context window used: 2026-09-28 to 2026-11-30 — 44 sessions
- Context supplied to Kronos: 44 sessions, no truncation needed (max_context=512; upstream predict() normalises over all supplied bars but attends over only the last max_context — borsagator #436)
- Upstream Kronos commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (pinned target: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`)
- Hugging Face revisions: model `NeoQuasar/Kronos-small` @ 901c26c1332695a2a8f243eb2f37243a37bea320; tokenizer `NeoQuasar/Kronos-Tokenizer-base` @ 0e0117387f39004a9016484a186a908917e22426
- Dependency versions: torch 2.15.0+cpu, pandas 2.2.2, numpy 2.5.5, transformers not installed, yahooquery 2.4.1
- Preferred post-merger context (from 2026-09-28) was accepted; no fallback needed.
- Last actual close: 12.010000228881836 on 2026-11-30
- Forecast horizon: next 21 sessions (Sun–Thu calendar; exchange holidays not modelled)

## Forecasted close path

- 2026-12-01: 12.0263
- 2026-12-02: 12.053
- 2026-12-03: 12.1193
- 2026-12-06: 12.2012
- 2026-12-07: 12.2399
- 2026-12-08: 12.3478
- 2026-12-09: 12.3229
- 2026-12-10: 12.326
- 2026-12-13: 12.4055
- 2026-12-14: 12.382
- 2026-12-15: 12.4806
- 2026-12-16: 12.5054
- 2026-12-17: 12.5821
- 2026-12-20: 12.6524
- 2026-12-21: 12.6558
- 2026-12-22: 12.7882
- 2026-12-23: 12.9339
- 2026-12-24: 12.9465
- 2026-12-27: 13.0505
- 2026-12-28: 13.0366
- 2026-12-29: 13.0987

**Change over the 21 sessions (last forecasted close vs last actual close): +9.06%**

## Caveat

Independent evaluations show Kronos direction accuracy near coin-flip — this forecast is a research lens, not a trading signal. Kronos is a sampling model: reruns can differ. Do not trade on this output alone.
