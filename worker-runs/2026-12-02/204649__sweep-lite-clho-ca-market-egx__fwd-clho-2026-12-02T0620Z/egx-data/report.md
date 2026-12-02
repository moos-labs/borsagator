# EGX data sources for CLHO — verdict

No POUL reference material applies to CLHO; the series below is reported as fetched.

## egxpy — ok
- Rows: 2580 · Range: 2016-04-14 → 2026-12-02
- Latest: 2026-12-02 close 14.21

## borsa — no_history
- API surface: REST API exposes quotes only (/v1/quote/{symbol}, /v1/quotes, /v1/stocks, /v1/health); Fetcher protocol = fetch_quote. No history/OHLC endpoint exists in the published API.
- Failure/finding: Borsa is a quote service by design: no historical OHLC endpoint or library function exists, so it cannot provide ex-day opens or any price history. Demo-service probe results above show its live surface.
