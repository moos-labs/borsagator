#!/usr/bin/env python3
"""Per-ticker Mubasher announcement harvest (INS-IMPROVE-171). Stdlib only,
LLM-free, resumable, descriptive (counts, no verdict).

Route (as given by Moos, Slack ts 1795884018.520799, from the 2026-11-26
data-update email's harvest_mubasher_financials.py; not independently
documented by me):
  base  https://english.mubasher.info/api/v1/tadawuly
  id    GET /search/global?query={sym}&tab=ALL -> data.companies.items ->
        the item with symbol == sym and market == "CASE" -> id
  list  GET /companyProfiles/{cid}/announcements?size=100&page={p}
        -> data.content (newest first), paged from 0 until isLast or empty
  header  User-Agent only; no token; HTTPS only; 0.5 s between requests.
The route is a parameter (--base), so a changed path needs no code edit.

Store layout (--out DIR, default ann2):
  DIR/<TICKER>.jsonl        one line per announcement, sorted by id desc:
                            {id, headline, date "DD-Mon-YYYY HH:MM", text,
                             attachments}; same schema disclosure_counts.py
                            reads. Dedup by id within a ticker.
  DIR/_state/<TICKER>.json  {cid, symbol, total_elements, pages_read,
                             rows, since, finished_at}; a ticker with a
                            state file for the same --since is skipped on
                            re-run (use --force to refetch).
Files are written to a temp name, fsynced, then renamed, so an interrupted
run never leaves a partial JSONL under the final name. A re-run merges by id
with an existing file.

History bound: items older than --since (default 2022-01-01) are not
stored; paging stops after the first page that contains one (the list is
newest first; this assumption is checked and reported, see order_ok).

Session-date rule: NOT applied here. The store keeps the raw Mubasher
stamp; scripts/disclosure_counts.py owns the session rule (Mubasher time
read as Cairo local, UNVERIFIED).
"""
import argparse
import datetime as dt
import html.parser
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True
BASE = "https://english.mubasher.info/api/v1/tadawuly"
UA = "Mozilla/5.0 (X11; Linux x86_64) Chrome/120"
ALIASES = {"FAITA": "FAIT"}          # listed under FAIT (Moos, relayed)
MON = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


class Fatal(Exception):
    """Auth/route failure: stop the run, never retry."""


def parse_date(s):
    """'DD-Mon-YYYY HH:MM' -> datetime, or None."""
    try:
        d, m, rest = s.strip().split("-", 2)
        y, hm = rest.split(" ")
        hh, mm = hm.split(":")
        return dt.datetime(int(y), MON[m], int(d), int(hh), int(mm))
    except (ValueError, KeyError, AttributeError):
        return None


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links = [], []

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "div", "tr", "li"):
            self.parts.append("\n")
        if tag == "a":
            for k, v in attrs:
                if k == "href" and v and v not in self.links:
                    self.links.append(v)

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(raw):
    """(text, hrefs). Whitespace collapsed per line, blank lines dropped."""
    p = _Text()
    p.feed(raw or "")
    lines = [" ".join(l.split()) for l in "".join(p.parts).split("\n")]
    return "\n".join(l for l in lines if l), p.links


def to_row(item):
    """API item -> store row, or None without an id."""
    iid = item.get("id")
    if iid is None or str(iid) == "":
        return None
    text, links = html_to_text(item.get("description"))
    return {"id": str(iid), "headline": (item.get("headline") or "").strip(),
            "date": item.get("date") or item.get("dateTime") or "",
            "text": text, "attachments": links}


class Throttle:
    """986f C: ONE delay between consecutive requests, shared by lookups, page
    requests and ticker transitions (including after a terminal page). wait()
    sleeps `pause` before every request except the first this object sees;
    pause <= 0 disables the delay."""

    def __init__(self, pause=0.5, sleep=None):
        self.pause, self.sleep, self.requests = pause, sleep, 0

    def wait(self):
        if self.requests and self.pause and self.pause > 0:
            (self.sleep or time.sleep)(self.pause)
        self.requests += 1

    def wrap(self, get):
        def throttled(url):
            self.wait()
            return get(url)
        return throttled


def http_get(url, timeout=30, retries=3, sleep=time.sleep):
    if not url.startswith("https://"):
        raise Fatal("https required: %s" % url)
    last = None
    for a in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                raise Fatal("HTTP %d for %s" % (e.code, url))
            if 400 <= e.code < 500 and e.code not in (408, 429):
                # 986h H3: any other 4xx is not transient: no retry, no sleep;
                # OSError sends main to the per-ticker failure path.
                raise OSError("giving up on %s: HTTP %d" % (url, e.code))
            last = e
        except (urllib.error.URLError, OSError, ValueError,
                http.client.IncompleteRead) as e:
            # 986f B: a truncated body (IncompleteRead is not an OSError) is
            # retried like a network error; after the last attempt it leaves
            # through the OSError below, so main records the failed ticker.
            last = e
        sleep(2 ** a * 2)
    raise OSError("giving up on %s: %s" % (url, last))


def lookup_cid(sym, base, get):
    q = urllib.parse.urlencode({"query": ALIASES.get(sym, sym), "tab": "ALL"})
    d = get("%s/search/global?%s" % (base, q))
    items = (((d.get("data") or {}).get("companies") or {}).get("items")) or []
    want = ALIASES.get(sym, sym)
    hits = [i for i in items if i.get("symbol") == want
            and i.get("market") == "CASE"]
    return hits[0]["id"] if hits else None


def harvest_ticker(sym, base, since, get, sleep=None, pause=0.5,
                   size=100, max_pages=400, throttle=None):
    """-> (rows by id, meta). Pages newest first until isLast, an empty page,
    or the first page holding an item older than `since`. 986f C: every request
    (the lookup and each page) goes through one Throttle; the caller passes a
    shared one so the delay also spans ticker transitions."""
    if throttle is None:
        throttle = Throttle(pause, sleep)
    get = throttle.wrap(get)
    cid = lookup_cid(sym, base, get)
    meta = {"symbol": sym, "cid": cid, "pages_read": 0, "total_elements": None,
            "order_ok": True, "stopped": None, "undated": 0}
    if cid is None:
        meta["stopped"] = "no CASE company id"
        return {}, meta
    rows, prev_min = {}, None
    for p in range(max_pages):
        d = (get("%s/companyProfiles/%s/announcements?size=%d&page=%d"
                 % (base, cid, size, p)) or {}).get("data") or {}
        content = d.get("content") or []
        meta["pages_read"] += 1
        meta["total_elements"] = d.get("totalElements", meta["total_elements"])
        if not content:
            meta["stopped"] = "empty page"
            break
        old_seen, stamps = False, []
        for it in content:
            r = to_row(it)
            if r is None:
                continue
            t = parse_date(r["date"])
            if t is None:
                meta["undated"] += 1
                continue
            # 981 F1: newest first means each stamp is <= the one before it
            # on the same page too (equal stamps stay in order).
            if stamps and t > stamps[-1]:
                meta["order_ok"] = False
            stamps.append(t)
            if t < since:
                old_seen = True
                continue
            rows[r["id"]] = r
        if stamps:
            if prev_min is not None and max(stamps) > prev_min:
                meta["order_ok"] = False
            prev_min = min(stamps)
        # 986a G2 (port of 981c F1): the date cutoff ends paging only while
        # the pages have been newest first; after an ordering violation keep
        # going to isLast or an empty page, so no qualifying item further on
        # is skipped and no completion state is written on a failed assumption.
        if old_seen and meta["order_ok"]:
            meta["stopped"] = "reached before --since"
            break
        if d.get("isLast"):
            meta["stopped"] = "isLast"
            break
    else:
        meta["stopped"] = "max_pages"
    return rows, meta


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_dir(os.path.dirname(path) or ".")


def load_existing(path):
    out = {}
    if os.path.exists(path):
        with open(path, "rb") as f:
            for raw in f:
                try:
                    r = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("id") is not None:
                    out[str(r["id"])] = r
    return out


DATA_START_DEFAULT = dt.datetime(2022, 1, 1)


def store(out_dir, sym, new_rows, meta, since):
    os.makedirs(os.path.join(out_dir, "_state"), exist_ok=True)
    path = os.path.join(out_dir, sym + ".jsonl")
    # 986a G3 / 986j J1: the JSONL and the state are two atomic writes, so the
    # order must be safe at EVERY interruption point for the direction of the
    # change. A reader starts measuring at the state's `since`; it must never
    # see a start EARLIER than what the JSONL covers.
    #  - narrowing (new since later than the old state's since, or than the
    #    reader's fallback DATA_START when no state is readable): write the new
    #    state FIRST, marked store-pending (never treated as done, so a rerun
    #    refetches), then the JSONL, then the final state. A crash leaves the
    #    old wider JSONL with the later start, which errs on the safe side.
    #  - widening or equal: JSONL first, then the state. A crash leaves the
    #    wider JSONL under the old later start, also safe.
    # The old state is never removed. DATA_START_DEFAULT mirrors the reader's
    # fallback (qrf_centre.DATA_START) for a ticker with no readable state.
    state_path = os.path.join(out_dir, "_state", sym + ".json")
    try:
        with open(state_path, encoding="utf-8") as f:
            old_since = dt.datetime.strptime(json.load(f)["since"], "%Y-%m-%d")
    except (OSError, ValueError, TypeError, KeyError):
        old_since = DATA_START_DEFAULT
    narrowing = since > old_since
    if narrowing:
        pre = dict(meta, since=since.strftime("%Y-%m-%d"), stopped="store-pending",
                   finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
        write_atomic(state_path, json.dumps(pre, indent=1))
    merged = load_existing(path)
    merged.update(new_rows)
    # 981 F3: state records `since`, so the stored rows must honour it: rows
    # dated before it are dropped, rows exactly on it stay. A row with no
    # parseable date cannot be placed and is kept.
    merged = {k: r for k, r in merged.items()
              if (parse_date(r.get("date")) or since) >= since}
    ordered = sorted(merged.values(), key=lambda r: int(r["id"])
                     if r["id"].isdigit() else 0, reverse=True)
    write_atomic(path, "".join(json.dumps(r, ensure_ascii=False) + "\n"
                               for r in ordered))
    st = dict(meta, rows=len(ordered), since=since.strftime("%Y-%m-%d"),
              finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
    write_atomic(state_path, json.dumps(st, indent=1))
    return ordered, st


def year_counts(rows):
    c = {}
    for r in rows:
        t = parse_date(r["date"])
        if t is not None:
            c[t.year] = c.get(t.year, 0) + 1
    return dict(sorted(c.items()))


TABLE_COLS = ["ticker", "lookup_symbol", "cid", "api_total", "rows_since_2022",
              "n_2022", "n_2023", "pages_read", "order_ok", "undated",
              "stop_reason"]


def count_row(out_dir, sym):
    """One count-table row from the stored state and JSONL, or a row with
    only the reason when the ticker was not stored (never a zero)."""
    sp = os.path.join(out_dir, "_state", sym + ".json")
    if not os.path.exists(sp):
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "not stored (no CASE id or run failed)"}
    st = json.load(open(sp, encoding="utf-8"))
    rows = load_existing(os.path.join(out_dir, sym + ".jsonl")).values()
    yc = year_counts(rows)
    # 981 F4: only rows dated on or after 2022-01-01 (undated rows excluded).
    since_2022 = sum(1 for r in rows
                     if (parse_date(r.get("date")) or dt.datetime.min)
                     >= dt.datetime(2022, 1, 1))
    return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
            "cid": st.get("cid"), "api_total": st.get("total_elements"),
            "rows_since_2022": since_2022, "n_2022": yc.get(2022, 0),
            "n_2023": yc.get(2023, 0), "pages_read": st.get("pages_read"),
            "order_ok": st.get("order_ok"), "undated": st.get("undated"),
            "stop_reason": st.get("stopped")}


def write_table(out_dir, syms, path):
    lines = ["\t".join(TABLE_COLS)]
    for sym in syms:
        r = count_row(out_dir, sym)
        lines.append("\t".join("" if r.get(c) is None else str(r.get(c))
                               for c in TABLE_COLS))
    write_atomic(path, "\n".join(lines) + "\n")
    print("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.
                                 RawDescriptionHelpFormatter)
    ap.add_argument("--tickers", default=None,
                    help="comma list, or @file with one ticker per line")
    ap.add_argument("--tickers-json", default=None,
                    help="JSON with rows[].ticker (e.g. sharia/benchmark/"
                    "sources/egx33.json); a trailing .CA is stripped")
    ap.add_argument("--table", default=None,
                    help="write the per-ticker count table (TSV) here")
    ap.add_argument("--out", default="ann2")
    ap.add_argument("--since", default="2022-01-01")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--pause", type=float, default=0.5)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if a.tickers_json:
        with open(a.tickers_json, encoding="utf-8") as f:
            syms = [r["ticker"].upper().rsplit(".CA", 1)[0]
                    for r in json.load(f)["rows"]]
    elif not a.tickers:
        ap.error("--tickers or --tickers-json is required")
    elif a.tickers.startswith("@"):
        with open(a.tickers[1:], encoding="utf-8") as f:
            syms = [l.strip().upper() for l in f if l.strip()]
    else:
        syms = [s.strip().upper() for s in a.tickers.split(",") if s.strip()]
    since = dt.datetime.strptime(a.since, "%Y-%m-%d")
    print("COUNTS\n  tickers requested %d, since %s, out %s"
          % (len(syms), a.since, a.out))
    os.makedirs(a.out, exist_ok=True)   # 986b F2: --out exists before any ticker, so --table works with nothing stored
    t0 = time.time()
    incomplete, failed = [], []
    throttle = Throttle(a.pause)   # 986f C: one throttle for the whole run
    for sym in syms:
        sp = os.path.join(a.out, "_state", sym + ".json")
        if not a.force and os.path.exists(sp):
            try:
                _st = json.load(open(sp))
                # 981 F2: a state that stopped at max_pages is incomplete
                # history and never counts as done.
                if _st.get("since") == a.since and _st.get("stopped") not in ("max_pages", "store-pending"):
                    print("  %s: skipped (state exists for this --since)" % sym)
                    continue
            except ValueError:
                pass
        try:
            rows, meta = harvest_ticker(sym, a.base, since,
                                        lambda u: http_get(u), pause=a.pause,
                                        throttle=throttle)
        except Fatal as e:
            print("  %s: FATAL %s; stopping" % (sym, e))
            return 2
        except OSError as e:
            print("  %s: failed %s; continuing (re-run resumes)" % (sym, e))
            failed.append(sym)   # 986a G4: remembered, reported, nonzero exit
            continue
        if meta["cid"] is None:
            print("  %s: no CASE company id (not stored)" % sym)
            continue
        if meta["stopped"] == "max_pages":
            # 981 F2: the remaining history was never fetched. Fail visibly,
            # write no completion state, so a re-run fetches this ticker.
            print("  %s: INCOMPLETE, max_pages reached after %d pages; "
                  "not stored, no completion state written"
                  % (sym, meta["pages_read"]))
            incomplete.append(sym)
            continue
        ordered, st = store(a.out, sym, rows, meta, since)
        yc = year_counts(ordered)
        print("  %s: cid %s rows %d (api total %s) pages %d stop '%s' "
              "order_ok %s undated %d by-year %s"
              % (sym, st["cid"], st["rows"], st["total_elements"],
                 st["pages_read"], st["stopped"], st["order_ok"],
                 st["undated"], yc))
    print("  elapsed %.1f s" % (time.time() - t0))
    if a.table:
        write_table(a.out, syms, a.table)
    if failed:
        print("FAILED tickers (%d): %s" % (len(failed), ", ".join(failed)))
    if incomplete:
        print("INCOMPLETE tickers (%d): %s" % (len(incomplete), ", ".join(incomplete)))
    if failed:
        return 4   # 986a G4: a requested ticker failed (completed files stay, re-run resumes)
    if incomplete:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
