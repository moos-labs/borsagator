#!/usr/bin/env python3
"""Checks for scripts/bar_quality.py and its hooks (INS-DQ-GATE).
No network. The 16 numbered groups follow the design message."""
import csv
import datetime
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bar_quality as B  # noqa: E402
import backtest_gate as G  # noqa: E402
import fetch_ohlcv_store as F  # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL", name, detail)


def bar(d, o=10.0, h=11.0, lo=9.0, c=10.5, v=100, a=None):
    r = {"date": d, "open": o, "high": h, "low": lo, "close": c,
         "volume": v}
    if a is not None:
        r["adjclose"] = a
    return r


def days(n, start="2024-01-01"):
    d0 = datetime.date.fromisoformat(start)
    out, d = [], d0
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += datetime.timedelta(days=1)
    return out


def series(n=80):
    out = []
    for i, d in enumerate(days(n)):
        c = 10 + 0.01 * i
        out.append(bar(d, c, c + 0.5, c - 0.5, c + 0.1, 100 + i))
    return out


def rules(q):
    return sorted(x["rule"] for x in q)


def one(rows, **kw):
    return B.validate_bars(rows, ticker="T", source="s", **kw)


def t1_fail_rules():
    s = series(10)
    s[3]["close"] = 99.0
    c, q, w = one(s)
    check("1 F1 close>high", rules(q) == ["F1:range"] and len(c) == 9, q)
    s = series(10); s[3]["close"] = 1.0
    check("1 F1 close<low", rules(one(s)[1]) == ["F1:range"])
    s = series(10); s[4]["open"] = 99.0
    check("1 F1 open out of range", rules(one(s)[1]) == ["F1:range"])
    s = series(10); s[2]["volume"] = -5
    check("1 F2 negative volume", rules(one(s)[1]) == ["F2:volume"])
    s = series(10); s[2]["high"], s[2]["low"] = 5.0, 15.0
    check("1 F6 high<low", rules(one(s)[1]) == ["F6:hilo"])
    s = series(10); s[5]["date"] = "2024-13-45"
    check("1 F7 bad date", rules(one(s)[1]) == ["F7:bad-date"])
    s = series(10)
    c, q, _ = one(s, today=s[5]["date"])
    check("1 F7 future dates", len(q) == 4 and
          all(x["rule"] == "F7:future-date" for x in q), rules(q))
    check("1 quarantine record has reason code + row",
          q[0]["reason"] == "dq-quarantine:F7:future-date"
          and q[0]["row"]["close"] is not None, q[0])


def t2_warn_rules():
    s = series(10)
    s[3].update(high=10.0, low=10.0, open=10.0, close=10.0, volume=0)
    c, q, w = one(s)
    check("2 W1 zero-range kept", q == [] and len(c) == 10 and
          "W1:zero-range" in rules(w), (q, rules(w)))
    s = series(10); s[6]["close"] = 10.6 * 1.6
    s[6]["high"] = s[6]["close"] + 1
    c, q, w = one(s)
    check("2 W2 jump kept", q == [] and "W2:jump" in rules(w), rules(w))
    s = series(10)
    for r in s[5:]:
        r["date"] = (datetime.date.fromisoformat(r["date"])
                     + datetime.timedelta(days=40)).isoformat()
    c, q, w = one(s)
    check("2 W3 gap kept", q == [] and "W3:gap" in rules(w), rules(w))
    s = series(10); s[4]["volume"] = None
    c, q, w = one(s)
    check("2 W8 missing volume kept", q == [] and
          "W8:volume-missing" in rules(w), rules(w))
    s = [bar(d, a=10.0) for d in days(3)]
    s[2]["adjclose"] = 9.0
    s[2]["close"] = 10.5
    s[2]["open"] = 10.1
    c, q, w = one(s)
    check("2 W7 adjclose ratio change",
          "W7:adjclose-ratio" in rules(w), rules(w))
    c, q, w = one(s, events=[s[2]["date"]])
    check("2 W7 silent when event on date",
          "W7:adjclose-ratio" not in rules(w), rules(w))
    c, q, w = one(series(10), prev_row_count=50)
    check("2 W5 truncated", "W5:truncated" in rules(w), rules(w))


def t3_ranges_exact():
    s = [bar("2024-01-02", h=11, lo=9, c=11), bar("2024-01-03", c=9.0)]
    s[1]["open"] = 9.0
    check("3 close == high / low boundaries pass", one(s)[1] == [])
    s = [bar("2024-01-02", o=11.0001)]
    check("3 open just above high fails", rules(one(s)[1]) ==
          ["F1:range"])


def t4_values():
    for name, val in (("nan", float("nan")), ("inf", float("inf")),
                      ("zero", 0.0), ("neg", -1.0), ("str", "abc")):
        s = series(6); s[2]["close"] = val
        check("4 F5 %s close" % name, rules(one(s)[1]) == ["F5:price"],
              rules(one(s)[1]))
    s = series(6); s[2]["volume"] = float("nan")
    check("4 non-finite volume", rules(one(s)[1]) == ["F2:volume"])
    s = series(6); s[2]["volume"] = ""
    c, q, w = one(s)
    check("4 empty volume stays missing (not 0)",
          q == [] and c[2]["volume"] == "" and
          "W8:volume-missing" in rules(w))
    check("4 close-only rows skip bar rules",
          one([{"date": "2024-01-02", "close": 5.0}])[1] == [])


def t5_duplicates():
    s = series(6)
    c, q, w = one(s + [dict(s[2])])
    check("5 identical duplicate merged + warned",
          len(c) == 6 and q == [] and "W6:duplicate-identical"
          in rules(w), (len(c), rules(w)))
    d = dict(s[2]); d["close"] = 10.2
    c, q, w = one(s + [d])
    check("5 conflicting duplicate: all copies quarantined, none kept",
          len(c) == 5 and rules(q) == ["F3:duplicate-conflict"] * 2,
          (len(c), rules(q)))
    # keep-last regression: the OLD store behaviour keeps one copy
    # silently; the gate must surface it.
    check("5 old keep-last behaviour is now visible", len(q) == 2)


def t6_order_future_unparseable():
    s = series(6)
    c, q, w = one([s[0], s[2], s[1], s[3], s[4], s[5]])
    check("6 out-of-order source: sorted + warned, none lost",
          [r["date"] for r in c] == [r["date"] for r in s] and
          "W9:out-of-order" in rules(w), rules(w))
    c, q, w = one(series(3) + [bar("not-a-date")])
    check("6 unparseable date quarantined, not dropped",
          len(q) == 1 and q[0]["row"]["date"] == "not-a-date")


def t7_zero_range_parkinson_unchanged():
    s = series(70)
    s[10].update(open=10.0, high=10.0, low=10.0, close=10.0, volume=0)
    c, q, w = one(s)
    check("7 zero-range zero-volume bar kept (not dropped)",
          len(c) == 70 and q == [])
    import math
    ok = [(r["open"], r["high"], r["low"], r["close"]) for r in c[-60:]]
    sig = math.sqrt(sum(math.log(h / l) ** 2 for _o, h, l, _c in ok)
                    / (4 * math.log(2) * len(ok)))
    ok2 = [(r["open"], r["high"], r["low"], r["close"]) for r in s[-60:]]
    sig2 = math.sqrt(sum(math.log(h / l) ** 2 for _o, h, l, _c in ok2)
                     / (4 * math.log(2) * len(ok2)))
    check("7 Parkinson sigma over the window identical with/without "
          "the gate", sig == sig2, (sig, sig2))


def payload(highs, lows, closes, vols, ts0=1675339200, step=86400):
    n = len(closes)
    return {"chart": {"result": [{
        "meta": {"gmtoffset": 7200},
        "timestamp": [ts0 + i * step for i in range(n)],
        "indicators": {"quote": [{"high": highs, "low": lows,
                                  "close": closes, "volume": vols}],
                       "adjclose": [{"adjclose": closes}]}}]}}


def t8_store_write():
    p = payload([2, 2, 4], [1, 1, 3], [1.5, 9.0, 3.5], [10, 10, 10])
    rows, quar, warns = F.check_payload(p, "T.CA", today="2030-01-01")
    check("8 gate returns clean tuples + quarantine",
          len(rows) == 2 and rules(quar) == ["F1:range"], rules(quar))
    with tempfile.TemporaryDirectory() as d:
        sc = os.path.join(d, "T_CA.quarantine.csv")
        F.write_quarantine(sc, quar)
        got = list(csv.DictReader(open(sc)))
        check("8 sidecar written atomically",
              len(got) == 1 and got[0]["rule"] == "F1:range"
              and not os.path.exists(sc + ".tmp"), got)
        F.write_quarantine(sc, [])
        check("8 clean run removes stale sidecar", not os.path.exists(sc))
        out = os.path.join(d, "T_CA.csv")
        F.write_csv(out, [("2024-01-02", 2, 1, 1.5, 10, 1.5)])
        before = open(out).read()
        try:
            F.write_csv(os.path.join(d, "nodir", "x.csv"), rows)
        except OSError:
            pass
        check("8 previous store file preserved on failed write",
              open(out).read() == before)


def run_main(p, extra):
    import io
    import contextlib
    orig = F.fetch
    F.fetch = lambda t, s, e, tries=3: p
    buf = io.StringIO()
    try:
        with tempfile.TemporaryDirectory() as d, \
                contextlib.redirect_stdout(buf):
            rc = F.main(["--out", d, "--tickers", "T.CA"] + extra)
            files = sorted(os.listdir(d))
            body = open(os.path.join(d, "T_CA.csv")).read()
    finally:
        F.fetch = orig
    return rc, files, body, buf.getvalue()


def t9_main_exit():
    bad = payload([2, 2, 4], [1, 1, 3], [1.5, 9.0, 3.5], [10, 10, 10])
    good = payload([2, 2, 4], [1, 1, 3], [1.5, 1.6, 3.5], [10, 10, 10])
    rc, files, body, out = run_main(bad, [])
    check("9 report-only: exit 0, store unchanged, counts printed",
          rc == 0 and "quarantined 1" in out and "report-only" in out
          and body.count("\n") == 4 and files == ["T_CA.csv"],
          (rc, files, out))
    rc, files, body, out = run_main(bad, ["--enforce-bar-quality"])
    check("9 enforced: exit 1, clean rows only, sidecar written",
          rc == 1 and body.count("\n") == 3 and
          "T_CA.quarantine.csv" in files, (rc, files))
    rc, files, body, out = run_main(good, ["--enforce-bar-quality"])
    check("9 enforced + clean: exit 0, no sidecar",
          rc == 0 and files == ["T_CA.csv"], (rc, files))


def stage_with(rows):
    d = tempfile.mkdtemp(prefix="bq-stage-")
    for rel in ("collected/pandas-ta", "collected/talib"):
        os.makedirs(os.path.join(d, rel))
        with open(os.path.join(d, rel, "indicators.csv"), "w",
                  newline="") as f:
            w = csv.writer(f)
            w.writerow(["Date", "Open", "High", "Low", "Close",
                        "Volume", "RSI"])
            for r in rows:
                w.writerow([r["date"], r["open"], r["high"], r["low"],
                            r["close"], r["volume"], 50])
    return d


def t10_audit():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "backtest", os.path.join(HERE, "backtest.py"))
    bt = importlib.util.module_from_spec(spec)
    sys.modules["backtest"] = bt
    spec.loader.exec_module(bt)
    s = series(70); s[30]["close"] = 99.0
    st = stage_with(s)
    rep = {}
    v = bt.bar_quality_stage(st, rep, enforce=False)
    check("10 report-only: no violation, counts recorded",
          v == [] and rep["collected/pandas-ta/indicators.csv"]
          ["quarantined"] == 1, (v, rep))
    rep = {}
    v = bt.bar_quality_stage(st, rep, enforce=True)
    check("10 enforced: F hit is a violation per file (cell fails)",
          len(v) == 2 and all("bar quality" in x for x in v), v)
    st2 = stage_with(series(70))
    rep = {}
    v = bt.bar_quality_stage(st2, rep, enforce=True)
    check("10 clean stage: zero violations, zero counts still reported",
          v == [] and rep["collected/talib/indicators.csv"]
          ["quarantined"] == 0, (v, rep))
    s = series(70); s[5].update(high=10.0, low=10.0, open=10.0,
                                close=10.0, volume=0)
    rep = {}
    v = bt.bar_quality_stage(stage_with(s), rep, enforce=True)
    check("10 W hit only: publishes, warning recorded",
          v == [] and rep["collected/talib/indicators.csv"]
          ["warnings"] >= 1, rep)


def t11_window():
    s = series(100)
    end = s[-1]["date"]
    bad = dict(s[60]); bad["close"] = 99.0
    rows = s[:60] + s[61:]
    c, q, w = one(rows + [bad])
    ok, why = B.window_check(c, q, end, n=60)
    check("11 quarantined day inside window excludes row (K=0)",
          not ok and why == "dq-quarantine:F1:range", why)
    ok, why = B.window_check(c, q, s[50]["date"], n=40)
    check("11 window ending before the bad day is unaffected",
          ok and why is None, why)
    ok, why = B.window_check(c, q, end, n=30)
    check("11 bad day older than the window does not exclude", ok, why)
    # window not shifted: with the bad day removed outright the same
    # 60-clean window would reach one session further back and pass.
    check("11 quarantined day still occupies its session",
          not B.window_check(c, q, end, n=60)[0])


def t12_horizon():
    s = series(100)
    cutoff = s[50]["date"]
    bad = dict(s[60]); bad["volume"] = -1
    c, q, w = one(s[:60] + s[61:] + [bad])
    ok, why = B.window_check(c, q, cutoff, n=21, forward=True)
    check("12 quarantined session inside the realised horizon blocks",
          not ok and why.startswith("dq-quarantine:"), why)
    ok, why = B.window_check(c, q, cutoff, n=5, forward=True)
    check("12 horizon shorter than the bad day passes", ok, why)


def t13_reasons_not_none():
    ok, why = B.window_check([], [], "2024-06-01", n=60)
    check("13 short window returns a reason, not None/silence",
          not ok and why == "dq-short-window:0 of 60", why)
    s = series(10)
    ok, why = B.window_check(s, [], s[-1]["date"], n=60)
    check("13 short window counts are exact",
          why == "dq-short-window:10 of 60", why)
    check("13 bad end date named", B.window_check(
        s, [], "zzz")[1] == "dq-bad-end-date")


def t14_clean_no_false_positive():
    s = series(400)
    c, q, w = one(s)
    check("14 clean series: zero quarantines, rows untouched",
          q == [] and c == s and all(a is b for a, b in zip(c, s)))
    rows = [{"date": r["date"], "close": r["close"]} for r in s]
    rec = G.bar_quality_record("T", rows)
    check("14 close-only feed has no bar record (unchanged)",
          rec is None)
    rec = G.bar_quality_record("T", s)
    check("14 bar feed record, zeros present",
          rec["quarantined"] == 0 and rec["by_rule"] == {}, rec)


def t15_idempotent():
    s = series(60); s[7]["close"] = 99.0; s.append(dict(s[3]))
    a = one(s)[1]
    b = one(s)[1]
    check("15 same input gives identical quarantine",
          json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "q.csv")
        F.write_quarantine(p, a)
        first = open(p).read()
        F.write_quarantine(p, b)
        check("15 sidecar identical after a second run",
              open(p).read() == first)


def t16_report_line_always():
    line = B.report_line("T", [], [], 100)
    check("16 zero is printed as zero", "quarantined 0" in line, line)
    c, q, w = one([bar("2024-01-02", c=99.0)])
    line = B.report_line("T", q, w, 1)
    check("16 rule counts in line", "F1:range=1" in line, line)
    s = B.summarize([], [])
    check("16 summary always has every key",
          set(s) == {"quarantined", "warnings", "by_rule",
                     "warn_by_rule"})


def t_gate_hook():
    rows = []
    for r in series(300):
        rows.append({"date": r["date"], "close": r["close"],
                     "high": r["high"], "low": r["low"],
                     "open": r["open"], "volume": r["volume"]})
    rows[100]["high"] = 1.0  # close above high
    base = dict(events_available=True, series_start=None,
                events_error=None, history_floor=None)
    rec = G.gate_ticker("T", rows, True, rows[-1]["date"])
    rec2 = G.gate_ticker("T", rows, True, rows[-1]["date"],
                         enforce_bar_quality=True)
    check("gate: report-only does not change admission",
          not any("bar quality" in x for x in rec["reasons"]),
          rec["reasons"])
    check("gate: enforced adds a named bar-quality reason",
          any("bar quality" in x for x in rec2["reasons"]),
          rec2["reasons"])
    check("gate: gate record shape unchanged",
          "bar_quality" not in rec and "bar_quality" not in rec2)


def t_m1_exit_code():
    """M1: an enforced bar-quality gate failure in the full backtest is an
    error (exit 1); report-only never is. Fixed synthetic rows, stub fetcher."""
    import backtest as BT
    rows = []
    for r in series(300):
        rows.append({"date": r["date"], "close": r["close"], "high": r["high"],
                     "low": r["low"], "open": r["open"], "volume": r["volume"]})
    rows[100]["high"] = 1.0  # close above high: F1
    clean_rows = [dict(r) for r in rows]
    clean_rows[100]["high"] = clean_rows[100]["close"] + 0.5
    with tempfile.TemporaryDirectory() as d:
        def cfg(enforce, rs):
            return {"out_root": os.path.join(d, "bt"), "runners": {}, "borsagator_root": d,
                    "latest_cutoff": rs[-1]["date"], "timeout": 5, "enforce_bar_quality": enforce,
                    "fetcher": (lambda t, rs=rs: (list(rs), [], True))}
        cut = rows[-1]["date"]
        r_enf = BT.run_cell(cut, "TST", cfg(True, rows))
        r_rep = BT.run_cell(cut, "TST", cfg(False, rows))
        r_cln = BT.run_cell(cut, "TST", cfg(True, clean_rows))
    check("M1 enforced bar-quality failure is status error", r_enf["status"] == "error"
          and "bar quality" in r_enf.get("reason", ""), str(r_enf.get("status")) + str(r_enf.get("reason")))
    check("M1 report-only is never an error", r_rep["status"] != "error", str(r_rep.get("reason")))
    check("M1 enforced with a clean series is not a bar-quality error",
          "bar quality" not in str(r_cln.get("reason", "")), str(r_cln.get("reason")))


def t_m2_market_today():
    """M2: F7 uses the payload's market date, not the machine's."""
    now = datetime.datetime(2026, 12, 1, 20, 0, tzinfo=datetime.timezone.utc)  # Tokyo is already 2026-12-02
    ts = int(datetime.datetime(2026, 12, 1, 20, 0, tzinfo=datetime.timezone.utc).timestamp())  # 12-02 05:00 local
    p = payload([2, 2], [1, 1], [1.5, 1.5], [10, 10], ts0=ts - 86400)
    p["chart"]["result"][0]["meta"]["gmtoffset"] = 32400
    check("M2 market_today applies the payload gmtoffset", F.market_today(p, now) == "2026-12-02", F.market_today(p, now))
    _rows, quar, _w = F.check_payload(p, "T.T", now=now)
    check("M2 the live in-progress bar dated market-today is not quarantined",
          not any(q["rule"].startswith("F7") for q in quar), str(rules(quar)))
    _rows, quar_old, _w = F.check_payload(p, "T.T", today=now.strftime("%Y-%m-%d"))
    check("M2 (control) a machine-local UTC today would have quarantined it",
          any(q["rule"].startswith("F7") for q in quar_old), str(rules(quar_old)))
    p2 = payload([2, 2], [1, 1], [1.5, 1.5], [10, 10], ts0=ts + 86400)
    p2["chart"]["result"][0]["meta"]["gmtoffset"] = 32400
    _rows, quar2, _w = F.check_payload(p2, "T.T", now=now)
    check("M2 a bar after the market date is still quarantined",
          any(q["rule"].startswith("F7") for q in quar2), str(rules(quar2)))
    # minors: sidecar and warning breakdown
    c, q, w = one([bar("2024-01-02"), bar("2024-01-03")])
    check("minor 6 adjclose change does not hide a stale copy",
          "F4:stale-copy" in rules(B.validate_bars([bar("2024-01-02", a=1.0), bar("2024-01-03", a=2.0)])[1]))
    check("minor 15 report line carries warning counts",
          "W4:flat-repeat=1" in B.report_line("T", [], [{"rule": "W4:flat-repeat"}], 5))


def main():
    for f in (t_m1_exit_code, t_m2_market_today, t1_fail_rules, t2_warn_rules, t3_ranges_exact, t4_values,
              t5_duplicates, t6_order_future_unparseable,
              t7_zero_range_parkinson_unchanged, t8_store_write,
              t9_main_exit, t10_audit, t11_window, t12_horizon,
              t13_reasons_not_none, t14_clean_no_false_positive,
              t15_idempotent, t16_report_line_always, t_gate_hook):
        f()
    print("test_bar_quality: %d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
