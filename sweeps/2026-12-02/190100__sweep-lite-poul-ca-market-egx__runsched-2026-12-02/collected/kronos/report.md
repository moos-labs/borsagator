# Kronos-small forecast — POUL.CA

- Model: `NeoQuasar/Kronos-small` with tokenizer `NeoQuasar/Kronos-Tokenizer-base` (CPU inference, seed 42, T=1.0, top_p=0.9, samples=32 draws aggregated per step by median; forecast.csv also carries close_p10/close_p90 across draws)
- Data source: yahooquery (yfinance is never used for Cairo tickers — Africa/Cairo DST crash; rows before 2019-01-01 dropped as corrupted)
- Context window used: 2026-09-28 to 2026-11-30 — 44 sessions
- Context supplied to Kronos: 44 sessions, no truncation needed (max_context=512; upstream predict() normalises over all supplied bars but attends over only the last max_context — borsagator #436)
- Upstream Kronos commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (pinned target: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`)
- Hugging Face revisions: model `NeoQuasar/Kronos-small` @ 901c26c1332695a2a8f243eb2f37243a37bea320; tokenizer `NeoQuasar/Kronos-Tokenizer-base` @ 0e0117387f39004a9016484a186a908917e22426
- Dependency versions: torch 2.15.0+cpu, pandas 2.2.2, numpy 2.5.5, transformers not installed, yahooquery 2.4.1
- Preferred post-merger context (from 2026-09-28) was accepted; no fallback needed.
- Last actual close: 7.139999866485596 on 2026-11-30
- Forecast horizon: next 21 sessions (Sun–Thu calendar; exchange holidays not modelled)

## Forecasted close path

- 2026-12-01: 7.1578
- 2026-12-02: 7.1943
- 2026-12-03: 7.3129
- 2026-12-06: 7.3042
- 2026-12-07: 7.3524
- 2026-12-08: 7.4533
- 2026-12-09: 7.4642
- 2026-12-10: 7.4711
- 2026-12-13: 7.5007
- 2026-12-14: 7.4959
- 2026-12-15: 7.5182
- 2026-12-16: 7.5241
- 2026-12-17: 7.4938
- 2026-12-20: 7.5357
- 2026-12-21: 7.568
- 2026-12-22: 7.6488
- 2026-12-23: 7.705
- 2026-12-24: 7.7861
- 2026-12-27: 7.8047
- 2026-12-28: 7.9624
- 2026-12-29: 8.1093

**Change over the 21 sessions (last forecasted close vs last actual close): +13.58%**

## Caveat

Independent evaluations show Kronos direction accuracy near coin-flip — this forecast is a research lens, not a trading signal. Kronos is a sampling model: reruns can differ. Do not trade on this output alone.
