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
