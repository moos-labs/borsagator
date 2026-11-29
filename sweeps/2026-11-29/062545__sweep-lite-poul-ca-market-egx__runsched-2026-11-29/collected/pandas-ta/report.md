# Technical snapshot — POUL.CA

- Last session: **2026-11-26**
- Data used: 1931 rows (2019-01-01 → 2026-11-26), after dropping rows before 2019-01-01; 6531 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 6.73 |
| High | 6.85 |
| Low | 6.63 |
| Close | 6.83 |
| RSI(14) | 18.2793 |
| MACD | -1.8947 |
| MACD signal | -2.1105 |
| MACD histogram | 0.2158 |
| EMA(20) | 8.7352 |
| EMA(50) | 14.3955 |
| EMA(200) | 25.3258 |
| ADX(14) | 58.1884 |
| Bollinger upper | 11.5193 |
| Bollinger mid | 8.77 |
| Bollinger lower | 6.0207 |
| Bollinger %B | 0.1472 |
| ATR(14) | 0.5287 |
| Stochastic %K | 2.834 |
| Stochastic %D | 2.2504 |

## Trend read (facts only)

- Close 6.83 is below EMA_20 8.7352 (-21.81%).
- Close 6.83 is below EMA_50 14.3955 (-52.55%).
- Close 6.83 is below EMA_200 25.3258 (-73.03%).
- RSI(14) is 18.2793, in the oversold zone (<= 30).
- MACD -1.8947 is above its signal line -2.1105 (histogram 0.2158).
- Price sits at %B 0.1472 of the Bollinger range (lower 6.0207, mid 8.77, upper 11.5193).
- ADX(14) is 58.1884, indicating a strong trend by the standard ADX scale (>= 25).
- Stochastic %K 2.834 is above %D 2.2504.
- ATR(14) is 0.5287 (7.74% of the close).

## Notes

- Source: Yahoo Finance chart API (raw daily OHLC, not dividend-adjusted), fetched directly — yfinance is not used because it crashes on Africa/Cairo DST timestamps.
- Indicators computed with pandas-ta-classic.
