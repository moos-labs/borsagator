# 🐊 Borsagator digest — sweep-lite POUL.CA market=EGX
<!-- borsagator-digest-status: complete -->

Started 2026-12-02 18:46 UTC · finished 19:01 UTC · 14 tools

| Tool | Category | Status | Key results | Run |
|---|---|---|---|---|
| yahooquery | data | ok | rows_POUL.CA.csv=1208; POUL.CA.csv_last_date=2026-11-30; POUL.CA.csv_last_close=7.139999866485596 | — |
| openbb | data | ok | rows_POUL_CA.csv=484; POUL_CA.csv_last_date=2026-12-01; POUL_CA.csv_last_close=7.070000171661377 | — |
| egx-data | data | ok | ticker=POUL.CA; symbol=POUL; rows_egxpy_poul.csv=3000; egxpy_poul.csv_last_date=2026-12-02; egxpy_poul.csv_last_close=7.01 | — |
| pandas-ta | technicals | ok | macd_signal=-1.9176; ticker=POUL.CA; date=2026-12-01; open=7.14; high=7.2 | — |
| talib | technicals | ok | ticker=POUL.CA; drop_before=2019-01-01; rows_fetched=6534; rows_used=1934; last_date=2026-12-01 | — |
| quantstats | stats | ok | ticker=POUL.CA; source=Yahoo chart API (direct, via requests); exchange_tz=Africa/Cairo; rows=2192; rows_ohlc.csv=2192 | — |
| vectorbt | backtest | ok | rows_poul_ohlc.csv=2441; poul_ohlc.csv_last_close=7.070000171661377 | — |
| financetoolkit | fundamentals | ok | company=Cairo Poultry Company (EGX: POUL); input_csv=data/poul_statements.csv | — |
| finbert | sentiment | ok | ticker=POUL.CA; window_days=30; english=19; translated=0; arabic_skipped=25 | — |
| finbert-tone | sentiment | ok | ticker=POUL.CA; window_days=30; english=19; translated=0; arabic_skipped=25 | — |
| financial-roberta | sentiment | ok | ticker=POUL.CA; window_days=30; english=17; translated=0; arabic_skipped=21 | — |
| kronos | forecast | ok | rows_forecast.csv=21; forecast.csv_last_date=2026-12-29; forecast.csv_last_close=8.1093 | — |
| financedatabase | data | ok | count=11; method=show_options(selection=...); rows_egypt_equities.csv=50; rows_us_sector_equities.csv=50 | — |
| news-disclosure | news | ok | ticker=POUL.CA; fetched_at=2026-12-02T19:00:59Z; tool=news-disclosure; news_count=30; disclosure_count=10 | — |

_Verdicts are each tool's own, preserved as reported — Borsagator never averages them into one score._

---

## 🎯 Ensemble forecast (synthesizer v2)

Base price 7.01 (egx-data/egxpy_poul.csv, 2026-12-02). Daily volatility σ 3.76% (egx-data/egxpy_poul.csv (σ60=0.0376, σ10=0.0284)). Kronos forecast rows are trading sessions — horizons read the row at the ledger's session count directly (price-series density 0.66/day). News risk: **shock** — earnings event: عمومية القاهرة للدواجن تُقر إضافة أنشطة جديدة وزيادة رأسمالها المرخص به - مجلة البوصلة الا; earnings event: عمومية "القاهرة للدواجن" تقر تحديد رأس المال المرخص به عند 2 مليار جنيه - جريدة المال; capital event: «القاهرة للدواجن» تقرر رفع رأس المال المرخص به إلى 2 مليار جنيه وتعديل غرض الشركة | أموال .
Ranges are the calibrated range (issue #594): centre 0, half-width k × σ60 × √(ledger sessions), k = 1.15 / 1.28 / 1.20. The risk overlay widens the range only (multiplier untested). Confidence is provisional (uncalibrated) until the scoring ledger has history.

Applied weights (frozen-v2): price-forecast ×1, technicals ×1, sentiment ×1, agent ×1, fundamentals ×1.

💰 **Corporate action:** dividend 1.9/share, ex-date 2026-11-16 — a mechanical ≈ -27.10% move is expected on the ex-date (not a market signal). Horizons spanning it are marked; the calibration ledger will score them dividend-adjusted. — via verified EGX disclosure event ev_bf7532c5c9185f9f113d (verbatim ex-date)

| Horizon | Direction | Expected | Range | Confidence |
|---|---|---|---|---|
| day | ➡ flat | +0.00% | -6.48% … +6.48% | 0.30 |
| week | ➡ flat | +0.00% | -16.13% … +16.13% | 0.30 |
| month | ➡ flat | +0.00% | -30.98% … +30.98% | 0.30 |

Family scores (−1…+1): technicals +0.50, sentiment +0.06, agent —, fundamentals +0.40, price-forecast +0.46.
Headline is the centre-0 range; family tilts are shadow challengers (tilt_centre_pct in ensemble.json), adopted only if they pass the RangeSkill gate (#594).

---

## 📊 Benchmark freeze (v1)

Frozen entrants: family-technicals, family-sentiment, family-fundamentals, kronos-alone, raw-llm-cohere, buy-and-hold.
Absent entrants: family-price-forecast (family-did-not-vote); family-agent (family-did-not-vote).

Frozen files live under `benchmark/` in this sweep dir; the calibration ledger scores them in a separate benchmark table (issue #79).


_Merged on the worker (borsagator-worker-6) at `sweeps/2026-12-02/190100__sweep-lite-poul-ca-market-egx__runsched-2026-12-02`; point-in-time inputs in `worker-runs/2026-12-02/sched-2026-12-02`._
