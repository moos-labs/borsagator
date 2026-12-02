# Borsagator report — ARCC.CA (2026-12-02)

Borsagator is not an investment adviser. This report is a computational output, not a recommendation to buy or sell. Verdicts are computed by the named analysis tools from public data; past performance does not predict future results. You decide — and you carry the risk. Securities involve risk of loss. You may lose money.

Job: sweep-lite ARCC.CA market=EGX · shape: sweep-lite ARCC.CA market=EGX · market: EGX
Model: borsagator-report-model/2 · sweep: sweeps/2026-12-02/195306__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-02T0620Z · archive commit: 5a2cfe6dbd46514cf12818f275fb642d3a59867a

## Model range (from the forecast)

## Model range (from the forecast)
Model range low at 59.61
Model range high at 76.15
Basis: week horizon range_low_pct / range_high_pct (expected_move_pct +/- half-range, % of base)
> This is a description of a computed model output, not a recommendation to buy, sell, or hold any security. You must make your own investment decisions.
Recommendation not available for this sweep.

## Family scores

## Family scores
Families disagree: fundamentals +0.40 vs price-forecast -0.23 (spread +0.63)
- price-forecast: -0.23
- technicals: +0.30
- sentiment: +0.15
- fundamentals: +0.40
- agent: no data
Applied weights (ledger): agent ×1.000, fundamentals ×1.000, price-forecast ×1.000, sentiment ×1.000, technicals ×1.000
Confidence basis: frozen v2 (factors 1.0 until n>=30 per family, #594)

## What changed

## What changed
First sweep of this ticker + job shape — nothing to compare against yet.

## Horizons + price

## Horizons + price
- day: flat +0.00% (range -4.90% … +4.90%, confidence 0.30)
- week: flat +0.00% (range -12.18% … +12.18%, confidence 0.30)
- month: flat +0.00% (range -23.41% … +23.41%, confidence 0.30)
Base price: 67.88 (egx-data/egxpy_arcc.csv, 2026-12-02)
Price cross-check: agree (common date 2026-11-30, base date 2026-12-02)
Witnesses stale: common date 2026-11-30 trails base date 2026-12-02.
- egx-data/egxpy_arcc.csv: 67.88 on 2026-12-02
- openbb/ARCC_CA.csv: 68.60 on 2026-12-01 (stale)
- pandas-ta/indicators.csv: 68.60 on 2026-12-01 (stale)
- talib/indicators.csv: 68.60 on 2026-12-01 (stale)
- yahooquery/ARCC.CA.csv: 67.15 on 2026-11-30 (stale)

## Reaction profile

## Reaction profile
No reaction profile for this ticker — no nudge applied.

## Per-tool sections

## Per-tool sections
### yahooquery
Status: ok · exit code: 0
Summary keys: ARCC.CA.csv_last_close, ARCC.CA.csv_last_date, rows_ARCC.CA.csv
No report for this tool.
### openbb
Status: ok · exit code: 0
Summary keys: ARCC_CA.csv_last_close, ARCC_CA.csv_last_date, rows_ARCC_CA.csv
No report for this tool.
### egx-data
Status: ok · exit code: 0
Summary keys: egxpy_arcc.csv_last_close, egxpy_arcc.csv_last_date, rows_egxpy_arcc.csv, symbol, ticker
# EGX data sources for ARCC — verdict

No POUL reference material applies to ARCC; the series below is reported as fetched.

## egxpy — ok
- Rows: 3000 · Range: 2014-07-20 → 2026-12-02
- Latest: 2026-12-02 close 67.88

## borsa — no_history
- API surface: REST API exposes quotes only (/v1/quote/{symbol}, /v1/quotes, /v1/stocks, /v1/health); Fetcher protocol = fetch_quote. No history/OHLC endpoint exists in the published API.
- Failure/finding: Borsa is a quote service by design: no historical OHLC endpoint or library function exists, so it cannot provide ex-day opens or any price history. Demo-service probe results above show its live surface.

### pandas-ta
Status: ok · exit code: 0
Summary keys: adx_14, atr_14, bb_lower, bb_mid, bb_pctb, bb_upper, close, date, drop_before, ema_20, ema_200, ema_50, first_date_used, high, indicators.csv_last_close, indicators.csv_last_date, last_date, low, macd, macd_hist
# Technical snapshot — ARCC.CA

- Last session: **2026-12-01**
- Data used: 1934 rows (2019-01-01 → 2026-12-01), after dropping rows before 2019-01-01; 3093 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 67.15 |
| High | 68.79 |
| Low | 67.21 |
| Close | 68.6 |
| RSI(14) | 55.1379 |
| MACD | 0.0902 |
| MACD signal | 0.0309 |
| MACD histogram | 0.0593 |
| EMA(20) | 67.1117 |
| EMA(50) | 67.1326 |
| EMA(200) | 60.4814 |
| ADX(14) | 11.4828 |
| Bollinger upper | 71.0918 |
| Bollinger mid | 67.5185 |
| Bollinger lower | 63.9452 |
| Bollinger %B | 0.6513 |
| ATR(14) | 2.3759 |
| Stochastic %K | 33.841 |
| Stochastic %D | 26.5765 |

## Trend read (facts only)

- Close 68.6 is above EMA_20 67.1117 (+2.22%).
- Close 68.6 is above EMA_50 67.1326 (+2.19%).
- Close 68.6 is above EMA_200 60.4814 (+13.42%).
- RSI(14) is 55.1379, in the neutral zone (30-70).
- MACD 0.0902 is above its signal line 0.0309 (histogram 0.0593).
- Price sits at %B 0.6513 of the Bollinger range (lower 63.9452, mid 67.5185, upper 71.0918).
- ADX(14) is 11.4828, indicating a weak / no clear trend (< 20).
- Stochastic %K 33.841 is above %D 26.5765.
- ATR(14) is 2.3759 (3.46% of the close).

## Notes

- Source: Yahoo Finance chart API (raw daily OHLC, not dividend-adjusted), fetched directly — yfinance is not used because it crashes on Africa/Cairo DST timestamps.
- Indicators computed with pandas-ta-classic.

### talib
Status: ok · exit code: 0
Summary keys: drop_before, indicators.csv_last_close, indicators.csv_last_date, last_close, last_date, rows_fetched, rows_indicators.csv, rows_used, ticker
No report for this tool.
### quantstats
Status: ok · exit code: 0
Summary keys: exchange_tz, ohlc.csv_last_close, rows, rows_ohlc.csv, source, ticker
# QuantStats report — POUL.CA

Data: Yahoo chart API (direct), 2192 sessions, 2018-01-01 → 2026-12-01 (Africa/Cairo).

## (1) Daily returns from 2026-09-28 (window start 2026-09-28)

- Sessions: 45 (44 daily returns)
- Close: 9.7100 → 7.0700
- Cumulative return: -27.19%
- Sharpe: -2.4417
- Sortino: -2.6771
- Max drawdown: -34.66%
- Volatility (annualised): 64.90%
- Daily win rate: 43.2%
- Tearsheet: ok (results/tearsheet.html)

> ⚠ Short-window caveat: this window is only a few dozen sessions (post-merger trading resumption), so Sharpe/Sortino/volatility are annualised from very little data — treat them as indicative, not stable.

## (2) Dividend-capture events (recomputed from the fetched data)

| End | Ex | Div | Entry close | Ex close | Capture @ ex close | Payday close | Capture @ payday |
|---|---|---|---|---|---|---|---|
| 2019-07-14 | 2019-07-15 | 0.25 | 4.9700 | 4.7800 | +1.21% | 4.6200 | -2.01% |
| 2021-05-17 | 2021-05-18 | 0.16 | 2.9300 | 2.8400 | +2.39% | 3.1400 | +12.63% |
| 2024-10-21 | 2024-10-22 | 0.847875 | 12.2500 | 12.0100 | +4.96% | 13.1800 | +14.51% |
| 2026-04-26 | 2026-04-27 | 0.33 | 34.9100 | 35.3500 | +2.21% | 35.7500 | +3.35% |

**Ex-day close** — n=4, mean +2.69%, win rate 100%, min +1.21%, max +4.96%

**Payday close (ex+2)** — n=4, mean +7.12%, win rate 75%, min -2.01%, max +14.51%

Capture = exit close + dividend − entry (last-cum) close, as % of entry close. Note: Yahoo's raw series is not merger-adjusted; % captures are scale-consistent per event. Events whose pre-2019 segment is corrupted in Yahoo's data are excluded from this runner's default event set.

### vectorbt
Status: ok · exit code: 0
Summary keys: poul_ohlc.csv_last_close, rows_poul_ohlc.csv
# Dividend-capture study — pilot run

- Ticker used: **POUL.CA**
- Fetch strategy used: **yahoo_chart_api**
- Data: 2441 rows, 2017-01-02 → 2026-12-01 (first close 3.6559998989105225, last close 7.070000171661377)
- Attempts: POUL.CA via yf_download_ignore_tz (0 rows), POUL.CA via yf_ticker_history (0 rows), POUL.CA via yahoo_chart_api (2441 rows)

Capture = dividend − (entry close − exit price); entry = close of the last session before the ex-date.

| Event | Rights-end | Ex-date | Div | Entry session | Entry close | Ex open → capture (% ) | Ex close → capture (%) | Payday close → capture (%) |
|---|---|---|---:|---|---:|---|---|---|
| 2018 ⚠ | 2018-04-05 | 2018-04-10 | 0.25 | 2018-04-09 | 3.7120 | 3.7120 → 0.2500 (6.73%) | 3.7120 → 0.2500 (6.73%) | 3.7120 → 0.2500 (6.73%) |
| 2019 | 2019-07-14 | 2019-07-15 | 0.25 | 2019-07-14 | 4.9700 | 4.9700 → 0.2500 (5.03%) | 4.7800 → 0.0600 (1.21%) | 4.6200 → -0.1000 (-2.01%) |
| 2021 | 2021-05-17 | 2021-05-18 | 0.16 | 2021-05-17 | 2.9300 | 2.9300 → 0.1600 (5.46%) | 2.8400 → 0.0700 (2.39%) | 3.1400 → 0.3700 (12.63%) |
| 2024 | 2024-10-21 | 2024-10-22 | 0.847875 | 2024-10-21 | 12.2500 | 12.2500 → 0.8479 (6.92%) | 12.0100 → 0.6079 (4.96%) | 13.1800 → 1.7779 (14.51%) |
| Apr 2026 | 2026-04-26 | 2026-04-27 | 0.33 | 2026-04-26 | 34.9100 | 34.9100 → 0.3300 (0.95%) | 35.3500 → 0.7700 (2.21%) | 35.7500 → 1.1700 (3.35%) |

## Averages (across events with data)

| Exit | Avg capture | Avg capture % | Events |
|---|---:|---:|---:|
| ex_open | 0.3676 | 5.02% | 5 |
| ex_close | 0.3516 | 3.50% | 5 |
| payday_close | 0.6936 | 7.04% | 5 |

## vectorbt showcase — Portfolio.from_signals (entries at cum closes, exits at ex-day closes)

- Events used: 5
- Init cash: 100000.0 → final value: 92548.36
- Total return: -7.4516%
- Trade count: 5

## Notes

- Downloaded entry closes match the verified exchange closes (median ratio 1.0000); the series is on the exchange scale and no rescaling was applied.
- Prices fetched with auto_adjust=False (no dividend adjustment), which is what a capture study needs.
- No fees, slippage or taxes are modelled.
- Event 2018: Downloaded prices around this event sit on a different scale than the verified exchange closes (ratio 0.4115); that segment of the provider series appears split-adjusted and/or stale, so this row's captures are not reliable.

### financetoolkit
Status: ok · exit code: 0
Summary keys: rows_statements.csv
# Fundamentals (generic) — ARCC.CA

Source: StockAnalysis.com EGX pages, fetched 2026-12-02T19:46:34.213997+00:00. Vendor statement basis; per-share figures computed here, never copied.

Shares: 374870000.0 (vendor shares outstanding (may lag corporate actions)). Live price: 68.5999984741211.

Periods: TTM, FY2025, FY2024, FY2023, FY2022, FY2021. Latest FY block: {"revenue_EGPm": {"value": 12447.0, "basis": "vendor income statement"}, "net_income_EGPm": {"value": 3581.0, "basis": "vendor income statement"}, "gross_margin_pct": {"value": 40.64, "basis": "vendor gross profit / revenue"}, "operating_margin_pct": {"value": 36.92, "basis": "vendor operating income / revenue"}, "net_margin_pct": {"value": 28.77, "basis": "vendor net income / revenue"}, "roe_pct": {"value": 77.13, "basis": "vendor net income / period-end shareholders' equity"}, "roa_pct": {"value": 40.77, "basis": "vendor net income / period-end total assets"}, "debt_to_equity_x": {"value": 0

### finbert
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT sentiment — live

- Model: `ProsusAI/finbert` (CPU)
- Texts scored: 28
- Label counts: positive=5, negative=6, neutral=17
- Mean probabilities: positive=0.1973, negative=0.2239, neutral=0.5788

| # | Predicted | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|--------|--------|--------|------|
| 1 | neutral | 0.0541 | 0.3106 | 0.6353 | Saudi Cement Companies … Sales Pressures and the Challenge of Operational Efficiency - ASHARQ AL-AWSAT English |
| 2 | neutral | 0.0518 | 0.0148 | 0.9333 | Raysut Cement rights issue draws RO 29.88 million in subscriptions - The Arabian Stories News - Howl.Link |
| 3 | neutral | 0.0200 | 0.0340 | 0.9459 | ARCC Jan 2029 20.000 call (ARCC290119C00020000) stock price, news, quote and history - Yahoo Finance UK |
| 4 | positive | 0.9186 | 0.0186 | 0.0628 | Arabian Cement stock: Nine-month net profit rises 20.2% - ad-hoc-news.de |
| 5 | neutral | 0.0395 | 0.0221 | 0.9384 | UNACEM appoints new independent director - https://megaproject.com/ |
| 6 | positive | 0.9320 | 0.0303 | 0.0376 | Why Is Ares Capital (ARCC) Up 2.3% Since Last Earnings Report? - Yahoo Finance |
| 7 | positive | 0.5434 | 0.0133 | 0.4434 | Arabian Cement stock: EUR22m mill plan gains preliminary approval - ad-hoc-news.de |
| 8 | neutral | 0.3262 | 0.0096 | 0.6642 | Green light for Golden Bay Cement - https://megaproject.com/ |
| 9 | neutral | 0.1104 | 0.0105 | 0.8791 | Arabian Cement plans EUR22m grinding expansion \| CemNet - CemNet.com |
| 10 | negative | 0.0074 | 0.9693 | 0.0233 | TASI: 5 stocks fall to 52-week lows - Argaam |
| 11 | neutral | 0.0418 | 0.0319 | 0.9263 | How a 68-Year-Old Collects $5,225 a Month From Just Three Tickers: VYM, DIVO, and ARCC - 24/7 Wall St. |
| 12 | neutral | 0.1680 | 0.0183 | 0.8137 | A December Rate Hike Looks Likely: Buy These 3 Dividend Stocks That Earn More When Rates Rise - 24/7 Wall St. |
| 13 | neutral | 0.0258 | 0.0688 | 0.9055 | SESCO Cement appoints Tim Kuebler as CEO - https://megaproject.com/ |
| 14 | neutral | 0.2132 | 0.0193 | 0.7675 | U.S. Army Now Wants Concrete Bunkers For Troops In Israel, Saudi Arabia And Lebanon - TWZ |
| 15 | neutral | 0.0295 | 0.0454 | 0.9252 | Here is What to Know Beyond Why Ares Capital Corporation (ARCC) is a Trending Stock - Yahoo Finance |
| 16 | positive | 0.6908 | 0.0074 | 0.3018 | Infinis partners with Breedon to deliver reliable renewable electricity to the UK industry group - https://megaproject.com/ |
| 17 | neutral | 0.0239 | 0.0411 | 0.9350 | MSCI updates Saudi firms in periodic index review - Argaam |
| 18 | negative | 0.1451 | 0.6819 | 0.1731 | Saudi-led coalition says it shot down Houthi missiles aimed at Riyadh - Reuters |
| 19 | neutral | 0.0200 | 0.0344 | 0.9456 | ARCC Nov 2026 18.000 call (ARCC261120C00018000) stock price, news, quote and history - Yahoo Finance UK |
| 20 | positive | 0.7188 | 0.2038 | 0.0774 | Ares Capital: Performance Back On Track - Seeking Alpha |
| 21 | neutral | 0.0578 | 0.0177 | 0.9245 | Piccalio Introduces Arcc Kids Table and Chair Set - The Toy Book |
| 22 | neutral | 0.0250 | 0.0423 | 0.9328 | Ares Capital Corporation (ARCC) Seasonal Returns Chart - Yahoo Finance - Yahoo! Finance Canada |
| 23 | negative | 0.1621 | 0.8224 | 0.0155 | MFIC: Portfolio losses cut NAV 3.8% as ARCC agreed to a $10.88-per-share acquisition - TradingView |
| 24 | negative | 0.0090 | 0.9540 | 0.0370 | MidCap Financial Q3 2026: NAV Falls to $12.86 Amid ARCC Deal - kalkine.com |
| 25 | negative | 0.0295 | 0.8916 | 0.0789 | Ares Capital: The Dividend Squeeze Is On - Seeking Alpha |
| 26 | neutral | 0.0381 | 0.1149 | 0.8470 | ARCC Students Staging 'Pride and Prejudice' - City of Coon Rapids, MN (.gov) |
| 27 | negative | 0.0643 | 0.8226 | 0.1131 | Iran's foreign minister says talks with Saudi Arabia are ongoing; Yemen fighting intensifies - Business Recorder |
| 28 | neutral | 0.0578 | 0.0180 | 0.9241 | Is Trending Stock Ares Capital Corporation (ARCC) a Buy Now? - Yahoo Finance |

### finbert-tone
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT-tone sentiment

- Model: `yiyanghkust/finbert-tone` (CPU)
- id2label: `{0: 'Neutral', 1: 'Positive', 2: 'Negative'}`
- Texts scored: 28
- Label counts: positive=6, negative=2, neutral=20
- Mean probabilities: positive=0.2059, negative=0.0713, neutral=0.7228

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | negative | Negative | 0.0000 | 1.0000 | 0.0000 | Saudi Cement Companies … Sales Pressures and the Challenge of Operational Efficiency - ASHARQ AL-AWSAT English |
| 2 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | Raysut Cement rights issue draws RO 29.88 million in subscriptions - The Arabian Stories News - Howl.Link |
| 3 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | ARCC Jan 2029 20.000 call (ARCC290119C00020000) stock price, news, quote and history - Yahoo Finance UK |
| 4 | positive | Positive | 1.0000 | 0.0000 | 0.0000 | Arabian Cement stock: Nine-month net profit rises 20.2% - ad-hoc-news.de |
| 5 | neutral | Neutral | 0.0000 | 0.0001 | 0.9999 | UNACEM appoints new independent director - https://megaproject.com/ |
| 6 | positive | Positive | 0.9982 | 0.0001 | 0.0018 | Why Is Ares Capital (ARCC) Up 2.3% Since Last Earnings Report? - Yahoo Finance |
| 7 | positive | Positive | 0.7538 | 0.0000 | 0.2462 | Arabian Cement stock: EUR22m mill plan gains preliminary approval - ad-hoc-news.de |
| 8 | neutral | Neutral | 0.0021 | 0.0017 | 0.9962 | Green light for Golden Bay Cement - https://megaproject.com/ |
| 9 | neutral | Neutral | 0.0001 | 0.0000 | 0.9999 | Arabian Cement plans EUR22m grinding expansion \| CemNet - CemNet.com |
| 10 | neutral | Neutral | 0.0000 | 0.0006 | 0.9994 | TASI: 5 stocks fall to 52-week lows - Argaam |
| 11 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | How a 68-Year-Old Collects $5,225 a Month From Just Three Tickers: VYM, DIVO, and ARCC - 24/7 Wall St. |
| 12 | positive | Positive | 1.0000 | 0.0000 | 0.0000 | A December Rate Hike Looks Likely: Buy These 3 Dividend Stocks That Earn More When Rates Rise - 24/7 Wall St. |
| 13 | neutral | Neutral | 0.0000 | 0.0009 | 0.9991 | SESCO Cement appoints Tim Kuebler as CEO - https://megaproject.com/ |
| 14 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | U.S. Army Now Wants Concrete Bunkers For Troops In Israel, Saudi Arabia And Lebanon - TWZ |
| 15 | neutral | Neutral | 0.0000 | 0.0001 | 0.9999 | Here is What to Know Beyond Why Ares Capital Corporation (ARCC) is a Trending Stock - Yahoo Finance |
| 16 | neutral | Neutral | 0.0012 | 0.0002 | 0.9986 | Infinis partners with Breedon to deliver reliable renewable electricity to the UK industry group - https://megaproject.com/ |
| 17 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | MSCI updates Saudi firms in periodic index review - Argaam |
| 18 | neutral | Neutral | 0.0000 | 0.0092 | 0.9908 | Saudi-led coalition says it shot down Houthi missiles aimed at Riyadh - Reuters |
| 19 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | ARCC Nov 2026 18.000 call (ARCC261120C00018000) stock price, news, quote and history - Yahoo Finance UK |
| 20 | positive | Positive | 0.9999 | 0.0000 | 0.0000 | Ares Capital: Performance Back On Track - Seeking Alpha |
| 21 | neutral | Neutral | 0.0000 | 0.0000 | 0.9999 | Piccalio Introduces Arcc Kids Table and Chair Set - The Toy Book |
| 22 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | Ares Capital Corporation (ARCC) Seasonal Returns Chart - Yahoo Finance - Yahoo! Finance Canada |
| 23 | negative | Negative | 0.0092 | 0.9529 | 0.0380 | MFIC: Portfolio losses cut NAV 3.8% as ARCC agreed to a $10.88-per-share acquisition - TradingView |
| 24 | neutral | Neutral | 0.0005 | 0.0159 | 0.9837 | MidCap Financial Q3 2026: NAV Falls to $12.86 Amid ARCC Deal - kalkine.com |
| 25 | neutral | Neutral | 0.0002 | 0.0135 | 0.9863 | Ares Capital: The Dividend Squeeze Is On - Seeking Alpha |
| 26 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | ARCC Students Staging 'Pride and Prejudice' - City of Coon Rapids, MN (.gov) |
| 27 | neutral | Neutral | 0.0000 | 0.0002 | 0.9998 | Iran's foreign minister says talks with Saudi Arabia are ongoing; Yemen fighting intensifies - Business Recorder |
| 28 | positive | Positive | 0.9999 | 0.0000 | 0.0000 | Is Trending Stock Ares Capital Corporation (ARCC) a Buy Now? - Yahoo Finance |

### financial-roberta
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# RoBERTa financial sentiment — live

- Model: `soleimanian/financial-roberta-large-sentiment` (CPU)
- id2label: `{0: 'negative', 1: 'neutral', 2: 'positive'}`
- Texts scored: 28
- Label counts: positive=10, negative=4, neutral=14
- Mean probabilities: positive=0.3657, negative=0.1430, neutral=0.4913

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | negative | negative | 0.0002 | 0.9971 | 0.0027 | Saudi Cement Companies … Sales Pressures and the Challenge of Operational Efficiency - ASHARQ AL-AWSAT English |
| 2 | positive | positive | 0.9820 | 0.0002 | 0.0178 | Raysut Cement rights issue draws RO 29.88 million in subscriptions - The Arabian Stories News - Howl.Link |
| 3 | neutral | neutral | 0.0003 | 0.0002 | 0.9995 | ARCC Jan 2029 20.000 call (ARCC290119C00020000) stock price, news, quote and history - Yahoo Finance UK |
| 4 | positive | positive | 0.9983 | 0.0008 | 0.0009 | Arabian Cement stock: Nine-month net profit rises 20.2% - ad-hoc-news.de |
| 5 | neutral | neutral | 0.0019 | 0.0002 | 0.9979 | UNACEM appoints new independent director - https://megaproject.com/ |
| 6 | positive | positive | 0.9975 | 0.0006 | 0.0019 | Why Is Ares Capital (ARCC) Up 2.3% Since Last Earnings Report? - Yahoo Finance |
| 7 | positive | positive | 0.9982 | 0.0008 | 0.0011 | Arabian Cement stock: EUR22m mill plan gains preliminary approval - ad-hoc-news.de |
| 8 | positive | positive | 0.9978 | 0.0006 | 0.0016 | Green light for Golden Bay Cement - https://megaproject.com/ |
| 9 | positive | positive | 0.9982 | 0.0006 | 0.0012 | Arabian Cement plans EUR22m grinding expansion \| CemNet - CemNet.com |
| 10 | negative | negative | 0.0003 | 0.9987 | 0.0010 | TASI: 5 stocks fall to 52-week lows - Argaam |
| 11 | neutral | neutral | 0.0010 | 0.0005 | 0.9985 | How a 68-Year-Old Collects $5,225 a Month From Just Three Tickers: VYM, DIVO, and ARCC - 24/7 Wall St. |
| 12 | neutral | neutral | 0.0037 | 0.0007 | 0.9957 | A December Rate Hike Looks Likely: Buy These 3 Dividend Stocks That Earn More When Rates Rise - 24/7 Wall St. |
| 13 | neutral | neutral | 0.0005 | 0.0002 | 0.9993 | SESCO Cement appoints Tim Kuebler as CEO - https://megaproject.com/ |
| 14 | neutral | neutral | 0.0024 | 0.0002 | 0.9974 | U.S. Army Now Wants Concrete Bunkers For Troops In Israel, Saudi Arabia And Lebanon - TWZ |
| 15 | neutral | neutral | 0.0003 | 0.0002 | 0.9995 | Here is What to Know Beyond Why Ares Capital Corporation (ARCC) is a Trending Stock - Yahoo Finance |
| 16 | positive | positive | 0.9981 | 0.0007 | 0.0013 | Infinis partners with Breedon to deliver reliable renewable electricity to the UK industry group - https://megaproject.com/ |
| 17 | neutral | neutral | 0.0004 | 0.0002 | 0.9995 | MSCI updates Saudi firms in periodic index review - Argaam |
| 18 | positive | positive | 0.9972 | 0.0009 | 0.0019 | Saudi-led coalition says it shot down Houthi missiles aimed at Riyadh - Reuters |
| 19 | neutral | neutral | 0.0003 | 0.0002 | 0.9995 | ARCC Nov 2026 18.000 call (ARCC261120C00018000) stock price, news, quote and history - Yahoo Finance UK |
| 20 | positive | positive | 0.9981 | 0.0008 | 0.0011 | Ares Capital: Performance Back On Track - Seeking Alpha |
| 21 | neutral | neutral | 0.3124 | 0.0004 | 0.6872 | Piccalio Introduces Arcc Kids Table and Chair Set - The Toy Book |
| 22 | neutral | neutral | 0.0013 | 0.0002 | 0.9985 | Ares Capital Corporation (ARCC) Seasonal Returns Chart - Yahoo Finance - Yahoo! Finance Canada |
| 23 | negative | negative | 0.0003 | 0.9988 | 0.0008 | MFIC: Portfolio losses cut NAV 3.8% as ARCC agreed to a $10.88-per-share acquisition - TradingView |
| 24 | negative | negative | 0.0003 | 0.9989 | 0.0009 | MidCap Financial Q3 2026: NAV Falls to $12.86 Amid ARCC Deal - kalkine.com |
| 25 | positive | positive | 0.9423 | 0.0003 | 0.0574 | Ares Capital: The Dividend Squeeze Is On - Seeking Alpha |
| 26 | neutral | neutral | 0.0008 | 0.0005 | 0.9987 | ARCC Students Staging 'Pride and Prejudice' - City of Coon Rapids, MN (.gov) |
| 27 | neutral | neutral | 0.0018 | 0.0012 | 0.9970 | Iran's foreign minister says talks with Saudi Arabia are ongoing; Yemen fighting intensifies - Business Recorder |
| 28 | neutral | neutral | 0.0028 | 0.0004 | 0.9968 | Is Trending Stock Ares Capital Corporation (ARCC) a Buy Now? - Yahoo Finance |

### kronos
Status: ok · exit code: 0
Summary keys: forecast.csv_last_close, forecast.csv_last_date, rows_forecast.csv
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

### financedatabase
Status: ok · exit code: 0
Summary keys: count, method, rows_egypt_equities.csv, rows_us_sector_equities.csv
No report for this tool.
### news-disclosure
Status: ok · exit code: 0
Summary keys: arabic_headlines, bodies_fetched, disclosure_count, egx_bodies_attached, egx_disclosures_added, egx_harvest_source, fetched_at, finbert_negative, finbert_neutral, finbert_positive, finbert_scored, latest_disclosure_date, latest_news_date, llm_provider, multilingual_negative, multilingual_neutral, multilingual_positive, multilingual_scored, news_count, ticker
No report for this tool.
### Tool run table
- yahooquery (data): ok, exit 0
- openbb (data): ok, exit 0
- egx-data (data): ok, exit 0
- pandas-ta (technicals): ok, exit 0
- talib (technicals): ok, exit 0
- quantstats (stats): ok, exit 0
- vectorbt (backtest): ok, exit 0
- financetoolkit (fundamentals): ok, exit 0
- finbert (sentiment): ok, exit 0
- finbert-tone (sentiment): ok, exit 0
- financial-roberta (sentiment): ok, exit 0
- kronos (forecast): ok, exit 0
- financedatabase (data): ok, exit 0
- news-disclosure (news): ok, exit 0

## News + disclosures

## News + disclosures
News: 37 · disclosures: 7 · identity scheme: resolved_url|title-date-hash
- Saudi Cement Companies … Sales Pressures and the Challenge of Operational Efficiency - ASHARQ AL-AWSAT English
- ARCC Jan 2029 20.000 call (ARCC290119C00020000) stock price, news, quote and history - Yahoo Finance UK
- Arabian Cement stock: Nine-month net profit rises 20.2% - ad-hoc-news.de
- 3 Saudi Stocks Tied To Vision 2030 Spending That Retail Investors May Miss - Yahoo Finance
- Heidelberg Materials UK’s Agecroft recycling plant secures BS EN 12620 certification for recycled sand - https://megaproject.com/
- CIMPOR and OYAK Çimento launch calcined clay alliance at COP31 - https://megaproject.com/
- UNACEM appoints new independent director - https://megaproject.com/
- MENA cement demand holds up as Gulf clinker exports fall - CemNet.com
- Why Is Ares Capital (ARCC) Up 2.3% Since Last Earnings Report? - Yahoo Finance
- Calix targets 2027 decision on Sanghi carbon capture project - https://megaproject.com/
- Arabian Cement stock: EUR22m mill plan gains preliminary approval - ad-hoc-news.de
- Green light for Golden Bay Cement - https://megaproject.com/
- Arabian Cement plans EUR22m grinding expansion | CemNet - CemNet.com
- العربية للأسمنت تفصح عن ضوابط التكلفة النهائية لمشروع الطاحونة العمودية - آراب فاينانس
- How a 68-Year-Old Collects $5,225 a Month From Just Three Tickers: VYM, DIVO, and ARCC - 24/7 Wall St.
- "العربية للأسمنت" تقر إنشاء طاحونة عمودية بـ22 مليون يورو لزيادة الإنتاج - Mubasher
- A December Rate Hike Looks Likely: Buy These 3 Dividend Stocks That Earn More When Rates Rise - 24/7 Wall St.
- SESCO Cement appoints Tim Kuebler as CEO - https://megaproject.com/
- U.S. Army Now Wants Concrete Bunkers For Troops In Israel, Saudi Arabia And Lebanon - TWZ
- Here is What to Know Beyond Why Ares Capital Corporation (ARCC) is a Trending Stock - Yahoo Finance
- Saudi cement’s growing inventories carry an untested cost - Argaam
- JADCO Awards $96M Al-Jouf Power Network Contract to ALTEC - SaudiGulf Projects
- بيان من العربية للاسمنت (ARCC.CA) بخصوص قرارات مجلس إدارة الشركة
- العربية للاسمنت (ARCC.CA) - قرارات مجلس إدارة الشركة
- العربية للاسمنت (ARCC.CA) تعلن نتائج أعمالها المستقلة عن الفترة: من 01/01/2026 إلى 30/09/2026
- العربية للاسمنت (ARCC.CA) تعلن نتائج أعمالها المجمعة عن الفترة: من 01/01/2026 إلى 30/09/2026
- العربية للاسمنت (ARCC.CA) - قرارات مجلس إدارة الشركة
- العربية للاسمنت (ARCC.CA) - دعوة الجمعية العامة العادية
- العربية للاسمنت (ARCC.CA) - قرارات مجلس إدارة الشركة

## Disclosure events

## Disclosure events
Disclosure events: 0 (0 confirmed, 0 candidates) · status: missing
Reason: no disclosure-events/ARCC-events.json in sweep dir

## Sentiment + fundamentals

## Sentiment + fundamentals
- finbert_negative: 0.15
- finbert_positive: 0.25
- multilingual_positive: 0.45
- multilingual_negative: 0.01
- translated_positive: 0.26
- translated_negative: 0.02
- finbert: 
- finbert-tone: 
- financial-roberta: 
Company: 
Valuation ratios are not carried in the model — no corrected-valuation callout in this report.

## Risks

## Risks
Risk level: shock · confidence cap: 0.30
- earnings event: Arabian Cement stock: Nine-month net profit rises 20.2% - ad-hoc-news.de
- Arabian Cement stock: Nine-month net profit rises 20.2% - ad-hoc-news.de (truncated title — see the archived news file for full text)
- Corporate action: dividend · ex-date: None · DPS: 4.25
Kronos ex-date rescale state not recorded.

## Price chart

## Price chart
Chart: egx-data/egxpy_arcc.csv price tail (30 points) + Kronos forecast cone (see HTML).
- egx-data/egxpy_arcc.csv: last 67.88 on 2026-12-02
- openbb/ARCC_CA.csv: last 68.60 on 2026-12-01
- pandas-ta/indicators.csv: last 68.60 on 2026-12-01
- talib/indicators.csv: last 68.60 on 2026-12-01
- yahooquery/ARCC.CA.csv: last 67.15 on 2026-11-30
- Kronos forecast: 21 points, last 63.88 at 2026-12-29

## LLM provenance

## LLM provenance
Model not recorded (pre-#74 run).

## Ledger pin

## Ledger pin
Ledger counts — sweeps: 129 · forecasts: 318 · matured: 88 · pending: 215 · invalid: 15
No accuracy figure is published until n ≥ 30 matured forecasts (n = 88).

## Data-quality flags

## Data-quality flags
- summary-format-diff: news-disclosure (parsed-identical, bytes differ from the canonical indent=2 form)
- witnesses-stale: common_date 2026-11-30 vs base_date 2026-12-02
- undated-actions: 1
- tree-sha-unavailable: archive SHA given by flag, no git checkout to derive the tree SHA
- recommendation-unavailable: no profiles/ARCC.CA.recommendation.json
- reaction-profile-missing: no profiles/ARCC.CA.json
- sharia-row-missing: AAOIFI ARCC.CA
- sharia-table-missing: DJIM
- sharia-row-missing: EGX33 ARCC.CA
- sharia-row-missing: FTSE ARCC.CA
- sharia-row-missing: ISLAMICLY ARCC.CA
- sharia-row-missing: MSCI ARCC.CA
- sharia-row-missing: MSCI_M ARCC.CA
- sharia-table-missing: SP_SHARIAH

## Sharia screening

## Sharia screening
NOT A FATWA — screening results per the selected standard; no Sharia Board certification.
ليست فتوى — نتائج فحص وفق المعيار المختار؛ لا توجد شهادة من هيئة رقابة شرعية.
> Screening result under the named standard only, computed from the company's published financials. This is not a fatwa, and not religious or investment advice.
> نتيجة فحص وفق المعيار المذكور فقط، محسوبة من القوائم المالية المنشورة للشركة. ليست فتوى، وليست نصيحة دينية أو استثمارية.
- AAOIFI: insufficient-data
- DJIM: insufficient-data
- EGX33: insufficient-data
- FTSE: insufficient-data
- ISLAMICLY: insufficient-data
- MSCI: insufficient-data
- MSCI_M: insufficient-data
- SP_SHARIAH: insufficient-data

## Provenance

## Provenance
Provenance: merged by worker · compiler: scripts/compile_model.py · model: borsagator-report-model/2
Viewer: <unassigned>

---

Borsagator is not an investment adviser. This report is a computational output, not a recommendation to buy or sell. Verdicts are computed by the named analysis tools from public data; past performance does not predict future results. You decide — and you carry the risk. Securities involve risk of loss. You may lose money.

Borsagator sells a computed report, not advice and not a managed service. The report shows what a fixed set of named analysis tools computed from public market data on a stated date. No person reviews your finances, no recommendation is tailored to you, and nothing in the report is a personal recommendation to buy, sell, or hold any security. Markets move; the tools can be wrong, data can be stale or corrected, and a reported figure can be superseded. Outputs are generated by automated tools with known limitations. Accuracy is not guaranteed. Past measured accuracy does not predict future results. You pay for the computation and delivery of the report, not for any outcome. Use of this product does not create an advisory or fiduciary relationship. Do not spend money you cannot afford to lose on the basis of any report. Data sources: listed per report; data may be delayed or incomplete.

### Arabic disclaimer

بورساجاتور ليست مستشارًا استثماريًا. هذا التقرير ناتج حسابي، وليس توصية بشراء أو بيع. النتائج الحسابية محسوبة بواسطة أدوات التحليل المذكورة من بيانات عامة؛ الأداء السابق لا يتنبأ بالنتائج المستقبلية. القرار قرارك — والمخاطرة عليك. الأوراق المالية تنطوي على مخاطر خسارة. قد تخسر مالك.

بورساجاتور تبيع تقريرًا محسوبًا، لا استشارة ولا خدمة إدارة. يعرض التقرير ما حسبته مجموعة ثابتة من أدوات التحليل المذكورة من بيانات سوق عامة في تاريخ محدد. لا يراجع أي شخص وضعك المالي، ولا توجد توصية مخصصة لك، ولا شيء في التقرير توصية شخصية بشراء أو بيع أو الاحتفاظ بأي ورقة مالية. الأسواق تتحرك؛ والأدوات قد تخطئ، والبيانات قد تكون قديمة أو مصححة، والأرقام قد تُستبدل. النواتج مولّدة بأدوات آلية لها قيود معروفة. الدقة غير مضمونة. الدقة المقاسة السابقة لا تتنبأ بالنتائج المستقبلية. أنت تدفع مقابل حساب التقرير وتسليمه، لا مقابل أي نتيجة. استخدام هذا المنتج لا ينشئ علاقة استشارية أو ائتمانية. لا تنفق مالًا لا تستطيع تحمل خسارته بناءً على أي تقرير. مصادر البيانات: تُذكر في كل تقرير؛ وقد تكون البيانات متأخرة أو غير مكتملة.

_Deterministic glue over the ensemble + reaction fit — research tooling, not financial advice._

Viewer: <unassigned>