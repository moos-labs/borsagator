#!/usr/bin/env python3
"""FX / metals daily harvest, phase 1 (INS-IMPROVE-151, #972). LLM-free.

FX: one canonical CSV per asset (date,high,low,close,volume,adjclose, same
header as fetch_ohlcv_store.py) from the Yahoo chart API, 13 verified spot
symbols.

METALS ARE A LABELLED RESEARCH PROXY, NOT SPOT AND NOT THE LBMA AM FIXING.
They come from Yahoo's COMEX continuous front-month FUTURES GC=F (gold) and
SI=F (silver), for model development only. The product stays spot-only until
a verified spot source exists. Every proxy artefact says so: file names end
_FUTURES_PROXY, the 8th column `proxy` (after the 7th, `roll_window`) repeats the label on every row, and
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

import publish_core as PC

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
    """990p F8: an existing --out is replaceable only when it carries the store marker. There is no filename-only
    fallback: a directory holding just EURUSD.csv (a name this fetcher also writes) could be a hand-curated file
    and must never be replaced or deleted (an empty directory is fine). A marker-less legacy store has to be marked by hand first."""
    if os.path.islink(path) or not os.path.isdir(path):
        return False
    if os.path.isfile(os.path.join(path, STORE_MARKER)):
        return True
    return not os.listdir(path)      # an empty directory holds nothing to lose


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


@contextlib.contextmanager
def pinned_store(final):
    """Read the store as ONE generation: resolve <store>/published ONCE and open every file beneath the
    returned path. A publish switches the link with one os.replace and the generation the reader resolved stays
    on disk (generations are pruned only by an explicit operator step), so no lock is needed to keep a reader on
    one generation. A store written before this build has no link: it is a plain directory and is read in place
    (nothing can switch it under the reader, because only this build publishes generations)."""
    link = os.path.join(final, "published")
    if os.path.lexists(link):
        yield PC.resolve_dir(link)
        return
    yield final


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


def _store_validator(store):
    """validate(gen) for publish_core.publish_dir: the marker, the manifest and every harvested series the run
    wrote are present as regular files, and no harvested CSV is header-only."""
    def validate(gen):
        for name in (STORE_MARKER, "FROZEN_DEFINITIONS.json"):
            p = os.path.join(gen, name)
            if not os.path.isfile(p) or os.path.islink(p):
                raise RuntimeError("store is missing %s" % name)
        for name in sorted(store):
            p = os.path.join(gen, name + ".csv")
            if not os.path.isfile(p) or os.path.islink(p):
                raise RuntimeError("store is missing %s.csv" % name)
            with open(p, encoding="utf-8") as fh:
                if sum(1 for _ in fh) <= 1:
                    raise RuntimeError("%s.csv is header-only" % name)
        return True
    return validate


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
    # publish_core: --out is the store DIRECTORY and <out>/published is the link to one generation directory. A
    # real directory at the link path is never converted (no live conversion in this build), and a store directory
    # that holds files but no published generation is never replaced (it may be hand-curated: 990p F8).
    link = os.path.join(final_out, "published")
    if os.path.lexists(link) and not os.path.islink(link):
        print("refusing: %s exists and is not a published generation link; this build does not convert a live "
              "store (move it aside and run again, or give a new --out)" % link)
        return 2
    if os.path.isdir(final_out) and os.listdir(final_out) and not os.path.islink(link):
        print("refusing: %s exists, holds files and has no published store (no %s marker); not replacing it"
              % (final_out, STORE_MARKER))
        return 2
    try:
        os.makedirs(final_out, exist_ok=True)
    except OSError as e:
        print("refusing: cannot create %s (%s)" % (final_out, e))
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

        def build(gen):
            """The run's stage is complete: move it into the generation directory, so publish_core validates and
            switches it with one os.replace and removes it whole if anything fails."""
            for n in sorted(os.listdir(stage)):
                os.replace(os.path.join(stage, n), os.path.join(gen, n))

        try:
            PC.publish_dir(link, build, validate=_store_validator(store), policy="closed")
        except PC.PublishError as e:
            print("refusing: %s" % e)
            return 2
        print("published %s -> %s" % (link, os.path.basename(PC.resolve_dir(link))))
        return 0
    finally:                                          # every exit removes this run's own stage dir
        if os.path.lexists(stage) and not os.path.islink(stage):
            # the stage only ever holds files this run wrote: publish_core moved them into the generation it
            # switched, so what is left here is an incomplete run's debris
            shutil.rmtree(stage, ignore_errors=True)
            if os.path.lexists(stage):
                print("warning: could not remove the run's stage directory %s" % stage)


if __name__ == "__main__":
    sys.exit(main())
