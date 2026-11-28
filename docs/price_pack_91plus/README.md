# Price pack for cells 91-102 (INS-IMPROVE-178)

Descriptive coverage only, no scoring. `coverage.txt` is the output of
`python3 scripts/price_pack_coverage.py /tmp/arch/ohlcv/yahoo --out docs/price_pack_91plus/coverage.txt`.

The canonical store (`ohlcv/yahoo`, 37 CSV files plus README.md = 38 files, fetched 2026-11-26 by
scripts/fetch_ohlcv_store.py, all ending 2026-11-25) lives in the cycle archive, not in this repo.
Nothing was fetched for this item: all six files were already present. The CSVs are not copied here.

Cutoffs 2025-08-15 and 2025-11-14 are Fridays (EGX closed), so the EGX tickers have no bar on the cutoff
date; the last bar on or before is the Thursday. NVDA trades on Fridays and has a bar on both cutoffs.
EGX files carry zero or blank volume bars (COMI, ETEL, HRHO, TMGH 6 in each window; SWDY 6 and 7), NVDA none.

HRHO disclosures (secondary): the Mubasher by-id route (cid 1174) reports totalElements 997 on
2026-11-28, the same as the 177 harvest (api_total 997). The newest item is 09-Jun-2026 08:15
("Declares Cash Dividends"). So the route holds no HRHO announcement after 2026-06-09. This says nothing
about other sources. COMI on the same route has items to 2026-11-10, so the route itself is live.
