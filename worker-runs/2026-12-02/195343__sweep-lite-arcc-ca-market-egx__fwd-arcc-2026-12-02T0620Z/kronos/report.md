# Kronos-small forecast — ARCC.CA

- Model: `NeoQuasar/Kronos-small` with tokenizer `NeoQuasar/Kronos-Tokenizer-base` (CPU inference, seed 42, T=1.0, top_p=0.9, samples=32 draws aggregated per step by median; forecast.csv also carries close_p10/close_p90 across draws)
- Data source: yahooquery (yfinance is never used for Cairo tickers — Africa/Cairo DST crash; rows before 2019-01-01 dropped as corrupted)
- Context window used: 2026-09-28 to 2026-11-30 — 44 sessions
- Context supplied to Kronos: 44 sessions, no truncation needed (max_context=512; upstream predict() normalises over all supplied bars but attends over only the last max_context — borsagator #436)
- Upstream Kronos commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (pinned target: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`)
- Hugging Face revisions: model `NeoQuasar/Kronos-small` @ 901c26c1332695a2a8f243eb2f37243a37bea320; tokenizer `NeoQuasar/Kronos-Tokenizer-base` @ 0e0117387f39004a9016484a186a908917e22426
- Dependency versions: torch 2.15.0+cpu, pandas 2.2.2, numpy 2.5.5, transformers not installed, yahooquery 2.4.1
- Preferred post-merger context (from 2026-09-28) was accepted; no fallback needed.
- Last actual close: 67.1500015258789 on 2026-11-30
- Forecast horizon: next 21 sessions (Sun–Thu calendar; exchange holidays not modelled)

## Forecasted close path

- 2026-12-01: 66.9736
- 2026-12-02: 66.7702
- 2026-12-03: 67.2218
- 2026-12-06: 66.9756
- 2026-12-07: 66.6669
- 2026-12-08: 66.5973
- 2026-12-09: 66.4698
- 2026-12-10: 66.1677
- 2026-12-13: 66.1948
- 2026-12-14: 65.5416
- 2026-12-15: 65.271
- 2026-12-16: 65.4323
- 2026-12-17: 65.3971
- 2026-12-20: 64.1968
- 2026-12-21: 63.7647
- 2026-12-22: 64.4274
- 2026-12-23: 64.0438
- 2026-12-24: 63.5378
- 2026-12-27: 63.9328
- 2026-12-28: 63.5254
- 2026-12-29: 63.8768

**Change over the 21 sessions (last forecasted close vs last actual close): -4.87%**

## Caveat

Independent evaluations show Kronos direction accuracy near coin-flip — this forecast is a research lens, not a trading signal. Kronos is a sampling model: reruns can differ. Do not trade on this output alone.
