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
