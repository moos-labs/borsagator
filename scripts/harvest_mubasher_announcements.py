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

    def handle_endtag(self, tag):
        # 1005p p-1: a closing block tag is a text boundary ("<div>Net profit</div>EGP 100");
        # inline tags (b, i, span, a ...) stay joined.
        if tag in ("p", "div", "tr", "li"):
            self.parts.append("\n")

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
    # 1005g g-1: validate field TYPES before normalisation. A missing or null field keeps
    # its default; a present field of the wrong type is a malformed response, raised as
    # OSError so it is a per-ticker failure (no archive, no completion state).
    for _k in ("headline", "date", "dateTime", "description"):
        _v = item.get(_k)
        if _v is not None and not isinstance(_v, str):
            raise OSError("malformed announcement field %s: %s, expected text"
                          % (_k, type(_v).__name__))
    if isinstance(iid, (dict, list, bool)):
        raise OSError("malformed announcement field id: %s" % type(iid).__name__)
    text, links = html_to_text(item.get("description"))
    return {"id": str(iid), "headline": (item.get("headline") or "").strip(),
            "date": item.get("date") or item.get("dateTime") or "",
            "text": text, "attachments": links}


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """1005e e-1: the initial URL must be https, and so must every redirect
    target; a redirect to any other scheme is refused (Fatal)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise Fatal("redirect to a non-https URL refused: %s" % newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_HttpsOnlyRedirect)
_URLOPEN_AT_IMPORT = urllib.request.urlopen


def _open(req, timeout):
    """Merge-forward seam (design choice, mine): requests go through the https-only-redirect opener
    (1005e e-1). The 986 tests replace urllib.request.urlopen to feed responses; when it has been
    replaced, that replacement is used, so both lineages' tests drive the same code path."""
    if urllib.request.urlopen is not _URLOPEN_AT_IMPORT:
        return urllib.request.urlopen(req, timeout=timeout)
    return _opener.open(req, timeout=timeout)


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
            with _open(req, timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                raise Fatal("HTTP %d for %s" % (e.code, url))
            if 400 <= e.code < 500 and e.code not in (408, 429):
                # 986h H3: any other 4xx is not transient: no retry, no sleep;
                # OSError sends main to the per-ticker failure path.
                raise OSError("giving up on %s: HTTP %d" % (url, e.code))
            last = e
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
            # 1005e e-2: IncompleteRead (an HTTPException) is transient too; 986f B: a truncated body is
            # retried like a network error, and after the last attempt it leaves through the OSError below.
            last = e
        sleep(2 ** a * 2)
    raise OSError("giving up on %s: %s" % (url, last))


def lookup_cid(sym, base, get):
    q = urllib.parse.urlencode({"query": ALIASES.get(sym, sym), "tab": "ALL"})
    d = get("%s/search/global?%s" % (base, q))
    # 1005g g-2 / 1005h g-2: validate the response structure before selecting CASE matches.
    # A missing or null level ({}, {"data": null}, {"companies": null}, {"items": null}) is
    # malformed too: OSError, a per-ticker failure, never an empty list that reads as "no
    # CASE company" (which would let main return 0 with the ticker silently omitted). Only a
    # present items list, including a valid [], is accepted; [] is a no-match.
    items = d
    for _lvl in (None, "data", "companies", "items"):
        if _lvl is not None:
            if not isinstance(items, dict) or items.get(_lvl) is None:
                raise OSError("malformed search response: %s is missing or null" % _lvl)
            items = items[_lvl]
        if _lvl != "items" and not isinstance(items, dict):
            raise OSError("malformed search response at %s: %s" % (_lvl or "top", type(items).__name__))
    if not isinstance(items, list):
        raise OSError("malformed search response: items is %s, expected a list" % type(items).__name__)
    if any(not isinstance(i, dict) for i in items):
        raise OSError("malformed search response: a non-object company entry")
    want = ALIASES.get(sym, sym)
    hits = [i for i in items if i.get("symbol") == want
            and i.get("market") == "CASE"]
    if not hits:
        return None
    # 1005j j-1: the selected entry's id must be present and usable. My choice of "usable":
    # an int (not a bool) of at least 1, or a non-empty string of ASCII digits (it becomes a URL
    # path segment). Missing or invalid raises OSError so the per-ticker failure handler records
    # it and the batch continues, instead of a KeyError that ends the run.
    _id = hits[0].get("id")
    if not ((isinstance(_id, int) and not isinstance(_id, bool) and _id >= 1)
            or (isinstance(_id, str) and _id.isascii() and _id.isdigit())):
        raise OSError("malformed search response: the %s entry has a missing or invalid id: %s"
                      % (want, ascii(_id)))
    return _id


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
        _page = get("%s/companyProfiles/%s/announcements?size=%d&page=%d"
                    % (base, cid, size, p))
        # 1005e e-3: a page must carry data.content as a list. {"data": null},
        # {} and a non-list content are malformed, never an empty page: they
        # fail the ticker (OSError path: no archive, no completion state).
        d = _page.get("data") if isinstance(_page, dict) else None
        if not isinstance(d, dict) or not isinstance(d.get("content"), list):
            raise OSError("malformed announcements page %d for %s" % (p, sym))
        content = d["content"]
        meta["pages_read"] += 1
        meta["total_elements"] = d.get("totalElements", meta["total_elements"])
        if not content:
            meta["stopped"] = "empty page"
            break
        old_seen, stamps = False, []
        for it in content:
            if not isinstance(it, dict):
                # 1005f f-1: a non-dict item (for example null) is a malformed
                # page: the per-ticker failure path records it and the batch continues.
                raise OSError("malformed announcement item on page %d for %s" % (p, sym))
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
        if old_seen and meta["order_ok"]:
            # 1005a-2: stopping on the first old item is only sound while the
            # newest-first order held. After an ordering failure a later page
            # can still carry newer items, so paging goes on instead.
            meta["stopped"] = "reached before --since"
            break
        # 1005i i-1: isLast is a JSON boolean. A string such as "false" is truthy and
        # would end paging early and write completion state for an incomplete archive;
        # any non-boolean value fails the ticker (OSError path). Absent still means "keep paging".
        _last = d.get("isLast", False)
        if not isinstance(_last, bool):
            raise OSError("malformed announcements page %d for %s: isLast is not a boolean" % (p, sym))
        if _last:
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


def _id_sort_key(iid):
    """1005n n-1: numeric sort key of an id. str.isdigit() is True for superscript and circled
    digits that int() rejects, so only ASCII digits are converted; any other id sorts as 0 (as a
    non-numeric id already did) instead of raising ValueError out of store()."""
    s = str(iid)
    return int(s) if s.isascii() and s.isdigit() else 0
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
    ordered = sorted(merged.values(), key=lambda r: _id_sort_key(r["id"]), reverse=True)
    # 1005a-3 / 986j J1 (merge-forward, design choice mine): the old state is NOT removed. A narrowing
    # store writes a store-pending state first (never a completion marker, so a rerun refetches), which
    # covers the 1005a-3 case (an interruption between the writes must not leave a marker that skips a
    # narrowed archive); a widening or equal store writes the JSONL first, so a crash leaves a wider
    # JSONL under the old, later start.
    write_atomic(path, "".join(json.dumps(r, ensure_ascii=False) + "\n"
                               for r in ordered))
    st = dict(meta, rows=len(ordered), since=since.strftime("%Y-%m-%d"),
              finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
    write_atomic(state_path, json.dumps(st, indent=1))
    return ordered, st


def year_counts(rows):
    c = {}
    for r in rows:
        t = parse_date(r.get("date"))   # 1005r-review r-2: a retained row without a date adds no year count
        if t is not None:
            c[t.year] = c.get(t.year, 0) + 1
    return dict(sorted(c.items()))


TABLE_COLS = ["ticker", "lookup_symbol", "cid", "api_total", "rows_since_2022",
              "n_2022", "n_2023", "pages_read", "order_ok", "undated",
              "stop_reason"]


def read_state(sp):
    """1005u u-1: (state dict, None) or (None, reason). A completion state that cannot be read (OSError),
    is not valid JSON (ValueError) or is not a JSON object (for example `[]`) is a per-ticker failure, handled
    like a missing or corrupt marker: the batch and the table output go on."""
    try:
        with open(sp, encoding="utf-8") as fh:
            st = json.load(fh)
    except OSError as e:
        return None, "state unreadable (%s)" % type(e).__name__
    except ValueError as e:
        return None, "state invalid (%s)" % type(e).__name__
    if not isinstance(st, dict):
        return None, "state is not a JSON object (%s)" % type(st).__name__
    return st, None


def count_row(out_dir, sym):
    """One count-table row from the stored state and JSONL, or a row with
    only the reason when the ticker was not stored (never a zero)."""
    sp = os.path.join(out_dir, "_state", sym + ".json")
    if not os.path.exists(sp):
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "not stored (no CASE id or run failed)"}
    st, why = read_state(sp)
    if st is None:
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "%s: not counted" % why}
    if not os.path.isfile(os.path.join(out_dir, sym + ".jsonl")):
        # 1005p p-2: a state without its archive is missing data, never a zero count
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym), "cid": st.get("cid"),
                "stop_reason": "archive missing (state present; not counted)"}
    try:
        rows = load_existing(os.path.join(out_dir, sym + ".jsonl")).values()
    except OSError as e:
        # 1005t t-2: an archive that exists but cannot be read is that ticker's failure, listed with
        # its reason and blank counts, never a crash of the requested table.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym), "cid": st.get("cid"),
                "stop_reason": "archive unreadable (%s: not counted)" % type(e).__name__}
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
    # 1005d F6: a ticker with no CASE id never reaches store(), so the report
    # directory may not exist yet (fresh --out with --table inside it).
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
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
            _st, _why = read_state(sp)    # 1005u u-1: unreadable, invalid or non-object state = no marker
            # 981 F2: a state that stopped at max_pages is incomplete
            # history and never counts as done; 986 "store-pending" likewise.
            if (_st is not None and _st.get("since") == a.since and _st.get("stopped") not in ("max_pages", "store-pending")
                    and os.path.isfile(os.path.join(a.out, sym + ".jsonl"))):   # 1005p p-2
                print("  %s: skipped (state exists for this --since)" % sym)
                continue
            if _st is None:
                print("  %s: %s; treated as no completion marker, fetching again" % (sym, _why))
        try:
            rows, meta = harvest_ticker(sym, a.base, since,
                                        lambda u: http_get(u), pause=a.pause,
                                        throttle=throttle)
        except Fatal as e:
            print("  %s: FATAL %s; stopping" % (sym, e))
            return 2
        except OSError as e:
            print("  %s: failed %s; continuing (re-run resumes)" % (sym, e))
            incomplete.append(sym)   # 1005a-4: a failed ticker makes the run exit nonzero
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
        try:
            ordered, st = store(a.out, sym, rows, meta, since)
        except OSError as e:
            # 1005s s-1: a storage failure (unreadable POUL.jsonl, failed write) marks this ticker
            # incomplete and the batch goes on; store() removes the completion marker before it
            # writes, so an interrupted write stays retryable (order unchanged).
            print("  %s: store failed %s; continuing (re-run resumes)" % (sym, e))
            incomplete.append(sym)
            continue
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
