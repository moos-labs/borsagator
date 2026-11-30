# Kronos-small forecast — POUL.CA

- Model: `NeoQuasar/Kronos-small` with tokenizer `NeoQuasar/Kronos-Tokenizer-base` (CPU inference, seed 42, T=1.0, top_p=0.9, samples=32 draws aggregated per step by median; forecast.csv also carries close_p10/close_p90 across draws)
- Data source: yahooquery (yfinance is never used for Cairo tickers — Africa/Cairo DST crash; rows before 2019-01-01 dropped as corrupted)
- Context window used: 2026-09-28 to 2026-11-25 — 41 sessions
- Context supplied to Kronos: 41 sessions, no truncation needed (max_context=512; upstream predict() normalises over all supplied bars but attends over only the last max_context — borsagator #436)
- Upstream Kronos commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (pinned target: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`)
- Hugging Face revisions: model `NeoQuasar/Kronos-small` @ 901c26c1332695a2a8f243eb2f37243a37bea320; tokenizer `NeoQuasar/Kronos-Tokenizer-base` @ 0e0117387f39004a9016484a186a908917e22426
- Dependency versions: torch 2.15.0+cpu, pandas 2.2.2, numpy 2.5.5, transformers not installed, yahooquery 2.4.1
- Preferred post-merger context (from 2026-09-28) was accepted; no fallback needed.
- Last actual close: 6.730000019073486 on 2026-11-25
- Forecast horizon: next 21 sessions (Sun–Thu calendar; exchange holidays not modelled)

## Forecasted close path

- 2026-11-26: 6.7022
- 2026-11-29: 6.897
- 2026-11-30: 7.1319
- 2026-12-01: 7.2531
- 2026-12-02: 7.4243
- 2026-12-03: 7.564
- 2026-12-06: 7.6787
- 2026-12-07: 7.7703
- 2026-12-08: 7.7845
- 2026-12-09: 7.906
- 2026-12-10: 7.8477
- 2026-12-13: 7.9407
- 2026-12-14: 8.0198
- 2026-12-15: 8.1078
- 2026-12-16: 8.1096
- 2026-12-17: 8.2778
- 2026-12-20: 8.3298
- 2026-12-21: 8.4853
- 2026-12-22: 8.6004
- 2026-12-23: 8.6878
- 2026-12-24: 8.7949

**Change over the 21 sessions (last forecasted close vs last actual close): +30.68%**

## Caveat

Independent evaluations show Kronos direction accuracy near coin-flip — this forecast is a research lens, not a trading signal. Kronos is a sampling model: reruns can differ. Do not trade on this output alone.
