# 🐊 Borsagator digest — sweep-lite ATQA.CA market=EGX
<!-- borsagator-digest-status: complete -->

Started 2026-12-02 20:37 UTC · finished 20:42 UTC · 14 tools

| Tool | Category | Status | Key results | Run |
|---|---|---|---|---|
| yahooquery | data | ok | rows_ATQA.CA.csv=1208; ATQA.CA.csv_last_date=2026-11-30; ATQA.CA.csv_last_close=9.579999923706055 | — |
| openbb | data | ok | rows_ATQA_CA.csv=484; ATQA_CA.csv_last_date=2026-12-01; ATQA_CA.csv_last_close=9.720000267028809 | — |
| egx-data | data | ok | ticker=ATQA.CA; symbol=ATQA; rows_egxpy_atqa.csv=3000; egxpy_atqa.csv_last_date=2026-12-02; egxpy_atqa.csv_last_close=9.72 | — |
| pandas-ta | technicals | ok | macd_signal=-0.2031; ticker=ATQA.CA; date=2026-12-01; open=9.58; high=9.75 | — |
| talib | technicals | ok | ticker=ATQA.CA; drop_before=2019-01-01; rows_fetched=2990; rows_used=1934; last_date=2026-12-01 | — |
| quantstats | stats | ok | ticker=POUL.CA; source=Yahoo chart API (direct, via requests); exchange_tz=Africa/Cairo; rows=2192; rows_ohlc.csv=2192 | — |
| vectorbt | backtest | ok | rows_poul_ohlc.csv=2441; poul_ohlc.csv_last_close=7.070000171661377 | — |
| financetoolkit | fundamentals | ok | rows_statements.csv=16 | — |
| finbert | sentiment | ok | ticker=ATQA.CA; window_days=90; english=1; translated=0; arabic_skipped=20 | — |
| finbert-tone | sentiment | ok | ticker=ATQA.CA; window_days=90; english=1; translated=0; arabic_skipped=20 | — |
| financial-roberta | sentiment | ok | ticker=ATQA.CA; window_days=90; english=1; translated=0; arabic_skipped=20 | — |
| kronos | forecast | ok | rows_forecast.csv=21; forecast.csv_last_date=2026-12-29; forecast.csv_last_close=9.5103 | — |
| financedatabase | data | ok | count=11; method=show_options(selection=...); rows_egypt_equities.csv=50; rows_us_sector_equities.csv=50 | — |
| news-disclosure | news | ok | ticker=ATQA.CA; fetched_at=2026-12-02T20:42:19Z; tool=news-disclosure; news_count=6; disclosure_count=3 | — |

_Verdicts are each tool's own, preserved as reported — Borsagator never averages them into one score._

---

## 🎯 Ensemble forecast (synthesizer v2)

Base price 9.72 (egx-data/egxpy_atqa.csv, 2026-12-02). Daily volatility σ 3.46% (egx-data/egxpy_atqa.csv (σ60=0.0346, σ10=0.0123)). Kronos forecast rows are trading sessions — horizons read the row at the ledger's session count directly (price-series density 0.66/day). News risk: **shock** — earnings event: 89.5% ارتفاعًا في أرباح عتاقة خلال 3 أشهر - آراب فاينانس.
Ranges are the calibrated range (issue #594): centre 0, half-width k × σ60 × √(ledger sessions), k = 1.15 / 1.28 / 1.20. The risk overlay widens the range only (multiplier untested). Confidence is provisional (uncalibrated) until the scoring ledger has history.

Applied weights (frozen-v2): price-forecast ×1, technicals ×1, sentiment ×1, agent ×1, fundamentals ×1.

| Horizon | Direction | Expected | Range | Confidence |
|---|---|---|---|---|
| day | ➡ flat | +0.00% | -5.96% … +5.96% | 0.30 |
| week | ➡ flat | +0.00% | -14.84% … +14.84% | 0.30 |
| month | ➡ flat | +0.00% | -28.52% … +28.52% | 0.30 |

Family scores (−1…+1): technicals +0.40, sentiment +0.35, agent —, fundamentals -0.35, price-forecast -0.07.
Headline is the centre-0 range; family tilts are shadow challengers (tilt_centre_pct in ensemble.json), adopted only if they pass the RangeSkill gate (#594).

---

## 📊 Benchmark freeze (v1)

Frozen entrants: family-technicals, family-sentiment, family-fundamentals, kronos-alone, raw-llm-cohere, buy-and-hold.
Absent entrants: family-price-forecast (family-did-not-vote); family-agent (family-did-not-vote).

Frozen files live under `benchmark/` in this sweep dir; the calibration ledger scores them in a separate benchmark table (issue #79).


_Merged on the worker (borsagator-worker-6) at `sweeps/2026-12-02/204220__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-02T0620Z`; point-in-time inputs in `worker-runs/2026-12-02/fwd-atqa-2026-12-02T0620Z`._
