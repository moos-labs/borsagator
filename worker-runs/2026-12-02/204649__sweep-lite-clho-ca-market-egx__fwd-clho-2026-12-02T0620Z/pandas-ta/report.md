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
