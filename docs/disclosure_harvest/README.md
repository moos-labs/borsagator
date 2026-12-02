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
  stamp. `scripts/disclosure_counts.py` owns the rule (before 14:30
  Sun-Thu is that day's session, else the next trading day, so 14:30 itself is next day (INS-IMPROVE-175); Mubasher time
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
- Stop-rule check (measured): a separate full pull of POUL with an explicit
  `--since 2000-01-01` (a bound before the oldest announcement; the CLI default
  is 2022-01-01, so omitting the flag does NOT reproduce full history) read
  9 pages and 813 rows, equal to the API `totalElements`,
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

## 5. Full 34-ticker run (INS-IMPROVE-171-FULL, measured)

List: `sharia/benchmark/sources/egx33.json` (blob 9c565849624552708dd813f8a9138fa3a212f0b3 on this
branch's base, `constituent_count` 34), read with `--tickers-json`; a trailing `.CA` is stripped.
Command: `harvest_mubasher_announcements.py --tickers-json sharia/benchmark/sources/egx33.json
--out docs/disclosure_harvest/full/ann2 --table docs/disclosure_harvest/full/count_table.tsv`

- Run time: **60.4 s** for 34 tickers, 87 announcement pages plus 34 id lookups, one run, no retries
  needed, no HTTP errors, every ticker stored. (The earlier 1.5-2.5 min extrapolation was an
  overestimate; this is the measured figure.)
- Count table: `docs/disclosure_harvest/full/count_table.tsv` (columns ticker, lookup_symbol, cid,
  api_total, rows_since_2022, n_2022, n_2023, pages_read, order_ok, undated, stop_reason). Per-ticker
  JSONL and state: `docs/disclosure_harvest/full/ann2/` (about 3.76 MB).
- order_ok True and undated 0 on all 34. 33 tickers stopped by "reached before --since", GOUR by isLast.
- **FAIT / FAITA**: both are in the list. FAITA is looked up as FAIT, so both resolve to cid 306
  (api_total 928, 227 rows since 2022, 2022: 45, 2023: 42) and their JSONL files are identical
  (compared row by row: 227 = 227, equal). Both are kept as separate rows and files so the
  per-ticker consumer finds `FAITA.jsonl` under its own name; they are ONE company's announcements, so
  any total across tickers must count the pair once.
- Totals as printed by the table: api_total 26,402, rows_since_2022 7,093, 2022: 1,913, 2023: 1,485
  (summed over the 34 rows, FAITA included). Counting the FAIT/FAITA pair once: 33 companies,
  rows_since_2022 6,866.
- Cross-check against Moos's relayed figures (his Slack message): TMGH 881, SAUD 638, MASR 1,391 and
  FAIT 928 equal the api_total here. POUL (813) is not in the 34.
- **Flag, GOUR**: cid 119411, api_total 15, all on one page, 0 rows in 2022 and 0 in 2023. The stop reason is
  isLast, not the date rule. Low coverage may be a recent listing or a CASE id that carries only part of
  the history; I did not check which, so treat GOUR's 2022-2023 count of 0 as "as returned by this id",
  not as a confirmed absence.
- Not done: timestamp check against EGX NewsDetails (carried item, per Moos); session-date counts.

## 6. Session-date counts and disclosure_counts.py compatibility (INS-IMPROVE-173)

Rule: `scripts/disclosure_counts.py` session rule as written there (Mubasher time read as Cairo
local, 14:30 close (>= 14:30 is next day, INS-IMPROVE-175), Sun-Thu, no holiday calendar; the rule is still PENDING Moos's confirmation and
the 20-item EGX NewsDetails timestamp check is still not done, so these are counts under that rule).
Files: `full/session_summary.tsv` (one row per ticker file, 34 rows) and `full/session_counts.tsv`
(ticker, session, n; 5,257 rows with n > 0), made by `scripts/session_count_table.py`.

Compatibility run: `disclosure_counts.load_counts()` on `full/ann2/` loads all 34 files with no
change needed. Per file, every JSONL line parses (unparsed 0 on all 34), ids are unique within each
ticker (no duplicates collapsed), and the items assigned to sessions equal the table's
rows_since_2022 for every ticker (7,093 in total; FAIT and FAITA each 227, counted per file).
`load_counts()` does read `_state/`: the state file supplies the coverage bounds and the
publication marker decides whether a ticker is mid-publication. What ignores `_state/` is the
session-table file listing (`session_count_table.py` walks `DIR/*.jsonl` only). A copy carrying
the JSONL files without `_state/` is therefore read with the legacy no-state treatment (measured
with no stored bounds, not unmeasured); that was measured on this run, not assumed. Tickers map
to `<T>.CA` (FAIT.CA, FAITA.CA). **Copying a managed harvest: stop publication for the entire copy, or use a filesystem snapshot. Preserving `_state/` with the JSONL files alone does not guarantee a consistent copy. Read a harvest directory only with a matching-or-newer `disclosure_counts` version.**
The session tables and `load_counts()` skip a ticker when its `_state/<T>.inprogress` marker is
present, and also when its state is a markerless unfinished state (`store-pending`, `max_pages` or `unverified empty page`; 1006s F1/F2: both readers apply
the same exclusion through `disclosure_counts.INCOMPLETE_STOPS`; `count_row()` applies it too), so a copy that carries the JSONL files without `_state/` counts an interrupted archive in the
copy's tables while the source's tables exclude it. `attachments` is a
list of URLs on all lines checked (ISPH, 349 of 349); the module does not read it. No fix to
disclosure_counts.py was needed, so it is unchanged.
Existing tests: test_disclosure_counts 23 passed, 0 failed; new test_session_count_table 8 passed,
0 failed (4 mutants, all caught).

## 7. Non-EGX33 backtest tickers (INS-IMPROVE-177)

Same script, route and `--since 2022-01-01` as sections 1-6, run for COMI, HRHO, SWDY and NVDA
into `full/ann2/` (stacked on 0dfa0b7e). Descriptive counts only.

| ticker | cid | api_total | rows since 2022 | 2022 | 2023 | 2024 | 2025 | 2026 | pages | order_ok | undated |
|---|---|---|---|---|---|---|---|---|---|---|---|
| COMI | 13337 | 937 | 184 | 43 | 42 | 36 | 34 | 29 | 2 | True | 0 |
| HRHO | 1174 | 997 | 181 | 45 | 43 | 37 | 40 | 16 | 2 | True | 0 |
| SWDY | 297 | 1072 | 248 | 92 | 37 | 52 | 40 | 27 | 3 | True | 0 |
| NVDA | none | unavailable | unavailable (no CASE id) | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable | unavailable |

NVDA: `search/global?query=NVDA` returns no company with symbol NVDA and market CASE (the only
company hit is NEDA, a different symbol), so the by-id route has nothing to list. No file or state
was written for NVDA. The table marks every NVDA count "unavailable" and never lists a zero: this is a route result, not a measured count of zero disclosures, and NVDA is not an EGX name.

Files: `full/count_table_177.tsv` (the script's `--table`, NVDA row empty), `full/session_summary_177.tsv`
and `full/session_counts_177.tsv` (427 rows with n > 0; 613 items assigned, 0 unparsed), made by
`scripts/session_count_table.py` on the three new files. The 34-ticker TSVs are unchanged.
`disclosure_counts.load_counts()` on `full/ann2/` now loads 37 files.
