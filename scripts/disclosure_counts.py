#!/usr/bin/env python3
"""Per-ticker per-session news-disclosure counts for the forward ledger
(INS-IMPROVE-007 / Moos round 12-13: news_count, has_disclosure).

Additive, optional, stdlib only. Reads the Mubasher announcement harvest
the cycle places under #768: one JSONL file per ticker, ann2/<TICKER>.jsonl,
each line {"id": str, "headline": str, "date": "DD-Mon-YYYY HH:MM",
"text": str, "attachments": [url, ...]}. The ticker is the file name
(POUL.jsonl -> POUL.CA); the line carries no ticker field. The directory
is a parameter (env LEDGER_DISCLOSURE_DIR); when it is unset or empty
nothing is added to any ledger row.

SESSION-DATE RULE (PENDING Moos's confirmation, stated here so it is
checkable): the Mubasher time is read as Cairo local time (the API does
not state a timezone; hours cluster 08-10 and 14-15, consistent with
Cairo, UNVERIFIED). EGX trades Sunday to Thursday and closes 14:30.
An item stamped before 14:30 on a trading day belongs to that
day's session; an item stamped at 14:30 or later, or on Friday or
Saturday, belongs to the next trading day (>= 14:30, aligned with the
174 check; evidence: ETEL 06-Apr-2026 14:30 is EGX 07/04, one item). No holiday calendar is applied (a
holiday session is not skipped), and the Mubasher time can trail the
EGX time by up to a day (POUL dividend example), so counts are a lower
bound on news timing accuracy until the 20-item EGX check is done.

Duplicates: items sharing an id within a ticker count once.
news_count is the number of distinct items assigned to the session;
has_disclosure is news_count > 0. Both are written only for tickers
that have a harvest file, so a ticker with no file carries no key (a
missing key is "not measured", never zero).
"""
import datetime as dt
import json
import os

CLOSE = (14, 30)
TRADING_DAYS = {6, 0, 1, 2, 3}      # Sun, Mon, Tue, Wed, Thu (weekday())
_MON = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def parse_stamp(s):
    """'12-Nov-2026 08:44' -> datetime, or None."""
    try:
        d, m, rest = str(s).strip().split("-", 2)
        y, hm = rest.split(" ")
        hh, mm = hm.split(":")
        return dt.datetime(int(y), _MON[m.title()[:3]], int(d),
                           int(hh), int(mm))
    except (ValueError, KeyError, AttributeError):
        return None


def session_date(stamp):
    """ISO date of the session an item belongs to (rule in the module
    doc), or None for an unparseable stamp."""
    t = stamp if isinstance(stamp, dt.datetime) else parse_stamp(stamp)
    if t is None:
        return None
    d = t.date()
    after_close = (t.hour, t.minute) >= CLOSE
    if d.weekday() not in TRADING_DAYS or after_close:
        d += dt.timedelta(days=1)
    while d.weekday() not in TRADING_DAYS:
        d += dt.timedelta(days=1)
    return d.isoformat()


def first_full_session(start):
    """1006g g-4: ISO date of the first session whose items were ALL inside a harvest that keeps
    stamps from calendar date `start` on, or None for an unparseable start. A session holds the
    stamps from the previous trading day's close (14:30) to its own, so it is fully covered only
    when that previous trading day is on or after `start`. With start 2025-03-03 (a trading day),
    03-03 is partial (it holds 02-Mar 15:00, which the harvester dropped) and 03-04 is the first
    full session. With a non-trading start the first trading day on or after it is partial too.
    Design choice, mine (the review allows this bound or a harvest of the earlier stamps)."""
    try:
        d = dt.date.fromisoformat(str(start)[:10])
    except ValueError:
        return None
    while d.weekday() not in TRADING_DAYS:
        d += dt.timedelta(days=1)
    d += dt.timedelta(days=1)
    while d.weekday() not in TRADING_DAYS:
        d += dt.timedelta(days=1)
    return d.isoformat()


class TickerCounts(dict):
    """{session_iso: n} for one ticker. `start` is the first date the harvest
    measured for it (the `since` stored in _state/<T>.json), or None when no
    readable state names one. 986i: a harvest narrowed with --since holds no
    older items, so earlier sessions are unmeasured, not zero. 1006i i-1: `end` is the
    harvest's coverage end as a naive Cairo-local datetime (the state's `acquired_from`, else
    `finished_at` for a legacy state written before `acquired_from` existed; a UTC instant, plus
    2 hours, the earlier of Cairo's two offsets, so the bound is conservative), or
    None when no readable state names one. Sessions after it are unmeasured, not zero."""
    start = None
    end = None
    # 1006t F1: True when a MANAGED state exists but names no usable coverage end (present-but-null or
    # unparseable `acquired_from`/`finished_at`, unreadable state). The coverage is then unknown, not
    # unbounded: annotate_rows leaves every row of the ticker unannotated. The legacy stateless case
    # (no state file) stays False and unbounded.
    end_unknown = False


def _since_from(raw):
    """The `since` date string from a state file's bytes, or None."""
    try:
        st = json.loads(raw.decode("utf-8"))
        s = st.get("since") if isinstance(st, dict) else None
        # 1006y F1: strptime accepts "2026-1-5"; the callers compare the result as a YYYY-MM-DD string,
        # so return the canonical zero-padded form, never the raw text.
        return dt.datetime.strptime(s, "%Y-%m-%d").date().isoformat()
    except (ValueError, TypeError, AttributeError):
        return None


def _since_is_invalid(raw):
    """1006v F2: True when the state is a JSON object carrying a `since` key whose value is not a
    valid YYYY-MM-DD date (a missing key is the full-history harvest, not invalid)."""
    try:
        st = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(st, dict) and "since" in st and _since_from(raw) is None


def _end_from(raw):
    """1006i i-1: the harvest coverage end (naive Cairo-local datetime, UTC + 2 h) from a state
    file's `acquired_from` (else `finished_at`), or None when absent or unparseable."""
    try:
        st = json.loads(raw.decode("utf-8"))
        # 1006j j-2: the coverage end is the acquisition START (`acquired_from`, taken before the first
        # request): items published during pagination can be missing. A state without that key (written
        # before 1006j) falls back to `finished_at`; a present but unusable `acquired_from` has no end.
        if isinstance(st, dict) and "acquired_from" in st:
            s = st.get("acquired_from")
        else:
            s = st.get("finished_at") if isinstance(st, dict) else None
        t = dt.datetime.fromisoformat(s)
        if t.tzinfo is None:
            return None
        return t.astimezone(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=2)
    except (ValueError, TypeError, AttributeError, UnicodeDecodeError, OverflowError):
        # 1006z F1: `+ timedelta(hours=2)` raises OverflowError for an acquired_from near datetime.max
        # (9999-12-31T23:00Z). OverflowError is not a ValueError, so it escaped load_counts() and aborted
        # every ticker. No end is the answer an unparseable one already gives: the managed state's
        # coverage is unknown (end_unknown), never unbounded.
        return None


def _state_has_end_key(raw):
    """1006k i-1: True when the state file is a readable object that carries `acquired_from` or
    `finished_at` (usable or not). Only a state with NEITHER may fall back to the max item stamp."""
    try:
        st = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return True      # unreadable: no end is claimed (never an end from the items)
    return not isinstance(st, dict) or "acquired_from" in st or "finished_at" in st


def _max_stamp_end(lines):
    """1006k i-1: LAST RESORT coverage end: the latest parseable item stamp in the harvest rows (a naive
    Cairo-local datetime, as parse_stamp gives). It is a lower bound on what was covered, never more;
    None when no row has a parseable stamp."""
    best = None
    for line in lines:
        try:
            t = parse_stamp(json.loads(line).get("date"))
        except (ValueError, AttributeError):
            continue
        if t is not None and (best is None or t > best):
            best = t
    return best


def last_full_session(end):
    """1006i i-1: ISO date of the last session whose items were ALL inside a harvest that
    covered stamps up to the local datetime `end`: session d holds stamps up to its own close
    (14:30), so it is fully covered only when d 14:30 <= end. None for no end. Design choice,
    mine, as first_full_session."""
    if end is None:
        return None
    d = end.date()
    for _ in range(14):
        if d.weekday() in TRADING_DAYS and dt.datetime.combine(d, dt.time(*CLOSE)) <= end:
            return d.isoformat()
        d -= dt.timedelta(days=1)
    return None


def _stored_since(directory, name):
    try:
        with open(os.path.join(directory, "_state", name + ".json"), "rb") as f:
            return _since_from(f.read())
    except OSError:
        return None


READ_TRIES = 3


# 1006s F1/F2: states that mark an unfinished harvest. A markerless state with one of these stops
# is excluded from the ledger counts and the session tables alike.
# 1006t F5: the single definition of the stop reasons that mark an unfinished harvest or publication;
# harvest_mubasher_announcements imports both names from here, so a new stop cannot diverge.
UNVERIFIED_EMPTY = "unverified empty page"
INCOMPLETE_STOPS = ("max_pages", UNVERIFIED_EMPTY, "store-pending")
# 1006y ARCH-1: the stop reasons of a harvest that read to its natural end. A state that carries a
# `stopped` value outside this set (null, "no CASE company id", a reason a rolled-back or newer harvester
# wrote) is not proof of completion, so a reused interrupted archive beside it is unmeasured.
COMPLETE_STOPS = ("isLast", "empty page", "reached before --since")


def stop_is_unfinished(state):
    """1006y ARCH-1: True when a state object records a stop reason that is not a completed one. A state
    with no `stopped` key at all is the legacy format and is not judged here."""
    if not isinstance(state, dict) or "stopped" not in state:
        return False
    s = state.get("stopped")
    return s in INCOMPLETE_STOPS or s not in COMPLETE_STOPS


def state_is_incomplete(directory, stem):
    """True when DIR/_state/<stem>.json is readable and its stop reason is an incomplete one."""
    raw = _read_state_raw(directory, stem)
    if not raw:
        return False
    try:
        st = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return False
    return stop_is_unfinished(st)


def _read_state_raw(directory, name):
    """State bytes; b"" when the state file is ABSENT (the legacy stateless case and the comparison value);
    None when it exists but cannot be read or is zero-byte (1006u F1, 1006v F1: unknown coverage, never legacy stateless)."""
    try:
        with open(os.path.join(directory, "_state", name + ".json"), "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return b""
    except OSError:
        return None
    # 1006v F1: a PRESENT zero-byte state is not an absent one (b"" is the legacy stateless case):
    # a truncated or interrupted write has no readable coverage, so it is unknown, never unbounded.
    return data if data else None


def _marker_present(directory, stem):
    """1006m m-2: store() writes DIR/_state/<stem>.inprogress first and clears it last."""
    return os.path.exists(os.path.join(directory, "_state", stem + ".inprogress"))


def _snapshot(directory, stem, filename=None):
    """986l: (since, jsonl lines) read as ONE snapshot, or None when no stable
    pair was seen. The state bytes and the JSONL's identity (inode, size,
    mtime) must be identical before and after the read, else it is retried
    READ_TRIES times; a concurrent store() therefore cannot pair a start from
    one publication with rows of another. No lock, no lock file and no
    directory is created, so a read-only harvest dir works. An unreadable
    JSONL (OSError) is also None, as before.
    1006m m-1: `filename` is the discovered JSONL name (POUL.JSONL on a case-sensitive filesystem);
    `stem` stays the key of the state file and the publication marker.
    1006m m-2: the publication marker is re-checked before the first read and after the last one of
    EVERY attempt, so a publication that begins during the snapshot is never accepted as a stable pair
    (store() writes the marker first and clears it last); a present marker retries, and after
    READ_TRIES the ticker is None (unmeasured)."""
    path = os.path.join(directory, filename or (stem + ".jsonl"))
    for _ in range(READ_TRIES):
        if _marker_present(directory, stem):
            continue
        try:
            s0 = os.stat(path)
            raw0 = _read_state_raw(directory, stem)
            with open(path, encoding="utf-8") as f:
                lines = f.readlines()
            raw1 = _read_state_raw(directory, stem)
            s1 = os.stat(path)
        except (OSError, UnicodeDecodeError):
            # 1006o o-3: UnicodeDecodeError is a ValueError, not an OSError, so it used to escape
            # _snapshot and abort load_counts for EVERY ticker. An undecodable JSONL is skipped like
            # an unreadable one, the handling the state readers already use.
            return None
        if _marker_present(directory, stem):
            continue
        # 1006n G1: a publication that began after the marker check above can replace the JSONL and, since
        # store() removes the old state before replacing it, make both state reads empty; if the writer then
        # finishes (state written, marker removed) before a later check, the pair used to pass. So the state
        # and the marker are read once more AFTER the final marker check, and the state must be identical on
        # all three reads. store() sets the marker before touching the state, so an all-empty pair with no
        # marker on any of the checks is the legacy "no state file" case (986i: measured, no stored bounds),
        # which stays accepted; the review's blanket "refuse empty state reads" would contradict that pinned
        # test, so it is reported to the parent rather than applied (design choice mine).
        raw2 = _read_state_raw(directory, stem)
        if _marker_present(directory, stem):
            continue
        key = lambda s: (s.st_ino, s.st_size, s.st_mtime_ns)
        if raw0 == raw1 == raw2 and key(s0) == key(s1):
            if raw0 is None:
                # 1006u F1: the state file exists but is unreadable on every read: coverage unknown.
                return (None, None, lines, True)
            if raw0:
                try:
                    state = json.loads(raw0.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    state = None
                if stop_is_unfinished(state):
                    # 1006y ARCH-1: also any other non-completion stop reason.
                    # 1006q F3 / 1006s F2: this state is explicitly an unfinished harvest or publication
                    # (store-pending, max_pages, unverified empty page),
                    # not a stable measured pair, even if the marker is absent.
                    return None
            _e = _end_from(raw0) if raw0 else None
            _unknown = False
            if _e is None and raw0 and _state_has_end_key(raw0):
                _unknown = True      # 1006t F1: managed state, no usable end: coverage unknown
            if _e is None and raw0 and not _state_has_end_key(raw0):
                # 1006k i-1 (Moos): acquired_from, then finished_at (legacy), then the max item stamp as a
                # last resort only. It never overrides either key, and a state that carries a key with an
                # unusable value keeps "no end".
                _e = _max_stamp_end(lines)
                if _e is None:
                    _unknown = True  # 1006u F2: the last-resort fallback found no stamp: unknown, not unbounded
            _since = _since_from(raw0) if raw0 else None
            if _since is not None and _rows_before(lines, _since):
                # 1006x A1: range match. store() filters rows dated before the state's `since`, so a
                # completed pair never holds one. A dated row before it means the archive belongs to
                # another publication (new metadata beside the previous archive): unmeasured.
                return None
            if _since is None and raw0 and _since_is_invalid(raw0):
                # 1006v F2: a managed state that names a `since` which does not parse bounds nothing:
                # the start is unknown, not unbounded history.
                _unknown = True
            return (_since, _e, lines, _unknown)
    return None


def _rows_before(lines, since):
    """1006x A1: True when any JSONL row has a parseable stamp on a calendar date before `since`."""
    for line in lines:
        try:
            t = parse_stamp(json.loads(line).get("date"))
        except (ValueError, AttributeError):
            continue
        if t is not None and t.date().isoformat() < since:
            return True
    return False


def load_counts(directory):
    """{ledger_ticker: {session_iso: n}} from DIR/<T>.jsonl. A ticker
    with a readable file but no usable item maps to {} (measured, zero
    items). Unreadable files and bad lines are skipped. 986l: the coverage
    start and the rows are one snapshot (see _snapshot); a ticker whose pair
    never stabilised is skipped like an unreadable file."""
    out = {}
    if not directory or not os.path.isdir(directory):
        return out
    for fn in sorted(os.listdir(directory)):
        if not fn.lower().endswith(".jsonl"):
            continue
        t = os.path.splitext(fn)[0].upper()
        ticker = t if t == "NVDA" or "." in t else t + ".CA"
        seen, per = set(), TickerCounts()
        # 1006k M-minor: a publication marker means the JSONL and state are mid-publication (an
        # interrupted store()): the ticker is unmeasured, not zero, so it is skipped like an unreadable
        # file and annotate_rows leaves its rows unannotated.
        if _marker_present(directory, os.path.splitext(fn)[0]):
            continue
        snap = _snapshot(directory, os.path.splitext(fn)[0], fn)
        if snap is None:
            continue
        per.start, per.end, lines, per.end_unknown = snap
        for line in lines:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            sd = session_date(rec.get("date"))
            rid = str(rec.get("id") or "")
            if sd is None or (rid and rid in seen):
                continue
            seen.add(rid)
            per[sd] = per.get(sd, 0) + 1
        out[ticker] = per
    return out


def annotate_rows(rows, counts):
    """Add news_count (int) and has_disclosure (bool) to each row whose
    ticker has a harvest file, keyed by the row's as_of session. Rows
    of other tickers are untouched. A row before the first fully covered session or after the last
    fully covered one (per.end) stays unannotated. Returns the number annotated."""
    n = 0
    for r in rows:
        per = counts.get(r.get("ticker"))
        if per is None:
            continue
        if getattr(per, "end_unknown", False):
            # 1006t F1: a managed harvest whose coverage end is unknown (present-but-null or unusable
            # key) is unmeasured for every session, never a measured zero after the acquisition.
            continue
        key = str(r.get("as_of"))[:10]
        start = getattr(per, "start", None)   # a plain dict has no start
        full = first_full_session(start) if start is not None else None
        if full is not None and key < full:
            # 986m m-1 and 1006g g-4: before the first FULLY covered session (the session of the
            # first measured date holds stamps the harvest dropped): unmeasured, not zero, so the
            # row stays unannotated (a missing key is not measured).
            continue
        end = getattr(per, "end", None)       # 1006j j-1: a plain dict has no end
        if end is not None:
            last = last_full_session(end)
            if last is None or key > last:
                # after the last FULLY covered session (the harvest ended before that session
                # closed, or no full session is within reach of the end): unmeasured, not zero
                continue
        c = per.get(key, 0)
        r["news_count"] = c
        r["has_disclosure"] = c > 0
        n += 1
    return n
