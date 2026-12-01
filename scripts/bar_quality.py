#!/usr/bin/env python3
"""Bar data-quality gate (INS-DQ-GATE, item 10g).

Pure functions, stdlib only, no IO. A bar that fails a rule is
QUARANTINED with a reason code: it is never silently dropped and never
repaired. Callers decide what a quarantine does (report only, or
fail closed); see scripts/fetch_ohlcv_store.py, scripts/backtest.py
audit_stage and scripts/backtest_gate.py gate_ticker.

Bars are dicts: date (required), high, low, close, optional open,
volume, adjclose. A key that is absent means "this source does not
carry the field" and its rules are skipped. A key that is present but
empty/None means "missing" for that bar.

Rules. F = fail (quarantine the bar), W = warn (keep, report).
  F1 range      low <= close <= high, and low <= open <= high when open
                is carried
  F2 volume     volume >= 0 (empty volume is missing, never coerced 0)
  F3 order/dup  dates strictly increasing and unique; a duplicate date
                whose rows differ quarantines every copy, an identical
                duplicate is merged and warned (W6)
  F4 stale      identical OHLCV with volume > 0 as the previous bar
                (a stale copy); with volume 0/missing it is W4
  F5 price      high/low/close/open finite and > 0 (when present)
  F6 hilo       high >= low
  F7 date       parseable ISO date, not after `today` when given
  W1 zero-range high == low (kept: a valid zero sigma is scored)
  W2 jump       |close / previous close - 1| over JUMP_WARN
  W3 gap        calendar gap over MAX_GAP_DAYS between kept bars
  W5 truncated  fewer rows than the previous run for the same ticker
  W7 adjclose   adjclose/close ratio changed with no event on the date
  W8 missing    volume missing (not zero)

Window rule (K=0): any quarantined day inside the scoring window
excludes the row with reason "dq-quarantine:<rule>".
"""
import datetime
import math

JUMP_WARN = 0.25
MAX_GAP_DAYS = 21
ADJ_RATIO_TOL = 1e-6
FIELDS = ("open", "high", "low", "close", "volume", "adjclose")


def _num(row, key):
    """(value, state): state ok | absent | missing | nonfinite | bad."""
    if key not in row:
        return None, "absent"
    v = row[key]
    if v is None or (isinstance(v, str) and not v.strip()):
        return None, "missing"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None, "bad"
    if not math.isfinite(f):
        return None, "nonfinite"
    return f, "ok"


def _date(s):
    try:
        return datetime.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _sig(row):
    return tuple(row.get(k) for k in FIELDS) + (str(row.get("date"))[:10],)


def _q(ticker, source, row, rule, detail):
    return {"ticker": ticker, "date": str(row.get("date"))[:10],
            "source": source, "rule": rule, "detail": detail,
            "reason": "dq-quarantine:" + rule,
            "row": {k: row.get(k) for k in ("date",) + FIELDS
                    if k in row}}


def _w(ticker, source, date, rule, detail):
    return {"ticker": ticker, "date": date, "source": source,
            "rule": rule, "detail": detail}


def validate_bars(rows, ticker="", source="", today=None,
                  prev_row_count=None, events=None):
    """(clean, quarantined, warnings). `rows` in SOURCE order. `today`
    is an ISO date; bars after it fail F7. `events` is an iterable of
    ex-dates (dividend/split) for W7. Clean rows are returned sorted
    by date, unmodified (same dict objects)."""
    quarantined, warnings = [], []
    today_d = _date(today) if today else None
    event_dates = set(str(e)[:10] for e in (events or []))

    # Pass 1: F7 date, F3 order and duplicates.
    survivors = []
    for r in rows:
        d = _date(r.get("date"))
        if d is None:
            quarantined.append(_q(ticker, source, r, "F7:bad-date",
                                  "unparseable date %r" % r.get("date")))
            continue
        if today_d is not None and d > today_d:
            quarantined.append(_q(ticker, source, r, "F7:future-date",
                                  "date %s after %s" % (d, today_d)))
            continue
        survivors.append((d, r))
    by_date = {}
    for d, r in survivors:
        by_date.setdefault(d, []).append(r)
    kept = []
    for d in sorted(by_date):
        group = by_date[d]
        sigs = set(_sig(g) for g in group)
        if len(group) > 1 and len(sigs) > 1:
            for g in group:
                quarantined.append(_q(
                    ticker, source, g, "F3:duplicate-conflict",
                    "%d rows for %s with differing values" % (
                        len(group), d)))
            continue
        if len(group) > 1:
            warnings.append(_w(ticker, source, str(d),
                               "W6:duplicate-identical",
                               "%d identical rows merged" % len(group)))
        kept.append((d, group[0]))
    # Out-of-order in source: report rows that arrive after a later
    # date (the sort above repairs order, but the source violated it).
    seen_max = None
    for r in rows:
        d = _date(r.get("date"))
        if d is None or (today_d is not None and d > today_d):
            continue
        if seen_max is not None and d < seen_max:
            warnings.append(_w(ticker, source, str(d),
                               "W9:out-of-order",
                               "source order not increasing at %s" % d))
        seen_max = d if seen_max is None else max(seen_max, d)

    # Pass 2: per-bar value rules.
    ok_bars = []
    for d, r in kept:
        v = {}
        bad = None
        for k in ("open", "high", "low", "close"):
            val, st = _num(r, k)
            v[k] = val
            if st in ("nonfinite", "bad") and bad is None:
                bad = ("F5:price", "%s is %s (%r)" % (k, st, r[k]))
            elif st == "missing" and bad is None:
                bad = ("F5:price", "%s missing" % k)
            elif st == "ok" and val <= 0 and bad is None:
                bad = ("F5:price", "%s non-positive (%s)" % (k, val))
        vol, vst = _num(r, "volume")
        if vst in ("nonfinite", "bad") and bad is None:
            bad = ("F2:volume", "volume is %s (%r)" % (vst, r["volume"]))
        elif vst == "ok" and vol < 0 and bad is None:
            bad = ("F2:volume", "negative volume %s" % vol)
        h, lo, c, o = v["high"], v["low"], v["close"], v["open"]
        if bad is None and h is not None and lo is not None and h < lo:
            bad = ("F6:hilo", "high %s < low %s" % (h, lo))
        if bad is None and h is not None and lo is not None:
            for k in ("close", "open"):
                x = v[k]
                if x is not None and not (lo <= x <= h):
                    bad = ("F1:range", "%s %s outside [%s, %s]"
                           % (k, x, lo, h))
                    break
        if bad:
            quarantined.append(_q(ticker, source, r, bad[0], bad[1]))
            continue
        ok_bars.append((d, r, v, vol, vst))

    # Pass 3: sequence rules over the surviving bars.
    clean = []
    prev = None
    for d, r, v, vol, vst in ok_bars:
        if prev is not None and _sig_nodate(r) == _sig_nodate(prev[1]) \
                and any(r.get(k) is not None for k in
                        ("open", "high", "low", "close")):
            pd_ = prev[0]
            if (d - pd_).days <= 4:
                if vol is not None and vol > 0:
                    quarantined.append(_q(
                        ticker, source, r, "F4:stale-copy",
                        "identical OHLCV to %s with volume %s"
                        % (pd_, vol)))
                    continue
                warnings.append(_w(ticker, source, str(d), "W4:flat-repeat",
                                   "identical to %s, volume zero/missing"
                                   % pd_))
        if v["high"] is not None and v["low"] is not None \
                and v["high"] == v["low"]:
            warnings.append(_w(ticker, source, str(d), "W1:zero-range",
                               "high == low == %s" % v["high"]))
        if vst == "missing":
            warnings.append(_w(ticker, source, str(d), "W8:volume-"
                               "missing", "volume empty (not zero)"))
        if prev is not None:
            pc = prev[2]["close"]
            if pc and v["close"] is not None:
                ch = v["close"] / pc - 1
                if abs(ch) > JUMP_WARN:
                    warnings.append(_w(ticker, source, str(d),
                                       "W2:jump", "close moved %.1f%%"
                                       % (ch * 100)))
            gap = (d - prev[0]).days
            if gap > MAX_GAP_DAYS:
                warnings.append(_w(ticker, source, str(d), "W3:gap",
                                   "%d calendar days since %s"
                                   % (gap, prev[0])))
            a0, _s0 = _num(prev[1], "adjclose")
            a1, _s1 = _num(r, "adjclose")
            if a0 and a1 and prev[2]["close"] and v["close"]:
                r0, r1 = a0 / prev[2]["close"], a1 / v["close"]
                if abs(r1 / r0 - 1) > ADJ_RATIO_TOL and \
                        str(d) not in event_dates:
                    warnings.append(_w(
                        ticker, source, str(d), "W7:adjclose-ratio",
                        "adjclose/close changed %.6f -> %.6f with no "
                        "dividend/split on the date" % (r0, r1)))
        clean.append(r)
        prev = (d, r, v)
    if prev_row_count is not None and \
            len(clean) + len(quarantined) < prev_row_count:
        warnings.append(_w(ticker, source, None, "W5:truncated",
                           "%d rows, previous run had %d"
                           % (len(clean) + len(quarantined),
                              prev_row_count)))
    quarantined.sort(key=lambda q: (q["date"], q["rule"]))
    return clean, quarantined, warnings


def _sig_nodate(r):
    return tuple(r.get(k) for k in FIELDS if k != "adjclose")


def summarize(quarantined, warnings):
    """Counts by rule. Always returns every key, zero included, so a
    report line is present even when clean."""
    qr, wr = {}, {}
    for q in quarantined:
        qr[q["rule"]] = qr.get(q["rule"], 0) + 1
    for w in warnings:
        wr[w["rule"]] = wr.get(w["rule"], 0) + 1
    return {"quarantined": len(quarantined), "warnings": len(warnings),
            "by_rule": qr, "warn_by_rule": wr}


def report_line(ticker, quarantined, warnings, rows_total):
    s = summarize(quarantined, warnings)
    return ("bar-quality %s rows %d quarantined %d warnings %d %s"
            % (ticker, rows_total, s["quarantined"], s["warnings"],
               ",".join("%s=%d" % kv for kv in sorted(
                   list(s["by_rule"].items())
                   + list(s["warn_by_rule"].items()))) or "-"))


def window_check(clean, quarantined, end_date, n=60, forward=False):
    """K=0 window rule. The window is n SESSIONS, counted over clean
    plus quarantined dates, ending at `end_date` (forward=False) or
    starting after it (forward=True, the realised horizon). Returns
    (ok, reason). A quarantined day inside the window gives
    (False, "dq-quarantine:<rule>[,<rule>]"); a window that is short
    even counting quarantined days gives (False, "dq-short-window:
    <have> of <n>"). A quarantined day is a visible gap, never
    removed: it still occupies its session, so later sessions do not
    shift."""
    end = _date(end_date)
    if end is None:
        return False, "dq-bad-end-date"
    dates = {}
    for r in clean:
        d = _date(r.get("date"))
        if d:
            dates[d] = None
    for q in quarantined:
        d = _date(q.get("date"))
        if d:
            dates.setdefault(d, [])
            if dates[d] is None:
                dates[d] = []
            dates[d].append(q["rule"])
    if forward:
        win = [d for d in sorted(dates) if d > end][:n]
    else:
        win = [d for d in sorted(dates) if d <= end][-n:]
    if len(win) < n:
        return False, "dq-short-window:%d of %d" % (len(win), n)
    rules = sorted(set(x for d in win for x in (dates[d] or [])))
    if rules:
        return False, "dq-quarantine:" + ",".join(rules)
    return True, None
