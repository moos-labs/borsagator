# Technical snapshot — ADIB.CA

- Last session: **2026-12-01**
- Data used: 1936 rows (2019-01-01 → 2026-12-01), after dropping rows before 2019-01-01; 6540 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 48.47 |
| High | 48.85 |
| Low | 47.7 |
| Close | 48.5 |
| RSI(14) | 55.2808 |
| MACD | -0.1783 |
| MACD signal | -0.294 |
| MACD histogram | 0.1157 |
| EMA(20) | 47.3172 |
| EMA(50) | 47.9961 |
| EMA(200) | 45.3949 |
| ADX(14) | 25.3383 |
| Bollinger upper | 50.6961 |
| Bollinger mid | 47.784 |
| Bollinger lower | 44.8719 |
| Bollinger %B | 0.6229 |
| ATR(14) | 1.4486 |
| Stochastic %K | 55.5955 |
| Stochastic %D | 41.2929 |

## Trend read (facts only)

- Close 48.5 is above EMA_20 47.3172 (+2.50%).
- Close 48.5 is above EMA_50 47.9961 (+1.05%).
- Close 48.5 is above EMA_200 45.3949 (+6.84%).
- RSI(14) is 55.2808, in the neutral zone (30-70).
- MACD -0.1783 is above its signal line -0.294 (histogram 0.1157).
- Price sits at %B 0.6229 of the Bollinger range (lower 44.8719, mid 47.784, upper 50.6961).
- ADX(14) is 25.3383, indicating a strong trend by the standard ADX scale (>= 25).
- Stochastic %K 55.5955 is above %D 41.2929.
- ATR(14) is 1.4486 (2.99% of the close).

## Notes

- Source: Yahoo Finance chart API (raw daily OHLC, not dividend-adjusted), fetched directly — yfinance is not used because it crashes on Africa/Cairo DST timestamps.
- Indicators computed with pandas-ta-classic.
