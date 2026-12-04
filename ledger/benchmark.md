# 🐊 Borsagator — forward quality benchmark (issue #79)

Source: `moos-labs/borsagator` branch `archive` (tree 166726a2, commit 166726a2). Sweeps archived: 203 (159 with a benchmark freeze).

**Benchmark rows: 1608 · matured: 398 · pending: 1156 · invalid: 54 · excluded gap-flagged: 0**

Quality gate: no quality claim for any (entrant, horizon) cell with fewer than 10 matured forecasts — such cells show their count and the gate wording only. Public accuracy claims need n ≥ 30 matured forecasts (D4).

## day (matured only)

| Entrant | n | Direction hit rate | Mean |error| (pp) | Range coverage |
|---|---|---|---|---|
| ensemble | 67 | 0.194 | 4.83 | 0.806 |
| buy-and-hold | 53 | 0.396 | 1.66 | 0.906 |
| family-agent | n=1 — below the n≥10 gate, no claim | — | — | — |
| family-fundamentals | 52 | 0.423 | 1.8 | 1.0 |
| family-price-forecast | 37 | 0.216 | 4.21 | 0.811 |
| family-sentiment | 46 | 0.348 | 1.76 | 1.0 |
| family-technicals | 52 | 0.442 | 1.89 | 1.0 |
| kronos-alone | 52 | 0.231 | 4.36 | 0.385 |
| raw-llm-cohere | 15 | 0.267 | 2.12 | 0.333 |

## week (matured only)

| Entrant | n | Direction hit rate | Mean |error| (pp) | Range coverage |
|---|---|---|---|---|
| ensemble | 24 | 0.042 | 13.4 | 1.0 |
| buy-and-hold | 15 | 0.067 | 5.06 | 1.0 |
| family-agent | n=1 — below the n≥10 gate, no claim | — | — | — |
| family-fundamentals | 15 | 0.4 | 5.72 | 1.0 |
| family-price-forecast | 14 | 0.143 | 14.48 | 0.5 |
| family-sentiment | 14 | 0.071 | 5.18 | 1.0 |
| family-technicals | 15 | 0.267 | 5.97 | 1.0 |
| kronos-alone | 15 | 0.2 | 15.9 | 0.133 |
| raw-llm-cohere | n=1 — below the n≥10 gate, no claim | — | — | — |

## month (matured only)

| Entrant | n | Direction hit rate | Mean |error| (pp) | Range coverage |
|---|---|---|---|---|
| ensemble | n=0 — below the n≥10 gate, no claim | — | — | — |
| buy-and-hold | n=0 — below the n≥10 gate, no claim | — | — | — |
| family-agent | n=0 — below the n≥10 gate, no claim | — | — | — |
| family-fundamentals | n=0 — below the n≥10 gate, no claim | — | — | — |
| family-price-forecast | n=0 — below the n≥10 gate, no claim | — | — | — |
| family-sentiment | n=0 — below the n≥10 gate, no claim | — | — | — |
| family-technicals | n=0 — below the n≥10 gate, no claim | — | — | — |
| kronos-alone | n=0 — below the n≥10 gate, no claim | — | — | — |
| raw-llm-cohere | n=0 — below the n≥10 gate, no claim | — | — | — |

## Band calibration (issue #593)

Per-cell fit of the calibration layer (trailing 30 clean matured rows per cell; centre correction b = median realised - expected, width factor k = 85th percentile of |residual - b| / half, shrunk toward the horizon pool). A cell ships uncalibrated until it or its pool reaches n >= 10.

| Ticker | Horizon | n | n_eff | Coverage (as published) | Coverage (calibrated, in-window) | k | b (pp) | Basis |
|---|---|---|---|---|---|---|---|---|
| ACGC.CA | day | 2 | 2 | 1.000 | 0.500 | 0.526 | +0.45 | pool |
| ACGC.CA | week | 1 | 1 | 1.000 | 0.000 | 1.577 | -15.08 | pool |
| ADIB.CA | day | 2 | 2 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| ADIB.CA | week | 1 | 1 | 1.000 | 0.000 | 1.577 | -15.08 | pool |
| AMOC.CA | day | 2 | 2 | 1.000 | 0.500 | 0.526 | +0.45 | pool |
| AMOC.CA | week | 1 | 1 | 1.000 | 1.000 | 1.577 | -15.08 | pool |
| ARCC.CA | day | 2 | 2 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| ARCC.CA | week | 1 | 1 | 1.000 | 1.000 | 1.577 | -15.08 | pool |
| ATQA.CA | day | 2 | 2 | 1.000 | 0.500 | 0.526 | +0.45 | pool |
| ATQA.CA | week | 1 | 1 | 1.000 | 1.000 | 1.577 | -15.08 | pool |
| CIRA.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| CLHO.CA | day | 2 | 2 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| CLHO.CA | week | 1 | 1 | 1.000 | 0.000 | 1.577 | -15.08 | pool |
| EFIH.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| EGAL.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| EGAS.CA | day | 1 | 1 | 1.000 | 0.000 | 0.526 | +0.45 | pool |
| ETEL.CA | day | 1 | 1 | 1.000 | 0.000 | 0.526 | +0.45 | pool |
| ETRS.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| FAIT.CA | day | 1 | 1 | 0.000 | 0.000 | 0.526 | +0.45 | pool |
| FAITA.CA | day | 1 | 1 | 1.000 | 0.000 | 0.526 | +0.45 | pool |
| GOUR.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| ICFC.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| IFAP.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| ISPH.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| JUFO.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| LCSW.CA | day | 1 | 1 | 0.000 | 0.000 | 0.526 | +0.45 | pool |
| MASR.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| MCQE.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| MPCO.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| MTIE.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| NVDA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| OCDI.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| OLFI.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| ORHD.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| ORWE.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| PHDC.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| POUL.CA | day | 26 | 26 | 0.577 | 0.923 | 1.385 | -5.62 | cell |
| POUL.CA | week | 18 | 4 | 1.000 | 1.000 | 1.849 | -19.38 | cell |
| RACC.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| RMDA.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| SAUD.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| SKPC.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |
| TMGH.CA | day | 1 | 1 | 1.000 | 1.000 | 0.526 | +0.45 | pool |

## Benchmark gaps & notes

- sweeps/2026-11-18/123709__sweep-lite-poul-ca-market-egx__runsched-2026-11-18: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-18/123709__sweep-lite-poul-ca-market-egx__runsched-2026-11-18: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-18/140522__sweep-poul-ca-market-egx__runmanual-sweep-2026-11-18-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-18/140522__sweep-poul-ca-market-egx__runmanual-sweep-2026-11-18-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-18/202544__sweep-lite-poul-ca-market-egx__runmanual-sweep-lite-2026-11-18-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-18/202544__sweep-lite-poul-ca-market-egx__runmanual-sweep-lite-2026-11-18-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-18/222037__sweep-lite-poul-ca-market-egx__runmanual-sweep-lite-2026-11-19-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-18/222037__sweep-lite-poul-ca-market-egx__runmanual-sweep-lite-2026-11-19-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-19/062255__sweep-lite-poul-ca-market-egx__runsched-2026-11-19: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-19/062255__sweep-lite-poul-ca-market-egx__runsched-2026-11-19: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-19/075206__sweep-lite-poul-ca-market-egx__runmanual-sweep-lite-2026-11-19-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-19/075206__sweep-lite-poul-ca-market-egx__runmanual-sweep-lite-2026-11-19-002: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-23/062543__sweep-lite-poul-ca-market-egx__runsched-2026-11-23: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-23/062543__sweep-lite-poul-ca-market-egx__runsched-2026-11-23: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/063413__sweep-lite-poul-ca-market-egx__runsched-2026-11-25: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/063413__sweep-lite-poul-ca-market-egx__runsched-2026-11-25: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/110009__sweep-lite-acgc-ca-market-egx__runw5-sweeplite-acgc-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/110009__sweep-lite-acgc-ca-market-egx__runw5-sweeplite-acgc-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/111021__sweep-lite-adib-ca-market-egx__runw5-sweeplite-adib-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/111021__sweep-lite-adib-ca-market-egx__runw5-sweeplite-adib-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/112115__sweep-lite-amoc-ca-market-egx__runw5-sweeplite-amoc-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/112115__sweep-lite-amoc-ca-market-egx__runw5-sweeplite-amoc-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/112926__sweep-lite-arcc-ca-market-egx__runw5-sweeplite-arcc-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/112926__sweep-lite-arcc-ca-market-egx__runw5-sweeplite-arcc-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/113637__sweep-lite-atqa-ca-market-egx__runw5-sweeplite-atqa-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/113637__sweep-lite-atqa-ca-market-egx__runw5-sweeplite-atqa-001: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/113637__sweep-lite-atqa-ca-market-egx__runw5-sweeplite-atqa-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/114458__sweep-lite-cira-ca-market-egx__runw5-sweeplite-cira-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/114458__sweep-lite-cira-ca-market-egx__runw5-sweeplite-cira-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/115426__sweep-lite-clho-ca-market-egx__runw5-sweeplite-clho-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/115426__sweep-lite-clho-ca-market-egx__runw5-sweeplite-clho-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/120234__sweep-lite-efid-ca-market-egx__runw5-sweeplite-efid-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/120234__sweep-lite-efid-ca-market-egx__runw5-sweeplite-efid-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/121054__sweep-lite-efih-ca-market-egx__runw5-sweeplite-efih-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/121054__sweep-lite-efih-ca-market-egx__runw5-sweeplite-efih-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/121852__sweep-lite-egal-ca-market-egx__runw5-sweeplite-egal-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/121852__sweep-lite-egal-ca-market-egx__runw5-sweeplite-egal-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/122721__sweep-lite-egas-ca-market-egx__runw5-sweeplite-egas-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/122721__sweep-lite-egas-ca-market-egx__runw5-sweeplite-egas-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/124034__sweep-lite-etel-ca-market-egx__runw5-sweeplite-etel-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/124034__sweep-lite-etel-ca-market-egx__runw5-sweeplite-etel-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/124806__sweep-lite-etrs-ca-market-egx__runw5-sweeplite-etrs-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/124806__sweep-lite-etrs-ca-market-egx__runw5-sweeplite-etrs-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/125656__sweep-lite-fait-ca-market-egx__runw5-sweeplite-fait-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/125656__sweep-lite-fait-ca-market-egx__runw5-sweeplite-fait-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/130440__sweep-lite-faita-ca-market-egx__runw5-sweeplite-faita-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/130440__sweep-lite-faita-ca-market-egx__runw5-sweeplite-faita-001: family-fundamentals absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/130440__sweep-lite-faita-ca-market-egx__runw5-sweeplite-faita-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/131220__sweep-lite-gour-ca-market-egx__runw5-sweeplite-gour-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/131220__sweep-lite-gour-ca-market-egx__runw5-sweeplite-gour-001: family-price-forecast absent (no-kronos-csv) — no rows
- sweeps/2026-11-25/131220__sweep-lite-gour-ca-market-egx__runw5-sweeplite-gour-001: family-technicals absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/131220__sweep-lite-gour-ca-market-egx__runw5-sweeplite-gour-001: kronos-alone absent (no-kronos-csv) — no rows
- sweeps/2026-11-25/131220__sweep-lite-gour-ca-market-egx__runw5-sweeplite-gour-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/131935__sweep-lite-icfc-ca-market-egx__runw5-sweeplite-icfc-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/131935__sweep-lite-icfc-ca-market-egx__runw5-sweeplite-icfc-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/132652__sweep-lite-ifap-ca-market-egx__runw5-sweeplite-ifap-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/132652__sweep-lite-ifap-ca-market-egx__runw5-sweeplite-ifap-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/133518__sweep-lite-isph-ca-market-egx__runw5-sweeplite-isph-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/133518__sweep-lite-isph-ca-market-egx__runw5-sweeplite-isph-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/134241__sweep-lite-jufo-ca-market-egx__runw5-sweeplite-jufo-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/134241__sweep-lite-jufo-ca-market-egx__runw5-sweeplite-jufo-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/135002__sweep-lite-lcsw-ca-market-egx__runw5-sweeplite-lcsw-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/135002__sweep-lite-lcsw-ca-market-egx__runw5-sweeplite-lcsw-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/135953__sweep-lite-masr-ca-market-egx__runw5-sweeplite-masr-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/135953__sweep-lite-masr-ca-market-egx__runw5-sweeplite-masr-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/140917__sweep-lite-mcqe-ca-market-egx__runw5-sweeplite-mcqe-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/140917__sweep-lite-mcqe-ca-market-egx__runw5-sweeplite-mcqe-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/141625__sweep-lite-mpco-ca-market-egx__runw5-sweeplite-mpco-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/141625__sweep-lite-mpco-ca-market-egx__runw5-sweeplite-mpco-001: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/141625__sweep-lite-mpco-ca-market-egx__runw5-sweeplite-mpco-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/142551__sweep-lite-mtie-ca-market-egx__runw5-sweeplite-mtie-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/142551__sweep-lite-mtie-ca-market-egx__runw5-sweeplite-mtie-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/143311__sweep-lite-ocdi-ca-market-egx__runw5-sweeplite-ocdi-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/143311__sweep-lite-ocdi-ca-market-egx__runw5-sweeplite-ocdi-001: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/143311__sweep-lite-ocdi-ca-market-egx__runw5-sweeplite-ocdi-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/144023__sweep-lite-olfi-ca-market-egx__runw5-sweeplite-olfi-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/144023__sweep-lite-olfi-ca-market-egx__runw5-sweeplite-olfi-001: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/144023__sweep-lite-olfi-ca-market-egx__runw5-sweeplite-olfi-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/144735__sweep-lite-orhd-ca-market-egx__runw5-sweeplite-orhd-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/144735__sweep-lite-orhd-ca-market-egx__runw5-sweeplite-orhd-001: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/144735__sweep-lite-orhd-ca-market-egx__runw5-sweeplite-orhd-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/145515__sweep-lite-orwe-ca-market-egx__runw5-sweeplite-orwe-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/145515__sweep-lite-orwe-ca-market-egx__runw5-sweeplite-orwe-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/150344__sweep-lite-phdc-ca-market-egx__runw5-sweeplite-phdc-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/150344__sweep-lite-phdc-ca-market-egx__runw5-sweeplite-phdc-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/151150__sweep-lite-racc-ca-market-egx__runw5-sweeplite-racc-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/151150__sweep-lite-racc-ca-market-egx__runw5-sweeplite-racc-001: raw-llm-cohere absent (llm-key-absent) — no rows
- sweeps/2026-11-25/195201__sweep-lite-rmda-ca-market-egx__runw5-sweeplite-rmda-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/195201__sweep-lite-rmda-ca-market-egx__runw5-sweeplite-rmda-001: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/201240__sweep-lite-saud-ca-market-egx__runw5-sweeplite-saud-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/201240__sweep-lite-saud-ca-market-egx__runw5-sweeplite-saud-001: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/201513__sweep-lite-skpc-ca-market-egx__runw5-sweeplite-skpc-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/201513__sweep-lite-skpc-ca-market-egx__runw5-sweeplite-skpc-001: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/201513__sweep-lite-skpc-ca-market-egx__runw5-sweeplite-skpc-001: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/202510__sweep-lite-tmgh-ca-market-egx__runw5-sweeplite-tmgh-001: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/202510__sweep-lite-tmgh-ca-market-egx__runw5-sweeplite-tmgh-001: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-25/214314__sweep-poul-ca-market-egx__runmanual-sweep-2026-11-25-cohere65: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/074217__sweep-lite-poul-ca-market-egx__runsched-2026-11-26: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/074217__sweep-lite-poul-ca-market-egx__runsched-2026-11-26: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/231959__sweep-lite-acgc-ca-market-egx__runw6-sweeplite-acgc-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/231959__sweep-lite-acgc-ca-market-egx__runw6-sweeplite-acgc-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/232510__sweep-lite-adib-ca-market-egx__runw6-sweeplite-adib-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/232510__sweep-lite-adib-ca-market-egx__runw6-sweeplite-adib-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/233106__sweep-lite-amoc-ca-market-egx__runw6-sweeplite-amoc-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/233106__sweep-lite-amoc-ca-market-egx__runw6-sweeplite-amoc-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/233444__sweep-lite-arcc-ca-market-egx__runw6-sweeplite-arcc-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/233444__sweep-lite-arcc-ca-market-egx__runw6-sweeplite-arcc-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/233704__sweep-lite-atqa-ca-market-egx__runw6-sweeplite-atqa-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/233704__sweep-lite-atqa-ca-market-egx__runw6-sweeplite-atqa-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/233704__sweep-lite-atqa-ca-market-egx__runw6-sweeplite-atqa-002: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/234006__sweep-lite-cira-ca-market-egx__runw6-sweeplite-cira-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/234006__sweep-lite-cira-ca-market-egx__runw6-sweeplite-cira-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/234528__sweep-lite-clho-ca-market-egx__runw6-sweeplite-clho-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/234528__sweep-lite-clho-ca-market-egx__runw6-sweeplite-clho-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/030440__sweep-lite-efih-ca-market-egx__runw6-sweeplite-efih-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/030440__sweep-lite-efih-ca-market-egx__runw6-sweeplite-efih-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/030746__sweep-lite-egal-ca-market-egx__runw6-sweeplite-egal-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/030746__sweep-lite-egal-ca-market-egx__runw6-sweeplite-egal-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/031155__sweep-lite-egas-ca-market-egx__runw6-sweeplite-egas-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/031155__sweep-lite-egas-ca-market-egx__runw6-sweeplite-egas-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/032111__sweep-lite-etel-ca-market-egx__runw6-sweeplite-etel-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/032111__sweep-lite-etel-ca-market-egx__runw6-sweeplite-etel-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/032506__sweep-lite-etrs-ca-market-egx__runw6-sweeplite-etrs-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/032506__sweep-lite-etrs-ca-market-egx__runw6-sweeplite-etrs-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034145__sweep-lite-fait-ca-market-egx__runw6-sweeplite-fait-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034145__sweep-lite-fait-ca-market-egx__runw6-sweeplite-fait-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034426__sweep-lite-faita-ca-market-egx__runw6-sweeplite-faita-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034426__sweep-lite-faita-ca-market-egx__runw6-sweeplite-faita-002: family-fundamentals absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034426__sweep-lite-faita-ca-market-egx__runw6-sweeplite-faita-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034648__sweep-lite-gour-ca-market-egx__runw6-sweeplite-gour-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034648__sweep-lite-gour-ca-market-egx__runw6-sweeplite-gour-002: family-price-forecast absent (no-kronos-csv) — no rows
- sweeps/2026-11-27/034648__sweep-lite-gour-ca-market-egx__runw6-sweeplite-gour-002: family-technicals absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/034648__sweep-lite-gour-ca-market-egx__runw6-sweeplite-gour-002: kronos-alone absent (no-kronos-csv) — no rows
- sweeps/2026-11-27/040324__sweep-lite-icfc-ca-market-egx__runw6-sweeplite-icfc-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/040324__sweep-lite-icfc-ca-market-egx__runw6-sweeplite-icfc-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/040547__sweep-lite-ifap-ca-market-egx__runw6-sweeplite-ifap-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/040547__sweep-lite-ifap-ca-market-egx__runw6-sweeplite-ifap-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/040847__sweep-lite-isph-ca-market-egx__runw6-sweeplite-isph-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/040847__sweep-lite-isph-ca-market-egx__runw6-sweeplite-isph-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/083902__sweep-lite-jufo-ca-market-egx__runw6-sweeplite-jufo-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/083902__sweep-lite-jufo-ca-market-egx__runw6-sweeplite-jufo-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/084131__sweep-lite-lcsw-ca-market-egx__runw6-sweeplite-lcsw-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/084131__sweep-lite-lcsw-ca-market-egx__runw6-sweeplite-lcsw-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/085043__sweep-lite-masr-ca-market-egx__runw6-sweeplite-masr-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/085043__sweep-lite-masr-ca-market-egx__runw6-sweeplite-masr-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/091213__sweep-lite-mcqe-ca-market-egx__runw6-sweeplite-mcqe-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/091213__sweep-lite-mcqe-ca-market-egx__runw6-sweeplite-mcqe-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/091437__sweep-lite-mpco-ca-market-egx__runw6-sweeplite-mpco-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/091437__sweep-lite-mpco-ca-market-egx__runw6-sweeplite-mpco-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/091437__sweep-lite-mpco-ca-market-egx__runw6-sweeplite-mpco-002: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/091948__sweep-lite-mtie-ca-market-egx__runw6-sweeplite-mtie-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/091948__sweep-lite-mtie-ca-market-egx__runw6-sweeplite-mtie-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/093803__sweep-lite-ocdi-ca-market-egx__runw6-sweeplite-ocdi-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/093803__sweep-lite-ocdi-ca-market-egx__runw6-sweeplite-ocdi-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/093803__sweep-lite-ocdi-ca-market-egx__runw6-sweeplite-ocdi-002: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/094536__sweep-lite-olfi-ca-market-egx__runw6-sweeplite-olfi-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/094536__sweep-lite-olfi-ca-market-egx__runw6-sweeplite-olfi-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/094536__sweep-lite-olfi-ca-market-egx__runw6-sweeplite-olfi-002: family-sentiment absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/094837__sweep-lite-orhd-ca-market-egx__runw6-sweeplite-orhd-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/094837__sweep-lite-orhd-ca-market-egx__runw6-sweeplite-orhd-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101006__sweep-lite-orwe-ca-market-egx__runw6-sweeplite-orwe-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101006__sweep-lite-orwe-ca-market-egx__runw6-sweeplite-orwe-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101353__sweep-lite-phdc-ca-market-egx__runw6-sweeplite-phdc-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101353__sweep-lite-phdc-ca-market-egx__runw6-sweeplite-phdc-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101646__sweep-lite-racc-ca-market-egx__runw6-sweeplite-racc-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101646__sweep-lite-racc-ca-market-egx__runw6-sweeplite-racc-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101919__sweep-lite-rmda-ca-market-egx__runw6-sweeplite-rmda-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/101919__sweep-lite-rmda-ca-market-egx__runw6-sweeplite-rmda-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/102356__sweep-lite-saud-ca-market-egx__runw6-sweeplite-saud-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/102356__sweep-lite-saud-ca-market-egx__runw6-sweeplite-saud-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/102621__sweep-lite-skpc-ca-market-egx__runw6-sweeplite-skpc-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/102621__sweep-lite-skpc-ca-market-egx__runw6-sweeplite-skpc-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/103422__sweep-lite-tmgh-ca-market-egx__runw6-sweeplite-tmgh-002: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-27/103422__sweep-lite-tmgh-ca-market-egx__runw6-sweeplite-tmgh-002: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-29/062545__sweep-lite-poul-ca-market-egx__runsched-2026-11-29: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-29/062545__sweep-lite-poul-ca-market-egx__runsched-2026-11-29: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-11-30/062256__sweep-lite-poul-ca-market-egx__runsched-2026-11-30: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-11-30/062256__sweep-lite-poul-ca-market-egx__runsched-2026-11-30: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-01/063905__sweep-lite-poul-ca-market-egx__runsched-2026-12-01: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-01/063905__sweep-lite-poul-ca-market-egx__runsched-2026-12-01: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/190100__sweep-lite-poul-ca-market-egx__runsched-2026-12-02: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/190100__sweep-lite-poul-ca-market-egx__runsched-2026-12-02: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/193252__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-02T0620Z: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/193252__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-02T0620Z: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/193908__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-02T0620Z: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/193908__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-02T0620Z: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/194517__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-02T0620Z: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/194517__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-02T0620Z: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/195306__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-02T0620Z: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/195306__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-02T0620Z: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/204220__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-02T0620Z: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/204220__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-02T0620Z: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/204642__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-02T0620Z: family-agent absent (family-did-not-vote) — no rows
- sweeps/2026-12-02/204642__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-02T0620Z: family-price-forecast absent (family-did-not-vote) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012123__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012156__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012228__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012301__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012333__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012405__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012438__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012509__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012541__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012612__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012742__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012813__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012845__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012918__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/012949__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013112__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013145__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013217__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013250__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013322__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013355__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013430__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013501__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013533__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013606__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013638__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013712__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013744__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/013822__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/061540__sweep-lite-poul-ca-market-egx__runsched-2026-12-03: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062209__sweep-lite-acgc-ca-market-egx__runfwd-acgc-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062232__sweep-lite-amoc-ca-market-egx__runfwd-amoc-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062255__sweep-lite-arcc-ca-market-egx__runfwd-arcc-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062312__sweep-lite-atqa-ca-market-egx__runfwd-atqa-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062349__sweep-lite-comi-ca-market-egx__runfwd-comi-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062404__sweep-lite-efid-ca-market-egx__runfwd-efid-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062424__sweep-lite-efih-ca-market-egx__runfwd-efih-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062440__sweep-lite-egal-ca-market-egx__runfwd-egal-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062458__sweep-lite-egas-ca-market-egx__runfwd-egas-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062516__sweep-lite-etel-ca-market-egx__runfwd-etel-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062533__sweep-lite-etrs-ca-market-egx__runfwd-etrs-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062544__sweep-lite-fait-ca-market-egx__runfwd-fait-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062559__sweep-lite-faita-ca-market-egx__runfwd-faita-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062633__sweep-lite-icfc-ca-market-egx__runfwd-icfc-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062645__sweep-lite-ifap-ca-market-egx__runfwd-ifap-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062710__sweep-lite-isph-ca-market-egx__runfwd-isph-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062725__sweep-lite-jufo-ca-market-egx__runfwd-jufo-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062736__sweep-lite-lcsw-ca-market-egx__runfwd-lcsw-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062804__sweep-lite-mcqe-ca-market-egx__runfwd-mcqe-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062817__sweep-lite-mpco-ca-market-egx__runfwd-mpco-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062844__sweep-lite-ocdi-ca-market-egx__runfwd-ocdi-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062919__sweep-lite-orhd-ca-market-egx__runfwd-orhd-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062938__sweep-lite-orwe-ca-market-egx__runfwd-orwe-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/062954__sweep-lite-phdc-ca-market-egx__runfwd-phdc-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063020__sweep-lite-racc-ca-market-egx__runfwd-racc-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063049__sweep-lite-rmda-ca-market-egx__runfwd-rmda-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063102__sweep-lite-saud-ca-market-egx__runfwd-saud-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/063131__sweep-lite-swdy-ca-market-egx__runfwd-swdy-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122229__sweep-lite-adib-ca-market-egx__runfwd-adib-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122347__sweep-lite-clho-ca-market-egx__runfwd-clho-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122632__sweep-lite-hrho-ca-market-egx__runfwd-hrho-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122806__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122843__sweep-lite-mtie-ca-market-egx__runfwd-mtie-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/122921__sweep-lite-oras-ca-market-egx__runfwd-oras-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123128__sweep-lite-skpc-ca-market-egx__runfwd-skpc-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/123202__sweep-lite-tmgh-ca-market-egx__runfwd-tmgh-2026-12-03T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: buy-and-hold absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: family-agent absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: family-fundamentals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: family-price-forecast absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: family-sentiment absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: family-technicals absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: kronos-alone absent (no-ensemble-no-base) — no rows
- sweeps/2026-12-03/133112__sweep-lite-masr-ca-market-egx__runfwd-masr-2026-12-02T0620Z: raw-llm-cohere absent (no-ensemble-no-base) — no rows
- 54 benchmark row(s) invalidated (validation mismatch or the issue-#87 guard) — never scored: buy-and-hold POUL.CA as of 2026-11-22 (day) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; buy-and-hold POUL.CA as of 2026-11-22 (week) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; buy-and-hold POUL.CA as of 2026-11-22 (month) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-fundamentals POUL.CA as of 2026-11-22 (day) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-fundamentals POUL.CA as of 2026-11-22 (week) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-fundamentals POUL.CA as of 2026-11-22 (month) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-price-forecast POUL.CA as of 2026-11-22 (day) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-price-forecast POUL.CA as of 2026-11-22 (week) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-price-forecast POUL.CA as of 2026-11-22 (month) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-sentiment POUL.CA as of 2026-11-22 (day) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-sentiment POUL.CA as of 2026-11-22 (week) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-sentiment POUL.CA as of 2026-11-22 (month) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-technicals POUL.CA as of 2026-11-22 (day) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-technicals POUL.CA as of 2026-11-22 (week) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; family-technicals POUL.CA as of 2026-11-22 (month) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; kronos-alone POUL.CA as of 2026-11-22 (day) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; kronos-alone POUL.CA as of 2026-11-22 (week) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; kronos-alone POUL.CA as of 2026-11-22 (month) from sweeps/2026-11-22/062207__sweep-lite-poul-ca-market-egx__runsched-2026-11-22; buy-and-hold POUL.CA as of 2026-11-24 (day) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; buy-and-hold POUL.CA as of 2026-11-24 (week) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; buy-and-hold POUL.CA as of 2026-11-24 (month) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-fundamentals POUL.CA as of 2026-11-24 (day) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-fundamentals POUL.CA as of 2026-11-24 (week) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-fundamentals POUL.CA as of 2026-11-24 (month) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-price-forecast POUL.CA as of 2026-11-24 (day) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-price-forecast POUL.CA as of 2026-11-24 (week) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-price-forecast POUL.CA as of 2026-11-24 (month) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-sentiment POUL.CA as of 2026-11-24 (day) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-sentiment POUL.CA as of 2026-11-24 (week) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-sentiment POUL.CA as of 2026-11-24 (month) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-technicals POUL.CA as of 2026-11-24 (day) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-technicals POUL.CA as of 2026-11-24 (week) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; family-technicals POUL.CA as of 2026-11-24 (month) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; kronos-alone POUL.CA as of 2026-11-24 (day) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; kronos-alone POUL.CA as of 2026-11-24 (week) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; kronos-alone POUL.CA as of 2026-11-24 (month) from sweeps/2026-11-24/062345__sweep-lite-poul-ca-market-egx__runsched-2026-11-24; buy-and-hold EFID.CA as of 2026-11-26 (day) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; buy-and-hold EFID.CA as of 2026-11-26 (week) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; buy-and-hold EFID.CA as of 2026-11-26 (month) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-fundamentals EFID.CA as of 2026-11-26 (day) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-fundamentals EFID.CA as of 2026-11-26 (week) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-fundamentals EFID.CA as of 2026-11-26 (month) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-sentiment EFID.CA as of 2026-11-26 (day) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-sentiment EFID.CA as of 2026-11-26 (week) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-sentiment EFID.CA as of 2026-11-26 (month) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-technicals EFID.CA as of 2026-11-26 (day) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-technicals EFID.CA as of 2026-11-26 (week) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; family-technicals EFID.CA as of 2026-11-26 (month) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; kronos-alone EFID.CA as of 2026-11-26 (day) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; kronos-alone EFID.CA as of 2026-11-26 (week) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; kronos-alone EFID.CA as of 2026-11-26 (month) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; raw-llm-cohere EFID.CA as of 2026-11-26 (day) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; raw-llm-cohere EFID.CA as of 2026-11-26 (week) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002; raw-llm-cohere EFID.CA as of 2026-11-26 (month) from sweeps/2026-11-26/234905__sweep-lite-efid-ca-market-egx__runw6-sweeplite-efid-002

_The ensemble is the reference row: the table is symmetric and fixed-order, and every cell is published as scored._
