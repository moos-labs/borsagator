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
