# Borsagator report — CLHO.CA (2026-12-02)

Borsagator is not an investment adviser. This report is a computational output, not a recommendation to buy or sell. Verdicts are computed by the named analysis tools from public data; past performance does not predict future results. You decide — and you carry the risk. Securities involve risk of loss. You may lose money.

Job: sweep-lite CLHO.CA market=EGX · shape: sweep-lite CLHO.CA market=EGX · market: EGX
Model: borsagator-report-model/2 · sweep: sweeps/2026-12-02/204642__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-02T0620Z · archive commit: b32a37b418daa7587f0a0e28ef01374ff09af4b8

## Model range (from the forecast)

## Model range (from the forecast)
Model range low at 13.01
Model range high at 15.41
Basis: week horizon range_low_pct / range_high_pct (expected_move_pct +/- half-range, % of base)
> This is a description of a computed model output, not a recommendation to buy, sell, or hold any security. You must make your own investment decisions.
Recommendation not available for this sweep.

## Family scores

## Family scores
Families disagree: technicals +0.45 vs fundamentals -0.35 (spread +0.80)
- price-forecast: -0.24
- technicals: +0.45
- sentiment: -0.15
- fundamentals: -0.35
- agent: no data
Applied weights (ledger): agent ×1.000, fundamentals ×1.000, price-forecast ×1.000, sentiment ×1.000, technicals ×1.000
Confidence basis: frozen v2 (factors 1.0 until n>=30 per family, #594)

## What changed

## What changed
First sweep of this ticker + job shape — nothing to compare against yet.

## Horizons + price

## Horizons + price
- day: flat +0.00% (range -3.39% … +3.39%, confidence 0.30)
- week: flat +0.00% (range -8.43% … +8.43%, confidence 0.30)
- month: flat +0.00% (range -16.20% … +16.20%, confidence 0.30)
Base price: 14.21 (egx-data/egxpy_clho.csv, 2026-12-02)
Price cross-check: agree (common date 2026-11-30, base date 2026-12-02)
Witnesses stale: common date 2026-11-30 trails base date 2026-12-02.
- egx-data/egxpy_clho.csv: 14.21 on 2026-12-02
- openbb/CLHO_CA.csv: 14.50 on 2026-12-01 (stale)
- pandas-ta/indicators.csv: 14.50 on 2026-12-01 (stale)
- talib/indicators.csv: 14.50 on 2026-12-01 (stale)
- yahooquery/CLHO.CA.csv: 14.75 on 2026-11-30 (stale)

## Reaction profile

## Reaction profile
No reaction profile for this ticker — no nudge applied.

## Per-tool sections

## Per-tool sections
### yahooquery
Status: ok · exit code: 0
Summary keys: CLHO.CA.csv_last_close, CLHO.CA.csv_last_date, rows_CLHO.CA.csv
No report for this tool.
### openbb
Status: ok · exit code: 0
Summary keys: CLHO_CA.csv_last_close, CLHO_CA.csv_last_date, rows_CLHO_CA.csv
No report for this tool.
### egx-data
Status: ok · exit code: 0
Summary keys: egxpy_clho.csv_last_close, egxpy_clho.csv_last_date, rows_egxpy_clho.csv, symbol, ticker
# EGX data sources for CLHO — verdict

No POUL reference material applies to CLHO; the series below is reported as fetched.

## egxpy — ok
- Rows: 2580 · Range: 2016-04-14 → 2026-12-02
- Latest: 2026-12-02 close 14.21

## borsa — no_history
- API surface: REST API exposes quotes only (/v1/quote/{symbol}, /v1/quotes, /v1/stocks, /v1/health); Fetcher protocol = fetch_quote. No history/OHLC endpoint exists in the published API.
- Failure/finding: Borsa is a quote service by design: no historical OHLC endpoint or library function exists, so it cannot provide ex-day opens or any price history. Demo-service probe results above show its live surface.

### pandas-ta
Status: ok · exit code: 0
Summary keys: adx_14, atr_14, bb_lower, bb_mid, bb_pctb, bb_upper, close, date, drop_before, ema_20, ema_200, ema_50, first_date_used, high, indicators.csv_last_close, indicators.csv_last_date, last_date, low, macd, macd_hist
# Technical snapshot — CLHO.CA

- Last session: **2026-12-01**
- Data used: 1934 rows (2019-01-01 → 2026-12-01), after dropping rows before 2019-01-01; 2466 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 14.75 |
| High | 14.85 |
| Low | 14.5 |
| Close | 14.5 |
| RSI(14) | 54.5058 |
| MACD | 0.0671 |
| MACD signal | -0.0409 |
| MACD histogram | 0.108 |
| EMA(20) | 14.2425 |
| EMA(50) | 14.5615 |
| EMA(200) | 14.4796 |
| ADX(14) | 21.3889 |
| Bollinger upper | 15.0129 |
| Bollinger mid | 14.1505 |
| Bollinger lower | 13.2881 |
| Bollinger %B | 0.7026 |
| ATR(14) | 0.5015 |
| Stochastic %K | 77.5742 |
| Stochastic %D | 71.9993 |

## Trend read (facts only)

- Close 14.5 is above EMA_20 14.2425 (+1.81%).
- Close 14.5 is below EMA_50 14.5615 (-0.42%).
- Close 14.5 is above EMA_200 14.4796 (+0.14%).
- RSI(14) is 54.5058, in the neutral zone (30-70).
- MACD 0.0671 is above its signal line -0.0409 (histogram 0.108).
- Price sits at %B 0.7026 of the Bollinger range (lower 13.2881, mid 14.1505, upper 15.0129).
- ADX(14) is 21.3889, indicating a developing trend (20-25).
- Stochastic %K 77.5742 is above %D 71.9993.
- ATR(14) is 0.5015 (3.46% of the close).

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
# Fundamentals (generic) — CLHO.CA

Source: StockAnalysis.com EGX pages, fetched 2026-12-02T20:43:37.394879+00:00. Vendor statement basis; per-share figures computed here, never copied.

Shares: 1449000000.0 (vendor shares outstanding (may lag corporate actions)). Live price: 14.5.

Periods: TTM, FY2025, FY2024, FY2023, FY2022, FY2021. Latest FY block: {"revenue_EGPm": {"value": 7227.0, "basis": "vendor income statement"}, "net_income_EGPm": {"value": 669.82, "basis": "vendor income statement"}, "gross_margin_pct": {"value": 39.55, "basis": "vendor gross profit / revenue"}, "operating_margin_pct": {"value": 20.62, "basis": "vendor operating income / revenue"}, "net_margin_pct": {"value": 9.27, "basis": "vendor net income / revenue"}, "roe_pct": {"value": 16.58, "basis": "vendor net income / period-end shareholders' equity"}, "roa_pct": {"value": 6.54, "basis": "vendor net income / period-end total assets"}, "debt_to_equity_x": {"value": 0.91

### finbert
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT sentiment — live

- Model: `ProsusAI/finbert` (CPU)
- Texts scored: 4
- Label counts: positive=0, negative=1, neutral=3
- Mean probabilities: positive=0.0708, negative=0.2230, neutral=0.7062

| # | Predicted | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|--------|--------|--------|------|
| 1 | neutral | 0.0584 | 0.0129 | 0.9287 | EGX Says Deal Executed On 18.4 Mln Shares Of Cleopatra Hospital For EGP 296.9 Mln - TradingView |
| 2 | negative | 0.0200 | 0.5632 | 0.4168 | Cleopatra Hospital Company stock faces delay in September filing - ad-hoc-news.de |
| 3 | neutral | 0.1866 | 0.0142 | 0.7992 | Best Specialized Hospitals Middle East 2027 - Newsweek Rankings |
| 4 | neutral | 0.0182 | 0.3017 | 0.6801 | Cleopatra Hospitals stock flags delay in financial statements - ad-hoc-news.de |

### finbert-tone
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# FinBERT-tone sentiment

- Model: `yiyanghkust/finbert-tone` (CPU)
- id2label: `{0: 'Neutral', 1: 'Positive', 2: 'Negative'}`
- Texts scored: 4
- Label counts: positive=0, negative=1, neutral=3
- Mean probabilities: positive=0.0000, negative=0.2647, neutral=0.7353

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | EGX Says Deal Executed On 18.4 Mln Shares Of Cleopatra Hospital For EGP 296.9 Mln - TradingView |
| 2 | negative | Negative | 0.0000 | 0.9990 | 0.0010 | Cleopatra Hospital Company stock faces delay in September filing - ad-hoc-news.de |
| 3 | neutral | Neutral | 0.0000 | 0.0000 | 1.0000 | Best Specialized Hospitals Middle East 2027 - Newsweek Rankings |
| 4 | neutral | Neutral | 0.0000 | 0.0599 | 0.9400 | Cleopatra Hospitals stock flags delay in financial statements - ad-hoc-news.de |

### financial-roberta
Status: ok · exit code: 0
Summary keys: arabic_skipped, arabic_total, count, english, label, model, ticker, translated, window_days
# RoBERTa financial sentiment — live

- Model: `soleimanian/financial-roberta-large-sentiment` (CPU)
- id2label: `{0: 'negative', 1: 'neutral', 2: 'positive'}`
- Texts scored: 4
- Label counts: positive=2, negative=2, neutral=0
- Mean probabilities: positive=0.4526, negative=0.4996, neutral=0.0478

| # | Predicted | Raw label | P(pos) | P(neg) | P(neu) | Text |
|---|-----------|-----------|--------|--------|--------|------|
| 1 | positive | positive | 0.9972 | 0.0005 | 0.0023 | EGX Says Deal Executed On 18.4 Mln Shares Of Cleopatra Hospital For EGP 296.9 Mln - TradingView |
| 2 | negative | negative | 0.0002 | 0.9987 | 0.0010 | Cleopatra Hospital Company stock faces delay in September filing - ad-hoc-news.de |
| 3 | positive | positive | 0.8127 | 0.0007 | 0.1866 | Best Specialized Hospitals Middle East 2027 - Newsweek Rankings |
| 4 | negative | negative | 0.0002 | 0.9985 | 0.0012 | Cleopatra Hospitals stock flags delay in financial statements - ad-hoc-news.de |

### kronos
Status: ok · exit code: 0
Summary keys: forecast.csv_last_close, forecast.csv_last_date, rows_forecast.csv
# Kronos-small forecast — CLHO.CA

- Model: `NeoQuasar/Kronos-small` with tokenizer `NeoQuasar/Kronos-Tokenizer-base` (CPU inference, seed 42, T=1.0, top_p=0.9, samples=32 draws aggregated per step by median; forecast.csv also carries close_p10/close_p90 across draws)
- Data source: yahooquery (yfinance is never used for Cairo tickers — Africa/Cairo DST crash; rows before 2019-01-01 dropped as corrupted)
- Context window used: 2026-09-28 to 2026-11-30 — 44 sessions
- Context supplied to Kronos: 44 sessions, no truncation needed (max_context=512; upstream predict() normalises over all supplied bars but attends over only the last max_context — borsagator #436)
- Upstream Kronos commit: `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (pinned target: `67b630e67f6a18c9e9be918d9b4337c960db1e9a`)
- Hugging Face revisions: model `NeoQuasar/Kronos-small` @ 901c26c1332695a2a8f243eb2f37243a37bea320; tokenizer `NeoQuasar/Kronos-Tokenizer-base` @ 0e0117387f39004a9016484a186a908917e22426
- Dependency versions: torch 2.15.0+cpu, pandas 2.2.2, numpy 2.5.5, transformers not installed, yahooquery 2.4.1
- Preferred post-merger context (from 2026-09-28) was accepted; no fallback needed.
- Last actual close: 14.75 on 2026-11-30
- Forecast horizon: next 21 sessions (Sun–Thu calendar; exchange holidays not modelled)

## Forecasted close path

- 2026-12-01: 14.6264
- 2026-12-02: 14.5159
- 2026-12-03: 14.5841
- 2026-12-06: 14.6361
- 2026-12-07: 14.6215
- 2026-12-08: 14.5394
- 2026-12-09: 14.5231
- 2026-12-10: 14.6275
- 2026-12-13: 14.4592
- 2026-12-14: 14.2867
- 2026-12-15: 14.1238
- 2026-12-16: 14.0061
- 2026-12-17: 13.8712
- 2026-12-20: 13.9327
- 2026-12-21: 13.7122
- 2026-12-22: 13.6472
- 2026-12-23: 13.6751
- 2026-12-24: 13.6315
- 2026-12-27: 13.6077
- 2026-12-28: 13.465
- 2026-12-29: 13.5905

**Change over the 21 sessions (last forecasted close vs last actual close): -7.86%**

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
News: 33 · disclosures: 1 · identity scheme: resolved_url|title-date-hash
- رحلة عطاء امتدت العمر كله.. تكريم أكبر معلم في المنيا تقديرًا لمسيرته التربوية | فيديوهات - المصري اليوم
- EGX Says Deal Executed On 18.4 Mln Shares Of Cleopatra Hospital For EGP 296.9 Mln - TradingView
- الداهش: العام الدراسي سيذهب كله سنة بيضاء أو سوداء طالما مرتبات المعلمين تُصرف - صحيفة الساعة 24
- بوطيب: "قضيت الليل كله ألعب على - Elbotola
- أحمد موسى: حصار إيران أضر بالعالم كله.. ونتمنى ألا تتصاعد الأحداث - صدى البلد
- "نتحمّل العنف كله عشان ولادنا": نساء معنّفات في غزة بلا مأوى بديل - Elaph
- Cleopatra Hospital Company’s consolidated profits down 16% YoY in 2022 - آراب فاينانس
- توقعات أسعار زوج دولار/ين USD/JPY: يتداول بشكل ثابت، لكن كلتا العملتين تتفوقان على نظرائهما - شبكة تواصل الإخبارية
- جمال الكشكي: العالم كله خاسر من الحروب والصراعات الراهنة - اليوم السابع
- Cleopatra Hospital Company stock faces delay in September filing - ad-hoc-news.de
- مريم الصادق المهدي للجزيرة: وقف الحرب أولا.. والعودة إلى السودان أملي كله - الجزيرة نت
- لماذا يعتبر حادث شاحنة بترول واحدة خطرًا على الطريق كله؟ - المصري اليوم
- زيركزي: العالم كله يقف ضد مانشستر يونايتد - الشرق رياضة
- "كله راح في لحظة".. "البوابة نيوز" تنشر 35 صورة توثق مشاهد حريق سيارة المواد البترولية أعلى دائري الوراق - البوابة نيوز
- Best Specialized Hospitals Middle East 2027 - Newsweek Rankings
- «عاجز والفريق كله سيئ».. نجم الأهلي السابق ينفجر غضبا بعد الخسارة من بيراميدز - المصري اليوم
- Cleopatra Hospitals stock flags delay in financial statements - ad-hoc-news.de
- من أضاع لغته أضاع مفتاح بيته وإن ملك مفاتيح العالم كله - جريدة الشرق
- صوته كله خشوع وشجن.. برنامج دولة التلاوة يحتفي بالشيخ محمد ساعى نصر الجرزاوى - اليوم السابع
- إلهام شاهين: قضيت عمري كله في السينما.. وأتمنى تقديم عمل تاريخي عن الملكة حتشبسوت - بوابة الشروق
- العالم كله يراهن على وول ستريت.. ماذا لو سقط السوق الأميركي؟ - العربي الجديد
- السنان للعسل والعطور.. شهرنا كله ابيض - alqhat.com
- بيان من شركة مستشفى كليوباترا (CLHO.CA) بخصوص القوائم المالية

## Disclosure events

## Disclosure events
Disclosure events: 0 (0 confirmed, 0 candidates) · status: missing
Reason: no disclosure-events/CLHO-events.json in sweep dir

## Sentiment + fundamentals

## Sentiment + fundamentals
- finbert_negative: 0.22
- finbert_positive: 0.07
- multilingual_positive: 0.37
- multilingual_negative: 0.40
- translated_positive: 0.07
- translated_negative: 0.27
- finbert: 
- finbert-tone: 
- financial-roberta: 
Company: 
Valuation ratios are not carried in the model — no corrected-valuation callout in this report.

## Risks

## Risks
Risk level: shock · confidence cap: 0.30
- earnings event: Cleopatra Hospital Company’s consolidated profits down 16% YoY in 2022 - آراب فاينانس
- legal event: جمال الكشكي: العالم كله خاسر من الحروب والصراعات الراهنة - اليوم السابع
- Cleopatra Hospital Company’s consolidated profits down 16% YoY in 2022 - آراب فاينانس (truncated title — see the archived news file for full text)
- جمال الكشكي: العالم كله خاسر من الحروب والصراعات الراهنة - اليوم السابع (truncated title — see the archived news file for full text)
Kronos ex-date rescale state not recorded.

## Price chart

## Price chart
Chart: egx-data/egxpy_clho.csv price tail (30 points) + Kronos forecast cone (see HTML).
- egx-data/egxpy_clho.csv: last 14.21 on 2026-12-02
- openbb/CLHO_CA.csv: last 14.50 on 2026-12-01
- pandas-ta/indicators.csv: last 14.50 on 2026-12-01
- talib/indicators.csv: last 14.50 on 2026-12-01
- yahooquery/CLHO.CA.csv: last 14.75 on 2026-11-30
- Kronos forecast: 21 points, last 13.59 at 2026-12-29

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
- recommendation-unavailable: no profiles/CLHO.CA.recommendation.json
- reaction-profile-missing: no profiles/CLHO.CA.json
- sharia-row-missing: AAOIFI CLHO.CA
- sharia-table-missing: DJIM
- sharia-row-missing: EGX33 CLHO.CA
- sharia-row-missing: FTSE CLHO.CA
- sharia-row-missing: ISLAMICLY CLHO.CA
- sharia-row-missing: MSCI CLHO.CA
- sharia-row-missing: MSCI_M CLHO.CA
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