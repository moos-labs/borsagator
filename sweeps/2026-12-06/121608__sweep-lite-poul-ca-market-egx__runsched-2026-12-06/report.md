# Borsagator report — POUL.CA (2026-12-06)

Borsagator is not an investment adviser. This report is a computational output, not a recommendation to buy or sell. Verdicts are computed by the named analysis tools from public data; past performance does not predict future results. You decide — and you carry the risk. Securities involve risk of loss. You may lose money.

Job: sweep-lite POUL.CA market=EGX · shape: sweep-lite POUL.CA market=EGX · market: EGX
Model: borsagator-report-model/2 · sweep: sweeps/2026-12-06/121608__sweep-lite-poul-ca-market-egx__runsched-2026-12-06 · archive commit: 63146ba8415cd2e74401db730d930dd3303e735e

## Model range (from the forecast)

## Model range (from the forecast)
Not available — no ensemble for this sweep.

## Family scores

## Family scores
Not available — no ensemble for this sweep.

## What changed

## What changed
First sweep of this ticker + job shape — nothing to compare against yet.

## Horizons + price

## Horizons + price
Not available — no ensemble for this sweep.

## Reaction profile

## Reaction profile
Built at 2026-11-14T23:44:23Z · walk-forward train 3 / test 6 · hits 0 · baseline hits 0
- dividend: median +5d +5.93% (n=None)
- earnings: median +5d — (n=None)
- management: median +5d — (n=None)
- other: median +5d +0.95% (n=None)
Events: 22 recorded.

## Per-tool sections

## Per-tool sections
### yahooquery
Status: error · exit code: None
Summary keys: 
No report for this tool.
### openbb
Status: error · exit code: None
Summary keys: 
No report for this tool.
### egx-data
Status: error · exit code: None
Summary keys: 
No report for this tool.
### pandas-ta
Status: error · exit code: None
Summary keys: 
No report for this tool.
### talib
Status: error · exit code: None
Summary keys: 
No report for this tool.
### quantstats
Status: error · exit code: None
Summary keys: 
No report for this tool.
### vectorbt
Status: error · exit code: None
Summary keys: 
No report for this tool.
### financetoolkit
Status: error · exit code: None
Summary keys: 
No report for this tool.
### finbert
Status: error · exit code: None
Summary keys: 
No report for this tool.
### finbert-tone
Status: error · exit code: None
Summary keys: 
No report for this tool.
### financial-roberta
Status: error · exit code: None
Summary keys: 
No report for this tool.
### kronos
Status: error · exit code: None
Summary keys: 
No report for this tool.
### financedatabase
Status: error · exit code: None
Summary keys: 
No report for this tool.
### news-disclosure
Status: error · exit code: None
Summary keys: 
No report for this tool.
### Tool run table
- yahooquery (data): error, exit None
- openbb (data): error, exit None
- egx-data (data): error, exit None
- pandas-ta (technicals): error, exit None
- talib (technicals): error, exit None
- quantstats (stats): error, exit None
- vectorbt (backtest): error, exit None
- financetoolkit (fundamentals): error, exit None
- finbert (sentiment): error, exit None
- finbert-tone (sentiment): error, exit None
- financial-roberta (sentiment): error, exit None
- kronos (forecast): error, exit None
- financedatabase (data): error, exit None
- news-disclosure (news): error, exit None
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'yahooquery'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'openbb'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'egx-data'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'pandas-ta'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'talib'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'quantstats'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'vectorbt'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'financetoolkit'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'finbert'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'finbert-tone'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'financial-roberta'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'kronos'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'financedatabase'}: failed
- {'detail': 'python3 -m venv failed', 'status': 'error', 'tool': 'news-disclosure'}: failed

## News + disclosures

## News + disclosures
News: 0 · disclosures: 0 · identity scheme: resolved_url|title-date-hash

## Disclosure events

## Disclosure events
Disclosure events: 0 (0 confirmed, 0 candidates) · status: missing
Reason: no disclosure-events/POUL-events.json in sweep dir

## Sentiment + fundamentals

## Sentiment + fundamentals
- finbert: 
- finbert-tone: 
- financial-roberta: 
Company: 
Valuation ratios are not carried in the model — no corrected-valuation callout in this report.

## Risks

## Risks
Risk level: None · confidence cap: not recorded
Kronos ex-date rescale state not recorded.

## Price chart

## Price chart
Chart data unavailable — price-series table instead.

## LLM provenance

## LLM provenance
Model not recorded (pre-#74 run).

## Ledger pin

## Ledger pin
Ledger counts — sweeps: 129 · forecasts: 318 · matured: 88 · pending: 215 · invalid: 15
No accuracy figure is published until n ≥ 30 matured forecasts (n = 88).

## Data-quality flags

## Data-quality flags
- ensemble-absent: no base price or merge no-ensemble (see digest.md)
- tree-sha-unavailable: archive SHA given by flag, no git checkout to derive the tree SHA
- degraded: partial-fleet (absent families: price-forecast, technicals, sentiment, fundamentals)
- news-file-missing: collected/news-disclosure/news.json
- disclosures-file-missing: collected/news-disclosure/disclosures.json
- recommendation-stale: profile as_of 2026-11-13 base 10.15 != sweep 2026-12-06 base None
- levels-unavailable: no ensemble
- sharia-insufficient-data: AAOIFI
- sharia-table-missing: DJIM
- sharia-insufficient-data: EGX33
- sharia-insufficient-data: FTSE
- sharia-insufficient-data: ISLAMICLY
- sharia-insufficient-data: MSCI
- sharia-insufficient-data: MSCI_M
- sharia-table-missing: SP_SHARIAH
Degraded: {'absent_families': ['price-forecast', 'technicals', 'sentiment', 'fundamentals'], 'absent_tools': ['yahooquery', 'openbb', 'egx-data', 'pandas-ta', 'talib', 'quantstats', 'vectorbt', 'financetoolkit', 'finbert', 'finbert-tone', 'financial-roberta', 'kronos', 'financedatabase', 'news-disclosure'], 'reason': 'partial-fleet'}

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