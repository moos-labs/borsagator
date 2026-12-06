# 🐊 Borsagator digest — sweep-lite FAITA.CA market=EGX
<!-- borsagator-digest-status: complete -->

Started 2026-12-06 06:29 UTC · finished 06:29 UTC · 14 tools

⚠️ **Degraded sweep:** yahooquery, openbb, egx-data, pandas-ta, talib, quantstats, vectorbt, financetoolkit, finbert, finbert-tone, financial-roberta, kronos, financedatabase, news-disclosure did not finish cleanly — families absent: price-forecast, technicals, sentiment, fundamentals. This digest is published with the banner so a 3-family ensemble is never read as a 5-family one (see #65 for tool keys).

| Tool | Category | Status | Key results | Run |
|---|---|---|---|---|
| yahooquery | data | error | python3 -m venv failed | — |
| openbb | data | error | python3 -m venv failed | — |
| egx-data | data | error | python3 -m venv failed | — |
| pandas-ta | technicals | error | python3 -m venv failed | — |
| talib | technicals | error | python3 -m venv failed | — |
| quantstats | stats | error | python3 -m venv failed | — |
| vectorbt | backtest | error | python3 -m venv failed | — |
| financetoolkit | fundamentals | error | python3 -m venv failed | — |
| finbert | sentiment | error | python3 -m venv failed | — |
| finbert-tone | sentiment | error | python3 -m venv failed | — |
| financial-roberta | sentiment | error | python3 -m venv failed | — |
| kronos | forecast | error | python3 -m venv failed | — |
| financedatabase | data | error | python3 -m venv failed | — |
| news-disclosure | news | error | python3 -m venv failed | — |

_Verdicts are each tool's own, preserved as reported — Borsagator never averages them into one score._

⚠️ **Ensemble skipped — no base price found:** no usable close could be read from the collected series or the digest metrics, so no ensemble forecast was produced for this sweep.

---

## 📊 Benchmark freeze (v1)

Absent entrants: family-price-forecast (no-ensemble-no-base); family-technicals (no-ensemble-no-base); family-sentiment (no-ensemble-no-base); family-agent (no-ensemble-no-base); family-fundamentals (no-ensemble-no-base); kronos-alone (no-ensemble-no-base); raw-llm-cohere (no-ensemble-no-base); buy-and-hold (no-ensemble-no-base).

Frozen files live under `benchmark/` in this sweep dir; the calibration ledger scores them in a separate benchmark table (issue #79).


_Merged on the worker (gdelt-m12) at `sweeps/2026-12-06/062955__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-06T0620Z`; point-in-time inputs in `worker-runs/2026-12-06/fwd-faita-2026-12-06T0620Z`._
