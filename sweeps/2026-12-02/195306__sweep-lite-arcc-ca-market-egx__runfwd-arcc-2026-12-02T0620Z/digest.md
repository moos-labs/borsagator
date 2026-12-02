# 🐊 Borsagator digest — sweep-lite ARCC.CA market=EGX
<!-- borsagator-digest-status: complete -->

Started 2026-12-02 19:45 UTC · finished 19:53 UTC · 14 tools

| Tool | Category | Status | Key results | Run |
|---|---|---|---|---|
| yahooquery | data | ok | rows_ARCC.CA.csv=1208; ARCC.CA.csv_last_date=2026-11-30; ARCC.CA.csv_last_close=67.1500015258789 | — |
| openbb | data | ok | rows_ARCC_CA.csv=484; ARCC_CA.csv_last_date=2026-12-01; ARCC_CA.csv_last_close=68.5999984741211 | — |
| egx-data | data | ok | ticker=ARCC.CA; symbol=ARCC; rows_egxpy_arcc.csv=3000; egxpy_arcc.csv_last_date=2026-12-02; egxpy_arcc.csv_last_close=67.88 | — |
| pandas-ta | technicals | ok | macd_signal=0.0309; ticker=ARCC.CA; date=2026-12-01; open=67.15; high=68.79 | — |
| talib | technicals | ok | ticker=ARCC.CA; drop_before=2019-01-01; rows_fetched=3093; rows_used=1934; last_date=2026-12-01 | — |
| quantstats | stats | ok | ticker=POUL.CA; source=Yahoo chart API (direct, via requests); exchange_tz=Africa/Cairo; rows=2192; rows_ohlc.csv=2192 | — |
| vectorbt | backtest | ok | rows_poul_ohlc.csv=2441; poul_ohlc.csv_last_close=7.070000171661377 | — |
| financetoolkit | fundamentals | ok | rows_statements.csv=17 | — |
| finbert | sentiment | ok | ticker=ARCC.CA; window_days=30; english=28; translated=0; arabic_skipped=22 | — |
| finbert-tone | sentiment | ok | ticker=ARCC.CA; window_days=30; english=28; translated=0; arabic_skipped=22 | — |
| financial-roberta | sentiment | ok | ticker=ARCC.CA; window_days=30; english=28; translated=0; arabic_skipped=22 | — |
| kronos | forecast | ok | rows_forecast.csv=21; forecast.csv_last_date=2026-12-29; forecast.csv_last_close=63.8768 | — |
| financedatabase | data | ok | count=11; method=show_options(selection=...); rows_egypt_equities.csv=50; rows_us_sector_equities.csv=50 | — |
| news-disclosure | news | ok | ticker=ARCC.CA; fetched_at=2026-12-02T19:53:04Z; tool=news-disclosure; news_count=37; disclosure_count=7 | — |

_Verdicts are each tool's own, preserved as reported — Borsagator never averages them into one score._

---

## 🎯 Ensemble forecast (synthesizer v2)

Base price 67.88 (egx-data/egxpy_arcc.csv, 2026-12-02). Daily volatility σ 2.84% (egx-data/egxpy_arcc.csv (σ60=0.0284, σ10=0.0190)). Kronos forecast rows are trading sessions — horizons read the row at the ledger's session count directly (price-series density 0.66/day). News risk: **shock** — earnings event: Arabian Cement stock: Nine-month net profit rises 20.2% - ad-hoc-news.de.
Ranges are the calibrated range (issue #594): centre 0, half-width k × σ60 × √(ledger sessions), k = 1.15 / 1.28 / 1.20. The risk overlay widens the range only (multiplier untested). Confidence is provisional (uncalibrated) until the scoring ledger has history.

Applied weights (frozen-v2): price-forecast ×1, technicals ×1, sentiment ×1, agent ×1, fundamentals ×1.

| Horizon | Direction | Expected | Range | Confidence |
|---|---|---|---|---|
| day | ➡ flat | +0.00% | -4.90% … +4.90% | 0.30 |
| week | ➡ flat | +0.00% | -12.18% … +12.18% | 0.30 |
| month | ➡ flat | +0.00% | -23.41% … +23.41% | 0.30 |

Family scores (−1…+1): technicals +0.30, sentiment +0.15, agent —, fundamentals +0.40, price-forecast -0.23.
Headline is the centre-0 range; family tilts are shadow challengers (tilt_centre_pct in ensemble.json), adopted only if they pass the RangeSkill gate (#594).

---

## 📊 Benchmark freeze (v1)

Frozen entrants: family-technicals, family-sentiment, family-fundamentals, kronos-alone, raw-llm-cohere, buy-and-hold.
Absent entrants: family-price-forecast (family-did-not-vote); family-agent (family-did-not-vote).

Frozen files live under `benchmark/` in this sweep dir; the calibration ledger scores them in a separate benchmark table (issue #79).


_Merged on the worker (borsagator-worker-6) at `sweeps/2026-12-02/195306__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-02T0620Z`; point-in-time inputs in `worker-runs/2026-12-02/fwd-arcc-2026-12-02T0620Z`._
