# 🐊 Borsagator digest — sweep-lite CLHO.CA market=EGX
<!-- borsagator-digest-status: complete -->

Started 2026-12-02 20:42 UTC · finished 20:46 UTC · 14 tools

| Tool | Category | Status | Key results | Run |
|---|---|---|---|---|
| yahooquery | data | ok | rows_CLHO.CA.csv=1208; CLHO.CA.csv_last_date=2026-11-30; CLHO.CA.csv_last_close=14.75 | — |
| openbb | data | ok | rows_CLHO_CA.csv=484; CLHO_CA.csv_last_date=2026-12-01; CLHO_CA.csv_last_close=14.5 | — |
| egx-data | data | ok | ticker=CLHO.CA; symbol=CLHO; rows_egxpy_clho.csv=2580; egxpy_clho.csv_last_date=2026-12-02; egxpy_clho.csv_last_close=14.21 | — |
| pandas-ta | technicals | ok | macd_signal=-0.0409; ticker=CLHO.CA; date=2026-12-01; open=14.75; high=14.85 | — |
| talib | technicals | ok | ticker=CLHO.CA; drop_before=2019-01-01; rows_fetched=2466; rows_used=1934; last_date=2026-12-01 | — |
| quantstats | stats | ok | ticker=POUL.CA; source=Yahoo chart API (direct, via requests); exchange_tz=Africa/Cairo; rows=2192; rows_ohlc.csv=2192 | — |
| vectorbt | backtest | ok | rows_poul_ohlc.csv=2441; poul_ohlc.csv_last_close=7.070000171661377 | — |
| financetoolkit | fundamentals | ok | rows_statements.csv=17 | — |
| finbert | sentiment | ok | ticker=CLHO.CA; window_days=30; english=4; translated=0; arabic_skipped=1 | — |
| finbert-tone | sentiment | ok | ticker=CLHO.CA; window_days=30; english=4; translated=0; arabic_skipped=1 | — |
| financial-roberta | sentiment | ok | ticker=CLHO.CA; window_days=30; english=4; translated=0; arabic_skipped=1 | — |
| kronos | forecast | ok | rows_forecast.csv=21; forecast.csv_last_date=2026-12-29; forecast.csv_last_close=13.5905 | — |
| financedatabase | data | ok | count=11; method=show_options(selection=...); rows_egypt_equities.csv=50; rows_us_sector_equities.csv=50 | — |
| news-disclosure | news | ok | ticker=CLHO.CA; fetched_at=2026-12-02T20:46:41Z; tool=news-disclosure; news_count=33; disclosure_count=1 | — |

_Verdicts are each tool's own, preserved as reported — Borsagator never averages them into one score._

---

## 🎯 Ensemble forecast (synthesizer v2)

Base price 14.21 (egx-data/egxpy_clho.csv, 2026-12-02). Daily volatility σ 1.96% (egx-data/egxpy_clho.csv (σ60=0.0196, σ10=0.0135)). Kronos forecast rows are trading sessions — horizons read the row at the ledger's session count directly (price-series density 0.66/day). News risk: **shock** — earnings event: Cleopatra Hospital Company’s consolidated profits down 16% YoY in 2022 - آراب فاينانس; legal event: جمال الكشكي: العالم كله خاسر من الحروب والصراعات الراهنة - اليوم السابع.
Ranges are the calibrated range (issue #594): centre 0, half-width k × σ60 × √(ledger sessions), k = 1.15 / 1.28 / 1.20. The risk overlay widens the range only (multiplier untested). Confidence is provisional (uncalibrated) until the scoring ledger has history.

Applied weights (frozen-v2): price-forecast ×1, technicals ×1, sentiment ×1, agent ×1, fundamentals ×1.

| Horizon | Direction | Expected | Range | Confidence |
|---|---|---|---|---|
| day | ➡ flat | +0.00% | -3.39% … +3.39% | 0.30 |
| week | ➡ flat | +0.00% | -8.43% … +8.43% | 0.30 |
| month | ➡ flat | +0.00% | -16.20% … +16.20% | 0.30 |

Family scores (−1…+1): technicals +0.45, sentiment -0.15, agent —, fundamentals -0.35, price-forecast -0.24.
Headline is the centre-0 range; family tilts are shadow challengers (tilt_centre_pct in ensemble.json), adopted only if they pass the RangeSkill gate (#594).

---

## 📊 Benchmark freeze (v1)

Frozen entrants: family-technicals, family-sentiment, family-fundamentals, kronos-alone, raw-llm-cohere, buy-and-hold.
Absent entrants: family-price-forecast (family-did-not-vote); family-agent (family-did-not-vote).

Frozen files live under `benchmark/` in this sweep dir; the calibration ledger scores them in a separate benchmark table (issue #79).


_Merged on the worker (borsagator-worker-6) at `sweeps/2026-12-02/204642__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-02T0620Z`; point-in-time inputs in `worker-runs/2026-12-02/fwd-clho-2026-12-02T0620Z`._
