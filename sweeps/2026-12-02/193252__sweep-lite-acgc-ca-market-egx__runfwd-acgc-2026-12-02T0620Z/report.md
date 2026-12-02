# Borsagator report — ACGC.CA (2026-12-02)

Borsagator is not an investment adviser. This report is a computational output, not a recommendation to buy or sell. Verdicts are computed by the named analysis tools from public data; past performance does not predict future results. You decide — and you carry the risk. Securities involve risk of loss. You may lose money.

Job: sweep-lite ACGC.CA market=EGX · shape: sweep-lite ACGC.CA market=EGX · market: EGX
Model: borsagator-report-model/2 · sweep: sweeps/2026-12-02/193252__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-02T0620Z · archive commit: cd1bce5a53862d833d7ef9444eb96d3582b3fbda

## Model range (from the forecast)

## Model range (from the forecast)
Model range low at 12.40
Model range high at 14.64
Basis: week horizon range_low_pct / range_high_pct (expected_move_pct +/- half-range, % of base)
> This is a description of a computed model output, not a recommendation to buy, sell, or hold any security. You must make your own investment decisions.
Recommendation not available for this sweep.

## Family scores

## Family scores
Families disagree: technicals +0.45 vs price-forecast -0.04 (spread +0.49)
- price-forecast: -0.04
- technicals: +0.45
- sentiment: +0.01
- fundamentals: +0.15
- agent: no data
Applied weights (ledger): agent ×1.000, fundamentals ×1.000, price-forecast ×1.000, sentiment ×1.000, technicals ×1.000
Confidence basis: frozen v2 (factors 1.0 until n>=30 per family, #594)

## What changed

## What changed
First sweep of this ticker + job shape — nothing to compare against yet.

## Horizons + price

## Horizons + price
- day: flat +0.00% (range -3.33% … +3.33%, confidence 0.45)
- week: flat +0.00% (range -8.28% … +8.28%, confidence 0.45)
- month: flat +0.00% (range -15.90% … +15.90%, confidence 0.45)
Base price: 13.52 (egx-data/egxpy_acgc.csv, 2026-12-02)
Price cross-check: agree (common date 2026-11-30, base date 2026-12-02)
Witnesses stale: common date 2026-11-30 trails base date 2026-12-02.
- egx-data/egxpy_acgc.csv: 13.52 on 2026-12-02
- openbb/ACGC_CA.csv: 13.61 on 2026-12-01 (stale)
- pandas-ta/indicators.csv: 13.61 on 2026-12-01 (stale)
- talib/indicators.csv: 13.61 on 2026-12-01 (stale)
- yahooquery/ACGC.CA.csv: 13.64 on 2026-11-30 (stale)

## Reaction profile

## Reaction profile
No reaction profile for this ticker — no nudge applied.

## Per-tool sections

## Per-tool sections
### yahooquery
Status: ok · exit code: 0
Summary keys: ACGC.CA.csv_last_close, ACGC.CA.csv_last_date, rows_ACGC.CA.csv
No report for this tool.
### openbb
Status: ok · exit code: 0
Summary keys: ACGC_CA.csv_last_close, ACGC_CA.csv_last_date, rows_ACGC_CA.csv
No report for this tool.
### egx-data
Status: ok · exit code: 0
Summary keys: egxpy_acgc.csv_last_close, egxpy_acgc.csv_last_date, rows_egxpy_acgc.csv, symbol, ticker
# EGX data sources for ACGC — verdict

No POUL reference material applies to ACGC; the series below is reported as fetched.

## egxpy — ok
- Rows: 3000 · Range: 2014-08-03 → 2026-12-02
- Latest: 2026-12-02 close 13.52

## borsa — no_history
- API surface: REST API exposes quotes only (/v1/quote/{symbol}, /v1/quotes, /v1/stocks, /v1/health); Fetcher protocol = fetch_quote. No history/OHLC endpoint exists in the published API.
- Failure/finding: Borsa is a quote service by design: no historical OHLC endpoint or library function exists, so it cannot provide ex-day opens or any price history. Demo-service probe results above show its live surface.

### pandas-ta
Status: ok · exit code: 0
Summary keys: adx_14, atr_14, bb_lower, bb_mid, bb_pctb, bb_upper, close, date, drop_before, ema_20, ema_200, ema_50, first_date_used, high, indicators.csv_last_close, indicators.csv_last_date, last_date, low, macd, macd_hist
# Technical snapshot — ACGC.CA

- Last session: **2026-12-01**
- Data used: 1934 rows (2019-01-01 → 2026-12-01), after dropping rows before 2019-01-01; 5955 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 13.64 |
| High | 13.7 |
| Low | 13.15 |
| Close | 13.61 |
| RSI(14) | 50.8554 |
| MACD | 0.1031 |
| MACD signal | 0.0878 |
| MACD histogram | 0.0153 |
| EMA(20) | 13.6002 |
| EMA(50) | 13.4197 |
| EMA(200) | 11.4849 |
| ADX(14) | 18.4683 |
| Bollinger upper | 14.247 |
| Bollinger mid | 13.591 |
| Bollinger lower | 12.935 |
| Bollinger %B | 0.5145 |
| ATR(14) | 0.4905 |
| Stochastic %K | 65.7534 |
| Stochastic %D | 75.5708 |

## Trend read (facts only)

- Close 13.61 is above EMA_20 13.6002 (+0.07%).
- Close 13.61 is above EMA_50 13.4197 (+1.42%).
- Close 13.61 is above EMA_200 11.4849 (+18.50%).
- RSI(14) is 50.8554, in the neutral zone (30-70).
- MACD 0.1031 is above its signal line 0.0878 (histogram 0.0153).
- Price sits at %B 0.5145 of the Bollinger range (lower 12.935, mid 13.591, upper 14.247).
- ADX(14) is 18.4683, indicating a weak / no clear trend (< 20).
- Stochastic %K 65.7534 is below %D 75.5708.
- ATR(14) is 0.4905 (3.60% of the close).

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
# Fundamentals (generic) — ACGC.CA

Source: StockAnalysis.com EGX pages, fetched 2026-12-02T19:27:55.906816+00:00. Vendor statement basis; per-share figures computed here, never copied.

Shares: 286000000.0 (vendor shares outstanding (may lag corporate actions)). Live price: 13.609999656677246.

Periods: TTM, FY2025, FY2024, FY2023, FY2022, FY2021. Latest FY block: {"revenue_EGPm": {"value": 2632.0, "basis": "vendor income statement"}, "net_income_EGPm": {"value": 404.23, "basis": "vendor income statement"}, "gross_margin_pct": {"value": 18.26, "basis": "vendor gross profit / revenue"}, "operating_margin_pct": {"value": 6.62, "basis": "vendor operating income / revenue"}, "net_margin_pct": {"value": 15.36, "basis": "vendor net income / revenue"}, "roe_pct": {"value": 11.68, "basis": "vendor net income / period-end shareholders' equity"}, "roa_pct": {"value": 6.97, "basis": "vendor net income / period-end total assets"}, "debt_to_equity_x": {"value": 0.46

### finbert
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT sentiment — live

- Model: `ProsusAI/finbert` (CPU)
- Texts scored: 6
- Label counts: positive=0, negative=0, neutral=6
- Mean probabilities: positive=0.0360, negative=0.0835, neutral=0.8805

| # | Predicted | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|--------|--------|--------|------|
| 1 | neutral | 0.0359 | 0.0192 | 0.9450 | Egypt Tracks Cotton From Collection to Finished Textile - Oz Arab Media |
| 2 | neutral | 0.0629 | 0.0165 | 0.9207 | VM/ACGC/EU/SWValley - Teams - FloWrestling |
| 3 | neutral | 0.0248 | 0.0666 | 0.9086 | ACGC 10-Q & SEC Filings - Yahoo Finance |
| 4 | neutral | 0.0231 | 0.0573 | 0.9196 | ACGC NT 10-Q & SEC Filings - Yahoo Finance |
| 5 | neutral | 0.0493 | 0.0122 | 0.9386 | ACP Holdings: May Mobility targets 10,000 vehicles \| ACGC SEC Filing - Form 425 - Stock Titan |
| 6 | neutral | 0.0198 | 0.3294 | 0.6508 | Arab Polvara stock faces lawsuit hearing delay to November 23 - ad-hoc-news.de |

### finbert-tone
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT-tone sentiment

- Model: `yiyanghkust/finbert-tone` (CPU)
- id2label: `{0: 'Neutral', 1: 'Positive', 2: 'Negative'}`
- Texts scored: 6
- Label counts: positive=0, negative=0, neutral=6
- Mean probabilities: positive=0.0002, negative=0.0137, neutral=0.9861

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | Egypt Tracks Cotton From Collection to Finished Textile - Oz Arab Media |
| 2 | neutral | Neutral | 0.0004 | 0.0001 | 0.9995 | VM/ACGC/EU/SWValley - Teams - FloWrestling |
| 3 | neutral | Neutral | 0.0000 | 0.0002 | 0.9997 | ACGC 10-Q & SEC Filings - Yahoo Finance |
| 4 | neutral | Neutral | 0.0000 | 0.0002 | 0.9998 | ACGC NT 10-Q & SEC Filings - Yahoo Finance |
| 5 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | ACP Holdings: May Mobility targets 10,000 vehicles \| ACGC SEC Filing - Form 425 - Stock Titan |
| 6 | neutral | Neutral | 0.0009 | 0.0816 | 0.9175 | Arab Polvara stock faces lawsuit hearing delay to November 23 - ad-hoc-news.de |

### financial-roberta
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# RoBERTa financial sentiment — live

- Model: `soleimanian/financial-roberta-large-sentiment` (CPU)
- id2label: `{0: 'negative', 1: 'neutral', 2: 'positive'}`
- Texts scored: 6
- Label counts: positive=1, negative=1, neutral=4
- Mean probabilities: positive=0.1630, negative=0.1666, neutral=0.6704

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | neutral | neutral | 0.0004 | 0.0002 | 0.9994 | Egypt Tracks Cotton From Collection to Finished Textile - Oz Arab Media |
| 2 | neutral | neutral | 0.0005 | 0.0002 | 0.9992 | VM/ACGC/EU/SWValley - Teams - FloWrestling |
| 3 | neutral | neutral | 0.0005 | 0.0002 | 0.9993 | ACGC 10-Q & SEC Filings - Yahoo Finance |
| 4 | neutral | neutral | 0.0005 | 0.0002 | 0.9993 | ACGC NT 10-Q & SEC Filings - Yahoo Finance |
| 5 | positive | positive | 0.9757 | 0.0002 | 0.0241 | ACP Holdings: May Mobility targets 10,000 vehicles \| ACGC SEC Filing - Form 425 - Stock Titan |
| 6 | negative | negative | 0.0003 | 0.9986 | 0.0011 | Arab Polvara stock faces lawsuit hearing delay to November 23 - ad-hoc-news.de |

### kronos
Status: ok · exit code: 0
Summary keys: forecast.csv_last_close, forecast.csv_last_date, rows_forecast.csv
# Kronos-small forecast — ACGC.CA

- Model: `NeoQuasar/Kronos-small` with tokenizer `NeoQuasar/Kronos-Tokenizer-base` (CPU inference, seed 42, T=1.0, top_p=0.9, samples=32 draws aggregated per step by median; forecast.csv also carries close_p10/close_p90 across draws)
- Data source: yahooquery (yfinance is never used for Cairo tickers — Africa/Cairo DST crash; rows before 2019-01-01 dropped as corrupted)
- Context window used: 2026-09-28 to 2026-11-30 — 44 sessions
- Context supplied to Kronos: 44 sessions, no truncation needed (max_context=512; upstream predict() normalises over all supplied bars but attends over only the last max_context — borsagator #436)
- Upstream Kronos commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (pinned target: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`)
- Hugging Face revisions: model `NeoQuasar/Kronos-small` @ 901c26c1332695a2a8f243eb2f37243a37bea320; tokenizer `NeoQuasar/Kronos-Tokenizer-base` @ 0e0117387f39004a9016484a186a908917e22426
- Dependency versions: torch 2.15.0+cpu, pandas 2.2.2, numpy 2.5.5, transformers not installed, yahooquery 2.4.1
- Preferred post-merger context (from 2026-09-28) was accepted; no fallback needed.
- Last actual close: 13.640000343322754 on 2026-11-30
- Forecast horizon: next 21 sessions (Sun–Thu calendar; exchange holidays not modelled)

## Forecasted close path

- 2026-12-01: 13.6423
- 2026-12-02: 13.6465
- 2026-12-03: 13.6217
- 2026-12-06: 13.7673
- 2026-12-07: 13.7583
- 2026-12-08: 13.7108
- 2026-12-09: 13.7413
- 2026-12-10: 13.7393
- 2026-12-13: 13.6359
- 2026-12-14: 13.54
- 2026-12-15: 13.4977
- 2026-12-16: 13.5007
- 2026-12-17: 13.4324
- 2026-12-20: 13.4016
- 2026-12-21: 13.2457
- 2026-12-22: 13.3476
- 2026-12-23: 13.3633
- 2026-12-24: 13.2276
- 2026-12-27: 13.2953
- 2026-12-28: 13.2392
- 2026-12-29: 13.3966

**Change over the 21 sessions (last forecasted close vs last actual close): -1.78%**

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
News: 9 · disclosures: 10 · identity scheme: resolved_url|title-date-hash
- العربية لحليج الأقطان تقرر توزيع أسهم مجانية على المساهمين - آراب فاينانس
- "العربية لحليج الأقطان" تشتري 555 ألف سهم خزينة - جريدة البورصة
- 80 تراجعا بأرباح العربية لحليج الأقطان بنهاية 2022 - آراب فاينانس
- البورصة تلزم العربية لحليج الأقطان بسداد 40 ألف جنيه لمخالفة قواعد القيد - جريدة المال
- العربية لحليج الأقطان تشتري 79.9 ألف سهم خزينة - مجلة البوصلة الاقتصادية
- "العربية لحليج الأقطان" تشتري 80 ألف سهم خزينة - جريدة البورصة
- "العربية للأسمنت": الموافقة على مشروع الطاحونة الجديدة مبدئية والتكلفة تقديرية - جريدة البورصة
- ACP Holdings: May Mobility targets 10,000 vehicles | ACGC SEC Filing - Form 425 - Stock Titan
- «حليج الأقطان»: تطوير «البراندات» المحلية يفتح الباب أمام زيادة العائد من صادرات المنسوجات. | أموال الغد - اخبارك نت
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم الخزينة
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم خزينة
- العربية لحليج الأقطان (ACGC.CA) - قرار لجنة القيد
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم خزينة
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم خزينة
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم الخزينة
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم الخزينة
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم خزينة
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم خزينة
- بيان من العربية لحليج الأقطان (ACGC.CA) بشأن شراء أسهم الخزينة

## Disclosure events

## Disclosure events
Disclosure events: 0 (0 confirmed, 0 candidates) · status: missing
Reason: no disclosure-events/ACGC-events.json in sweep dir

## Sentiment + fundamentals

## Sentiment + fundamentals
- finbert_negative: 0.01
- finbert_positive: 0.05
- multilingual_positive: 0.37
- multilingual_negative: 0.05
- translated_positive: 0.10
- translated_negative: 0.08
- finbert: 
- finbert-tone: 
- financial-roberta: 
Company: 
Valuation ratios are not carried in the model — no corrected-valuation callout in this report.

## Risks

## Risks
Risk level: elevated · confidence cap: 0.45
- dividend event: العربية لحليج الأقطان تقرر توزيع أسهم مجانية على المساهمين - آراب فاينانس
- 1 disclosure(s) in the last 3 days
- العربية لحليج الأقطان تقرر توزيع أسهم مجانية على المساهمين - آراب فاينانس (truncated title — see the archived news file for full text)
- Corporate action: dividend · ex-date: None · DPS: 4.5
- Corporate action: dividend · ex-date: None · DPS: 4.25
Kronos ex-date rescale state not recorded.

## Price chart

## Price chart
Chart: egx-data/egxpy_acgc.csv price tail (30 points) + Kronos forecast cone (see HTML).
- egx-data/egxpy_acgc.csv: last 13.52 on 2026-12-02
- openbb/ACGC_CA.csv: last 13.61 on 2026-12-01
- pandas-ta/indicators.csv: last 13.61 on 2026-12-01
- talib/indicators.csv: last 13.61 on 2026-12-01
- yahooquery/ACGC.CA.csv: last 13.64 on 2026-11-30
- Kronos forecast: 21 points, last 13.40 at 2026-12-29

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
- undated-actions: 2
- tree-sha-unavailable: archive SHA given by flag, no git checkout to derive the tree SHA
- recommendation-unavailable: no profiles/ACGC.CA.recommendation.json
- reaction-profile-missing: no profiles/ACGC.CA.json
- sharia-row-missing: AAOIFI ACGC.CA
- sharia-table-missing: DJIM
- sharia-row-missing: EGX33 ACGC.CA
- sharia-row-missing: FTSE ACGC.CA
- sharia-row-missing: ISLAMICLY ACGC.CA
- sharia-row-missing: MSCI ACGC.CA
- sharia-row-missing: MSCI_M ACGC.CA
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