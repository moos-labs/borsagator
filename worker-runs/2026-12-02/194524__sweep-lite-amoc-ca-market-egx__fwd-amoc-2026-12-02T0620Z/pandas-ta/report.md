# Technical snapshot — AMOC.CA

- Last session: **2026-12-01**
- Data used: 1934 rows (2019-01-01 → 2026-12-01), after dropping rows before 2019-01-01; 5072 rows fetched in total.

## Latest values

| Item | Value |
|---|---:|
| Open | 12.01 |
| High | 12.22 |
| Low | 11.95 |
| Close | 12.05 |
| RSI(14) | 36.0103 |
| MACD | -0.3626 |
| MACD signal | -0.2502 |
| MACD histogram | -0.1124 |
| EMA(20) | 12.6525 |
| EMA(50) | 12.7648 |
| EMA(200) | 10.6675 |
| ADX(14) | 18.5294 |
| Bollinger upper | 13.9481 |
| Bollinger mid | 12.807 |
| Bollinger lower | 11.6659 |
| Bollinger %B | 0.1683 |
| ATR(14) | 0.4964 |
| Stochastic %K | 20.7773 |
| Stochastic %D | 18.8631 |

## Trend read (facts only)

- Close 12.05 is below EMA_20 12.6525 (-4.76%).
- Close 12.05 is below EMA_50 12.7648 (-5.60%).
- Close 12.05 is above EMA_200 10.6675 (+12.96%).
- RSI(14) is 36.0103, in the neutral zone (30-70).
- MACD -0.3626 is below its signal line -0.2502 (histogram -0.1124).
- Price sits at %B 0.1683 of the Bollinger range (lower 11.6659, mid 12.807, upper 13.9481).
- ADX(14) is 18.5294, indicating a weak / no clear trend (< 20).
- Stochastic %K 20.7773 is above %D 18.8631.
- ATR(14) is 0.4964 (4.12% of the close).

## Notes

- Source: Yahoo Finance chart API (raw daily OHLC, not dividend-adjusted), fetched directly — yfinance is not used because it crashes on Africa/Cairo DST timestamps.
- Indicators computed with pandas-ta-classic.
