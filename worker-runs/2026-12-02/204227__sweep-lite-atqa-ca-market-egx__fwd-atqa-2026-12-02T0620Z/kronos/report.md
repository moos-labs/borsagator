# Kronos-small forecast — ATQA.CA

- Model: `NeoQuasar/Kronos-small` with tokenizer `NeoQuasar/Kronos-Tokenizer-base` (CPU inference, seed 42, T=1.0, top_p=0.9, samples=32 draws aggregated per step by median; forecast.csv also carries close_p10/close_p90 across draws)
- Data source: yahooquery (yfinance is never used for Cairo tickers — Africa/Cairo DST crash; rows before 2019-01-01 dropped as corrupted)
- Context window used: 2026-09-28 to 2026-11-30 — 44 sessions
- Context supplied to Kronos: 44 sessions, no truncation needed (max_context=512; upstream predict() normalises over all supplied bars but attends over only the last max_context — borsagator #436)
- Upstream Kronos commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (pinned target: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`)
- Hugging Face revisions: model `NeoQuasar/Kronos-small` @ 901c26c1332695a2a8f243eb2f37243a37bea320; tokenizer `NeoQuasar/Kronos-Tokenizer-base` @ 0e0117387f39004a9016484a186a908917e22426
- Dependency versions: torch 2.15.0+cpu, pandas 2.2.2, numpy 2.5.5, transformers not installed, yahooquery 2.4.1
- Preferred post-merger context (from 2026-09-28) was accepted; no fallback needed.
- Last actual close: 9.579999923706055 on 2026-11-30
- Forecast horizon: next 21 sessions (Sun–Thu calendar; exchange holidays not modelled)

## Forecasted close path

- 2026-12-01: 9.3735
- 2026-12-02: 9.5989
- 2026-12-03: 9.7182
- 2026-12-06: 9.7846
- 2026-12-07: 9.585
- 2026-12-08: 9.6263
- 2026-12-09: 9.7321
- 2026-12-10: 9.8166
- 2026-12-13: 9.6719
- 2026-12-14: 9.6087
- 2026-12-15: 9.5773
- 2026-12-16: 9.5779
- 2026-12-17: 9.5399
- 2026-12-20: 9.4736
- 2026-12-21: 9.435
- 2026-12-22: 9.436
- 2026-12-23: 9.5284
- 2026-12-24: 9.4339
- 2026-12-27: 9.5317
- 2026-12-28: 9.5967
- 2026-12-29: 9.5103

**Change over the 21 sessions (last forecasted close vs last actual close): -0.73%**

## Caveat

Independent evaluations show Kronos direction accuracy near coin-flip — this forecast is a research lens, not a trading signal. Kronos is a sampling model: reruns can differ. Do not trade on this output alone.
