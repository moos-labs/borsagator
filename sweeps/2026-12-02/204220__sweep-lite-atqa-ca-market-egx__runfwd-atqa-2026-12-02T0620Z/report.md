# Borsagator report — ATQA.CA (2026-12-02)

Borsagator is not an investment adviser. This report is a computational output, not a recommendation to buy or sell. Verdicts are computed by the named analysis tools from public data; past performance does not predict future results. You decide — and you carry the risk. Securities involve risk of loss. You may lose money.

Job: sweep-lite ATQA.CA market=EGX · shape: sweep-lite ATQA.CA market=EGX · market: EGX
Model: borsagator-report-model/2 · sweep: sweeps/2026-12-02/204220__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-02T0620Z · archive commit: 745dab18c6120bd1757ed0de2776ddd54fd99307

## Model range (from the forecast)

## Model range (from the forecast)
Model range low at 8.28
Model range high at 11.16
Basis: week horizon range_low_pct / range_high_pct (expected_move_pct +/- half-range, % of base)
> This is a description of a computed model output, not a recommendation to buy, sell, or hold any security. You must make your own investment decisions.
Recommendation not available for this sweep.

## Family scores

## Family scores
Families disagree: technicals +0.40 vs fundamentals -0.35 (spread +0.75)
- price-forecast: -0.07
- technicals: +0.40
- sentiment: +0.35
- fundamentals: -0.35
- agent: no data
Applied weights (ledger): agent ×1.000, fundamentals ×1.000, price-forecast ×1.000, sentiment ×1.000, technicals ×1.000
Confidence basis: frozen v2 (factors 1.0 until n>=30 per family, #594)

## What changed

## What changed
First sweep of this ticker + job shape — nothing to compare against yet.

## Horizons + price

## Horizons + price
- day: flat +0.00% (range -5.96% … +5.96%, confidence 0.30)
- week: flat +0.00% (range -14.84% … +14.84%, confidence 0.30)
- month: flat +0.00% (range -28.52% … +28.52%, confidence 0.30)
Base price: 9.72 (egx-data/egxpy_atqa.csv, 2026-12-02)
Price cross-check: agree (common date 2026-11-30, base date 2026-12-02)
Witnesses stale: common date 2026-11-30 trails base date 2026-12-02.
- egx-data/egxpy_atqa.csv: 9.72 on 2026-12-02
- openbb/ATQA_CA.csv: 9.72 on 2026-12-01 (stale)
- pandas-ta/indicators.csv: 9.72 on 2026-12-01 (stale)
- talib/indicators.csv: 9.72 on 2026-12-01 (stale)
- yahooquery/ATQA.CA.csv: 9.58 on 2026-11-30 (stale)

## Reaction profile

## Reaction profile
No reaction profile for this ticker — no nudge applied.

## Per-tool sections

## Per-tool sections
### yahooquery
Status: ok · exit code: 0
Summary keys: ATQA.CA.csv_last_close, ATQA.CA.csv_last_date, rows_ATQA.CA.csv
No report for this tool.
### openbb
Status: ok · exit code: 0
Summary keys: ATQA_CA.csv_last_close, ATQA_CA.csv_last_date, rows_ATQA_CA.csv
No report for this tool.
### egx-data
Status: ok · exit code: 0
Summary keys: egxpy_atqa.csv_last_close, egxpy_atqa.csv_last_date, rows_egxpy_atqa.csv, symbol, ticker
# EGX data sources for ATQA — verdict

No POUL reference material applies to ATQA; the series below is reported as fetched.

## egxpy — ok
- Rows: 3000 · Range: 2014-07-07 → 2026-12-02
- Latest: 2026-12-02 close 9.72

## borsa — no_history
- API surface: REST API exposes quotes only (/v1/quote/{symbol}, /v1/quotes, /v1/stocks, /v1/health); Fetcher protocol = fetch_quote. No history/OHLC endpoint exists in the published API.
- Failure/finding: Borsa is a quote service by design: no historical OHLC endpoint or library function exists, so it cannot provide ex-day opens or any price history. Demo-service probe results above show its live surface.

### pandas-ta
Status: ok · exit code: 0
Summary keys: adx_14, atr_14, bb_lower, bb_mid, bb_pctb, bb_upper, close, date, drop_before, ema_20, ema_200, ema_50, first_date_used, high, indicators.csv_last_close, indicators.csv_last_date, last_date, low, macd, macd_hist
# Technical snapshot — ATQA.CA

- Last session: **2026-12-01**
- Data used: 1934 rows (2019-01-01 → 2026-12-01), after dropping rows before 2019-01-01; 2990 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 9.58 |
| High | 9.75 |
| Low | 9.5 |
| Close | 9.72 |
| RSI(14) | 43.931 |
| MACD | -0.1954 |
| MACD signal | -0.2031 |
| MACD histogram | 0.0077 |
| EMA(20) | 9.9124 |
| EMA(50) | 10.3386 |
| EMA(200) | 10.2612 |
| ADX(14) | 28.9455 |
| Bollinger upper | 10.5737 |
| Bollinger mid | 9.8995 |
| Bollinger lower | 9.2253 |
| Bollinger %B | 0.3669 |
| ATR(14) | 0.443 |
| Stochastic %K | 15.9596 |
| Stochastic %D | 13.4736 |

## Trend read (facts only)

- Close 9.72 is below EMA_20 9.9124 (-1.94%).
- Close 9.72 is below EMA_50 10.3386 (-5.98%).
- Close 9.72 is below EMA_200 10.2612 (-5.27%).
- RSI(14) is 43.931, in the neutral zone (30-70).
- MACD -0.1954 is above its signal line -0.2031 (histogram 0.0077).
- Price sits at %B 0.3669 of the Bollinger range (lower 9.2253, mid 9.8995, upper 10.5737).
- ADX(14) is 28.9455, indicating a strong trend by the standard ADX scale (>= 25).
- Stochastic %K 15.9596 is above %D 13.4736.
- ATR(14) is 0.443 (4.56% of the close).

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
# Fundamentals (generic) — ATQA.CA

Source: StockAnalysis.com EGX pages, fetched 2026-12-02T20:38:36.162488+00:00. Vendor statement basis; per-share figures computed here, never copied.

Shares: 1200000000.0 (vendor shares outstanding (may lag corporate actions)). Live price: 9.720000267028809.

Periods: TTM, FY2025, FY2024, FY2023, FY2022, FY2021. Latest FY block: {"revenue_EGPm": {"value": 6331.0, "basis": "vendor income statement"}, "net_income_EGPm": {"value": 30.75, "basis": "vendor income statement"}, "gross_margin_pct": {"value": 7.26, "basis": "vendor gross profit / revenue"}, "operating_margin_pct": {"value": 2.62, "basis": "vendor operating income / revenue"}, "net_margin_pct": {"value": 0.49, "basis": "vendor net income / revenue"}, "roe_pct": {"value": 1.3, "basis": "vendor net income / period-end shareholders' equity"}, "roa_pct": {"value": 0.74, "basis": "vendor net income / period-end total assets"}, "debt_to_equity_x": {"value": 0.445, "b

### finbert
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT sentiment — live

- Model: `ProsusAI/finbert` (CPU)
- Texts scored: 1
- Label counts: positive=0, negative=0, neutral=1
- Mean probabilities: positive=0.1410, negative=0.0112, neutral=0.8478

| # | Predicted | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|--------|--------|--------|------|
| 1 | neutral | 0.1410 | 0.0112 | 0.8478 | Misr National Steel continues rebar production at its Ataqa plant - SteelRadar |

### finbert-tone
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT-tone sentiment

- Model: `yiyanghkust/finbert-tone` (CPU)
- id2label: `{0: 'Neutral', 1: 'Positive', 2: 'Negative'}`
- Texts scored: 1
- Label counts: positive=0, negative=0, neutral=1
- Mean probabilities: positive=0.0000, negative=0.0000, neutral=1.0000

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | Misr National Steel continues rebar production at its Ataqa plant - SteelRadar |

### financial-roberta
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# RoBERTa financial sentiment — live

- Model: `soleimanian/financial-roberta-large-sentiment` (CPU)
- id2label: `{0: 'negative', 1: 'neutral', 2: 'positive'}`
- Texts scored: 1
- Label counts: positive=1, negative=0, neutral=0
- Mean probabilities: positive=0.9325, negative=0.0002, neutral=0.0673

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | positive | positive | 0.9325 | 0.0002 | 0.0673 | Misr National Steel continues rebar production at its Ataqa plant - SteelRadar |

### kronos
Status: ok · exit code: 0
Summary keys: forecast.csv_last_close, forecast.csv_last_date, rows_forecast.csv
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
News: 6 · disclosures: 3 · identity scheme: resolved_url|title-date-hash
- 89.5% ارتفاعًا في أرباح عتاقة خلال 3 أشهر - آراب فاينانس
- Misr National Steel continues rebar production at its Ataqa plant - SteelRadar
- 500 ألف طن سنويًا.. «عتاقة» تدخل سباق إنتاج البليت في مصر برخصة جديدة - شبكة تواصل الإخبارية
- الجارحي: «عتاقة» تقدمت لرخصة بليت بطاقة 500 ألف طن وحصلت على الموافقة الفنية.. ولم تتقدم لرخصة الـ200 ألف طن - موقع مصر الإخباري
- أرباح «عتاقة» ترتفع 24.3% خلال 9 أشهر رغم تراجع المبيعات - جريدة المال
- أرباح "عتاقة" ترتفع إلى 175 مليون جنيه خلال 9 أشهر - جريدة البورصة
- بيان من مصر الوطنية للصلب - عتاقة (ATQA.CA)
- مصر الوطنية للصلب - عتاقة (ATQA.CA) تعلن نتائج أعمالها عن الفترة: من 01/01/2026 إلى 30/09/2026
- مصر الوطنية للصلب - عتاقة (ATQA.CA) - محضر اجتماع مجلس إدارة الشركة

## Disclosure events

## Disclosure events
Disclosure events: 0 (0 confirmed, 0 candidates) · status: missing
Reason: no disclosure-events/ATQA-events.json in sweep dir

## Sentiment + fundamentals

## Sentiment + fundamentals
- finbert_negative: 0.01
- finbert_positive: 0.14
- multilingual_positive: 0.44
- multilingual_negative: 0.04
- translated_positive: 0.54
- translated_negative: 0.02
- finbert: 
- finbert-tone: 
- financial-roberta: 
Company: 
Valuation ratios are not carried in the model — no corrected-valuation callout in this report.

## Risks

## Risks
Risk level: shock · confidence cap: 0.30
- earnings event: 89.5% ارتفاعًا في أرباح عتاقة خلال 3 أشهر - آراب فاينانس
- 89.5% ارتفاعًا في أرباح عتاقة خلال 3 أشهر - آراب فاينانس (truncated title — see the archived news file for full text)
Kronos ex-date rescale state not recorded.

## Price chart

## Price chart
Chart: egx-data/egxpy_atqa.csv price tail (30 points) + Kronos forecast cone (see HTML).
- egx-data/egxpy_atqa.csv: last 9.72 on 2026-12-02
- openbb/ATQA_CA.csv: last 9.72 on 2026-12-01
- pandas-ta/indicators.csv: last 9.72 on 2026-12-01
- talib/indicators.csv: last 9.72 on 2026-12-01
- yahooquery/ATQA.CA.csv: last 9.58 on 2026-11-30
- Kronos forecast: 21 points, last 9.51 at 2026-12-29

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
- tree-sha-unavailable: archive SHA given by flag, no git checkout to derive the tree SHA
- recommendation-unavailable: no profiles/ATQA.CA.recommendation.json
- reaction-profile-missing: no profiles/ATQA.CA.json
- sharia-row-missing: AAOIFI ATQA.CA
- sharia-table-missing: DJIM
- sharia-row-missing: EGX33 ATQA.CA
- sharia-row-missing: FTSE ATQA.CA
- sharia-row-missing: ISLAMICLY ATQA.CA
- sharia-row-missing: MSCI ATQA.CA
- sharia-row-missing: MSCI_M ATQA.CA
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