#!/usr/bin/env python3
"""FX / metals daily harvest, phase 1 (INS-IMPROVE-151, #972). LLM-free.

FX: one canonical CSV per asset (date,high,low,close,volume,adjclose, same
header as fetch_ohlcv_store.py) from the Yahoo chart API, 8 verified spot
symbols.

METALS ARE A LABELLED RESEARCH PROXY, NOT SPOT AND NOT THE LBMA AM FIXING.
They come from Yahoo's COMEX continuous front-month FUTURES GC=F (gold) and
SI=F (silver), for model development only. The product stays spot-only until
a verified spot source exists. Every proxy artefact says so: file names end
_FUTURES_PROXY, a 7th column `proxy` repeats the label on every row, and
FROZEN_DEFINITIONS.json records it. No Frankfurter metal series is used.

Futures facts verified live 2026-11-28 (chart API): instrumentType FUTURE,
exchange COMEX (CMX), exchangeTimezoneName America/New_York, 5,104 daily bars
2006-08-31..2026-11-27, weekday bars only. The chart `meta.gmtoffset` is a
FIXED -18000 (EST) for the whole history, while bar timestamps sit at
00:00 / 07:00 / 09:30 New York local; applying the fixed offset puts some
bars on a Sunday. The proxy session date is therefore the timestamp
converted with America/New_York (zoneinfo), not meta.gmtoffset.

Usage:
  python3 scripts/fetch_fx_metals_store.py --out DIR [--today YYYY-MM-DD]
      [--fx-years 10] [--metal-years 20] [--score-run]
--score-run drops every bar of each series dated on or after --today (a
live or partial day, and anything later when --today is historical).
--today defaults to the UTC date of the run, never the host's local date
(990s): bars are dated in UTC, so a host east of Greenwich would otherwise
keep an unfinished UTC bar. Descriptive tool, no verdict.
"""
import argparse
import contextlib
import csv
import datetime
import glob
import json
import math
import os
import re
import shutil
import sys
import time
import uuid

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fetch_ohlcv_store as Y  # noqa: E402

# name -> Yahoo symbol, verified by chart-API call (instrumentType CURRENCY,
# exchange CCY, history from 2001 to 2026-11-27/28).
FX_SYMBOLS = {
    "USDEGP": "EGP=X", "EUREGP": "EUREGP=X", "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X", "USDJPY": "JPY=X", "USDCHF": "CHF=X",
    "AUDUSD": "AUDUSD=X", "USDCAD": "CAD=X",
    # added INS-IMPROVE-154 follow-up: the other five of the 13 FX series.
    # SAR=X/AED=X are the pegged controls (Yahoo also serves USDSAR=X, USDAED=X).
    "EURGBP": "EURGBP=X", "EURJPY": "EURJPY=X", "GBPEGP": "GBPEGP=X",
    "USDSAR": "USDSAR=X", "USDAED": "USDAED=X",
}
PROXY_LABEL = "futures-proxy-NOT-spot-NOT-LBMA-AM"
ROLL_WINDOW_DAYS = 5   # calendar days either side of a CME FND / last-trade date
# name -> Yahoo symbol; verified live: FUTURE / COMEX / America/New_York.
METAL_PROXY = {"XAUUSD_FUTURES_PROXY": "GC=F", "XAGUSD_FUTURES_PROXY": "SI=F"}
REJECTED_YAHOO = {
    "XAUUSD=X": "Not Found", "XAGUSD=X": "Not Found", "XAU=X": "Not Found",
    "XAG=X": "Not Found",
    "XAU-USD": "crypto-token listing, not spot gold"}
EGP_FLOAT_DATE = "2024-03-06"        # the float EVENT (CBE, 2024-03-06)
EGP_FLOAT_FIRST_CLOSE = "2024-03-07"  # first close that prints the floated level; the
# 2024-03-06 bar carries a stale pre-float close (pre-reg section 3), so it is pre-float here
WEEK_SESSIONS, MONTH_SESSIONS = 5, 21

FROZEN_DEFINITIONS = {
    "fx_close": "Yahoo chart-API daily bar close (raw close), session date "
                "= the UTC calendar date of the bar timestamp (meta.gmtoffset "
                "is not added). Futures use a separate New York date rule.",
    "metals_proxy_label": PROXY_LABEL + ": research proxy for model "
                          "development only; the product stays spot-only "
                          "until a verified spot source exists.",
    "metals_proxy_close": "Yahoo GC=F / SI=F continuous front-month COMEX "
                          "future, raw daily close as served (adjclose "
                          "equals close; verified 0 differences). USD per "
                          "troy ounce. Session date = bar timestamp in "
                          "America/New_York (NOT meta.gmtoffset). Bars with "
                          "a null, zero, negative or non-finite close are "
                          "skipped (and counted); a bar with a positive close "
                          "but a null high or low is kept with those fields "
                          "left empty; zero-volume bars are kept.",
    "metals_proxy_roll": "NOT back-adjusted. Yahoo splices contracts at "
                         "roll with no adjustment and publishes no roll "
                         "dates, so a return on a roll day includes the "
                         "calendar spread. Treat roll-day returns as "
                         "contaminated until roll dates are sourced.",
    "metals_proxy_roll_dates": "Yahoo's GC=F / SI=F splice dates are NOT "
                               "published and cannot be reconstructed (Yahoo "
                               "keeps only live contracts). No roll date is "
                               "asserted. Instead every bar within "
                               + str(ROLL_WINDOW_DAYS) + " calendar days of "
                               "a CME first-notice or last-trade date is "
                               "flagged roll_window=1 and scorers must drop "
                               "the return ending on a flagged date.",
    "metals_roll_window_rule": "Events for ALL 12 delivery months of both "
                               "metals (more drops, not fewer): last trade "
                               "= third last business day of the delivery "
                               "month (CME COMEX rulebook ch.113 gold, "
                               "ch.112 silver); first notice = last business "
                               "day of the preceding month (third-party "
                               "sources; consistent with GC=F switching "
                               "contract on 2025-11-28, the first notice "
                               "date of the December 2025 delivery). Business day = a weekday that "
                               "is not in exchange_holidays() (New Year, MLK, "
                               "Presidents, Good Friday, Memorial, Juneteenth "
                               "from 2022, Independence, Labor, Thanksgiving, "
                               "Christmas; weekend holidays observed per "
                               "_observed(); a Saturday New Year is not "
                               "observed). That list is RULE-BASED: the CME "
                               "holiday calendar is NOT sourced (CME's "
                               "calendar endpoints block scripted access) and "
                               "only the 2025-11-27 Thanksgiving closure is "
                               "tied to a CME notice, so a wrong or missing "
                               "entry can shift a roll event by a business "
                               "day. No margin is claimed to absorb that. "
                               "Consistency check against published "
                               "dates: GCZ6 last trade 2026-12-29 / first "
                               "notice 2026-11-30; GCG7 last trade "
                               "2027-02-24; GCQ6 last trade 2026-08-27 / "
                               "first notice 2026-07-31 (futuresclock.com, "
                               "rule-calculated, third party).",
    "metals_roll_silver_evidence": "SI=F splices MONTHLY, including months "
                                   "outside silver's Mar/May/Jul/Sep/Dec "
                                   "delivery cycle, so silver keeps the 12-"
                                   "month windows. Evidence (exact close "
                                   "match of SI=F vs Yahoo individual "
                                   "contract tickers, checked 2026-11-28, "
                                   "0 mismatches inside each range): SI=F "
                                   "== SIZ25.CMX 2025-11-26..2025-12-29 (22 "
                                   "bars); == SIX26.CMX (Nov 2026) "
                                   "2026-10-29..2026-11-25 (20 bars); == "
                                   "SIZ26.CMX on 2026-11-27. Each switch "
                                   "falls the business day after the "
                                   "outgoing contract's last trade date "
                                   "(Oct 2026 contract 2026-10-28, Nov "
                                   "2026 contract 2026-11-25, Nov 2025 "
                                   "contract 2025-11-25). Older splices "
                                   "cannot be checked (expired contract "
                                   "tickers are not served).",
    "metals_close_frozen_for_product": "LBMA AM fixing (morning London "
                                       "time), spot; NOT available in this "
                                       "store.",
    "gold_egp_proxy": "derived: XAUUSD_FUTURES_PROXY close x USDEGP close, "
                      "same date; also a futures proxy.",
    "egp_regime_split": "float event " + EGP_FLOAT_DATE + "; first floating "
                        "close " + EGP_FLOAT_FIRST_CLOSE + " (the " + EGP_FLOAT_DATE
                        + " bar has a stale pre-float close and is classed pre-float)",
    "week_sessions": WEEK_SESSIONS, "month_sessions": MONTH_SESSIONS,
}


def years_back(today, years):
    d = datetime.date.fromisoformat(today)
    try:
        return d.replace(year=d.year - years).isoformat()
    except ValueError:                      # 29 Feb
        return d.replace(year=d.year - years, day=28).isoformat()


def _bars_keep_close(payload, session_date, invalid_dates=None):
    """(rows, skipped) shared by the FX and futures parsers (990l l-1). Pre-registration section 2:
    only a NULL, zero, negative or non-finite CLOSE session is dropped and counted (990x F3/F5); a session with a positive close stays even
    when its high or low is missing (those two fields are left empty, nothing is filled), so the
    session sequence the scorers index (5-session returns, sigma windows) is not shortened.
    A close that is absent from the payload (no key, or past the end of the list) is a NULL close
    too. session_date(result, t) gives the session date of timestamp t. 990z: when `invalid_dates` is a set, the
    session date of every dropped bar is added to it, so main() can count a date that is present but unusable."""
    res = (payload.get("chart") or {}).get("result")
    if not res:
        raise ValueError("no result: %s" % ((payload.get("chart") or {}).get("error"),))
    r = res[0]
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    adj = ((r.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose") or []

    def field(name, i):
        arr = q.get(name)
        if arr is None:                 # 990z: a null (or absent) array is missing data, not a crash
            return None
        try:
            return arr[i]
        except (KeyError, IndexError, TypeError):
            return None

    out, skipped = {}, 0
    for i, t in enumerate(r.get("timestamp") or []):
        c = field("close", i)
        # 990v F2: a NULL or non-positive (zero) close is not a session. 990x F5: neither is a non-finite one
        # (inf passes `c > 0`, then breaks the scorers' parse_close); a non-numeric close is likewise dropped.
        try:
            ok = c is not None and math.isfinite(c) and c > 0
        except TypeError:
            ok = False
        if not ok:
            skipped += 1
            if invalid_dates is not None:
                invalid_dates.add(session_date(r, t))
            continue
        h, lo = field("high", i), field("low", i)
        d = session_date(r, t)
        v = field("volume", i)          # 990x F6: same safe accessor as high/low; a short volume list means None
        a = adj[i] if i < len(adj) else None
        out[d] = (d, "" if h is None else h, "" if lo is None else lo, c,
                  "" if v is None else v, "" if a is None else a)
    if invalid_dates is not None:
        invalid_dates.difference_update(out)    # a date that also has a usable bar is not an invalid date
    return [out[d] for d in sorted(out)], skipped


def parse_futures(payload, invalid_dates=None):
    """(rows, skipped) for a futures chart response: like fetch_ohlcv_store
    parse_chart, but the session date is the timestamp in the exchange's own
    timezone (meta.exchangeTimezoneName), and a bar is dropped (and counted) only when its close is null, zero, negative or non-finite (990l l-1, 990z)."""
    from zoneinfo import ZoneInfo
    res = (payload.get("chart") or {}).get("result")
    if not res:
        raise ValueError("no result: %s" % ((payload.get("chart") or {}).get("error"),))
    tz = ZoneInfo(((res[0].get("meta") or {}).get("exchangeTimezoneName")) or "America/New_York")
    return _bars_keep_close(payload, lambda r, t: datetime.datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d"), invalid_dates)


def parse_fx(payload, invalid_dates=None):
    """(rows, skipped) for an FX chart response (990l l-1). Same rows as
    fetch_ohlcv_store.parse_chart, except the session date: here it is the UTC date of the timestamp and
    meta.gmtoffset is not added (futures use the separate New York date rule, parse_futures). A bar is dropped only
    when its close is null, zero, negative or non-finite; a positive-close bar with a missing high or low is kept with those fields empty.
    fetch_ohlcv_store.parse_chart itself is shared with the equity harvest and is not changed."""
    def day(r, t):
        # F2: the bar stays on its own UTC day; meta.gmtoffset is not added (23:00 UTC with +3600 is still that UTC day)
        return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d")
    return _bars_keep_close(payload, day, invalid_dates)


def utc_today(now=None):
    """990s: the run's UTC date - the boundary bar dates are compared against. Bars are dated in UTC
    (parse_fx) and drop_final_partial() keeps only bars dated before the boundary, so a host-local date
    would keep an unfinished UTC bar on any host east of Greenwich: a UTC+09 host at 2026-11-23T18:00Z is
    already 2026-11-24 locally and would keep the partial 2026-11-23 UTC bar (a registered exclusion)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return now.astimezone(datetime.timezone.utc).date().isoformat()


def today_boundary(given=None, now=None):
    """--today when given (an explicit override is normalised to YYYY-MM-DD), otherwise the UTC date of the run."""
    if not given:
        return utc_today(now)
    g = str(given)
    # F3: normalise to the ISO date so string comparison with bar dates is sound (20250103 -> 2025-01-03).
    # date.fromisoformat takes the compact form only on Python 3.11+, so it is spelled out (6112464884 F4).
    if re.fullmatch(r"\d{8}", g):
        g = "%s-%s-%s" % (g[:4], g[4:6], g[6:8])
    try:
        return datetime.date.fromisoformat(g).isoformat()
    except ValueError:
        raise SystemExit("refused: --today %r is not a valid date" % (given,))


def drop_final_partial(rows, today):
    """Score runs: drop EVERY bar whose date is >= today and count them (990g g-1). With a
    historical --today the fetch still runs to the wall clock, so several bars can sit on or after
    the boundary (a partial --today bar and the later ones); only completed bars before today stay.
    The normal case, one partial final bar, drops that one bar. Name kept for compatibility."""
    kept = [r for r in rows if r[0] < today]
    return kept, len(rows) - len(kept)


# Roll-window exclusion (option a, accepted by Moos 2026-11-28).
# Yahoo's splice dates for GC=F / SI=F are not published, so every bar within
# ROLL_WINDOW_DAYS calendar days of a CME first-notice or last-trade date is
# flagged roll_window=1 and its return must be excluded by scorers. All 12
# delivery months are used for both metals (both list every month), which
# drops MORE, not less.


def _nth_weekday(year, month, weekday, n):
    d = datetime.date(year, month, 1)
    d += datetime.timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
    return d


def _last_weekday(year, month, weekday):
    d = datetime.date(year + (month == 12), month % 12 + 1, 1) - datetime.timedelta(days=1)
    return d - datetime.timedelta(days=(d.weekday() - weekday) % 7)


def _easter(year):
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return datetime.date(year, month, (h + l - 7 * m + 114) % 31 + 1)


def _observed(d):
    """Saturday holiday is observed on the Friday, Sunday on the Monday."""
    if d.weekday() == 5:
        return d - datetime.timedelta(days=1)
    if d.weekday() == 6:
        return d + datetime.timedelta(days=1)
    return d


def exchange_holidays(year):
    """US exchange holidays on which COMEX metals have no business day:
    New Year, MLK, Presidents, Good Friday, Memorial, Juneteenth (from 2022),
    Independence, Labor, Thanksgiving, Christmas. RULE-BASED, not read from the
    CME holiday calendar: only the 2025-11-27 Thanksgiving closure is tied to a
    CME notice (25-328). A wrong entry shifts a roll event by one business
    day; the +/-ROLL_WINDOW_DAYS window absorbs most of that, not all."""
    # New Year's Day on a Saturday is NOT observed on the Friday (CME keeps 2021-12-31 a business
    # day, per review 6103339802 citing CME notice MSN12-28-21; I did not read the notice text);
    # a Sunday one is observed on the Monday (990b b-1)
    h = {_nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
         _easter(year) - datetime.timedelta(days=2),
         _last_weekday(year, 5, 0),
         _observed(datetime.date(year, 7, 4)),
         _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 11, 3, 4),
         _observed(datetime.date(year, 12, 25))}
    if year >= 2022:
        h.add(_observed(datetime.date(year, 6, 19)))
    if datetime.date(year, 1, 1).weekday() != 5:
        h.add(_observed(datetime.date(year, 1, 1)))
    return h


def _business_days_of(year, month):
    hol = exchange_holidays(year) | exchange_holidays(year + 1)
    d = datetime.date(year, month, 1)
    out = []
    while d.month == month:
        if d.weekday() < 5 and d not in hol:
            out.append(d)
        d += datetime.timedelta(days=1)
    return out


def last_trade_date(year, month):
    """CME rule (COMEX rulebook ch.113 gold / ch.112 silver, Termination of
    Trading): third last business day of the delivery month, business day =
    weekday that is not an exchange holiday (see exchange_holidays)."""
    return _business_days_of(year, month)[-3]


def first_notice_date(year, month):
    """Last business day of the month preceding the delivery month (rule
    stated by third-party sources only; consistent with the observed
    GC=F splice on 2025-11-28). Same business-day definition as above."""
    y, m = (year - 1, 12) if month == 1 else (year, month - 1)
    return _business_days_of(y, m)[-1]


def roll_event_dates(first_year, last_year):
    ev = set()
    for y in range(first_year, last_year + 2):
        for m in range(1, 13):
            ev.add(last_trade_date(y, m))
            ev.add(first_notice_date(y, m))
    return ev


def roll_window_dates(first_year, last_year, days=ROLL_WINDOW_DAYS):
    out = set()
    for e in roll_event_dates(first_year, last_year):
        for k in range(-days, days + 1):
            out.add((e + datetime.timedelta(days=k)).isoformat())
    return out


def _tmp_name(path):
    """990o f-2: a run-unique temp name, so two runs writing one path never share a temp file."""
    return "%s.tmp-%d-%s" % (path, os.getpid(), uuid.uuid4().hex[:8])


STORE_MARKER = ".fx-metals-store"      # 990p F8: written into every published store; its presence says "this is a store"
_STORE_FILE_OK = ("FROZEN_DEFINITIONS.json", STORE_MARKER)


class StoreRefused(Exception):
    """--out is not a place this fetcher may replace."""


def store_csv_names():
    """990q: the exact CSV filenames this fetcher writes, so a directory holding some other .csv is never
    mistaken for a store. Built at call time because the derived-cross table is defined further down."""
    return {n + ".csv" for n in set(FX_SYMBOLS) | set(METAL_PROXY) | set(DERIVED_CROSS) | {"XAUEGP_FUTURES_PROXY"}}


def looks_like_store(path):
    """990p F8: an existing --out is replaceable only when it carries the store marker, or (a store written
    before the marker existed) holds nothing but the files this fetcher writes: its own CSV names and
    FROZEN_DEFINITIONS.json. 990q: a .csv file of any other name is foreign, so a CSV-only directory such as one
    holding savings.csv is not a store and is never replaced or deleted."""
    if os.path.islink(path) or not os.path.isdir(path):
        return False
    names = os.listdir(path)
    if STORE_MARKER in names:
        return True
    own = store_csv_names()
    return all(n in _STORE_FILE_OK or (n in own and os.path.isfile(os.path.join(path, n))) for n in names)


def validate_out(path):
    """990p F8: resolve --out once and refuse paths that must never be moved aside and removed."""
    if not path or not str(path).strip():
        raise StoreRefused("--out is empty")
    raw = os.path.expanduser(str(path))
    final = os.path.realpath(raw)       # 990v F1: realpath first (resolves alias/.. through the link), never abspath first
    real = final
    if os.path.islink(raw.rstrip(os.sep) or os.sep):
        raise StoreRefused("--out %s is a symlink; give the real store directory" % final)
    if os.path.exists(final) and not os.path.isdir(final):
        raise StoreRefused("--out %s exists and is not a directory" % final)
    guard = [os.path.realpath(os.getcwd()), os.path.realpath(os.path.expanduser("~")),
             os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))]
    for g in guard:
        if real == g or g.startswith(real.rstrip(os.sep) + os.sep) or os.path.dirname(real) == real:
            raise StoreRefused("--out %s is, or contains, the working directory, the repository or the home directory" % final)
    return final


def _exchange(a, b):
    """Atomically exchange two directory entries (renameat2 RENAME_EXCHANGE). False when the platform has no such call."""
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        fn = libc.renameat2
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        return fn(-100, os.fsencode(a), -100, os.fsencode(b), 2) == 0
    except (AttributeError, OSError):
        return False


def _is_own_tmp_name(n):
    """990x F7: True only for a temp name this fetcher actually creates: _tmp_name() applied to one of its CSV
    files, '<csv>.tmp-<pid>-<8 hex>'. The manifest and marker writers create no temp file, so a name such as
    FROZEN_DEFINITIONS.json.tmp-notes is an operator's file, never ours."""
    m = re.fullmatch(r"(.+)\.tmp-\d+-[0-9a-f]{8}", n)
    return bool(m) and m.group(1) in store_csv_names()


def _foreign_names(path):
    """990w F1/F2/F5: names in directory `path` this fetcher never wrote (unrelated files, subdirectories, links).
    Ownership is decided by contents, never by the directory's name or the liveness of a process. This fetcher's
    own atomic-write temp files (<csv>.tmp-*) count as its own. An unreadable directory reports its failure as a
    foreign marker so it is preserved, not deleted."""
    own = store_csv_names() | set(_STORE_FILE_OK)
    try:
        names = os.listdir(path)
    except OSError:
        return ["<unreadable>"]
    return [n for n in names
            if not ((n in own or _is_own_tmp_name(n))
                    and os.path.isfile(os.path.join(path, n)) and not os.path.islink(os.path.join(path, n)))]


def _preserve_or_remove(path, final):
    """990w F1/F2/F5: the one rule for deleting a generation or staging directory: when it holds unrelated files
    it is renamed to <final>.preserved-* and left for the operator (the _discard_generation rule); only a
    directory holding this fetcher's own files is removed. Returns "preserved:<new path>" or "removed"."""
    foreign = _foreign_names(path)
    if foreign:
        keep = "%s.preserved-%d-%s" % (final, os.getpid(), uuid.uuid4().hex[:8])
        os.rename(path, keep)
        print("kept directory with unrelated files %s at %s" % (sorted(foreign), keep))
        return "preserved:" + keep
    shutil.rmtree(path, ignore_errors=True)
    if os.path.lexists(path):         # 990z: ignore_errors hides a failed removal; report it instead of "removed"
        return "failed:" + path
    return "removed"


def _discard_generation(path, final):
    """990v F4/F6: remove a replaced previous generation. A marked store may hold files this fetcher never wrote;
    those are never deleted: such a generation is renamed to <final>.preserved-* and left for the operator. A
    generation holding only this fetcher's own files is removed (path is first renamed to a .trash-* name when it
    is not already one, so a failed removal is reclaimed by sweep_stranded). 990w: the foreign check is
    _foreign_names, and every other deleter (_reclaim_leftovers, main's finally) applies the same rule."""
    foreign = _foreign_names(path)
    if foreign:
        keep = "%s.preserved-%d-%s" % (final, os.getpid(), uuid.uuid4().hex[:8])
        os.rename(path, keep)
        print("kept previous generation with unrelated files %s at %s" % (sorted(foreign), keep))
        return
    if ".trash-" not in os.path.basename(path):
        trash = "%s.trash-%d-%s" % (final, os.getpid(), uuid.uuid4().hex[:8])
        os.rename(path, trash)
        path = trash
    shutil.rmtree(path, ignore_errors=True)
    if os.path.lexists(path):         # 990z: surfaces through _cleanup_after_publish as a warning; publication stays successful
        raise OSError("previous generation %s could not be removed" % path)


def _cleanup_after_publish(fn):
    """990x A3 (decision recorded): once the new generation is live, a failure while cleaning up the previous one
    must not look like a failed publish. Cleanup runs best-effort; an ordinary error (Exception, so Ctrl-C and
    kill still propagate) is returned as a warning string and the caller reports 'published with cleanup
    warning' with exit status 0. publish_dir therefore returns None (clean) or the warning text, and it raises
    only when the publish itself did not happen. The leftover previous generation is listed or reclaimed by the
    next sweep_stranded."""
    try:
        fn()
    except Exception as e:     # noqa: BLE001
        return "%s: %s" % (type(e).__name__, e)
    return None


def _join_warnings(*ws):
    """F5: combine cleanup warnings (None when all are clean) so a failed live-record write is surfaced, not dropped."""
    ws = [w for w in ws if w]
    return "; ".join(ws) if ws else None


def _open_lock_nofollow(lockp, mode):
    """6112464884 ARCH-1: the publish lock doubles as the mutable recovery record, so opening it must not
    follow a symlink: a swapped-in link at the lock path would redirect the truncating record write (or the
    exclusive lock itself) to an arbitrary file. Opens by fd with O_NOFOLLOW; a symlink at the lock path
    raises OSError (ELOOP) and the callers refuse. mode is 'a+' (create + read/write) or 'r' (read only)."""
    flags = {"a+": os.O_RDWR | os.O_CREAT, "r": os.O_RDONLY}[mode]
    fd = os.open(lockp, flags | getattr(os, "O_NOFOLLOW", 0), 0o666)
    return os.fdopen(fd, "r+" if mode == "a+" else "r")


def _read_record(lockp):
    """990z: the publication record kept in <final>.publish.lock: {"seq", "state": "moving"|"live", "old"?}.
    None when absent, empty (a lock file from before records existed) or unreadable. 6112464884 ARCH-1: a
    symlinked lock is never followed, so its content cannot steer recovery either; it reads as no record."""
    try:
        with _open_lock_nofollow(lockp, "r") as fh:
            rec = json.loads(fh.read() or "null")
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and isinstance(rec.get("seq"), int) else None


def _write_record(lf, rec):
    """990z: replace the record in the open lock file. Caller holds the exclusive publish lock."""
    lf.seek(0)
    lf.truncate()
    lf.write(json.dumps(rec, sort_keys=True))
    lf.flush()
    os.fsync(lf.fileno())


def publish_dir(stage, final):
    """990p F9: publish a completely written staging directory as `final`, as a unit. A single-publisher lock
    (flock on <final>.publish.lock) stops a second publisher from removing a just-installed generation. When the
    platform has an atomic exchange the two directories swap in one step, so `final` is never absent and every
    file in it is complete; otherwise the old directory is moved aside and put back on ANY interruption, and
    `final` is briefly absent between the two renames. 990q: what is promised is a complete directory, not a
    multi-file snapshot - a reader that opens several files by path across a publish can see one file from the
    previous generation and the next from the new one (scripts/score_fx_holdout.py cross_counts does exactly
    that). A consumer that needs one generation must hold <final>.publish.lock while it reads, or read a single
    file; pinned_store() below is that read lock for a scorer, and it restores a stranded generation before
    reading (990s; 990x A2: see pinned_store for what that costs on a read-only mount). An existing `final` that does not look like a store is refused (990p F8).
    990r: "put back on ANY interruption" covers an exception raised in this process (the except branch below
    renames the old directory back). It does NOT cover the process being killed (SIGKILL, power loss) between
    the two renames: then `final` stays absent and <final>.old-<pid>-<id> holds the previous generation.
    sweep_stranded() below puts it back at the next start; until then readers see no store."""
    import fcntl
    final = os.path.realpath(final)
    lockp = final + ".publish.lock"
    try:                                       # ARCH-1: a symlink at the lock path is refused, never followed
        lf = _open_lock_nofollow(lockp, "a+")
    except OSError as e:
        raise StoreRefused("publish lock %s is not a regular file (%s); refusing to publish" % (lockp, e))
    try:
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise StoreRefused("another publisher holds %s" % lockp)
        prev = _read_record(lockp)
        seq = (prev["seq"] if prev else 0) + 1
        if not os.path.lexists(final):
            os.rename(stage, final)
            return _cleanup_after_publish(lambda: _write_record(lf, {"seq": seq, "state": "live"}))   # F4/F5
        if not looks_like_store(final):
            raise StoreRefused("%s exists and does not look like a store (no %s marker, other files present); not replacing it"
                               % (final, STORE_MARKER))
        if _exchange(stage, final):
            # the exchanged-out previous generation (990x A3: failure here is a warning, final is already the new one)
            w1 = _cleanup_after_publish(lambda: _write_record(lf, {"seq": seq, "state": "live"}))
            return _join_warnings(w1, _cleanup_after_publish(lambda: _discard_generation(stage, final)))
        old = "%s.old-%d-%s" % (final, os.getpid(), uuid.uuid4().hex[:8])
        # 990z: the record naming the generation about to be moved aside is written (and synced) BEFORE the first
        # rename, under the exclusive lock, so a kill between the two renames leaves proof of which directory is the
        # last live generation.
        _write_record(lf, {"seq": seq, "state": "moving", "old": os.path.basename(old)})
        # 6112464884 F1: BOTH renames sit inside the try. The rollback restores the previous generation from
        # whichever rename state the failure left behind: only when the first rename happened and the second
        # did not (a failed rollback still leaves the "moving" record for sweep_stranded to recover from).
        try:
            os.rename(final, old)
            os.rename(stage, final)
        except BaseException:
            # ARCH (CodeRabbit 6113591936): decide from the filesystem, not from a flag set after the first
            # rename, so an interrupt between the rename and the flag cannot leave `final` absent and the
            # record marked live: when final is gone and the moved-aside generation exists, put it back.
            if not os.path.lexists(final) and os.path.isdir(old):
                os.rename(old, final)
            if os.path.lexists(final):      # an absent store is never marked live; "moving" stays for sweep_stranded
                _cleanup_after_publish(lambda: _write_record(lf, {"seq": seq, "state": "live"}))   # publish failed; the original exception propagates
            raise
        w1 = _cleanup_after_publish(lambda: _write_record(lf, {"seq": seq, "state": "live"}))
        trash = "%s.trash-%d-%s" % (final, os.getpid(), uuid.uuid4().hex[:8])

        def _cleanup():
            os.rename(old, trash)
            _discard_generation(trash, final)
        return _join_warnings(w1, _cleanup_after_publish(_cleanup))
    finally:
        # 990q: flock guards the open file, not the pathname. Unlinking lockp on the way out - including the
        # refusal path - would let a new publisher create and lock a fresh file while this one still holds the
        # old inode, so the lock file stays and only the descriptor is closed.
        lf.close()


# 990z (was 990x A1 RESIDUAL): recovery no longer trusts directory mtime. publish_dir records, under the exclusive
# publish lock and before its first rename, {"seq", "state": "moving", "old": <basename>} in <final>.publish.lock and
# rewrites it with state "live" once the new generation is in place. A stranded '<final>.old-*' directory is restored
# only when the record says state "moving" and names it. 6112464884 ARCH-2: the legacy mtime heuristic for a missing
# or unreadable record is REMOVED - it picked a store-shaped sibling by mtime and even an empty directory passed.
# Recovery now restores the generation named in the record, or refuses: a store whose last publish predates the
# record (empty lock file) is left for the operator, and an empty candidate directory is never restored. The record
# does not prove the generation's contents are complete; there is still no per-generation content manifest or hash.
# 990x F9 added: only generated '.trash-<pid>-<hex>' / '.stage-<pid>-<hex>' names are reclaimed.
def _stranded_olds(final):
    """Every <final>.old-* directory, newest mtime first (order is used only for listing). A publish killed
    between its two renames leaves one holding the previous generation."""
    olds = [p for p in glob.glob(glob.escape(final) + ".old-*") if os.path.isdir(p) and not os.path.islink(p)]
    return sorted(olds, key=lambda p: (os.stat(p).st_mtime_ns, p), reverse=True)


def _pick_stranded(final, olds):
    """The stranded generation that would be restored as `final`, or None (same rules as _restore_stranded_locked).
    6112464884 ARCH-2: selection is narrowed to the generation NAMED by the publication record. When the record is
    missing or unreadable there is no proof of order, so recovery refuses (no mtime guess); a candidate must look
    like a store AND hold at least one file, so an empty directory never passes."""
    rec = _read_record(final + ".publish.lock")
    if rec is None:
        return None                                   # ARCH-2: no usable record -> refuse, never pick by mtime
    cands = [p for p in olds
             if not os.path.lexists(p + ".publish.lock") and looks_like_store(p) and os.listdir(p)]
    named = os.path.join(os.path.dirname(final), rec.get("old") or "")
    return named if rec.get("state") == "moving" and named in cands else None


def _restore_stranded_locked(final, olds):
    """Put the last live generation back as `final` when `final` is absent. The caller holds the publish lock.
    990z: the generation comes from the publication record; a sibling that has its own .publish.lock is a separately
    published store and is never adopted. Returns the report lines and drops the moved directory from `olds`."""
    if os.path.lexists(final):
        return []
    pick = _pick_stranded(final, olds)
    if pick is None:
        return []
    os.rename(pick, final)
    olds.remove(pick)
    return ["restored %s from stranded %s (a publish was killed between its renames)" % (final, pick)]


def _open_pin_lock(lockp):
    """990x A2: (file, writable). Opens the publish lock for writing when the directory allows it; on a read-only
    mount or a directory the scorer cannot write, falls back to a read-only open of an existing lock file (a
    shared flock works on it). (None, False) when there is no lock file and none can be created; the caller
    refuses that case (990z): a legacy store published before its lock file existed can still be replaced by a
    writer, so reading it unlocked is not safe."""
    try:
        return _open_lock_nofollow(lockp, "a+"), True     # ARCH-1: O_NOFOLLOW; a symlinked lock is never opened
    except OSError:
        pass
    try:
        return _open_lock_nofollow(lockp, "r"), False
    except OSError:
        return None, False


def _read_only_fallback(final, olds, why):
    """ARCH-3: `final` is absent and could not be restored (%s). Returns the stranded generation to read in place
    (with a warning on stderr), or raises FileNotFoundError naming what to do."""
    pick = _pick_stranded(final, olds)
    if pick is None:
        raise FileNotFoundError("store %s is absent and no stranded generation can be identified (%s); run the harvest "
                                "or restore the store from a writable location" % (final, why))
    sys.stderr.write("warning: store %s is absent (a publish was killed between its renames); %s; reading the "
                     "stranded previous generation %s in place. Run the harvest or a writable scorer to restore it.\n"
                     % (final, why, pick))
    return pick


@contextlib.contextmanager
def pinned_store(final):
    """990s: read a store as ONE generation. Holds <final>.publish.lock for the whole read, so a publish
    cannot swap the directory between two separate opens - the hazard publish_dir documents, and what
    score_fx_holdout.run does when it loads the derived series and then re-opens USDEGP.csv and the cross-rate
    sources for the cross diagnostics. The lock waits out a publisher in flight instead of refusing. A
    generation left stranded by a publish killed between its two renames is restored first (the same recovery
    sweep_stranded does at the next harvest), so a scorer never reads a store that is absent only because a
    publish died. Yields `final` unchanged.
    990x A2 (decision recorded): the 990s/990t restore-before-read is kept as designed, but it is the ONLY
    mutation the pin path makes and it needs write access to the store's parent directory. When the lock cannot
    be opened for writing (read-only mount, unwritable directory) the pin takes a shared lock on the existing
    lock file read-only and does NOT restore, so an otherwise readable store can still be scored; 990z: with no lock
    file at all (and none creatable) it raises PermissionError instead of reading unlocked. Scoring on a writable parent can still restore a stranded generation.
    990x F8: when the parent directory is missing there is nothing to pin, and yielding unpinned could let a
    reader span a publish, so this fails loudly (FileNotFoundError) instead of yielding."""
    import fcntl
    final = os.path.realpath(final)
    if not os.path.isdir(os.path.dirname(final)):
        raise FileNotFoundError("store parent directory %s does not exist, cannot pin %s"
                                % (os.path.dirname(final), final))
    lf, writable = _open_pin_lock(final + ".publish.lock")
    if lf is None:
        raise PermissionError("cannot open or create %s.publish.lock, so %s cannot be pinned; refusing to read it unlocked"
                              % (final, final))
    try:
        fcntl.flock(lf, fcntl.LOCK_EX if writable else fcntl.LOCK_SH)   # waits out a publisher in flight
        target = final
        if writable:
            olds = _stranded_olds(final)
            try:
                _restore_stranded_locked(final, olds)
            except OSError as e:
                if os.path.lexists(final):
                    raise
                target = _read_only_fallback(final, olds, "restore failed: %s" % e)
            if not os.path.lexists(final) and target == final and olds:
                # ARCH-2: stranded generations exist but none can be identified (no usable record, or the
                # named generation is gone). Fail with the same clear diagnostic the read-only path gives
                # instead of yielding an absent store. With no stranded generations at all the store is
                # simply absent and the reader's own open fails inside the pin, as before.
                target = _read_only_fallback(final, olds, "no stranded generation can be identified")
        elif not os.path.lexists(final):
            # ARCH-3: read-only pin, final absent (a publish was killed between its renames). Never skip silently:
            # read the stranded generation in place with a warning, or fail with a diagnostic.
            target = _read_only_fallback(final, _stranded_olds(final), "the lock is read-only, so it cannot be restored")
        yield target
    finally:
        lf.close()


def write_proxy_csv(path, rows):
    tmp = _tmp_name(path)
    if rows:
        win = roll_window_dates(int(rows[0][0][:4]) - 1, int(rows[-1][0][:4]) + 1)
    else:
        win = set()
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "high", "low", "close", "volume", "adjclose",
                    "roll_window", "proxy"])
        for r in rows:
            w.writerow(list(r) + [1 if r[0] in win else 0, PROXY_LABEL])
    os.replace(tmp, path)


def derive_gold_egp(xau_rows, egp_rows):
    """XAUUSD close x USDEGP close on dates present in both; close only."""
    egp = {r[0]: float(r[3]) for r in egp_rows}
    out = []
    for r in xau_rows:
        if r[0] in egp:
            out.append((r[0], "", "", float(r[3]) * egp[r[0]], "", ""))
    return out


DERIVED_LABEL = "DERIVED-cross-rate-not-fetched"
# derived file name -> (numerator series, denominator series), both harvested
DERIVED_CROSS = {"SAREGP_DERIVED": ("USDEGP", "USDSAR"),
                 "AEDEGP_DERIVED": ("USDEGP", "USDAED")}


def derive_cross(num_rows, den_rows, invalid_num=(), invalid_den=()):
    """Cross rate = numerator close / denominator close (USDEGP / USDSAR =
    EGP per SAR). Common-date rule: a date is kept only when BOTH series have
    a bar with a positive close on that same session date; every other date is
    dropped and counted. Close only: high/low of a ratio cannot be built from
    two series' highs and lows, so those columns stay empty. Returns
    (rows, n_dropped_numerator_only, n_dropped_denominator_only, n_dropped_invalid_close_both_present).
    990f f-1: a date present in BOTH series (non-empty close) whose close is not positive in either is
    counted apart from the single-series-only dates; the single-series counts are taken on the dates
    present before the validity filter, so an invalid close no longer hides in them or in (0, 0).
    990z: the parsers drop zero/negative/non-finite closes before rows reach the store, so main() passes the
    session dates they dropped (`invalid_num`, `invalid_den`); a date counts as present in a series when it has
    a row or a dropped invalid bar. Ratios are still written only for dates with two usable closes."""
    num = {r[0]: float(r[3]) for r in num_rows if r[3] not in ("", None)}
    den = {r[0]: float(r[3]) for r in den_rows if r[3] not in ("", None)}
    pnum, pden = set(num) | set(invalid_num), set(den) | set(invalid_den)
    both = pnum & pden
    ok = sorted(d for d in both if d in num and d in den and num[d] > 0 and den[d] > 0)
    out = [(d, "", "", num[d] / den[d], "", "") for d in ok]
    return out, len(pnum - pden), len(pden - pnum), len(both) - len(ok)


def write_derived_csv(path, rows, formula):
    tmp = _tmp_name(path)
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "high", "low", "close", "volume", "adjclose",
                    "derived", "formula"])
        for r in rows:
            w.writerow([r[0], "", "", repr(r[3]), "", "", DERIVED_LABEL, formula])
    os.replace(tmp, path)


def egp_regime(date):
    return "float" if date >= EGP_FLOAT_FIRST_CLOSE else "pre-float"


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


_LEFTOVER_RE = re.compile(r"\.(trash|stage)-(\d+)-[0-9a-f]{8}")


def _reclaim_leftovers(final):
    """990v F6: delete <final>.trash-* (only ever created under the publish lock) and <final>.stage-<pid>-* whose
    run is no longer alive; a live run's staging directory is left alone. Caller holds the publish lock."""
    out = []
    for p in glob.glob(glob.escape(final) + ".trash-*") + glob.glob(glob.escape(final) + ".stage-*"):
        if os.path.islink(p) or not os.path.isdir(p):
            continue
        # 990x F9: only names this fetcher generates ('.trash-<pid>-<8 hex>', '.stage-<pid>-<8 hex>') are ours; a
        # sibling such as store.trash-manual is a legal --out path and is never touched.
        m = _LEFTOVER_RE.fullmatch(p[len(final):])
        if not m:
            continue
        # 990y F9: a generated-looking name that has its own '<name>.publish.lock' is a legal --out store of its own
        # (only a published store ever has that lock), so it is never reclaimed as a leftover of `final`.
        if os.path.lexists(p + ".publish.lock"):
            continue
        if m.group(1) == "stage":
            pid = int(m.group(2))
            if pid == os.getpid() or _pid_alive(pid):
                continue
        res = _preserve_or_remove(p, final)       # 990w F1/F5: a leftover holding unrelated files is kept, not deleted
        if res == "removed":
            out.append("reclaimed leftover %s" % p)
        elif res.startswith("failed:"):
            out.append("could not remove leftover %s (still present)" % p)
        else:
            out.append("kept leftover %s with unrelated files at %s" % (p, res[len("preserved:"):]))
    return out


def sweep_stranded(final):
    """990r A3: startup recovery for a publish killed between its two renames (see publish_dir). Runs under the
    same publish lock, so it never races a live publisher (when the lock is held it does nothing and says so).
    Returns a list of report lines. With `final` absent, the NEWEST <final>.old-* directory that looks like a
    store is renamed back to `final`; any other .old-* directory is left and listed, never deleted. With `final`
    present, leftovers are only listed (a publisher that finished its renames but was killed before rmtree), never
    deleted by this sweep: deleting a previous generation is the publisher's job, and an operator can remove it."""
    import fcntl
    final = os.path.realpath(final)
    out = []
    if not os.path.isdir(os.path.dirname(final)):
        return out
    try:                                       # ARCH-1: a symlink at the lock path is refused, never followed
        lf = _open_lock_nofollow(final + ".publish.lock", "a+")
    except OSError as e:
        return ["sweep skipped: cannot open %s.publish.lock safely (%s)" % (final, e)]
    try:
        try:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return ["sweep skipped: another publisher holds %s.publish.lock" % final]
        out += _reclaim_leftovers(final)
        olds = _stranded_olds(final)
        if not olds:
            return out
        out += _restore_stranded_locked(final, olds)
        for p in olds:
            out.append("stranded previous generation left in place: %s" % p)
        return out
    finally:
        lf.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--today", default=None)   # 990s: resolved below to the UTC date, not the host's local date
    ap.add_argument("--fx-years", type=int, default=10)
    ap.add_argument("--metal-years", type=int, default=20)
    ap.add_argument("--score-run", action="store_true")
    a = ap.parse_args(argv)
    a.today = today_boundary(a.today)             # 990s: the default is the UTC date of the run
    if a.fx_years < 5 or a.metal_years < 5:
        print("refused: minimum history is 5 years")
        return 2
    # 990o f-2: a run writes into its own fresh staging directory and publishes it as a unit only when
    # every fetch succeeded; a failed run leaves the existing output directory untouched.
    try:
        final_out = validate_out(a.out)           # 990p F8: validated once, before anything is staged
    except StoreRefused as e:
        print("refusing: %s" % e)
        return 2
    for _line in sweep_stranded(final_out):      # 990r A3: before anything else looks at final_out
        print(_line)
    if os.path.lexists(final_out) and not looks_like_store(final_out):
        print("refusing: %s exists and does not look like a store (no %s marker, other files present); not replacing it"
              % (final_out, STORE_MARKER))
        return 2
    stage = "%s.stage-%d-%s" % (final_out, os.getpid(), uuid.uuid4().hex[:8])
    os.makedirs(stage)
    try:
        a.out = stage
        end = int(time.time()) + 86400
        fx_start = years_back(a.today, a.fx_years)
        m_start = years_back(a.today, a.metal_years)
        fails, store, bad_dates = 0, {}, {}

        def _cut(dates):    # F6: the same score-run cutoff the rows get (dates on or after today are dropped)
            return {d for d in dates if d < a.today} if a.score_run else dates

        def finish(rows):
            return drop_final_partial(rows, a.today) if a.score_run else (rows, 0)

        for name, sym in FX_SYMBOLS.items():
            try:
                bad_dates[name] = set()
                rows, skipped = parse_fx(Y.fetch(sym, fx_start, end), bad_dates[name])
            except (RuntimeError, ValueError) as e:
                print("FAIL %s %s" % (name, e))
                fails += 1
                continue
            rows, dropped = finish(rows)
            if not rows:                                  # 990v F5: no usable bars is a failure, never a header-only CSV
                print("FAIL %s no usable bars" % name)
                fails += 1
                continue
            store[name] = rows
            Y.write_csv(os.path.join(a.out, name + ".csv"), rows)
            print("%-22s yahoo:%-10s %s .. %s rows %d skipped %d dropped_final %d" % (
                name, sym, rows[0][0] if rows else "-", rows[-1][0] if rows else "-",
                len(rows), skipped, dropped))
        for name, sym in METAL_PROXY.items():
            try:
                rows, skipped = parse_futures(Y.fetch(sym, m_start, end))
            except (RuntimeError, ValueError) as e:
                print("FAIL %s %s" % (name, e))
                fails += 1
                continue
            rows, dropped = finish(rows)
            if not rows:
                print("FAIL %s no usable bars" % name)
                fails += 1
                continue
            store[name] = rows
            write_proxy_csv(os.path.join(a.out, name + ".csv"), rows)
            print("%-22s yahoo:%-10s [%s] %s .. %s rows %d skipped %d dropped_final %d" % (
                name, sym, PROXY_LABEL, rows[0][0] if rows else "-",
                rows[-1][0] if rows else "-", len(rows), skipped, dropped))
        if "XAUUSD_FUTURES_PROXY" in store and "USDEGP" in store:
            rows = derive_gold_egp(store["XAUUSD_FUTURES_PROXY"], store["USDEGP"])
            write_proxy_csv(os.path.join(a.out, "XAUEGP_FUTURES_PROXY.csv"), rows)
            print("XAUEGP_FUTURES_PROXY   derived %d rows [%s]" % (len(rows), PROXY_LABEL))
        for dname, (nn, dd) in DERIVED_CROSS.items():
            if nn in store and dd in store:
                rows, n_only, d_only, bad_both = derive_cross(store[nn], store[dd], _cut(bad_dates.get(nn, ())), _cut(bad_dates.get(dd, ())))
                # 6112464884 F2: two positive finite closes can still quotient to inf or 0 (50.0 / 1e-310).
                # Validate every derived close before publishing; on a failure the run is incomplete and the
                # previous generation stays live.
                bad_close = [r[0] for r in rows if not (math.isfinite(r[3]) and r[3] > 0)]
                if bad_close:
                    print("FAIL %s derived close not finite and positive on %d date(s) (first %s); not publishing"
                          % (dname, len(bad_close), bad_close[0]))
                    fails += 1
                    continue
                write_derived_csv(os.path.join(a.out, dname + ".csv"), rows, "%s / %s" % (nn, dd))
                print("%-22s derived %d rows %s .. %s [%s] dropped %s-only %d, %s-only %d, invalid close in both %d" % (
                    dname, len(rows), rows[0][0] if rows else "-", rows[-1][0] if rows else "-",
                    DERIVED_LABEL, nn, n_only, dd, d_only, bad_both))
        man = dict(FROZEN_DEFINITIONS)
        man["derived_cross_rates"] = {k: {"formula": "%s / %s" % v, "label": DERIVED_LABEL,
            "common_date_rule": "kept only on session dates where both series have a positive close; close only, no high/low",
            "session_rules": "inputs are the harvested per-series session dates unchanged; no extra merge applied here"}
            for k, v in DERIVED_CROSS.items()}
        man["rejected_yahoo_spot_metal_symbols"] = REJECTED_YAHOO
        man["fx_symbols"] = FX_SYMBOLS
        man["metal_proxy_symbols"] = METAL_PROXY
        man["score_run_drops_final_bar_dated_on_or_after_today"] = True
        with open(os.path.join(a.out, "FROZEN_DEFINITIONS.json"), "w") as f:
            json.dump(man, f, indent=2, sort_keys=True)
        with open(os.path.join(a.out, STORE_MARKER), "w") as f:
            f.write("fx-metals store written by fetch_fx_metals_store.py\n")
        for fn in sorted(os.listdir(stage)):              # 990v F5: never publish a header-only CSV
            if fn[:-4] in store and fn.endswith(".csv"):    # harvested series only; a derived cross may be legitimately empty
                with open(os.path.join(stage, fn)) as fh:
                    if sum(1 for _ in fh) <= 1:
                        print("FAIL %s header-only CSV" % fn)
                        fails += 1
        if fails:
            print("run incomplete: %d fetch failure(s), nothing published, %s left as it was" % (fails, final_out))
            return 1
        try:
            warn = publish_dir(stage, final_out)
        except StoreRefused as e:
            print("refusing: %s" % e)
            return 2
        if warn:                                      # 990x A3: the new generation IS live; only cleanup failed
            print("published with cleanup warning: %s is the new generation; cleanup or live-record write failed (%s)"
                  % (final_out, warn))
        return 0
    finally:                                          # 990v F6: every exit removes this run's stage dir
        if os.path.lexists(stage) and not os.path.islink(stage):
            # 990w F2/F5: after publish_dir's exchange `stage` holds the PREVIOUS generation. Ordinary failed-harvest
            # staging data holds only this fetcher's files and is removed; a directory with unrelated files (the
            # exchanged-out generation, e.g. when _discard_generation was interrupted) is preserved.
            try:                                      # 990z: after publish_dir returned, cleanup must not turn exit 0 into a traceback
                res_c = _preserve_or_remove(stage, final_out)
                if res_c.startswith("failed:"):
                    print("warning: could not remove %s; sweep_stranded or an operator can clear it" % stage)
            except Exception as e:                    # noqa: BLE001
                print("warning: final cleanup of %s failed (%s: %s); left in place" % (stage, type(e).__name__, e))
        elif os.path.islink(stage):
            os.unlink(stage)


if __name__ == "__main__":
    sys.exit(main())
