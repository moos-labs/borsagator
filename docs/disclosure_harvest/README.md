# Mubasher per-ticker disclosure harvest: design and one-ticker proof (INS-IMPROVE-171)

Descriptive only. No verdict word. Route and aggregate figures marked
"Moos" are as stated in Moos's Slack message ts 1795884018.520799 and were
not measured by me; everything marked "measured" was run in this task.

## 1. Design

- **Route** (Moos): base `https://english.mubasher.info/api/v1/tadawuly`;
  id lookup `GET /search/global?query={sym}&tab=ALL`, item with
  `symbol == sym` and `market == "CASE"`; announcements
  `GET /companyProfiles/{cid}/announcements?size=100&page={p}`, newest
  first, `data.content`, until `isLast` or an empty page. Header:
  User-Agent only, HTTPS only, no token. FAITA is looked up as FAIT
  (Moos); EKHO is not on CASE (Moos), so it yields "no CASE company id"
  and is not stored.
- **Script**: `scripts/harvest_mubasher_announcements.py`, stdlib only,
  LLM-free. `--tickers A,B,..` or `@file`, `--since 2022-01-01`,
  `--out DIR`, `--base` (route is a parameter), `--pause 0.5`, `--force`.
- **History bound**: items older than `--since` are dropped; paging stops
  after the first page containing one. The newest-first assumption is
  tracked per ticker as `order_ok`.
- **Store layout**: `ann2/<TICKER>.jsonl` (one line
  `{id, headline, date "DD-Mon-YYYY HH:MM", text, attachments}`, sorted by
  id desc, same schema `scripts/disclosure_counts.py` reads) and
  `ann2/_state/<TICKER>.json` (cid, total_elements, pages_read, rows,
  since, stop reason, order_ok, undated, finished_at). Atomic write (temp,
  fsync, rename, dir fsync).
- **Dedup**: by `id` within a ticker; a re-run merges with the existing
  file by id. Corrupt existing lines are skipped on load.
- **Session-date rule**: not applied at harvest. The store keeps the raw
  stamp. `scripts/disclosure_counts.py` owns the rule (at or before 14:30
  Sun-Thu is that day's session, else the next trading day; Mubasher time
  read as Cairo local, UNVERIFIED). The 20-item EGX NewsDetails timestamp
  comparison has not been run (Moos), so that rule stays unverified, and
  whether Mubasher id equals EGX NewsID is unverified.
- **Rate limits**: 0.5 s sleep between pages (Moos); 3 attempts with
  2/4/8 s backoff on 5xx or network errors; 401/403/404 stop the run
  (Fatal, never retried); a failed ticker is skipped and the run
  continues; a re-run skips tickers whose state file carries the same
  `--since`.
- **Not in scope here**: the 34-ticker EGX33 freeze list. I did not find
  it in the repo, so `--tickers` takes it as an input. Mubasher dates
  are stored as given.

## 2. One-ticker proof: POUL (measured)

Command: `harvest_mubasher_announcements.py --tickers POUL --out ann2 --force`

    COUNTS
      tickers requested 1, since 2022-01-01
      POUL: cid 62 rows 158 (api total 813) pages 2 stop 'reached before --since'
            order_ok True undated 0 by-year {2022: 29, 2023: 36, 2024: 31, 2025: 26, 2026: 36}

- **2022-2023 disclosures for POUL: 65** (2022: 29, 2023: 36), 65 distinct ids.
- Files: `docs/disclosure_harvest/ann2/POUL.jsonl` (158 rows, 2022-01-01
  onward) and `ann2/_state/POUL.json`.
- Stop-rule check (measured): a separate full pull of POUL with no
  `--since` read 9 pages and 813 rows, equal to the API `totalElements`,
  oldest 2008-11-09, newest 2026-11-12, newest-first order held on every
  page, and the rows dated 2022-01-01 or later were the same 158 ids as the
  stopped pull. This checks the stop rule for POUL only.
- Of the 65 rows for 2022-2023, 53 carry at least one attachment link and
  none has empty text.

## 3. Count-table shape and run-time estimate

Count table, one row per ticker: `ticker, cid, api_total, rows_since_2022,
n_2022, n_2023, pages_read, order_ok, undated, stop_reason`; a ticker
with no CASE id is listed with its reason, never as zero. A per-session
count table (the 169 disclosure-counts input) is derived afterwards by
`disclosure_counts.py` from these files.

Timing: measured on POUL, the full 9-page pull plus the search call took
7.1 s (about 0.8 s per call including the 0.5 s pause). The stopped pull
took 1.3 s for 3 calls. Extrapolation, not measured for other tickers:
with the stop rule a ticker needs ceil(rows_since_2022 / 100) + 1 pages
plus one search call, so roughly 3 to 5 calls (about 2 to 4 s) at POUL's
density; 34 tickers is therefore about 1.5 to 2.5 minutes. Upper bound
without the stop rule, using Moos's ~782 items per ticker average
(8 pages + 1 search, about 7 s per ticker): about 4 minutes for 34.
The single-run time is small, so the unknowns are density per ticker and
rate-limit behaviour at volume, neither measured here.

## 4. Tests

`scripts/test_harvest_mubasher_announcements.py`: 27 checks, offline, fixed
synthetic pages (date parsing, HTML to text, stop rule, boundary at
`--since`, dedup, order flag, undated, CASE lookup, FAITA alias, merge
on re-run, atomic write, http refused). Five mutants (boundary, order flag,
stop rule, merge, CASE filter) were each caught.
