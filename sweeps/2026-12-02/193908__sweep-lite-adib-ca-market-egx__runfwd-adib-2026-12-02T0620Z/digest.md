# 🐊 Borsagator digest — sweep-lite ADIB.CA market=EGX
<!-- borsagator-digest-status: complete -->

Started 2026-12-02 19:33 UTC · finished 19:39 UTC · 14 tools

| Tool | Category | Status | Key results | Run |
|---|---|---|---|---|
| yahooquery | data | ok | rows_ADIB.CA.csv=1210; ADIB.CA.csv_last_date=2026-11-30; ADIB.CA.csv_last_close=48.470001220703125 | — |
| openbb | data | ok | rows_ADIB_CA.csv=484; ADIB_CA.csv_last_date=2026-12-01; ADIB_CA.csv_last_close=48.5 | — |
| egx-data | data | ok | ticker=ADIB.CA; symbol=ADIB; rows_egxpy_adib.csv=3000; egxpy_adib.csv_last_date=2026-12-02; egxpy_adib.csv_last_close=47.8 | — |
| pandas-ta | technicals | ok | macd_signal=-0.294; ticker=ADIB.CA; date=2026-12-01; open=48.47; high=48.85 | — |
| talib | technicals | ok | ticker=ADIB.CA; drop_before=2019-01-01; rows_fetched=6540; rows_used=1936; last_date=2026-12-01 | — |
| quantstats | stats | ok | ticker=POUL.CA; source=Yahoo chart API (direct, via requests); exchange_tz=Africa/Cairo; rows=2192; rows_ohlc.csv=2192 | — |
| vectorbt | backtest | ok | rows_poul_ohlc.csv=2441; poul_ohlc.csv_last_close=7.070000171661377 | — |
| financetoolkit | fundamentals | ok | rows_statements.csv=13 | — |
| finbert | sentiment | ok | ticker=ADIB.CA; window_days=30; english=40; translated=0; arabic_skipped=90 | — |
| finbert-tone | sentiment | ok | ticker=ADIB.CA; window_days=30; english=40; translated=0; arabic_skipped=90 | — |
| financial-roberta | sentiment | ok | ticker=ADIB.CA; window_days=30; english=40; translated=0; arabic_skipped=90 | — |
| kronos | forecast | ok | rows_forecast.csv=21; forecast.csv_last_date=2026-12-29; forecast.csv_last_close=46.4186 | — |
| financedatabase | data | ok | count=11; method=show_options(selection=...); rows_egypt_equities.csv=50; rows_us_sector_equities.csv=50 | — |
| news-disclosure | news | ok | ticker=ADIB.CA; fetched_at=2026-12-02T19:39:07Z; tool=news-disclosure; news_count=27; disclosure_count=4 | — |

_Verdicts are each tool's own, preserved as reported — Borsagator never averages them into one score._

---

## 🎯 Ensemble forecast (synthesizer v2)

Base price 47.8 (egx-data/egxpy_adib.csv, 2026-12-02). Daily volatility σ 2.26% (egx-data/egxpy_adib.csv (σ60=0.0226, σ10=0.0156)). Kronos forecast rows are trading sessions — horizons read the row at the ledger's session count directly (price-series density 0.66/day). News risk: **shock** — capital event: Adib Raises Dh1.75 Billion As Rights Issue Attracts Over Dh13 Billion In Subscriptions - M.
Ranges are the calibrated range (issue #594): centre 0, half-width k × σ60 × √(ledger sessions), k = 1.15 / 1.28 / 1.20. The risk overlay widens the range only (multiplier untested). Confidence is provisional (uncalibrated) until the scoring ledger has history.

Applied weights (frozen-v2): price-forecast ×1, technicals ×1, sentiment ×1, agent ×1, fundamentals ×1.

| Horizon | Direction | Expected | Range | Confidence |
|---|---|---|---|---|
| day | ➡ flat | +0.00% | -3.90% … +3.90% | 0.30 |
| week | ➡ flat | +0.00% | -9.71% … +9.71% | 0.30 |
| month | ➡ flat | +0.00% | -18.65% … +18.65% | 0.30 |

Family scores (−1…+1): technicals +0.30, sentiment +0.33, agent —, fundamentals +0.40, price-forecast -0.14.
Headline is the centre-0 range; family tilts are shadow challengers (tilt_centre_pct in ensemble.json), adopted only if they pass the RangeSkill gate (#594).

---

## 📊 Benchmark freeze (v1)

Frozen entrants: family-technicals, family-sentiment, family-fundamentals, kronos-alone, raw-llm-cohere, buy-and-hold.
Absent entrants: family-price-forecast (family-did-not-vote); family-agent (family-did-not-vote).

Frozen files live under `benchmark/` in this sweep dir; the calibration ledger scores them in a separate benchmark table (issue #79).


_Merged on the worker (borsagator-worker-6) at `sweeps/2026-12-02/193908__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-02T0620Z`; point-in-time inputs in `worker-runs/2026-12-02/fwd-adib-2026-12-02T0620Z`._
