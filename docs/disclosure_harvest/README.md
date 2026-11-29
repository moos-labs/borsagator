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
- **History bound**: items older than `--since` are dropped from the store.
  Paging does not stop at the cutoff: a run reads pages to `isLast` or an
  empty page (at most `max_pages` = 400; reaching it is INCOMPLETE and
  nothing is stored). The newest-first assumption is tracked per ticker as
  `order_ok`.
- **Store layout**: `ann2/<TICKER>.jsonl` (one line
  `{id, headline, date "DD-Mon-YYYY HH:MM", text, attachments}`, sorted by
  id desc, same schema `scripts/disclosure_counts.py` reads) and
  `ann2/_state/<TICKER>.json` (cid, total_elements, pages_read, rows,
  since, stop reason, order_ok, undated, finished_at). Atomic write (temp,
  fsync, rename, dir fsync). Durability by platform (981ae): on POSIX the directory is fsynced
  after every rename. Windows cannot open a directory, so there the directory sync is skipped;
  file fsync and the atomic rename stay, but Windows does not guarantee which directory entries
  survive a power loss right after a rename. On a first harvest there is no previous file, and on a
  refresh the old completion marker is removed before the new one is published, so after such a loss
  neither the old nor the new file (or marker) is guaranteed to be present. A rerun re-harvests from
  whatever survived (a missing marker is not a completed run).
- **Per-ticker lock by platform (981ak ak-2)**: POSIX uses flock on `_state/<TICKER>.lock` and Windows
  with `msvcrt` uses a byte-range lock on the same file; the OS releases both when the process ends, so a
  crash needs no cleanup and the lock file is never deleted. Only a platform with neither falls back to the
  exclusively created `_state/<TICKER>.lock.excl`: a crash can leave it behind and a rerun waits up to 120 s
  for it, then that ticker fails (exit 3). Recovery there is manual: once no harvest run is active, delete
  that one `.lock.excl` file and rerun. (Windows with `msvcrt` is covered by a test that uses a fake
  `msvcrt`, not a real Windows run: not verified on Windows.)
- **Recovery when only the JSONL survives (981ah ah-7)**: three states are different.
  (1) The marker is gone but `_state/<TICKER>.source.json` survives: a rerun re-harvests the ticker and
  merges into the archive, because the source record proves which source and company id wrote it.
  (2) Both the marker and the source record are gone and only `<TICKER>.jsonl` survives: its source is
  unknown, so a rerun still fetches the ticker but the store REFUSES to merge into that archive
  (`SourceMismatch`: "no readable state or source record ... not merged"), the ticker is incomplete and
  the run exits 3. `--force` only bypasses the skip decision; it does not bypass this refusal (the
  refusal is in the store, which `--force` does not reach). What to do: keep the surviving JSONL
  untouched and harvest into a FRESH `--out`, or restore only the matching `<TICKER>.source.json`
  from a backup, then retry in place with a plain rerun (a restored COMPLETED marker makes the rerun skip the
  ticker, so if the marker was restored as well, rerun with `--force`). Do not delete the JSONL to force a merge. This is the
  conservative path: an archive of unknown provenance is never merged.
  (3) The JSONL is gone: a surviving marker is stale, and the run re-harvests the ticker.
- **Dedup**: by `id` within a ticker; a re-run merges with the existing
  file by id. Corrupt existing lines are skipped on load.
- **Session-date rule**: not applied at harvest. The store keeps the raw
  stamp. `scripts/disclosure_counts.py` owns the rule (at or before 14:30
  Sun-Thu is that day's session, else the next trading day; Mubasher time
  read as Cairo local, UNVERIFIED). The 20-item EGX NewsDetails timestamp
  comparison has not been run (Moos), so that rule stays unverified, and
  whether Mubasher id equals EGX NewsID is unverified.
- **Rate limits**: `--pause` (default 0.5 s) is one shared throttle: it
  delays the lookup, every page request and each ticker transition, not only
  pages. A failed request is retried up to 3 attempts on 5xx or network
  errors, waiting max(2, pause) s then max(4, pause) s between them and not
  waiting after the third failure (no 8 s wait exists); 401/403/404 stop the run
  (Fatal, never retried); any other 4xx (400, 410, 429 ...) is not retried and
  fails only that ticker on its first attempt; a failed ticker is skipped and the run
  continues and the table is still written; a re-run skips a ticker only when all of these hold: its state file carries the same
  `--since`
  and the same `--base` (981j: the state records the source, and a different
  source or company id is refused instead of merged into the archive).
- **Cutoff (981k)**: the date cutoff no longer stops paging. A run reads pages
  to `isLast` or an empty page and drops rows older than `--since`, because no
  sourced ordering guarantee for the endpoint exists and a newer item can
  appear pages after the first old one. The 'reached before --since' stop
  reason was removed. The figures 87 pages and 60.4 s (Section 5) are the
  ORIGINAL run's, measured with the old stop rule, as is POUL's 2 pages in
  Section 2; none of them was re-run. Section 5 also records a re-harvest of
  33 tickers with the current rule, which produced the new total of 281
  pages; that re-harvest was not timed. A current run reads more pages.
- **Not in scope here**: the 34-ticker EGX33 freeze list. I did not find
  it in the repo, so `--tickers` takes it as an input. Mubasher dates
  are stored as given.

## 2. One-ticker proof: POUL (measured)

Command (a fresh output directory each time: with `--force` the pull is refetched but still merges into an existing output, so a reused directory would not repeat the proof):

```sh
OUT=$(mktemp -d /tmp/poul-proof.XXXXXX) || exit 1
python3 scripts/harvest_mubasher_announcements.py --tickers POUL --out "$OUT" --force
```

Use a fresh `--out`. The committed `docs/disclosure_harvest/ann2` archive is
legacy and unproven (its `_state/POUL.json` has no `base` key and there is no
`POUL.source.json`), so since 981m the store refuses to merge into it and a run
pointed at `ann2` exits 3 with a SourceMismatch. Do not re-harvest that archive
in place; the figures below came from the original run into `ann2`.

    COUNTS
      tickers requested 1, since 2022-01-01
      POUL: cid 62 rows 158 (api total 813) pages 2 stop 'reached before --since'
            order_ok True undated 0 by-year {2022: 29, 2023: 36, 2024: 31, 2025: 26, 2026: 36}

(History: this run used the old stop rule, which no longer exists. The code now
pages to `isLast`, so the same command reads all 9 pages. These figures were
not re-run.)

- **2022-2023 disclosures for POUL: 65** (2022: 29, 2023: 36), 65 distinct ids.
- Files: `docs/disclosure_harvest/ann2/POUL.jsonl` (158 rows, 2022-01-01
  onward) and `ann2/_state/POUL.json`.
- Stop-rule check (measured): a separate full pull of POUL read 9 pages and 813 rows, equal to the API `totalElements`,
  oldest 2008-11-09, newest 2026-11-12, newest-first order held on every
  page, and the rows dated 2022-01-01 or later were the same 158 ids as the
  stopped pull. This checks the stop rule for POUL only.
  Method (981h H1): `--since` defaults to 2022-01-01, so a pull with no
  `--since` stopped after 2 pages under the old rule (158 rows, as above); the 9-page pull needs
  a cutoff earlier than the oldest row, for example
  `OUT=$(mktemp -d /tmp/poul-full.XXXXXX) && python3 scripts/harvest_mubasher_announcements.py --tickers POUL --since 2000-01-01 --out "$OUT"`
  (the harvest runs only when `mktemp -d` succeeded)
  (a fresh directory each time: a second run into the same directory finds the matching marker
  and skips POUL, so it would not repeat the full-history pull).
  The exact `--since` value and output directory used for the original
  9-page pull were not recorded; the 9 pages, 813 rows and oldest date
  2008-11-09 are the figures noted at the time, not re-run for this fix.
- Of the 65 rows for 2022-2023, 53 carry at least one attachment link and
  none has empty text.

## 3. Count-table shape and run-time estimate

Count table, one row per ticker: `ticker, lookup_symbol, cid, api_total,
rows_since_2022, n_2022, n_2023, pages_read, order_ok, undated, stop_reason`; a ticker
with no CASE id is listed with its reason, never as zero. A per-session
count table (the 169 disclosure-counts input) is derived afterwards from these files by
`scripts/session_count_table.py`, which writes `full/session_summary.tsv` and `full/session_counts.tsv`
(see section 6 to regenerate them; `disclosure_counts.py` only reads the archives, and
`load_counts()` is a compatibility check there, not the report writer).

Timing (history, old stop rule; not re-run): measured on POUL, the full 9-page pull plus the search call took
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
This is a **rebuild on the committed output**, not the command of the measured run
below: every ticker's state in the committed `ann2/` is complete for the default `--since` and `--base`,
so on this tree the command skips all 34 tickers and only rewrites the count table. Repeating the harvest
needs a fresh `--out` directory; it pages to `isLast`, so its page counts will differ from the historical 87
(the 60.4 s run used the stop rule that was removed).

Which completion markers let a plain rerun skip a ticker: a matching `--since` and `--base` are not enough.
The complete skip rule: the state carries the same `--since` and `--base`, the stored stop reason is `isLast` or `empty page` (the last page was read or an empty page ended the run), and the ticker's JSONL archive exists as a regular file (a directory of that name does not count; a zero-byte regular file does). A marker
with stop reason `reached before --since` (the removed rule) is refetched, as is `max_pages`, a state
that is readable but not valid JSON or not an object (a corrupt marker), and a state whose archive is gone.
A marker that cannot be opened at all (for example a PermissionError) is different: that ticker is marked
incomplete (exit 3) and the run continues WITHOUT refetching it. Restore read access to the marker before a
plain rerun.

Command (one line):

```sh
python3 scripts/harvest_mubasher_announcements.py --tickers-json sharia/benchmark/sources/egx33.json --out docs/disclosure_harvest/full/ann2 --table docs/disclosure_harvest/full/count_table.tsv
```

A fresh harvest sets BOTH `--out` and `--table` to paths outside the committed output. Changing only
`--out` would still write the report to the committed `full/count_table.tsv`, and that report would then
describe the fresh harvest while the committed archives and session tables describe the checked-in snapshot.
The rebuild command above stays unchanged.

```sh
ROOT=$(mktemp -d /tmp/egx33-fresh.XXXXXX) || exit 1
python3 scripts/harvest_mubasher_announcements.py --tickers-json sharia/benchmark/sources/egx33.json --out "$ROOT/ann2" --table "$ROOT/count_table.tsv"
```

`mktemp -d` allocates a new root each time, so a repeat run starts with no completion markers and
fetches every ticker (a fixed directory would reuse its markers and skip the completed tickers).

- Run time: **60.4 s** for 34 tickers, 87 announcement pages plus 34 id lookups, one run, no retries
  needed, no HTTP errors, every ticker stored. (The earlier 1.5-2.5 min extrapolation was an
  overestimate; this is the measured figure.)
- Count table: `docs/disclosure_harvest/full/count_table.tsv` (columns ticker, lookup_symbol, cid,
  api_total, rows_since_2022, n_2022, n_2023, pages_read, order_ok, undated, stop_reason). Per-ticker
  JSONL and state: `docs/disclosure_harvest/full/ann2/` (about 3.76 MB).
- order_ok True and undated 0 on all 34. In the original run 33 tickers stopped by "reached before --since"
  (the old stop rule, since removed) and GOUR by isLast.
- **Re-harvest (981l, measured)**: those 33 tickers were re-harvested with the current rule (paging to
  `isLast`), and `count_table.tsv` was regenerated from the new archives. All 34 states now carry
  stop reason isLast (GOUR was not re-run; its files are unchanged). `pages_read` summed over the table is 281
  (it was 87). Every other table total is unchanged (api_total 26,402, rows_since_2022 7,093, 2022: 1,913,
  2023: 1,485), and no JSONL file changed. The run time of 60.4 s above is for the old rule and was not
  re-measured for the re-harvest.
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
local, 14:30 close, Sun-Thu, no holiday calendar; the rule is still PENDING Moos's confirmation and
the 20-item EGX NewsDetails timestamp check is still not done, so these are counts under that rule).
Files: `full/session_summary.tsv` (one row per ticker file, 34 rows) and `full/session_counts.tsv`
(ticker, session, n; 5,257 rows with n > 0), made by `scripts/session_count_table.py`.
Count semantics (981z z-4): in the summary, `items` and `parsed` count input rows (two rows with the
same id count twice in both); `assigned` and the sessions table count distinct ids (rows sharing an
id within a ticker count once; a row with no id always counts); `unparsed` is items minus parsed.
Non-object and malformed lines are not rows.

Compatibility run: `disclosure_counts.load_counts()` on `full/ann2/` loads all 34 files with no
change needed. Per file, every JSONL line parses (unparsed 0 on all 34), ids are unique within each
ticker (no duplicates collapsed), and the items assigned to sessions equal the table's
rows_since_2022 for every ticker (7,093 in total; FAIT and FAITA each 227, counted per file). The
`_state/` subdirectory is ignored. Tickers map to `<T>.CA` (FAIT.CA, FAITA.CA). `attachments` is a
list of URLs on all lines checked (ISPH, 349 of 349); the module does not read it. No fix to
disclosure_counts.py was needed, so it is unchanged.
Existing tests: test_disclosure_counts 23 passed, 0 failed; new test_session_count_table 8 passed,
0 failed (4 mutants, all caught).
