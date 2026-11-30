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
                             rows, since, acquired_from, finished_at}; a ticker with a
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
import uuid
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
    if not isinstance(item, dict):      # 1006p #2
        return None
    iid = item.get("id")
    if iid is None or str(iid) == "":
        return None
    # 1006t F2: only a string or a real integer is an id. A list/dict/bool/float would be stringified
    # ('[1]') and collide with the string '[1]', silently replacing a record by id; fail the ticker.
    if isinstance(iid, bool) or not isinstance(iid, (str, int)):
        raise OSError("announcement item has an invalid id type (%s)" % type(iid).__name__)
    _d = item.get("date")
    if _d is None or _d == "":
        _d = item.get("dateTime")
    if _d is None:
        _d = ""
    # 1006t F3: a wrong-type date would be dropped as undated while the page still terminates with
    # isLast and publishes coverage; fail the ticker instead.
    if not isinstance(_d, str):
        raise OSError("announcement item %s has an invalid date type (%s)" % (iid, type(_d).__name__))
    desc = item.get("description")
    text, links = html_to_text(desc if isinstance(desc, str) else "")
    # 1006r 4735943520: a non-string headline (numeric, list) is coerced, never an AttributeError that
    # escapes the per-ticker handler and stops the batch.
    hl = item.get("headline")
    hl = "" if hl is None or isinstance(hl, (dict, list)) else str(hl)
    return {"id": str(iid), "headline": hl.strip(),
            "date": _d,
            "text": text, "attachments": links}


class _HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """1006b-1: the initial URL must be https, and so must every redirect
    target; a redirect to any other scheme is refused (Fatal). Same handler as
    the 1005e e-1 fix on the shift-plus-asymmetric branch."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise Fatal("redirect to a non-https URL refused: %s" % newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_HttpsOnlyRedirect)


def http_get(url, timeout=30, retries=3, sleep=time.sleep):
    if not url.startswith("https://"):
        raise Fatal("https required: %s" % url)
    last = None
    for a in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with _opener.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                raise Fatal("HTTP %d for %s" % (e.code, url))
            last = e
        except (urllib.error.URLError, OSError, ValueError,
                http.client.HTTPException) as e:
            # 1006f f-7: a truncated body (IncompleteRead inherits HTTPException, not OSError or
            # ValueError) is retried like a network error; after the last attempt it leaves
            # through the OSError below, so main records the failed ticker.
            # 1006aa F1: catch HTTPException itself, not only IncompleteRead: BadStatusLine and
            # LineTooLong (a malformed status line from the server) are not OSError and used to
            # escape http_get past main()'s per-ticker OSError catch, aborting the whole batch.
            # HTTPException is a superset of IncompleteRead, and HTTPError is still handled by
            # the earlier clause first (including the 401/403/404 Fatal path).
            last = e
        sleep(2 ** a * 2)
    raise OSError("giving up on %s: %s" % (url, last))


class Pacer:
    """1006d d-5: one request path for the whole harvest. Every request after the first
    (company lookups, first pages, later pages, the lookup of the next ticker) is preceded
    by `pause` seconds. http_get keeps its own retry backoff."""

    def __init__(self, get, sleep=time.sleep, pause=0.5):
        self._get, self._sleep, self._pause, self._started = get, sleep, pause, False

    def __call__(self, url):
        if self._started:
            self._sleep(self._pause)
        self._started = True
        return self._get(url)


# 1006t F5: one shared definition (1006n G5: no completion state, never stored)
from disclosure_counts import INCOMPLETE_STOPS, UNVERIFIED_EMPTY, stop_is_unfinished  # noqa: E402


def lookup_cid(sym, base, get):
    """CASE company id for sym, or None when the search itself SUCCEEDED and has no CASE match.
    1006o o-4: a response that carries no result set at all (an error body, a truncated reply:
    no data.companies.items list) is a FAILED search, not "no match". It raises OSError, which
    main() records as a failed ticker, instead of returning None and letting the run exit 0 with
    the ticker silently unstored."""
    q = urllib.parse.urlencode({"query": ALIASES.get(sym, sym), "tab": "ALL"})
    d = get("%s/search/global?%s" % (base, q))
    data = d.get("data") if isinstance(d, dict) else None
    comp = data.get("companies") if isinstance(data, dict) else None
    items = comp.get("items") if isinstance(comp, dict) else None
    if not isinstance(items, list):
        raise OSError("company lookup for %s returned no result set" % sym)
    # 1006r 4735943524: [None] (non-object entries only) is a failed lookup, not "no CASE match".
    if items and not any(isinstance(i, dict) for i in items):
        raise OSError("company lookup for %s returned no usable result entries" % sym)
    want = ALIASES.get(sym, sym)
    hits = [i for i in items if isinstance(i, dict) and i.get("symbol") == want
            and i.get("market") == "CASE"]
    if not hits:
        return None
    # 1006p #1: a CASE hit with no usable id is a FAILED lookup, not "no match": it raises OSError so
    # main() marks the ticker incomplete and goes on (never a KeyError escaping the batch, never a
    # silent None that lets the run exit 0 with the ticker unstored).
    cid = hits[0].get("id")
    if isinstance(cid, bool) or not (isinstance(cid, int) and cid >= 1 or
                                     isinstance(cid, str) and cid.isascii() and cid.isdigit() and cid):
        raise OSError("company lookup for %s returned a CASE hit with an invalid id" % sym)
    return cid


class FetchedRows(dict):
    """1006u F6: {id: row} plus `fetched_at` {id: aware UTC datetime the page holding that row arrived}.
    The archive schema is unchanged; the fetch time only decides, in a stale run's merge, whether the row
    postdates the stored publication."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fetched_at = {}


def _keep_total(prior, d):
    """1006v F3: the page's totalElements when it is a usable count (a non-negative int, not a bool),
    else the earlier value: a later null or garbage total must not erase an earlier usable one, or
    the contradiction check goes vacuous and isLast alone verifies a partial archive."""
    new = d.get("totalElements", prior)
    usable = isinstance(new, int) and not isinstance(new, bool) and new >= 0
    prior_usable = isinstance(prior, int) and not isinstance(prior, bool) and prior >= 0
    return prior if (prior_usable and not usable) else new


def harvest_ticker(sym, base, since, get, sleep=time.sleep, pause=0.5,
                   size=100, max_pages=400):
    if not isinstance(get, Pacer):     # a shared Pacer (main) also paces the ticker transitions
        get = Pacer(get, sleep, pause)
    """-> (rows by id, meta). Pages newest first until isLast, an empty page,
    or the first page holding an item older than `since`."""
    # 1006j j-2: the coverage bound is taken BEFORE the first request: an announcement published
    # while later pages are being read may be missing from the archive, so the end of coverage is the
    # start of acquisition, not finished_at (kept as completion metadata only).
    acquired_from = dt.datetime.now(dt.timezone.utc).isoformat()
    cid = lookup_cid(sym, base, get)
    meta = {"symbol": sym, "cid": cid, "pages_read": 0, "total_elements": None,
            "order_ok": True, "stopped": None, "undated": 0, "acquired_from": acquired_from}
    if cid is None:
        meta["stopped"] = "no CASE company id"
        return {}, meta
    rows, prev_min = FetchedRows(), None
    # 1006z F2: DISTINCT ids that became a row so far (dated or not, before or after --since); id-less
    # items excluded. rows[id] stores one row per id, so an id the feed repeats across pages must not
    # advance the count: otherwise items_read can reach totalElements with an announcement missing and
    # the isLast branch marks the ticker complete.
    items_read = 0
    _read_ids = set()
    for p in range(max_pages):
        response = get("%s/companyProfiles/%s/announcements?size=%d&page=%d"
                       % (base, cid, size, p))
        if not isinstance(response, dict) or not isinstance(response.get("data"), dict):
            raise OSError("announcement page %d returned a malformed response" % p)
        d = response["data"]
        # 1006p #2: [None] (or any list of non-objects) is truthy but holds no item: drop non-dict
        # entries so it reads as an empty page instead of crashing in to_row.
        _raw = d.get("content")
        content = [c for c in _raw if isinstance(c, dict)] if isinstance(_raw, list) else []
        meta["pages_read"] += 1
        _page_at = dt.datetime.now(dt.timezone.utc)     # 1006u F6: when this page (and its rows) was fetched
        if isinstance(_raw, list) and len(content) != len(_raw):
            # 1006s A1: a page holding any non-object item is not a verified page: the omitted
            # disclosures would otherwise become measured zeroes under a valid terminal signal.
            # Stop unverified (nothing stored, no completion state), never discard and continue.
            meta["total_elements"] = _keep_total(meta["total_elements"], d)
            meta["stopped"] = UNVERIFIED_EMPTY
            break
        meta["total_elements"] = _keep_total(meta["total_elements"], d)
        if not content and isinstance(_raw, list) and _raw:
            # 1006r 4735943530: a page of non-object entries only ([null]) is not a verified empty page,
            # whatever isLast says: never publish an empty archive from it.
            meta["stopped"] = UNVERIFIED_EMPTY
            break
        if not content:
            # 1006n G5: an empty page is a genuine end only when the response carried a content list AND
            # says it is the end (isLast true) or its totalElements is a count already met by the items
            # read. A response with no content key (an error body, a truncated reply) or one that
            # contradicts totalElements is not proof of a terminal page: "unverified empty page", which
            # main() treats like max_pages (nothing stored, no coverage window published).
            _te = meta["total_elements"]
            # 1006o o-5: a terminal flag that is not a real boolean ("false", "0", 1) proves nothing
            # on either branch; only a strict boolean is read as the end of the list.
            _bad_last = "isLast" in d and not isinstance(d.get("isLast"), bool)
            _te_ok = isinstance(_te, int) and not isinstance(_te, bool) and _te >= 0
            # 1006u F4: a totalElements the rows read have not reached is a contradiction that isLast
            # cannot override: an empty terminal page with items_read < totalElements is NOT verified.
            verified = (isinstance(d.get("content"), list) and not _bad_last
                        and not (_te_ok and items_read < _te)
                        and (d.get("isLast") is True or (_te_ok and items_read >= _te)))
            meta["stopped"] = "empty page" if verified else UNVERIFIED_EMPTY
            break
        # 1006o o-5: the non-empty branch used truthy `if d.get(isLast):`, so the string "false"
        # stopped paging and published a partial archive that the next same---since run then skipped.
        # An isLast value that is not a boolean is not proof of completion: stop unverified.
        _islast = d.get("isLast")
        if "isLast" in d and not isinstance(_islast, bool):
            meta["stopped"] = UNVERIFIED_EMPTY
            break
        old_seen, stamps = False, []
        for it in content:
            r = to_row(it)
            if r is None:
                continue
            if r["id"] not in _read_ids:
                # 1006u F5: only items that survive to_row count toward completion; 1006z F2: once each.
                _read_ids.add(r["id"])
                items_read += 1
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
            rows.fetched_at[r["id"]] = _page_at
        if stamps:
            if prev_min is not None and max(stamps) > prev_min:
                meta["order_ok"] = False
            prev_min = min(stamps)
        # 1006b-2: the early stop assumes newest-first order. When the order check
        # has failed (here or on an earlier page) an older item proves nothing about
        # later pages, so keep paging to isLast (or max_pages, which fails the
        # ticker); the early stop stays for ordered feeds.
        if old_seen and meta["order_ok"]:
            meta["stopped"] = "reached before --since"
            break
        if _islast is True:
            # 1006y F2: a terminal page is not proof of a complete list when the feed's own totalElements
            # says more items exist than were read (the empty-page branch already applies this rule).
            _te2 = meta["total_elements"]
            if isinstance(_te2, int) and not isinstance(_te2, bool) and _te2 >= 0 and items_read < _te2:
                meta["stopped"] = UNVERIFIED_EMPTY
            else:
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


class ArchiveEncodingError(OSError):
    """1006z F3: the archive body cannot be encoded as UTF-8 (a lone surrogate in a headline). It is a
    per-ticker failure like a write error, so main() marks the ticker incomplete and keeps going."""


class StaleCoverage(OSError):
    """1006r: a stale run that cannot honestly cover the requested range or finalise another run's state."""


class StoreBusy(OSError):
    """1006n G6: another writer holds this ticker's claim."""


def _claim(out_dir, sym):
    """1006n G6: an exclusive, non-blocking advisory lock on DIR/_state/<sym>.lock, held by the open file
    descriptor (released by the OS if the process dies, so it can never go stale). Two writers of the same
    ticker cannot interleave their merge, state and marker; the second gets StoreBusy and nothing is touched."""
    import fcntl
    fd = os.open(os.path.join(out_dir, "_state", sym + ".lock"), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise StoreBusy("another writer holds the claim on %s" % sym)
    return fd


def write_atomic(path, text):
    # 1006n G6: a per-run temp name, so two writers never share (or clobber) one .tmp file
    tmp = "%s.%d.%s.tmp" % (path, os.getpid(), uuid.uuid4().hex[:8])
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        # 1006o o-6: per-run unique temp names (G6) mean every failed attempt used to leave its own
        # orphan .tmp behind. Remove this run's temp file before the error leaves the function.
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    _fsync_dir(os.path.dirname(path) or ".")


def load_existing(path, strict=False):
    out = {}
    # 1006r 4735943543: strict readers (count_row) open the file unconditionally, so a vanished
    # archive raises FileNotFoundError (an OSError) instead of reading as an empty archive.
    if strict or os.path.exists(path):
        with open(path, "rb") as f:
            for raw in f:
                try:
                    r = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("id") is not None:
                    out[str(r["id"])] = r
    return out


def store(out_dir, sym, new_rows, meta, since):
    os.makedirs(os.path.join(out_dir, "_state"), exist_ok=True)
    fd = _claim(out_dir, sym)     # 1006n G6: held until the publication is complete
    try:
        return _store_claimed(out_dir, sym, new_rows, meta, since)
    finally:
        os.close(fd)


def _id_sort_key(iid):
    """1006p A2: ASCII digits only. str.isdigit() is True for superscript and circled digits that int()
    rejects, which raised ValueError before any write."""
    s = str(iid)
    return int(s) if s.isascii() and s.isdigit() else 0


def read_state(sp):
    """1006p A3: (state dict, None) or (None, reason). An unreadable file (OSError), invalid JSON
    (ValueError) or valid JSON that is not an object is a refetch, never an exception."""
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


def _store_claimed(out_dir, sym, new_rows, meta, since):
    path = os.path.join(out_dir, sym + ".jsonl")
    merged = load_existing(path)
    state_path = os.path.join(out_dir, "_state", sym + ".json")
    try:
        with open(state_path, encoding="utf-8") as f:
            old_state = json.load(f)
    except (OSError, ValueError):
        old_state = {}
    old_acquired = old_state.get("acquired_from") if isinstance(old_state, dict) else None
    new_acquired = meta.get("acquired_from")
    try:
        stale_run = bool(old_acquired and new_acquired and
                         dt.datetime.fromisoformat(new_acquired) < dt.datetime.fromisoformat(old_acquired))
    except (TypeError, ValueError):
        stale_run = False
    effective_since = since
    if stale_run and not os.path.exists(path) and not (
            isinstance(old_state, dict) and old_state.get("stopped") in INCOMPLETE_STOPS):
        # 1006y F3: the newer run's archive JSONL is missing, so there is nothing of its coverage to
        # preserve: its cutoff (since, acquired_from, finished_at) must not be claimed for rows this
        # older run alone holds. Publish as an ordinary run with this run's own range and metadata.
        stale_run = False
    if stale_run:
        # 1006r 4735943537: never finalise from another run's unfinished state.
        if isinstance(old_state, dict) and old_state.get("stopped") in INCOMPLETE_STOPS:
            raise StaleCoverage("%s: newer run's state is still %s; not finalised by this older run"
                                % (sym, old_state.get("stopped")))
        # 1006r 4735943532: the stored coverage starts later than the requested --since, so the
        # requested range stays unmeasured: report it, never success.
        try:
            _os = dt.date.fromisoformat(str(old_state.get("since"))[:10]) if isinstance(old_state, dict) and old_state.get("since") else None
        except ValueError:
            _os = None
        if _os is not None and _os > since.date():
            raise StaleCoverage("%s: stored coverage starts %s, later than requested %s; range unmeasured"
                                % (sym, _os.isoformat(), since.date().isoformat()))
        # An older, slower harvest may add missing IDs but cannot overwrite rows
        # or move any coverage metadata backward from a newer acquisition.
        # 1006u F6: newness is decided by when the ROW was fetched, not by when this run's lookup started
        # (acquired_from). A row this run fetched AFTER the stored publication finished (finished_at) is
        # at least as new as the stored one and replaces it; rows fetched earlier, or without a known
        # fetch time, only fill missing ids.
        _pub_at = None
        try:
            _fa = old_state.get("finished_at") if isinstance(old_state, dict) else None
            if _fa:
                _pub_at = dt.datetime.fromisoformat(str(_fa))
                if _pub_at.tzinfo is None:
                    _pub_at = _pub_at.replace(tzinfo=dt.timezone.utc)
        except (TypeError, ValueError):
            _pub_at = None
        _fetched = getattr(new_rows, "fetched_at", {})
        for iid, row in new_rows.items():
            _t = _fetched.get(iid)
            if _pub_at is not None and _t is not None and _t > _pub_at:
                merged[iid] = row
            else:
                merged.setdefault(iid, row)
        old_since = old_state.get("since") if isinstance(old_state, dict) else None
        if old_since:
            try:
                effective_since = dt.datetime.combine(dt.date.fromisoformat(str(old_since)[:10]), dt.time())
            except ValueError:
                effective_since = since
    else:
        merged.update(new_rows)
    # 981 F3: state records `since`, so the stored rows must honour it: rows
    # dated before it are dropped, rows exactly on it stay. A row with no
    # parseable date cannot be placed and is kept.
    merged = {k: r for k, r in merged.items()
              if (parse_date(r.get("date")) or effective_since) >= effective_since}
    ordered = sorted(merged.values(), key=lambda r: _id_sort_key(r["id"]), reverse=True)
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ordered)
    try:
        body.encode("utf-8")
    except UnicodeEncodeError as e:
        # 1006z F3: the UTF-8 check stays here, before anything is published, but the error is raised as an
        # OSError so main()'s per-ticker handler marks this ticker incomplete and goes on to the later ones.
        # It used to escape that OSError-only catch and stop the CLI before every remaining ticker.
        raise ArchiveEncodingError("archive is not UTF-8 encodable: %s" % e)
    # 1006a F1: the old completion state is removed (durably) BEFORE the archive
    # is replaced. An interruption between the two steps then leaves no state
    # claiming a --since the archive no longer holds, so the next run with the
    # old --since refetches the ticker instead of skipping it.
    state_path = os.path.join(out_dir, "_state", sym + ".json")
    # 1006q A2: a widened coverage archive is published before a pending state is written,
    # so an older reader cannot mistake the wider claims for completed coverage.
    try:
        with open(state_path, encoding="utf-8") as f:
            prior_state = json.load(f)
    except (OSError, ValueError):
        prior_state = {}
    try:
        prior_since = dt.date.fromisoformat(str(prior_state.get("since"))) if isinstance(prior_state, dict) and prior_state.get("since") else None
    except ValueError:
        prior_since = None
    since_date = effective_since.date() if isinstance(effective_since, dt.datetime) else effective_since
    widened = prior_since is not None and since_date < prior_since and not stale_run
    # 1006k M-minor: an in-progress marker is written (durably) BEFORE the old state is removed and
    # cleared only AFTER the new state is written. An interruption in between leaves the marker, so a
    # reader knows the JSONL/state pair is mid-publication (unmeasured) rather than a stateless file
    # that would read as measured with no bounds (zero counts).
    marker_path = os.path.join(out_dir, "_state", sym + ".inprogress")
    write_atomic(marker_path, json.dumps({"symbol": sym, "started": dt.datetime.now(dt.timezone.utc).isoformat()}))
    # 1006p A1: the old state is REPLACED by a store-pending state (the base format, never a completion
    # marker), not removed. A stop after this point leaves a state that the base reader treats as unfinished
    # (a removed state read as a stateless archive, i.e. measured with no bounds, on rollback), and that
    # this head also never skips (store-pending is in INCOMPLETE_STOPS).
    # 1006s N1: the pending state is written in one place. 1006q A2: matching-or-newer
    # disclosure_counts is required for a managed harvest copy.
    # 1006u F7: for a widened range the pending state carries the PRIOR since and is written BEFORE the archive
    # (as in the non-widened branch), so a failed pending write leaves the old archive beside the old state,
    # never new wider rows beside the old state.
    pending = dict(meta, since=(prior_since if widened else effective_since).strftime("%Y-%m-%d"), stopped="store-pending",
                   finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
    if stale_run and old_acquired:
        # 1006s F3: a stale run keeps the stored (newer) acquisition timestamp, not its own.
        pending["acquired_from"] = old_acquired
    # 1006w A1: do NOT reorder this after the archive replace. A crash between the two would leave the new
    # archive beside the OLD completed state (a range the state no longer describes), and a reader that
    # predates the .inprogress marker cannot see the marker to tell. Written first, the worst case is a
    # store-pending state (unfinished for base and newer readers) beside the intact old archive.
    write_atomic(state_path, json.dumps(pending, indent=1))
    if stale_run and isinstance(old_state, dict):
        st = dict(old_state)
        st["rows"] = len(ordered)
        st["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    else:
        st = dict(meta, rows=len(ordered), since=effective_since.strftime("%Y-%m-%d"),
                  finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
    write_atomic(path, body)
    # 1006s A2: the marker is cleared BEFORE the final state is written. An interruption between the
    # two leaves a markerless store-pending state (unfinished for every reader, never skipped), not a
    # completed state with a marker that a rolled-back harvester (no marker logic) would skip on.
    try:
        os.remove(marker_path)
    except FileNotFoundError:
        pass
    _fsync_dir(os.path.dirname(marker_path))
    write_atomic(os.path.join(out_dir, "_state", sym + ".json"),
                 json.dumps(st, indent=1))
    return ordered, st


def _resume_still_valid(out_dir, sym, sp, st_before, since):
    """1006s F5: re-validate the publication right before a resume skip. The state must be unchanged
    since it was read, no marker may have appeared, and the archive must still hold nothing dated
    before the state's `since` (a newer publication whose merge filter dropped those rows). Any doubt
    or read error means refetch."""
    marker = os.path.join(out_dir, "_state", sym + ".inprogress")
    try:
        if os.path.exists(marker):
            return False
        st_now, _why = read_state(sp)
        if st_now != st_before or stop_is_unfinished(st_now):
            # 1006z F4: any non-completion stop is unfinished here too. Testing INCOMPLETE_STOPS alone let
            # stopped:null pass a skip while disclosure_counts treats the same state as unmeasured.
            return False
        rows = list(load_existing(os.path.join(out_dir, sym + ".jsonl"), strict=True).values())
        floor = dt.datetime.strptime(str(st_now.get("since"))[:10], "%Y-%m-%d")
        if any((parse_date(r.get("date")) or floor) < floor for r in rows):
            return False
        # 1006z U1: a managed state records how many rows it published (`rows`). An archive that lost a
        # line (a truncated write, a hand edit) no longer matches it, and skipping the ticker would leave
        # its counts short for good: refetch instead, and say why. A legacy state with no recorded count
        # keeps the checks above only.
        recorded = st_now.get("rows")
        if isinstance(recorded, int) and not isinstance(recorded, bool) and recorded != len(rows):
            print("  %s: resume refused: state records %d rows, archive holds %d"
                  % (sym, recorded, len(rows)))
            return False
        return not os.path.exists(marker)
    except (OSError, ValueError, AttributeError):
        return False


def strip_ca(ticker):
    """1006o o-8: strip a .CA SUFFIX only. rsplit('.CA', 1)[0] turned ABC.CAP into ABC, a
    genuine wrong-ticker lookup."""
    t = (ticker or "").strip().upper()
    return t[:-3] if t.endswith(".CA") else t


def clean_symbol(sym):
    """1006o o-9: the symbol becomes part of the state, lock, JSONL and marker paths, so it is
    validated BEFORE any path is built from it. None for anything that could escape the
    directory or name a non-symbol file."""
    s = (sym or "").strip().upper()
    if not s or s.startswith(".") or ".." in s or "\x00" in s:
        return None
    for sep in ("/", "\\", os.sep, os.altsep):
        if sep and sep in s:
            return None
    return s


def year_counts(rows):
    c = {}
    for r in rows:
        t = parse_date(r.get("date"))     # 1006s F4: a retained dateless record has no date key
        if t is not None:
            c[t.year] = c.get(t.year, 0) + 1
    return dict(sorted(c.items()))


TABLE_COLS = ["ticker", "lookup_symbol", "cid", "api_total", "rows_since_2022",
              "n_2022", "n_2023", "pages_read", "order_ok", "undated",
              "stop_reason"]


def _reason_row(sym, reason):
    return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
            "stop_reason": reason}


def count_row(out_dir, sym):
    """One count-table row from ONE completed publication's state and JSONL, or a row with
    only the reason when the ticker was not stored (never a zero).
    1006o o-7: the state and the rows are read as one snapshot: the publication marker is
    checked before and after the reads and the state bytes must be identical on both, the rule
    the G1 ledger reader already applies. Before this, a narrowing harvest between the two
    unguarded reads mixed old stop metadata with new counts, and a writer stopped after the
    state publish but before the marker clear was still counted."""
    sp = os.path.join(out_dir, "_state", sym + ".json")
    jp = os.path.join(out_dir, sym + ".jsonl")
    marker = os.path.join(out_dir, "_state", sym + ".inprogress")
    if not os.path.exists(sp):
        return _reason_row(sym, "not stored (no CASE id or run failed)")
    if os.path.exists(marker):
        return _reason_row(sym, "unmeasured (publication in progress)")
    if not os.path.exists(jp):
        # 1006o o-10: a completion state without its archive is unavailable, not zero counts.
        return _reason_row(sym, "unavailable (state present, archive missing)")
    raw0 = raw1 = None
    rows = []
    for _ in range(5):
        if os.path.exists(marker):
            return _reason_row(sym, "unmeasured (publication in progress)")
        try:
            with open(sp, "rb") as f:
                raw0 = f.read()
            rows = list(load_existing(jp, strict=True).values())
            with open(sp, "rb") as f:
                raw1 = f.read()
        except OSError:
            return _reason_row(sym, "unavailable (unreadable state or archive)")
        if os.path.exists(marker):
            return _reason_row(sym, "unmeasured (publication in progress)")
        if raw0 == raw1:
            break
    else:
        return _reason_row(sym, "unmeasured (publication in progress)")
    try:
        st = json.loads(raw0.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _reason_row(sym, "unavailable (unreadable state)")
    if not isinstance(st, dict):
        return _reason_row(sym, "unavailable (state is not an object)")
    if stop_is_unfinished(st):     # 1006r 4735943553: same exclusion as load_counts() (1006y: any non-completion stop)
        return _reason_row(sym, "unmeasured (%s)" % st.get("stopped"))
    # 1006y F4: the row counts items since 2022-01-01 and per year, so the stored cutoff must reach back
    # that far and the archive must hold nothing the cutoff excludes. A state whose `since` is later than
    # 2022-01-01 (or not a valid date) cannot support these counts; a dated row before the stored
    # `since` means the archive belongs to another publication. Not stored as a count, never a zero.
    if "since" in st:
        try:
            _floor = dt.datetime.strptime(str(st.get("since")), "%Y-%m-%d")
        except ValueError:
            return _reason_row(sym, "unavailable (stored since is not a valid date)")
        if _floor > dt.datetime(2022, 1, 1):
            return _reason_row(sym, "unmeasured (stored since %s is after 2022-01-01)" % _floor.date().isoformat())
        if any((parse_date(r.get("date")) or _floor) < _floor for r in rows):
            return _reason_row(sym, "unavailable (archive holds rows before the stored since)")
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
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)   # 1006p B1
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
            syms = [strip_ca(r["ticker"]) for r in json.load(f)["rows"]]
    elif not a.tickers:
        ap.error("--tickers or --tickers-json is required")
    elif a.tickers.startswith("@"):
        with open(a.tickers[1:], encoding="utf-8") as f:
            syms = [l.strip().upper() for l in f if l.strip()]
    else:
        syms = [s.strip().upper() for s in a.tickers.split(",") if s.strip()]
    cleaned = []
    for s in syms:
        c = clean_symbol(s)
        if c is None:
            # 1006o o-9: a symbol with a path separator or dot-dot never reaches a path.
            print("refusing ticker %r: not a usable symbol" % (s,))
            return 2
        cleaned.append(c)
    syms = cleaned
    since = dt.datetime.strptime(a.since, "%Y-%m-%d")
    print("COUNTS\n  tickers requested %d, since %s, out %s"
          % (len(syms), a.since, a.out))
    t0 = time.time()
    pacer = Pacer(lambda u: http_get(u), pause=a.pause)     # 1006d d-5: shared across tickers
    incomplete = []
    for sym in syms:
        sp = os.path.join(a.out, "_state", sym + ".json")
        # 1006l F2: a ticker with an unfinished-publication marker is never skipped: the process
        # stopped after writing the new state but before clearing the marker, and
        # disclosure_counts.load_counts() still excludes it, so only a refetch (a successful store()
        # clears the marker) makes its counts available. A completed publication (no marker) still skips.
        # 1006o o-10: a completion state whose archive is gone is not a completed ticker: a deleted
        # POUL.jsonl used to be skipped, and count_row then reported zeros for it.
        if not a.force and os.path.exists(sp) \
                and os.path.exists(os.path.join(a.out, sym + ".jsonl")) \
                and not os.path.exists(os.path.join(a.out, "_state", sym + ".inprogress")):
            # 1006p #4/A3: a checked reader: an unreadable, invalid or non-object state refetches
            _st, _why = read_state(sp)
            if os.path.exists(os.path.join(a.out, "_state", sym + ".inprogress")):
                _st = None     # 1006r 4735943559: a marker appeared during read_state: never skip
            # 981 F2: a state that stopped at max_pages (or store-pending, 1006p A1) is incomplete
            # history and never counts as done.
            # 1006z F4: the skip needs a completion stop, not merely a stop outside INCOMPLETE_STOPS:
            # stopped:null used to pass here while disclosure_counts read the same state as unmeasured.
            if _st is not None and _st.get("since") == a.since and not stop_is_unfinished(_st) \
                    and _resume_still_valid(a.out, sym, sp, _st, since):
                print("  %s: skipped (state exists for this --since)" % sym)
                continue
        try:
            rows, meta = harvest_ticker(sym, a.base, since,
                                        pacer, pause=a.pause)
        except Fatal as e:
            print("  %s: FATAL %s; stopping" % (sym, e))
            return 2
        except OSError as e:
            print("  %s: failed %s; continuing (re-run resumes)" % (sym, e))
            incomplete.append(sym)      # 1006a F2: an all-fail run must not exit 0
            continue
        if meta["cid"] is None:
            print("  %s: no CASE company id (not stored)" % sym)
            continue
        if meta["stopped"] in INCOMPLETE_STOPS:
            # 981 F2: the remaining history was never fetched. Fail visibly,
            # write no completion state, so a re-run fetches this ticker.
            # 1006n G5: an unverified empty page is the same case.
            print("  %s: INCOMPLETE, %s after %d pages; "
                  "not stored, no completion state written"
                  % (sym, meta["stopped"], meta["pages_read"]))
            incomplete.append(sym)
            continue
        try:
            ordered, st = store(a.out, sym, rows, meta, since)
        except StoreBusy as e:
            print("  %s: %s; not stored by this run (re-run resumes)" % (sym, e))
            incomplete.append(sym)
            continue
        except OSError as e:
            # 1006o A2: any other write failure (a full disk, a permission error) belongs to this
            # ticker: mark it incomplete and keep going, so later tickers are still harvested and
            # the INCOMPLETE summary is still printed.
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
    if incomplete:
        print("INCOMPLETE tickers (%d): %s" % (len(incomplete), ", ".join(incomplete)))
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
