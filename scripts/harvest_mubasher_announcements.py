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
stored. The date cutoff does not stop paging (981k): a run pages to isLast or
an empty page, subject to max_pages=400 (reaching it is INCOMPLETE and nothing
is stored). The newest-first order is checked and reported, see order_ok.

Session-date rule: NOT applied here. The store keeps the raw Mubasher
stamp; scripts/disclosure_counts.py owns the session rule (Mubasher time
read as Cairo local, UNVERIFIED).
"""
import argparse
import datetime as dt
import html.parser
import contextlib
import http.client
import json
import math
import ntpath
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import fcntl
except ImportError:          # non-POSIX: no per-ticker lock (981h H7)
    fcntl = None
try:
    import msvcrt            # 981ak ak-2: Windows byte-range locks are released by the OS at process exit
except ImportError:
    msvcrt = None

sys.dont_write_bytecode = True
MAX_PAUSE = 9223372036.0   # 981p-5: the largest timeout time.sleep accepts (threading.TIMEOUT_MAX)
BASE = "https://english.mubasher.info/api/v1/tadawuly"
UA = "Mozilla/5.0 (X11; Linux x86_64) Chrome/120"
ALIASES = {"FAITA": "FAIT"}          # listed under FAIT (Moos, relayed)
MON = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


class Malformed(OSError):
    """981f G1/G2: a decoded API payload has the wrong shape. An OSError so
    the existing failed-ticker path (INCOMPLETE, exit 3, re-run resumes)
    handles it."""


class Fatal(Exception):
    """Auth/route failure: stop the run, never retry."""


def parse_date(s):
    """'DD-Mon-YYYY HH:MM' -> datetime, or None."""
    try:
        d, m, rest = s.strip().split("-", 2)
        y, hm = rest.split(" ")
        if len(y) != 4 or not all(c in "0123456789" for c in y):
            # 981t t-1: the year has exactly four digits ("202" is not 0202).
            # 981v v-2: ASCII digits only: int() accepts "2_23" (underscore) and
            # non-ASCII digits, which would become a wrong year.
            raise ValueError("year is not four ASCII digits")
        hh, mm = hm.split(":")
        return dt.datetime(int(y), MON[m], int(d), int(hh), int(mm))
    except (ValueError, KeyError, AttributeError, OverflowError):
        # 981g H1: an oversized year (or day/hour) raises OverflowError from
        # datetime(); it is an undated record like any other bad stamp.
        return None


class Throttle:
    """981g H2: ONE delay between consecutive requests, shared by lookups,
    page requests and ticker transitions (including after a terminal page).
    wait() sleeps `pause` before every request except the first one this
    object sees; pause <= 0 disables the delay."""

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


def _text_ok(v):
    """981j I3: False when a string (or any string nested in a list/dict) has
    an unpaired surrogate, which cannot be encoded as UTF-8. 981af af-1: a value nested past
    the interpreter's recursion limit is unusable (it could not be written back either), so it
    is False, not an exception that aborts the batch."""
    try:
        return _text_ok_rec(v)
    except RecursionError:
        return False


def _text_ok_rec(v):
    if isinstance(v, str):
        try:
            v.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return True
    if isinstance(v, (list, tuple)):
        return all(_text_ok_rec(x) for x in v)
    if isinstance(v, dict):
        return all(_text_ok_rec(k) and _text_ok_rec(x) for k, x in v.items())
    return True


def _pick_date(item):
    """981r r-2: the primary date, or dateTime when the primary is absent,
    empty or whitespace-only. The selected text is kept as it came."""
    for k in ("date", "dateTime"):
        v = item.get(k)
        if v and v.strip():
            return v
    return ""


def to_row(item):
    """API item -> store row, or None without an id."""
    if not isinstance(item, dict):
        raise Malformed("announcement item is %s, not an object"
                        % type(item).__name__)
    iid = item.get("id")
    if iid is None or (isinstance(iid, str) and iid == ""):
        return None
    # 981i H2: the id is validated the way load_existing validates it, before
    # any string conversion, so a stored row is always a row --table counts.
    if not _valid_id(iid):
        raise Malformed("announcement id %r is not a number or a nonblank string"
                        % (iid,))
    # 981f G1: validate the consumed field types before using them.
    for k in ("headline", "description", "date", "dateTime"):
        v = item.get(k)
        if v is not None and not isinstance(v, str):
            raise Malformed("announcement %s: field %s is %s, not text"
                            % (iid, k, type(v).__name__))
    text, links = html_to_text(item.get("description"))
    row = {"id": str(iid), "headline": (item.get("headline") or "").strip(),
           "date": _pick_date(item),
           "text": text, "attachments": links}
    # 981j I3: invalid Unicode is refused here, before any state is touched.
    if not _text_ok(row) or not _text_ok(item.get("dateTime")):
        raise Malformed("announcement %s: invalid Unicode (unpaired surrogate)"
                        % (row["id"].encode("ascii", "backslashreplace").decode("ascii"),))
    return row


class HttpsOnlyRedirect(urllib.request.HTTPRedirectHandler):
    """981h H2: a redirect target must be https too (the initial URL check
    alone let a 3xx to http:// be followed)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise Fatal("redirect to non-https refused: %s" % newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(HttpsOnlyRedirect)


def http_get(url, timeout=30, retries=3, sleep=time.sleep, pause=0):
    """981h H3: between attempts sleep max(backoff, pause), so --pause also
    spaces retries; with pause 0 the sleep is the plain backoff."""
    if not url.startswith("https://"):
        raise Fatal("https required: %s" % url)
    last = None
    for a in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with _OPENER.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                # 981z z-1: 401/403/404 stop the whole run (Fatal), never retried.
                raise Fatal("HTTP %d for %s" % (e.code, url))
            if 400 <= e.code < 500:
                # 981z z-1: any other 4xx (400, 410, 429 ...) is a permanent failure of this
                # request: no retry, no backoff. It is an OSError, so it fails only this ticker
                # (the per-ticker path), the batch continues and the table is still written.
                # 5xx and network failures keep retrying. Which codes are Fatal follows the
                # README; treating every other 4xx as non-retryable is my choice.
                raise OSError("HTTP %d for %s (permanent client error, not retried)" % (e.code, url))
            last = e
        except (urllib.error.URLError, OSError, ValueError,
                http.client.HTTPException, RecursionError) as e:
            # 981ah ah-4: http.client.HTTPException (BadStatusLine, RemoteDisconnected, IncompleteRead
            # ...) is a transport failure: retried, then this ticker fails, not the batch. HTTPError
            # (a URLError) keeps its own branch above, so 401/403/404 still stop the batch.
            # 981ag ag-1: a body nested past the decoder's depth limit is a decode failure like
            # any other (retried, then the OSError below fails this ticker, not the batch)
            last = e
        if a < retries - 1:   # 981l F5: no sleep after the final failed attempt
            sleep(max(2 ** a * 2, pause or 0))
    raise OSError("giving up on %s: %s" % (url, last))


def lookup_cid(sym, base, get):
    q = urllib.parse.urlencode({"query": ALIASES.get(sym, sym), "tab": "ALL"})
    d = get("%s/search/global?%s" % (base, q))
    # 981f G1: decoded JSON types are checked before any field access. A
    # valid empty companies/items collection still means "no company".
    if not isinstance(d, dict) or not isinstance(d.get("data"), dict):
        raise Malformed("search response has no data object")
    comp = d["data"].get("companies")
    if comp is None:
        comp = {}
    if not isinstance(comp, dict):
        raise Malformed("search companies is %s, not an object"
                        % type(comp).__name__)
    items = comp.get("items")
    if items is None:
        items = []
    if not isinstance(items, list) or not all(isinstance(i, dict)
                                              for i in items):
        raise Malformed("search items is not a list of objects")
    want = ALIASES.get(sym, sym)
    hits = [i for i in items if i.get("symbol") == want
            and i.get("market") == "CASE"]
    if not hits:
        return None
    # 981h H4: a matching CASE result must carry a usable id; a missing or
    # wrong-typed one is a malformed payload (failed ticker), not a KeyError.
    cid = hits[0].get("id")
    if isinstance(cid, bool) or not (isinstance(cid, int)
                                     or (isinstance(cid, str) and cid.strip()
                                         and _text_ok(cid))):
        raise Malformed("search match for %s has no valid id" % want)
    return cid


def harvest_ticker(sym, base, since, get, sleep=None, pause=0.5,
                   size=100, max_pages=400, throttle=None):
    """-> (rows by id, meta). Pages newest first until isLast or an empty page
    (981k: the date cutoff does not stop paging). 981g H2: every
    request (the lookup and each page) goes through one Throttle; the caller
    passes a shared one so the delay also spans ticker transitions."""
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
        # 981l F6: the id is one path segment: quote() it with no safe characters,
        # so "/", "?" or "#" in an id cannot change the route or start a query.
        resp = get("%s/companyProfiles/%s/announcements?size=%d&page=%d"
                   % (base, urllib.parse.quote(str(cid), safe=""), size, p))
        # 981f G2: the page counts as retrieved only with the expected
        # envelope: a data object holding a content list. An explicit
        # content: [] is a valid empty page.
        if (not isinstance(resp, dict) or not isinstance(resp.get("data"), dict)
                or not isinstance(resp["data"].get("content"), list)):
            raise Malformed("announcements page %d: no data.content list" % p)
        d = resp["data"]
        content = d["content"]
        # 981h H5: isLast, when present, must be a JSON boolean ("false" is
        # a truthy string and would end paging early).
        if "isLast" in d and not isinstance(d["isLast"], bool):
            raise Malformed("announcements page %d: isLast is %s, not a boolean"
                            % (p, type(d["isLast"]).__name__))
        # 981l F7: totalElements, when present, must be a JSON integer (it is
        # stored in the state and printed after the marker is published).
        if "totalElements" in d and (isinstance(d["totalElements"], bool)
                                     or not isinstance(d["totalElements"], int)):
            raise Malformed("announcements page %d: totalElements is %s, not an integer"
                            % (p, type(d["totalElements"]).__name__))
        meta["pages_read"] += 1
        meta["total_elements"] = d.get("totalElements", meta["total_elements"])
        if not content:
            meta["stopped"] = "empty page"
            break
        stamps = []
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
            # 981p-2: no pre-merge cutoff test. A corrected announcement that
            # moved before --since must reach the merge so it replaces (and
            # then, through the post-merge filter in _store_locked, removes)
            # the stale archived copy.
            rows[r["id"]] = r
        if stamps:
            if prev_min is not None and max(stamps) > prev_min:
                meta["order_ok"] = False
            prev_min = min(stamps)
        # 981k K1 (I2): the date cutoff never ends paging. order_ok only covers
        # the pages already read, and no sourced ordering guarantee for the
        # endpoint exists, so a newer item can first appear any number of pages
        # after the first old one. Paging runs to isLast or an empty page (or
        # max_pages, which is incomplete); rows older than --since are dropped.
        if d.get("isLast"):
            meta["stopped"] = "isLast"
            break
    else:
        meta["stopped"] = "max_pages"
    return rows, meta


# 981p-8: only a stop that ends the CURRENT paging rule is a completed
# harvest: isLast or an empty page. An old-rule marker ("reached before
# --since", when paging ended at the cutoff) and max_pages are not.
DONE_STOPS = ("isLast", "empty page")
LEGACY_STOP = "reached before --since"     # 981ac ac-2: stop reason of old unordered archives
_NO_BASE = object()


def _stored_base(st):
    """981p-4: the source a stored record names. A present null means the
    default source (as store() resolves it); a missing key matches nothing."""
    if "base" not in st:
        return _NO_BASE
    return BASE if st["base"] is None else st["base"]


# 981ae ae-1: Windows cannot open a directory with os.open, so the directory fsync is POSIX only.
# File fsync and atomic os.replace stay on every platform; on Windows the rename itself is not
# followed by a directory sync, so a power loss can lose the most recent rename (documented in the
# README durability note). POSIX behaviour is unchanged.
_DIR_FSYNC = os.name != "nt"


def _sync_directory(path):
    if not _DIR_FSYNC:
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_dir(path):
    _sync_directory(path)


def _makedirs_synced(path):
    """981af af-2: os.makedirs(path, exist_ok=True), then sync the PARENT directory of every
    directory this call newly created (file and directory syncs inside a new directory do not
    persist the entry that names it). Same platform policy as _sync_directory (no-op where
    directories cannot be synced). An existing directory is left alone."""
    missing, p = [], os.path.abspath(path)
    while not os.path.isdir(p):
        missing.append(p)
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    os.makedirs(path, exist_ok=True)
    synced = set()
    for q in reversed(missing):
        _sync_directory(os.path.dirname(q))
        synced.add(os.path.dirname(q))
    # 981ah ah-5: ALWAYS sync the parent of `path`, also when `path` already exists. If an earlier
    # call created it and its parent sync failed, a retry finds nothing missing; without this the
    # entry that names `path` is never persisted although later writes report success. Residual
    # (stated, mine): ancestors above the parent that an earlier failed call created are not
    # re-synced; only the directory's own parent is.
    par = os.path.dirname(os.path.abspath(path))
    if par not in synced:
        _sync_directory(par)


def write_atomic(path, text):
    # 981i H3: a unique staging file in the destination directory (two runs
    # on one path no longer share a name); removed again on any failure.
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=os.path.basename(path) + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    _fsync_dir(os.path.dirname(path) or ".")


def _valid_id(v):
    return not isinstance(v, bool) and (isinstance(v, int)
                                        or (isinstance(v, str) and v.strip() != ""))


def load_existing(path, rejected=None, require=False):
    """Archive rows by id. 981h H6: a row is kept only with a valid id (int
    or non-empty string, stored as a string) and a date that is absent or a
    string; an absent date is an undated row, kept. Every other line is
    skipped and its reason appended to `rejected` when a list is given.
    981ak ak-3: with require=True the archive MUST be opened: a missing file raises
    FileNotFoundError (the count path then reports it as missing), so an empty result always means
    "opened, no usable rows". The default keeps the optional-file behaviour of the merge path
    (a missing file is an empty archive).
"""
    out = {}
    if require or os.path.exists(path):
        with open(path, "rb") as f:
            for n, raw in enumerate(f, 1):
                try:
                    r = json.loads(raw.decode("utf-8"))
                except RecursionError:
                    # 981af af-1: a line nested past the decoder's limit is unusable, not fatal
                    if rejected is not None:
                        rejected.append((n, "nested too deeply"))
                    continue
                except ValueError:
                    if rejected is not None and raw.strip():
                        rejected.append((n, "not JSON"))
                    continue
                if not isinstance(r, dict):
                    if rejected is not None:
                        rejected.append((n, "not an object"))
                    continue
                if not _valid_id(r.get("id")):
                    if rejected is not None:
                        rejected.append((n, "no valid id"))
                    continue
                if "date" in r and not isinstance(r["date"], str):
                    if rejected is not None:
                        rejected.append((n, "date is not a string"))
                    continue
                try:
                    text_ok = _text_ok_rec(r)
                except RecursionError:
                    # 981af af-1: decodable, but too deeply nested to validate or write back
                    if rejected is not None:
                        rejected.append((n, "nested too deeply"))
                    continue
                if not text_ok:
                    # 981j I3: an unpaired surrogate cannot be written back.
                    if rejected is not None:
                        rejected.append((n, "invalid Unicode"))
                    continue
                r = dict(r, id=str(r["id"]))
                out[r["id"]] = r
    return out


LOCK_WAIT_S = 120   # 981ad ad-1: how long the no-flock fallback waits for another writer

_HELD = threading.local()   # 981x x-4: the locks THIS thread holds


@contextlib.contextmanager
def ticker_lock(out_dir, sym):
    """981h H7: exclusive per-ticker lock (flock on _state/<sym>.lock,
    released when the process ends, so a crash leaves nothing stale). It
    serialises the archive-plus-state rewrite of two concurrent runs."""
    # 981x x-4: re-entrant inside one process (main() holds the lock across fetch and
    # store, and store() takes it again); flock on a second descriptor would deadlock.
    key = (os.path.realpath(out_dir), sym)
    held = _HELD.__dict__.setdefault("keys", set())
    if key in held:
        yield
        return
    if fcntl is None and msvcrt is not None:
        # 981ak ak-2: Windows. A byte-range lock (msvcrt.locking, non-blocking, polled until
        # LOCK_WAIT_S) on _state/<sym>.lock. The OS releases it when the process ends, so a crash
        # leaves a lock file that the next run locks again WITHOUT deleting anything (the file is
        # never removed). A live holder still ends in OSError after LOCK_WAIT_S (design choice, mine).
        _makedirs_synced(os.path.join(out_dir, "_state"))
        lpath = os.path.join(out_dir, "_state", sym + ".lock")
        wfd = os.open(lpath, os.O_RDWR | os.O_CREAT, 0o644)
        deadline = time.monotonic() + LOCK_WAIT_S
        try:
            while True:
                try:
                    os.lseek(wfd, 0, 0)
                    msvcrt.locking(wfd, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise OSError("another run holds the publication lock for %s (%s); not "
                                      "publishing." % (sym, lpath))
                    time.sleep(0.05)
        except BaseException:
            os.close(wfd)
            raise
        held.add(key)
        try:
            yield
        finally:
            held.discard(key)
            try:
                os.lseek(wfd, 0, 0)
                msvcrt.locking(wfd, msvcrt.LK_UNLCK, 1)
            except OSError as _e:
                _say("  %s: lock release warning (unlock): %s (lock file %s)" % (sym, _e, lpath))
            try:
                os.close(wfd)
            except OSError as _e:
                _say("  %s: lock release warning (close): %s (lock file %s)" % (sym, _e, lpath))
        return
    if fcntl is None:
        # 981ad ad-1: without flock the per-ticker publication is still serialised, by an
        # exclusively created lock file (O_CREAT|O_EXCL is atomic on every platform), never
        # silently unlocked. A writer that cannot take it within LOCK_WAIT_S raises OSError, so
        # its ticker is failed BEFORE publication. A crash leaves the file behind; the error
        # names it and it is removed by hand once no run is active (design choice, mine).
        _makedirs_synced(os.path.join(out_dir, "_state"))
        lpath = os.path.join(out_dir, "_state", sym + ".lock.excl")
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                xfd = os.open(lpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                break
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise OSError("another run holds the publication lock for %s (%s); not "
                                  "publishing. Remove the file if no run is active." % (sym, lpath))
                time.sleep(0.05)
        held.add(key)
        try:
            yield
        finally:
            held.discard(key)
            # 981ag ag-2: a failed release never raises into the batch (the publication it guarded
            # stays valid). It is logged with the lock path; the file is left, and the next run's
            # wait error names it.
            try:
                os.close(xfd)
            except OSError as _e:
                _say("  %s: lock release warning (close): %s (lock file %s)" % (sym, _e, lpath))
            try:
                os.remove(lpath)
            except FileNotFoundError:
                pass
            except OSError as _e:
                _say("  %s: lock release warning: could not remove %s: %s; remove it once no run is "
                     "active, the next run for this ticker waits on it" % (sym, lpath, _e))
        return
    _makedirs_synced(os.path.join(out_dir, "_state"))
    fd = os.open(os.path.join(out_dir, "_state", sym + ".lock"),
                 os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        held.add(key)
        yield
    finally:
        held.discard(key)
        try:
            os.close(fd)     # 981ag ag-2: closing the flock descriptor frees the lock; a failure is logged
        except OSError as _e:
            _say("  %s: lock release warning (close): %s" % (sym, _e))


@contextlib.contextmanager
def read_lock(out_dir, sym):
    """981j I5: shared lock for the read paths. It never creates a directory or
    a lock file and tolerates any failure to open or lock (a read-only _state,
    a missing lock file): the read then goes ahead UNLOCKED. 981l F8: that is
    not safe by itself, since a writer can create and take the lock after the
    reader's failed open, so a reader must not assume the lock held. count_row
    re-reads the state after the archive and reports a reason-only row when
    the publication changed (see _count_row_read)."""
    fd = None
    if fcntl is not None:
        try:
            fd = os.open(os.path.join(out_dir, "_state", sym + ".lock"), os.O_RDONLY)
            fcntl.flock(fd, fcntl.LOCK_SH)
        except OSError:
            if fd is not None:
                os.close(fd)
            fd = None
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)


class SourceMismatch(OSError):
    """981j I7: the stored archive belongs to another company id or source."""


_NO_BASE = object()   # 981v v-4: the committed state carries no `base` key


class Superseded(Exception):
    """981q q-2: a newer fetch already published for this ticker.
    981s s-2/s-5: `committed_since` is the --since of the COMMITTED newer result
    (its completion state), or None when only a source record (provenance
    written before the archive is replaced, not a completed publication) is
    newer."""
    def __init__(self, msg, committed_since=None, committed_base=_NO_BASE,
                 committed_cid=None, committed_stopped=None):
        super().__init__(msg)
        # 981ac ac-3: the committed marker's stop reason; only DONE_STOPS is a completed publication
        self.committed_stopped = committed_stopped
        self.committed_since = committed_since
        # 981v v-4: the committed result's source, so a success path can require
        # the same base and company id as this run (not only the same cutoff)
        self.committed_base = committed_base
        self.committed_cid = committed_cid


def _utf8_ok(s):
    """981s s-3: True when `s` encodes as UTF-8 (no unpaired surrogate)."""
    try:
        s.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


LOCK_STALE_S = 300   # 981af af-3: an exclusive-create lock file older than this with no live owner is stale


def _pid_alive_windows(pid, k32=None):
    """981ah ah-2: Windows liveness probe that cannot signal or terminate the owner (os.kill on
    Windows can fall through to TerminateProcess). OpenProcess with the query-only right, then
    GetExitCodeProcess: STILL_ACTIVE (259) means alive. True/False, or None when it cannot be
    answered (no ctypes, an access denied, any other failure): the caller then treats the owner
    as not provably dead. `k32` is injectable for tests."""
    try:
        if k32 is None:
            import ctypes
            k32 = ctypes.windll.kernel32
        import ctypes
        h = k32.OpenProcess(0x1000, False, int(pid))    # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            err = k32.GetLastError()
            return False if err == 87 else None          # ERROR_INVALID_PARAMETER: no such pid
        try:
            code = ctypes.c_ulong(0)
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return None
            return code.value == 259                      # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    except Exception:
        return None


def _pid_alive(pid):
    """True/False when the process `pid` on this host can be probed, None when it cannot be
    (no os.kill semantics, or the probe is not permitted to answer)."""
    if os.name == "nt":
        return _pid_alive_windows(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError, OverflowError, AttributeError):
        return None
    return True


def _lock_is_stale(lpath):
    """981af af-3: (stale, token). A lock file is stale when its recorded owner pid is not alive
    on this host, or when it is older than LOCK_STALE_S and its owner cannot be shown alive
    (no or unreadable pid, or no liveness probe). A live owner, or a young file, is never stale.
    `token` is the (mtime_ns, content) read, so the recovery can verify it is removing the
    same file it judged."""
    try:
        st = os.stat(lpath)
        with open(lpath, "rb") as f:
            body = f.read(64)
    except OSError:
        return False, None
    token = (st.st_mtime_ns, body)
    try:
        pid = int(body.decode("ascii", "replace").split()[0])
    except (ValueError, IndexError):
        pid = None
    alive = _pid_alive(pid) if pid is not None and pid > 0 else None
    if alive is False:
        return True, token
    if alive is True:
        return False, token
    return (time.time() - st.st_mtime) > LOCK_STALE_S, token


def _recover_stale_lock(lpath, token):
    """Remove a lock file judged stale; True when the lock entry is gone (removed here or already
    absent), False when it stands (a different lock, or it could not be removed).
    981ah ah-1: NO rename. The file is read again IMMEDIATELY before removal and removed only if
    its (mtime_ns, content) token is exactly the one judged stale and it is still judged stale;
    anything else (a newer lock, an unreadable file, a live owner) leaves the entry in place.
    Nothing is ever moved aside or put back, so a live lock cannot be displaced. Residual (stated,
    mine): a lock created between the re-read and the remove is removed; that window is the gap
    between two adjacent system calls and needs the stale lock to be replaced in exactly it."""
    try:
        st = os.stat(lpath)
        with open(lpath, "rb") as f:
            body = f.read(64)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if (st.st_mtime_ns, body) != token:
        return False
    if not _lock_is_stale(lpath)[0]:
        return False
    try:
        os.remove(lpath)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def _acquire_generation_lock(sdir):
    """981af af-3: take the global generation lock; returns the release function.
    With fcntl: an OS-held flock on _state/_generation.lock (a separate file that is never
    replaced), released by the OS when the owner exits, so a killed run leaves nothing stale; a
    live holder excludes for up to LOCK_WAIT_S, then OSError. Without fcntl: the exclusively
    created _generation.lock.excl (as 981ae), now recording the owner pid, with stale-lock
    recovery (dead owner, or age over LOCK_STALE_S with no live owner); a live holder still
    excludes and a held lock still ends in OSError after LOCK_WAIT_S."""
    deadline = time.monotonic() + LOCK_WAIT_S
    if fcntl is not None:
        gpath = os.path.join(sdir, "_generation.lock")
        gfd = os.open(gpath, os.O_RDWR | os.O_CREAT, 0o644)
        while True:
            try:
                fcntl.flock(gfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    os.close(gfd)
                    raise OSError("another run holds the generation lock (%s); not reserving a "
                                  "generation." % gpath)
                time.sleep(0.01)

        def _release_flock():
            os.close(gfd)       # closing the descriptor releases the flock
        return _release_flock
    lpath = os.path.join(sdir, "_generation.lock.excl")
    while True:
        try:
            lfd = os.open(lpath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            break
        except FileExistsError:
            stale, token = _lock_is_stale(lpath)
            if stale and _recover_stale_lock(lpath, token):
                continue        # the stale entry is gone: take the lock at once
            # 981ah ah-3: a stale lock that could not be removed (or a live holder) falls through
            # to the deadline and the back-off; recovery that makes no progress never spins.
            if time.monotonic() >= deadline:
                raise OSError("another run holds the generation lock (%s); not reserving a "
                              "generation." % lpath)
            time.sleep(0.01)
    try:
        os.write(lfd, ("%d\n" % os.getpid()).encode("ascii"))
    except OSError:
        pass

    def _release_excl():
        os.close(lfd)
        try:
            os.remove(lpath)
        except FileNotFoundError:
            pass
    return _release_excl


def next_generation(out_dir):
    """981s s-4: the fetch order number. A persisted counter incremented under
    an exclusive lock, so the order of fetch starts survives wall-clock resets
    (time.time_ns() does not). finished_at stays display metadata. Raises
    OSError when the counter cannot be read or written."""
    sdir = os.path.join(out_dir, "_state")
    _makedirs_synced(sdir)
    cpath = os.path.join(sdir, "_generation")
    # 981w w-1: the counter is replaced atomically (temp file in the same directory,
    # fsync, os.replace, fsync of the directory), so it always holds a COMPLETE old or
    # new value and never a half-written, decreased one. os.replace swaps the inode, so
    # the exclusive lock lives on a separate, never-replaced lock file.
    # 981ae ae-2: the read/increment/replace is serialised by an exclusively created lock file
    # (O_CREAT|O_EXCL, atomic on every platform), the same mechanism everywhere, not flock.
    release = _acquire_generation_lock(sdir)
    try:
        try:
            with open(cpath, "rb") as _cf:
                raw = _cf.read(64).decode("ascii", "replace").strip()
        except FileNotFoundError:
            raw = ""
        try:
            cur = int(raw) if raw else 0
        except ValueError:
            cur = 0
        # 981aa aa-1: the counter must never be BELOW a generation a marker already records.
        # With _generation missing, unreadable or restored older than the markers (a restored
        # _state/<sym>.json with fetch_started 20 against a counter of 0), the next number would
        # fall below that marker, _store_locked would call this run superseded, and a forced
        # refresh would drop its fetched rows and be reported as success. The floor is the
        # largest integer fetch_started in any _state/*.json (state or source record); the next
        # number is above it, so only a genuinely later reservation can supersede this one.
        for _fn in os.listdir(sdir):
            if not _fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(sdir, _fn), encoding="utf-8") as _mf:
                    _m = json.load(_mf)
            except (OSError, ValueError, RecursionError):
                # 981ad ad-2: a marker nested past the JSON depth limit raises RecursionError;
                # it is an invalid marker here (skipped), valid integer generations still set the floor.
                continue
            _mfs = _m.get("fetch_started") if isinstance(_m, dict) else None
            if isinstance(_mfs, int) and not isinstance(_mfs, bool) and _mfs > cur:
                cur = _mfs
        gen = cur + 1
        data = str(gen).encode("ascii")
        # 981ac ac-1 (CWE-59): the staging file is created EXCLUSIVELY (O_EXCL, which also never
        # follows a symlink at the final component; 981ad: O_NOFOLLOW was redundant and is removed) under a unique name, so a pre-planted
        # symlink or file in _state cannot make a truncating open modify a file outside _state.
        # An existing entry of that name is a collision: another name is tried, and after a few
        # collisions the run fails with OSError (the caller reports the ticker incomplete).
        tfd = tmp = None
        for _try in range(5):
            tmp = "%s.%s.tmp" % (cpath, os.urandom(6).hex())
            try:
                tfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                              0o644)
                break
            except FileExistsError:
                continue
        if tfd is None:
            raise OSError("cannot create an exclusive staging file for the generation counter in %s" % sdir)
        try:
            try:
                _n = 0
                while _n < len(data):
                    _n += os.write(tfd, data[_n:])
                os.fsync(tfd)
            finally:
                os.close(tfd)
            os.replace(tmp, cpath)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        # one platform-aware helper for every directory sync (981ae ae-1)
        _sync_directory(sdir)
    finally:
        release()
    return gen


def store(out_dir, sym, new_rows, meta, since, base=None, fetched_at=None):
    """981q q-2: `fetched_at` (981s s-4: the next_generation() number taken
    BEFORE the fetch started) orders publications. Under the ticker lock, a committed result whose fetch
    started later than this one makes this publication refuse (Superseded), so
    an older overlapping run cannot restore stale rows or a completion marker.
    None keeps the unordered behaviour."""
    with ticker_lock(out_dir, sym):
        return _store_locked(out_dir, sym, new_rows, meta, since, base, fetched_at)


def _id_sort_key(r):
    """981i H4: newest-first order key. Plain ASCII decimal ids sort
    numerically without int() (length of the zero-stripped digits, then the
    digits); every other id, such as "\u00b2" (isdigit is true, int() raises),
    is opaque and sorts below all decimal ids."""
    i = r["id"]
    if i.isascii() and i.isdecimal():
        z = i.lstrip("0")
        return (1, len(z), z)
    return (0, 0, "")


def _store_locked(out_dir, sym, new_rows, meta, since, base=None, fetched_at=None):
    if base is None:
        # 981o: None means the default source. It is resolved here so the
        # provenance records never carry a null that later reads as "unknown".
        base = BASE
    _makedirs_synced(os.path.join(out_dir, "_state"))
    path = os.path.join(out_dir, sym + ".jsonl")
    # 981j I7: rows of another company id or source are never merged into this
    # archive. The old state names the source it was built from; a legacy
    # state without a base only has its cid compared.
    # 981l F9: the provenance is not only the completion state (which 981b
    # removes before the archive is replaced): _state/<sym>.source.json names
    # the source of the archive and is never removed. With neither record
    # readable and an archive present, the archive's source is unknown and it
    # is not merged.
    state_file = os.path.join(out_dir, "_state", sym + ".json")
    source_file = os.path.join(out_dir, "_state", sym + ".source.json")
    known = False
    proven = False   # 981m 981-1: some readable record names the source (carries `base`)
    legacy_info = None   # 981y y-2: (cutoff, unordered?) of the archive on disk, from state or source
    _weak = False   # 981ad ad-3: legacy_info came from an incomplete non-LEGACY_STOP marker
    _ordered_done = False   # 981ae ae-4: a valid COMPLETED ORDERED marker (authoritative)
    for _pf in (state_file, source_file):
        try:
            with open(_pf, encoding="utf-8") as _f:
                _old = json.load(_f)
        except (OSError, ValueError, RecursionError):
            continue
        if not isinstance(_old, dict):
            continue
        known = True
        _fs = _old.get("fetch_started")
        if _pf == state_file:
            # 981aa aa-2: the cutoff must PARSE before the marker counts. An unparseable
            # `since` (ordered or not) must not set state_ok, or the source-record fallback
            # for the legacy cutoff is skipped and a later, narrower run could delete archived
            # rows. A valid marker (ordered or legacy) stays authoritative over the source record.
            _cut_ok = False
            if isinstance(_old.get("since"), str):
                try:
                    dt.datetime.strptime(_old["since"], "%Y-%m-%d")
                    _cut_ok = True
                except ValueError:
                    pass
            # 981ab ab-1: and only a COMPLETED marker (stopped in DONE_STOPS, the rule the skip check
            # uses). A max_pages marker is incomplete history: it must not lift the source record's
            # legacy narrowing guard.
            if (_cut_ok and not (isinstance(_fs, int) and not isinstance(_fs, bool))
                    and _old.get("stopped") not in DONE_STOPS):
                # 981ad ad-3: ANY unordered, not-completed stop reason (LEGACY_STOP, max_pages left by
                # an earlier version, or none) keeps its parseable cutoff; state_ok stays False.
                # 981ac ac-2: an UNORDERED archive stopped at "reached before --since" is not a
                # completed marker (state_ok stays False), but its cutoff is remembered, so a
                # same-cutoff refresh copies it to the source record and a failed refresh cannot
                # let a later, narrower --since delete the older rows.
                legacy_info = (_old["since"], True)
                _weak = _old.get("stopped") != LEGACY_STOP
            if _cut_ok and _old.get("stopped") in DONE_STOPS:
                legacy_info = (_old["since"], not (isinstance(_fs, int) and not isinstance(_fs, bool)))
                _ordered_done = isinstance(_fs, int) and not isinstance(_fs, bool)
        elif ((legacy_info is None or not _ordered_done) and isinstance(_old.get("archive_since"), str)):
            if legacy_info is None:
                legacy_info = (_old["archive_since"], bool(_old.get("archive_legacy")))
            else:
                # 981ad ad-3 with 981ab ab-1: an incomplete (max_pages) marker must not LIFT the
                # source record's narrowing guard, so the earlier of the two cutoffs stays
                try:
                    if dt.datetime.strptime(_old["archive_since"], "%Y-%m-%d") < dt.datetime.strptime(legacy_info[0], "%Y-%m-%d"):
                        # 981af af-4: the earlier cutoff is kept, but the refusal follows the STRICTEST
                        # applicable record: if either record says the archive is unordered (legacy),
                        # the retained tuple stays legacy, so a nonlegacy source record cannot lift the
                        # marker's legacy narrowing refusal (and it is what the source record persists).
                        legacy_info = (_old["archive_since"], bool(legacy_info[1] or _old.get("archive_legacy")))
                except ValueError:
                    pass
        if (fetched_at is not None and isinstance(_fs, int) and not isinstance(_fs, bool)
                and _fs > fetched_at):
            _is_state = _pf == state_file
            raise Superseded("a newer fetch of %s is already published" % sym,
                             committed_since=(_old.get("since") if _is_state
                                              and isinstance(_old.get("since"), str) else None),
                             committed_base=((BASE if _old.get("base") is None else _old.get("base"))
                                             if _is_state and "base" in _old else _NO_BASE),
                             committed_cid=(_old.get("cid") if _is_state else None),
                             committed_stopped=(_old.get("stopped") if _is_state else None))
        # 981ap-2: a state record with NO integer fetch_started (a legacy record) cannot order
        # this publication, so the ordering check above is skipped. An archive it describes
        # must not be narrowed by a publication whose --since is LATER than the recorded one
        # (the merge would drop every archived row dated before the new cutoff). That publication
        # is refused like a superseded one, carrying the recorded cutoff so main reports the
        # ticker incomplete. Same or earlier --since (an ordinary refresh) is allowed. Only an ordered
        # publication (fetched_at given) is checked; None keeps the unordered behaviour.
        if (_pf == state_file and fetched_at is not None and os.path.exists(path)
                and not (isinstance(_fs, int) and not isinstance(_fs, bool))
                and isinstance(_old.get("since"), str)):
            try:
                _rec_since = dt.datetime.strptime(_old["since"], "%Y-%m-%d")
            except ValueError:
                _rec_since = None
            if _rec_since is not None and since > _rec_since:
                raise Superseded("the stored archive for %s has no ordering value (legacy state) and "
                                 "this publication would narrow it from %s to %s"
                                 % (sym, _old["since"], since.strftime("%Y-%m-%d")),
                                 committed_since=_old["since"],
                                 committed_base=((BASE if _old.get("base") is None else _old.get("base"))
                                                 if "base" in _old else _NO_BASE),
                                 committed_cid=_old.get("cid"))
        # 981y y-2: a forced same-cutoff refresh removes the state marker before the archive is
        # replaced. If that replacement fails, the legacy cutoff would be gone. The source record
        # therefore carries the last published cutoff and whether it was unordered (legacy); with
        # the state marker gone, the same no-narrowing rule is applied from it. A successful
        # ordered publication rewrites the record with archive_legacy false.
        if (_pf == source_file and fetched_at is not None and os.path.exists(path)
                and legacy_info is not None and legacy_info[1]):
            try:
                _rs = dt.datetime.strptime(legacy_info[0], "%Y-%m-%d")
            except ValueError:
                _rs = None
            if _rs is not None and since > _rs:
                raise Superseded("the stored archive for %s still has only a legacy (unordered) "
                                 "cutoff %s and this publication would narrow it to %s"
                                 % (sym, legacy_info[0], since.strftime("%Y-%m-%d")),
                                 committed_since=legacy_info[0],
                                 committed_base=((BASE if _old.get("base") is None else _old.get("base"))
                                                 if "base" in _old else _NO_BASE),
                                 committed_cid=_old.get("cid"))
        # 981o: a stored null base (written by an earlier store(base=None)) means
        # the default source; a record with no `base` key at all stays legacy.
        _ob = (BASE if _old.get("base") is None else _old.get("base")) if "base" in _old else None
        # 981p-3: with no archive there is nothing to protect from a merge, so a
        # source record left by a failed archive write must not refuse a rerun
        # for another cid or base (the legacy check below has the same gate).
        if os.path.exists(path) and (
                (_old.get("cid") is not None and str(_old.get("cid")) != str(meta.get("cid")))
                or (_ob is not None and _ob != base)):
            raise SourceMismatch(
                "stored archive for %s is from cid %s / source %s, not cid %s / %s; "
                "use a fresh --out" % (sym, _old.get("cid"), _old.get("base"),
                                       meta.get("cid"), base))
        # 981ab ab-2: provenance needs a usable company id as well as the base. A record with the
        # right base and no cid proves nothing; conflicting cids were refused above.
        if ("base" in _old and _old.get("cid") not in (None, "")
                and str(_old.get("cid")) == str(meta.get("cid"))):   # store() always writes the key (null = the default source)
            proven = True
    if known and not proven and os.path.exists(path):
        # 981n N3: the refusal protects an EXISTING archive of unprovable
        # origin. A stale base-less marker with no archive has nothing to merge
        # into, so the fresh harvest replaces it and writes a proven record.
        # 981m 981-1: only legacy records (none carries a `base` key) were
        # found. They can prove the cid at most, and a run for another --base
        # can resolve to the same cid, so the source is unproven and the
        # archive is not merged. Records that carry a base keep the comparison
        # above unchanged. Recovery from an earlier accidental merge needs a
        # fresh --out.
        raise SourceMismatch(
            "stored archive for %s has only legacy records with no source (base), so it "
            "cannot be shown to match source %s and is not merged; use a fresh --out"
            % (sym, base))
    if not known and os.path.exists(path):
        raise SourceMismatch(
            "stored archive for %s has no readable state or source record, so its source "
            "is unknown and it is not merged; use a fresh --out or remove the archive" % sym)
    rejected = []
    merged = load_existing(path, rejected)
    merged.update(new_rows)
    # 981 F3: state records `since`, so the stored rows must honour it: rows
    # dated before it are dropped, rows exactly on it stay. A row with no
    # parseable date cannot be placed and is kept.
    merged = {k: r for k, r in merged.items()
              if (parse_date(r.get("date")) or since) >= since}
    ordered = sorted(merged.values(), key=_id_sort_key, reverse=True)
    state_path = os.path.join(out_dir, "_state", sym + ".json")
    # 981j I3: serialise (and prove encodable) BEFORE the old state is removed,
    # so an unencodable row cannot leave an archive without its marker.
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ordered)
    body.encode("utf-8")
    # 981b: the old completion state is removed (and the removal made
    # durable) BEFORE the archive is replaced. If the state write below
    # fails, no state survives, so a later run with the old --since cannot
    # skip a ticker whose archive was already narrowed. An unremovable old
    # state raises before the archive is touched.
    # 981r r-3: the source record is written BEFORE the marker is removed, so
    # at every interruption point at least one provenance record survives (a
    # failed source write leaves the marker and the archive untouched).
    _src = {"cid": meta.get("cid"), "base": base, "symbol": sym, "fetch_started": fetched_at}
    if legacy_info is not None and os.path.exists(path):
        _src["archive_since"], _src["archive_legacy"] = legacy_info[0], legacy_info[1]
    write_atomic(source_file, json.dumps(_src, indent=1))
    try:
        os.remove(state_path)
    except FileNotFoundError:
        pass
    _fsync_dir(os.path.dirname(state_path))
    # 981m 981-2: the source record is persisted BEFORE the archive is replaced
    # (kept for good, 981l F9). If the archive write then fails, the recorded
    # source stays, so a same-source retry proceeds instead of raising
    # SourceMismatch on an archive with no provenance.
    write_atomic(path, body)
    st = dict(meta, rows=len(ordered), since=since.strftime("%Y-%m-%d"), base=base,
              archive_rejected=len(rejected), fetch_started=fetched_at,
              finished_at=dt.datetime.now(dt.timezone.utc).isoformat())
    try:
        write_atomic(state_path, json.dumps(st, indent=1))
    except OSError:
        # 981h H8: write_atomic renames before it syncs the directory, so a
        # failure after the rename leaves the new state visible while the
        # caller reports the ticker incomplete. Remove it so a rerun cannot
        # skip the ticker.
        try:
            os.remove(state_path)
        except FileNotFoundError:
            pass
        raise
    if fetched_at is not None and (os.path.exists(source_file)):
        # 981y y-2: the ordered publication succeeded; the source record no longer carries a
        # legacy restriction (best effort: a stale legacy note is ignored while a state exists).
        try:
            _src2 = {k: v for k, v in _src.items() if k not in ("archive_since", "archive_legacy")}
            write_atomic(source_file, json.dumps(_src2, indent=1))
        except OSError:
            pass
    return ordered, st


def year_counts(rows):
    c = {}
    for r in rows:
        t = parse_date(r.get("date"))     # 981h H6: absent date = undated
        if t is not None:
            c[t.year] = c.get(t.year, 0) + 1
    return dict(sorted(c.items()))


TABLE_COLS = ["ticker", "lookup_symbol", "cid", "api_total", "rows_since_2022",
              "n_2022", "n_2023", "pages_read", "order_ok", "undated",
              "stop_reason"]


def count_row(out_dir, sym, failed=None, since=None, base=None):
    """One count-table row from the stored state and JSONL, or a row with
    only the reason when the ticker was not stored (never a zero).
    981h H11: a ticker in `failed` (sym -> reason, this run) gets a
    reason-only row even when an older state exists."""
    if failed and sym in failed:
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "failed this run: %s" % failed[sym]}
    # 981i H5 / 981l F8: state and archive are read under the shared lock when
    # one can be taken, and in every case the state is re-read after the
    # archive: a changed state means two publications, so the row carries the
    # reason only. No directory, no lock (a read must not create one).
    if not os.path.isdir(out_dir):
        # 981j I4: no directory, nothing stored: the absent result, no read.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "not stored (no CASE id or run failed)"}
    # 981j I5: the shared read lock tolerates a read-only _state.
    with read_lock(out_dir, sym):
        return _count_row_read(out_dir, sym, since, base)


def _count_row_read(out_dir, sym, since=None, base=None):
    sp = os.path.join(out_dir, "_state", sym + ".json")
    if not os.path.exists(sp):
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "not stored (no CASE id or run failed)"}
    # 981f G3: an unreadable or non-object state gives a reason-only row.
    try:
        with open(sp, "rb") as f:
            raw_state = f.read()
        st = json.loads(raw_state.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "state unreadable: %s" % e}
    if not isinstance(st, dict):
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "state unreadable: not an object"}
    if since is not None and st.get("since") != since:
        # 981p-6: the archive was produced for another cutoff (a concurrent
        # run with a different --since): its counts are not this run's.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "_since_mismatch": True,   # 981x x-5: the status of THIS read, used by write_table
                "stop_reason": "stored since %s differs from this run's %s (not counted)"
                               % (st.get("since") if (isinstance(st.get("since"), str)
                                                      and _utf8_ok(st.get("since")))
                                  else ascii(st.get("since")), since)}
    if base is not None and _stored_base(st) != base:
        # 981ae ae-5: the requested source differs from the one the stored publication was built
        # from (or the record names none): its counts are not this run's. A reason-only row, no
        # "cid", so write_table's unpublished check marks the ticker incomplete.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "stored source differs from this run's source (not counted)"}
    if st.get("stopped") not in DONE_STOPS:
        # 981ab ab-4: a marker that did not finish (max_pages, or no stop reason) is not a completed
        # run: no counts, a reason-only row so write_table marks the ticker incomplete.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "state is not a completed run (stopped=%s; not counted)" % ascii(st.get("stopped"))}
    ap_ = os.path.join(out_dir, sym + ".jsonl")
    if not os.path.isfile(ap_):     # 981ab ab-5: a regular file only
        # 981h H10: a missing archive is not an empty one: no counts.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "archive missing (state present)"}
    try:
        _rej = []
        _loaded = load_existing(ap_, _rej, require=True)   # 981ak ak-3: the archive must be opened
        rows = _loaded.values()
    except FileNotFoundError:
        rows = None
    if rows is None:
        # 981ag ag-3 / 981ak ak-3: the archive was moved aside after the isfile() check: missing data is
        # reported as missing (a reason-only row, so the ticker is incomplete), never as zero counts. The
        # open itself is the evidence (a file moved away and restored before a later exists() recheck no
        # longer reads as opened-empty); an archive that opens and is zero bytes still reports zero.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "archive missing (disappeared before the read)"}
    # 981aj aj-2: a completed marker records the published row count. When the rows decoded from the
    # archive do not match it (a damaged line was dropped), the archive cannot substantiate the count:
    # a reason-only row, never zero or short counts under the original CID and stop reason. An
    # archive read as empty that the marker also records as empty keeps its zero counts.
    _mrows = st.get("rows")
    _mrows_int = isinstance(_mrows, int) and not isinstance(_mrows, bool)
    if not _mrows_int and _rej:
        # 981ak ak-4: a legacy or hand-restored marker with no integer row count cannot substantiate an
        # archive that had a rejected line (the only line may be the malformed one, leaving no decoded
        # rows): a reason-only row, never numeric zeros under the marker's cid. A clean archive with no
        # rejected lines keeps its numeric counts.
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "archive has rejected lines and the marker records no row count "
                               "(rejected lines=%d; not counted)" % len(_rej)}
    if _mrows_int and _mrows != len(_loaded):
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "archive does not match the marker (marker rows=%d, decoded rows=%d,"
                               " rejected lines=%d; not counted)" % (_mrows, len(_loaded), len(_rej))}
    # 981l F8: the state must be byte-identical after the archive read.
    try:
        with open(sp, "rb") as f:
            same = f.read() == raw_state
    except OSError:
        same = False
    if not same:
        return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                "stop_reason": "state changed during read (a run was publishing)"}
    # 981q q-3: the reported fields are validated as saved state: a value that
    # cannot be written as UTF-8 (an escaped unpaired surrogate) gives a
    # reason-only row so it cannot break the table write for every ticker.
    for _k in ("cid", "total_elements", "pages_read", "order_ok", "undated", "stopped"):
        try:
            str(st.get(_k)).encode("utf-8")
        except UnicodeEncodeError:
            return {"ticker": sym, "lookup_symbol": ALIASES.get(sym, sym),
                    "stop_reason": "state metadata invalid: %s is not valid text" % _k}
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


def tsv_cell(v):
    """981i H6: a cell value with the backslash, tab, newline and carriage
    return escaped as backslash-backslash, backslash-t, backslash-n and backslash-r, so no value can shift a column or
    split a row. Plain numbers and the blank for None are unchanged."""
    if v is None:
        return ""
    return (str(v).replace("\\", "\\\\").replace("\t", "\\t")
            .replace("\n", "\\n").replace("\r", "\\r"))


def table_path_conflict(out_dir, syms, table):
    """981q q-4: a reason string when the report path would overwrite harvest
    data (a ticker archive, state, provenance or lock file, or anything in
    _state or a .jsonl directly in --out), else None. Paths are resolved."""
    rt = os.path.realpath(table)
    ro = os.path.realpath(out_dir)
    # 981t t-2: a symlinked _state directory is resolved too, so the protected
    # path is where the harvest files really live.
    rs = os.path.realpath(os.path.join(ro, "_state"))
    # 981aa aa-3: ANY descendant of the resolved _state directory is protected, not only its
    # immediate children (<out>/_state/ADIB.json/report.tsv would make ADIB.json a directory).
    if rt == rs or rt.startswith(rs.rstrip(os.sep) + os.sep):
        return "inside the harvest state directory %s" % rs
    # 981ac ac-4: the consumer (disclosure_counts.load_counts) lowercases the extension, so the
    # archive namespace is matched case-insensitively here.
    if os.path.dirname(rt) == ro and rt.lower().endswith(".jsonl"):
        return "a .jsonl file directly in --out (ticker archive namespace)"
    # 981z z-3: the FIRST component under --out ending in .jsonl is archive namespace, whether the
    # report is that component or sits anywhere below it (main() would create it as a directory,
    # blocking that ticker's later archive even when the ticker is not in this run).
    try:
        _rel = os.path.relpath(rt, ro)
    except ValueError:
        # 981ae ae-6: another Windows drive has no relative path. It is outside the archive
        # namespace; the resolved-alias checks below still run (a symlink may point at a harvest file).
        _rel = os.curdir
    if _rel != os.curdir and not _rel.startswith(os.pardir + os.sep) and _rel != os.pardir:
        if _rel.split(os.sep)[0].lower().endswith(".jsonl"):
            return "under a .jsonl path directly in --out (ticker archive namespace)"
    # 981ab ab-3: tickers outside this run are protected too. An existing archive or state entry
    # of ANY ticker (ADIB.jsonl may be a symlink to a file outside --out) is a harvest file the
    # report must not replace, so its resolved location is compared as well.
    _paths = []
    for s in syms:
        _paths.extend((os.path.join(ro, s + ".jsonl"),
                       os.path.join(rs, s + ".json"), os.path.join(rs, s + ".source.json"),
                       os.path.join(rs, s + ".lock")))
    for _dir, _suffixes in ((ro, (".jsonl",)), (rs, (".json", ".lock"))):
        try:
            _names = sorted(os.listdir(_dir))
        except OSError:
            _names = []
        for _n in _names:
            if _n.lower().endswith(_suffixes):
                _paths.append(os.path.join(_dir, _n))
    if True:
        for p in _paths:
            # 981x x-2: the protected FILE itself may be a symlink (POUL.jsonl -> elsewhere):
            # a report destination that resolves to where it really lives collides too.
            if rt == p or rt == os.path.realpath(p):
                return "the harvest file %s" % p
            # 981y y-3: a report path BELOW a reserved file (POUL.jsonl/report.tsv) would make
            # main() create that file as a directory and block the archive afterwards.
            for _q in (p, os.path.realpath(p)):
                if rt.startswith(_q.rstrip(os.sep) + os.sep):
                    return "below the harvest file %s (it would become a directory)" % p
    return None


def write_table(out_dir, syms, path, failed=None, since=None, unpublished=None, base=None):
    """Writes the report and returns the tickers whose row was reason-only because the stored
    archive is for another cutoff (981x x-5: that status comes from the same read that built
    the row, so a ticker this run stored and another run replaced is caught as well)."""
    lines = ["\t".join(TABLE_COLS)]
    mismatched = []
    for sym in syms:
        r = count_row(out_dir, sym, failed, since, base)
        if r.get("_since_mismatch"):
            mismatched.append(sym)
        elif ("cid" not in r and unpublished is not None
              and not (failed and sym in failed)):
            # 981y y-4: a ticker this run did not mark failed (it was stored or skipped as done)
            # whose report read finds no valid publication (state missing or unreadable, archive
            # missing, state changed during the read, invalid metadata) is not complete.
            unpublished[sym] = r.get("stop_reason")
        lines.append("\t".join(tsv_cell(r.get(c)) for c in TABLE_COLS))
    write_atomic(path, "\n".join(lines) + "\n")
    _say("\n".join(lines))   # 981aa aa-4: console copy only; the file keeps its exact UTF-8
    return mismatched


def _old_marker(out_dir, sym, since_str, base=None):
    """981i H8: True when a state for this ticker, matching `since_str`, is
    present with its archive and would make a plain run skip it."""
    try:
        with open(os.path.join(out_dir, "_state", sym + ".json"),
                  encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError, RecursionError):
        return False
    return (isinstance(st, dict) and st.get("since") == since_str
            and _stored_base(st) == (BASE if base is None else base)
            and st.get("stopped") in DONE_STOPS
            and os.path.isfile(os.path.join(out_dir, sym + ".jsonl")))


def _skip_decision(a, sym, sp):
    """True when a plain run skips `sym`. Caller holds the ticker lock."""
    if not os.path.exists(sp):
        return False
    try:
        with open(sp, encoding="utf-8") as _f:
            _st = json.load(_f)
    except (ValueError, RecursionError):
        return False

    def _matches(st):
        return (isinstance(st, dict) and st.get("since") == a.since
                and _stored_base(st) == a.base
                and st.get("stopped") in DONE_STOPS)
    # 981 F2: a state that stopped at max_pages is incomplete history and
    # never counts as done. 981f G4: a non-object state is corrupt and is
    # re-harvested. 981j I7: the state must name the same source.
    if _matches(_st):
        # 981h H10: skip only with the archive present; a state whose archive
        # is gone is stale and re-harvested.
        if os.path.isfile(os.path.join(a.out, sym + ".jsonl")):     # 981ab ab-5
            # 981m 981-3: recheck. The state is read again AFTER the archive
            # check, and the skip stands only if it still matches the
            # requested cutoff and source (a run may have published between
            # the two reads when the lock is absent). No lock is required.
            try:
                with open(sp, encoding="utf-8") as _f2:
                    _st2 = json.load(_f2)
            except (OSError, ValueError, RecursionError):
                _st2 = None
            if not _matches(_st2):
                _say("  %s: state changed during the skip check; re-harvesting" % sym)
                return False
            _say("  %s: skipped (state exists for this --since)" % sym)
            return True
        _say("  %s: state exists but archive is missing; re-harvesting" % sym)
    return False


def _say(line):
    """981l F7: a status line never raises after the marker is published; text
    that cannot be encoded (an unpaired surrogate) is printed escaped."""
    try:
        print(line)
    except UnicodeEncodeError:
        print(line.encode("ascii", "backslashreplace").decode("ascii"))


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
    # 981p-5: --pause goes to time.sleep: it must be finite and within the
    # range sleep accepts (zero stays valid and disables the spacing).
    if not (math.isfinite(a.pause) and a.pause <= MAX_PAUSE):
        ap.error("--pause must be a finite number of seconds no larger than %g: %r"
                 % (MAX_PAUSE, a.pause))
    if a.tickers_json:
        with open(a.tickers_json, encoding="utf-8") as f:
            # 981i H7: .CA is stripped only as a suffix (AAA.CAX stays)
            try:
                _doc = json.load(f)
            except (ValueError, RecursionError) as _e:
                ap.error("--tickers-json is not readable JSON: %s" % type(_e).__name__)
        # 981v v-5: validate the decoded structure before normalising
        if not isinstance(_doc, dict) or not isinstance(_doc.get("rows"), list):
            ap.error("--tickers-json must hold an object with a 'rows' list")
        for _i, _r in enumerate(_doc["rows"]):
            if not isinstance(_r, dict) or not isinstance(_r.get("ticker"), str):
                ap.error("--tickers-json rows[%d] must be an object with a string 'ticker': %r"
                         % (_i, _r))
        syms = [(t[:-3] if t.endswith(".CA") else t)
                for t in (r["ticker"].upper() for r in _doc["rows"])]
    elif not a.tickers:
        ap.error("--tickers or --tickers-json is required")
    elif a.tickers.startswith("@"):
        with open(a.tickers[1:], encoding="utf-8") as f:
            syms = [l.strip().upper() for l in f if l.strip()]
    else:
        syms = [s.strip().upper() for s in a.tickers.split(",") if s.strip()]
    # 981r r-4: the normalised list is deduplicated, input order kept (FAIT and
    # FAITA are different strings and stay distinct).
    syms = list(dict.fromkeys(syms))
    # 981h H9: a ticker becomes a file name under --out, so path separators
    # and NUL are refused through the parser error path.
    # 981ak ak-5 (CWE-22): a drive-qualified name ("C:X") makes Windows os.path.join discard the --out
    # prefix, so the per-ticker lock would be created outside --out. ntpath.splitdrive is used on every
    # platform so the refusal is the same everywhere; a single-component name such as FAITA is unaffected.
    bad = [x for x in syms if "/" in x or "\\" in x or "\x00" in x or not x or ntpath.splitdrive(x)[0]]
    if bad:
        ap.error("invalid ticker(s) (empty, path separator, drive-qualified or NUL): %s"
                 % ", ".join(repr(x) for x in bad))
    # 981x x-3: after normalisation a ticker must be encodable as UTF-8 (an escaped lone
    # surrogate passes the checks above and raises UnicodeEncodeError in urlencode, ending the run).
    bad = [x for x in syms if not _utf8_ok(x)]
    if bad:
        ap.error("invalid ticker(s) (not valid UTF-8 text): %s" % ", ".join(ascii(x) for x in bad))
    try:
        since = dt.datetime.strptime(a.since, "%Y-%m-%d")
    except ValueError:
        ap.error("--since must be YYYY-MM-DD: %r" % a.since)
    # 981j I6: one canonical form for the state compare, the stale hint, the
    # banner and the stored state ("2022-1-1" is "2022-01-01").
    a.since = since.strftime("%Y-%m-%d")
    if a.table:
        # 981af af-5: the report must never replace the ticker list that was just read. Checked
        # before any harvesting; separate report paths are unaffected.
        _lists = []
        if a.tickers_json:
            _lists.append(a.tickers_json)
        elif a.tickers and a.tickers.startswith("@"):
            _lists.append(a.tickers[1:])
        for _lf in _lists:
            _same = os.path.realpath(_lf) == os.path.realpath(a.table)
            if not _same:
                try:
                    _same = os.path.samefile(_lf, a.table)
                except (OSError, ValueError):
                    _same = False
            if _same:
                ap.error("--table %r is the ticker list %r; choose a separate report path"
                         % (a.table, _lf))
    if a.table:
        _tc = table_path_conflict(a.out, syms, a.table)
        if _tc:
            ap.error("--table %r collides with %s; choose a separate report path" % (a.table, _tc))
    if a.table:
        # 981s s-6: a fresh --out with --table directly inside it: the report
        # parent must exist even when no ticker creates the directory. Only the
        # layout where the table sits under --out is covered (the q-4 collision
        # guard above has already passed).
        _tr = os.path.dirname(os.path.realpath(a.table))
        _or = os.path.realpath(a.out)
        if _tr == _or or _tr.startswith(_or + os.sep):
            _makedirs_synced(_tr)
    _say("COUNTS\n  tickers requested %d, since %s, out %s"
          % (len(syms), a.since, a.out))
    t0 = time.time()
    incomplete = []
    failed = {}                    # 981h H11: sym -> reason, this run
    throttle = Throttle(a.pause)   # 981g H2: one throttle for the whole run
    def stale_hint(sym):
        # 981i H8: a failed refresh leaves the last good archive and, when it
        # exists, an old state for this --since that a plain rerun will skip.
        if _old_marker(a.out, sym, a.since, a.base):
            _say("  %s: the previous archive and its state for --since %s "
                  "are kept; a plain rerun skips this ticker, so the refresh "
                  "needs another --force" % (sym, a.since))

    skipped = []                   # 981t t-3: tickers a plain run skipped

    for sym in syms:
        sp = os.path.join(a.out, "_state", sym + ".json")
        if not a.force:
            # 981k K2 (I10): the state read and the archive check happen under
            # a lock, so the skip decision sees one consistent state/archive
            # pair. The lock is released before harvest_ticker, so no network
            # fetch holds it.
            try:
                # 981l F10: the shared read_lock, not the exclusive ticker_lock
                # (which needs write access to _state): a read-only _state must
                # not mark a completed ticker incomplete.
                with read_lock(a.out, sym):
                    skip = _skip_decision(a, sym, sp)
            except OSError as e:
                # 981e F1: an unreadable state file (or lock) marks this ticker
                # incomplete and the batch continues.
                _say("  %s: failed state read %s; continuing (re-run resumes)"
                      % (sym, e))
                incomplete.append(sym)
                failed[sym] = "state read: %s" % e
                continue
            if skip:
                skipped.append(sym)
                continue
        # 981x x-4: the generation is reserved INSIDE the ticker lock and the lock is held
        # across fetch and store, so for one ticker the reservation order is the fetch order
        # and the later-starting fetch is the later publication. Other tickers are independent.
        _lk = contextlib.ExitStack()
        try:
            try:
                _lk.enter_context(ticker_lock(a.out, sym))
            except OSError as e:
                _say("  %s: failed fetch ordering %s; continuing (re-run resumes)" % (sym, e))
                incomplete.append(sym)
                failed[sym] = "fetch ordering: %s" % e
                continue
            if not a.force:
                # 981y y-5: the skip decision is repeated INSIDE the ticker lock. Another run may
                # have published this ticker while we waited for the lock; a plain run must then
                # skip instead of repeating the full fetch (whose network error would mark the
                # ticker incomplete although the archive already matches). --force is unchanged.
                try:
                    _skip_locked = _skip_decision(a, sym, sp)
                except OSError as e:
                    _say("  %s: failed state read %s; continuing (re-run resumes)" % (sym, e))
                    incomplete.append(sym)
                    failed[sym] = "state read: %s" % e
                    continue
                if _skip_locked:
                    skipped.append(sym)
                    continue
            try:
                fetch_started = next_generation(a.out)   # 981q q-2 / 981s s-4: orders publications
            except OSError as e:
                _say("  %s: failed fetch ordering %s; continuing (re-run resumes)" % (sym, e))
                incomplete.append(sym)
                failed[sym] = "fetch ordering: %s" % e
                continue
            try:
                rows, meta = harvest_ticker(sym, a.base, since,
                                            lambda u: http_get(u, pause=a.pause),
                                            pause=a.pause,
                                            throttle=throttle)
            except Fatal as e:
                _say("  %s: FATAL %s; stopping" % (sym, e))
                stale_hint(sym)
                return 2
            except OSError as e:
                _say("  %s: failed %s; continuing (re-run resumes)" % (sym, e))
                incomplete.append(sym)      # 981c F2: listed in INCOMPLETE, exit 3
                failed[sym] = str(e)
                stale_hint(sym)
                continue
            if meta["cid"] is None:
                _say("  %s: no CASE company id (not stored)" % sym)
                failed[sym] = "no CASE company id"
                stale_hint(sym)
                continue
            if meta["stopped"] == "max_pages":
                # 981 F2: the remaining history was never fetched. Fail visibly,
                # write no completion state, so a re-run fetches this ticker.
                _say("  %s: INCOMPLETE, max_pages reached after %d pages; "
                      "not stored, no completion state written"
                      % (sym, meta["pages_read"]))
                incomplete.append(sym)
                failed[sym] = "max_pages reached"
                stale_hint(sym)
                continue
            try:
                ordered, st = store(a.out, sym, rows, meta, since, a.base, fetch_started)
            except Superseded as e:
                # 981q q-2: a newer committed result stands; nothing was written.
                # 981v v-4: the success path needs the committed result to match the
                # requested --since AND --base AND this run's company id; another
                # source's newer result is not this run's result.
                _same_src = (e.committed_base is not _NO_BASE
                             and e.committed_base == (BASE if a.base is None else a.base)
                             and e.committed_cid is not None
                             and str(e.committed_cid) == str(meta["cid"]))
                if (e.committed_since == a.since and _same_src
                        and e.committed_stopped not in DONE_STOPS):
                    # 981ac ac-3: the same stop-reason rule as the skip check: a committed marker
                    # that stopped at max_pages (or anything not in DONE_STOPS) is not a completed
                    # publication, so this ticker is incomplete and the run exits 3.
                    _say("  %s: %s; the committed state is not a completed run (stopped=%s); "
                          "INCOMPLETE" % (sym, e, ascii(e.committed_stopped)))
                    incomplete.append(sym)
                    failed[sym] = "superseded: committed state is not a completed run"
                    continue
                if e.committed_since == a.since and _same_src:
                    # 981x x-1: a matching committed state completes this ticker only with its
                    # archive present (the plain-run rule in _skip_decision); a state whose archive
                    # is gone is a recovery case, so the ticker is incomplete.
                    if os.path.isfile(os.path.join(a.out, sym + ".jsonl")):     # 981ab ab-5
                        _say("  %s: %s; this older fetch is not published" % (sym, e))
                        continue
                    _say("  %s: %s; the committed state matches but its archive is missing; "
                          "INCOMPLETE" % (sym, e))
                    incomplete.append(sym)
                    failed[sym] = "superseded: committed archive missing"
                    continue
                if e.committed_since == a.since:
                    _say("  %s: %s; the committed result is for another --base or company "
                          "id; this older fetch is not published; INCOMPLETE" % (sym, e))
                    incomplete.append(sym)
                    failed[sym] = "superseded by a result for another base or company id"
                    continue
                # 981s s-2/s-5: either only a source record is newer (the newer
                # attempt may have stopped before or after replacing the archive;
                # no completion state proves a publication) or the committed
                # result used another --since: nothing here covers this run's
                # cutoff, so the ticker is incomplete (exit 3), not silently done.
                _say("  %s: %s; this older fetch is not published and no committed "
                      "result covers --since %s; INCOMPLETE" % (sym, e, a.since))
                incomplete.append(sym)
                failed[sym] = ("superseded: newer attempt has no completion state"
                               if e.committed_since is None else
                               "superseded by a result for another --since")
                continue
            except (OSError, UnicodeEncodeError) as e:
                # 981j I3: UnicodeEncodeError joins OSError here, so one bad row
                # fails its ticker and later tickers still run.
                # 981d: a persistence failure (unremovable state, fsync or write
                # error) marks this ticker incomplete and the run continues. The
                # state is invalidated before the archive is replaced (981b), so
                # a failure leaves no state that could skip the ticker.
                _say("  %s: store failed %s; continuing (re-run resumes)" % (sym, e))
                incomplete.append(sym)
                failed[sym] = "store failed: %s" % e
                stale_hint(sym)
                continue
        finally:
            try:
                _lk.close()
            except OSError as _e:
                # 981ag ag-2: an unlock failure after the work never stops the batch or the table
                _say("  %s: lock cleanup failed %s; continuing" % (sym, _e))
        yc = year_counts(ordered)
        _say("  %s: cid %s rows %d (api total %s) pages %d stop '%s' "
             "order_ok %s undated %d by-year %s"
             % (sym, st["cid"], st["rows"], st["total_elements"],
                st["pages_read"], st["stopped"], st["order_ok"],
                st["undated"], yc))
    # 981t t-3: a ticker skipped on a matching state may have been republished
    # by another run for a different cutoff before the table write: its row
    # would be reason-only, so it is not complete for this --since.
    for sym in skipped:
        # 981af af-6: the recheck applies the FULL completion rule of the initial skip (cutoff,
        # source base, a terminal stop reason and a regular archive file), under the same shared
        # read lock. An unchanged publication still passes; anything else marks the ticker incomplete.
        try:
            with read_lock(a.out, sym):
                def _final_ok():
                    with open(os.path.join(a.out, "_state", sym + ".json"), encoding="utf-8") as _f:
                        _cur = json.load(_f)
                    return (isinstance(_cur, dict) and _cur.get("since") == a.since
                            and _stored_base(_cur) == a.base
                            and _cur.get("stopped") in DONE_STOPS)
                # 981ah ah-6: marker, archive, then the marker AGAIN (the _skip_decision recheck,
                # without a second skip message). Without fcntl another run can replace the archive
                # between the first marker read and the archive check; the decision then rests on a
                # marker read taken after the archive check it authorizes.
                _ok = (_final_ok()
                       and os.path.isfile(os.path.join(a.out, sym + ".jsonl"))
                       and _final_ok())
        except (OSError, ValueError, RecursionError):
            _ok = False
        if not _ok:
            _say("  %s: skipped, but the stored state no longer matches --since %s "
                  "(republished by another run)" % (sym, a.since))
            incomplete.append(sym)
            failed[sym] = "state changed after skip"
    _say("  elapsed %.1f s" % (time.time() - t0))
    if a.table:
        _unpub = {}
        for sym in write_table(a.out, syms, a.table, failed, a.since, _unpub, a.base):
            if sym not in incomplete:
                _say("  %s: the stored archive is for another cutoff than --since %s when "
                      "the report was built (republished by another run)" % (sym, a.since))
                incomplete.append(sym)
                failed[sym] = "state changed before the report"
        for sym, why in _unpub.items():
            if sym not in incomplete:
                _say("  %s: INCOMPLETE, the report read found no valid publication (%s)" % (sym, why))
                incomplete.append(sym)
                failed[sym] = "no valid publication at report time"
    if incomplete:
        _say("INCOMPLETE tickers (%d): %s" % (len(incomplete), ", ".join(incomplete)))
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
