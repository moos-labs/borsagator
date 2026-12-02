# Technical snapshot — POUL.CA

- Last session: **2026-12-01**
- Data used: 1934 rows (2019-01-01 → 2026-12-01), after dropping rows before 2019-01-01; 6534 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 7.14 |
| High | 7.2 |
| Low | 7.06 |
| Close | 7.07 |
| RSI(14) | 23.035 |
| MACD | -1.6403 |
| MACD signal | -1.9176 |
| MACD histogram | 0.2773 |
| EMA(20) | 8.3039 |
| EMA(50) | 13.5671 |
| EMA(200) | 24.7863 |
| ADX(14) | 57.9983 |
| Bollinger upper | 11.2562 |
| Bollinger mid | 8.386 |
| Bollinger lower | 5.5158 |
| Bollinger %B | 0.2707 |
| ATR(14) | 0.4584 |
| Stochastic %K | 11.6711 |
| Stochastic %D | 8.8135 |

## Trend read (facts only)

- Close 7.07 is below EMA_20 8.3039 (-14.86%).
- Close 7.07 is below EMA_50 13.5671 (-47.89%).
- Close 7.07 is below EMA_200 24.7863 (-71.48%).
- RSI(14) is 23.035, in the oversold zone (<= 30).
- MACD -1.6403 is above its signal line -1.9176 (histogram 0.2773).
- Price sits at %B 0.2707 of the Bollinger range (lower 5.5158, mid 8.386, upper 11.2562).
- ADX(14) is 57.9983, indicating a strong trend by the standard ADX scale (>= 25).
- Stochastic %K 11.6711 is above %D 8.8135.
- ATR(14) is 0.4584 (6.48% of the close).

## Notes

- Source: Yahoo Finance chart API (raw daily OHLC, not dividend-adjusted), fetched directly — yfinance is not used because it crashes on Africa/Cairo DST timestamps.
- Indicators computed with pandas-ta-classic.
