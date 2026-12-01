# Technical snapshot — POUL.CA

- Last session: **2026-11-29**
- Data used: 1932 rows (2019-01-01 → 2026-11-29), after dropping rows before 2019-01-01; 6532 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 6.83 |
| High | 7.0 |
| Low | 6.87 |
| Close | 7.0 |
| RSI(14) | 21.0757 |
| MACD | -1.8182 |
| MACD signal | -2.052 |
| MACD histogram | 0.2338 |
| EMA(20) | 8.57 |
| EMA(50) | 14.1055 |
| EMA(200) | 25.1435 |
| ADX(14) | 58.5011 |
| Bollinger upper | 11.4707 |
| Bollinger mid | 8.6425 |
| Bollinger lower | 5.8143 |
| Bollinger %B | 0.2096 |
| ATR(14) | 0.5031 |
| Stochastic %K | 5.2205 |
| Stochastic %D | 3.335 |

## Trend read (facts only)

- Close 7.0 is below EMA_20 8.57 (-18.32%).
- Close 7.0 is below EMA_50 14.1055 (-50.37%).
- Close 7.0 is below EMA_200 25.1435 (-72.16%).
- RSI(14) is 21.0757, in the oversold zone (<= 30).
- MACD -1.8182 is above its signal line -2.052 (histogram 0.2338).
- Price sits at %B 0.2096 of the Bollinger range (lower 5.8143, mid 8.6425, upper 11.4707).
- ADX(14) is 58.5011, indicating a strong trend by the standard ADX scale (>= 25).
- Stochastic %K 5.2205 is above %D 3.335.
- ATR(14) is 0.5031 (7.19% of the close).

## Notes

- Source: Yahoo Finance chart API (raw daily OHLC, not dividend-adjusted), fetched directly — yfinance is not used because it crashes on Africa/Cairo DST timestamps.
- Indicators computed with pandas-ta-classic.
