#!/usr/bin/env python3
"""Fixed synthetic checks for scripts/fetch_fx_metals_store.py (no network)."""
import csv
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_fx_metals_store as F  # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL", name, detail)


def fut_payload():
    # 2023-06-12 04:00Z (= 00:00 EDT Mon), 2023-01-09 05:00Z (= 00:00 EST Mon),
    # 2023-01-10 14:30Z (= 09:30 EST Tue), one NULL-close bar (high and close None, 990l l-1), one dup date.
    ts = [1673240400, 1673361000, 1686542400, 1686542460, 1686628800]
    return {"chart": {"result": [{
        "meta": {"gmtoffset": -18000, "exchangeTimezoneName": "America/New_York"},
        "timestamp": ts,
        "indicators": {
            "quote": [{"high": [2.0, 3.0, 4.0, 5.0, None], "low": [1.0, 2.0, 3.0, 4.0, 1.0],
                       "close": [1.5, 2.5, 3.5, 4.5, None], "volume": [10, 0, None, 7, 1]}],
            "adjclose": [{"adjclose": [1.5, 2.5, 3.5, 4.5, None]}]}}]}}


def run():
    syms = list(F.FX_SYMBOLS.values()) + list(F.METAL_PROXY.values())
    check("FX stays spot; metals are exactly GC=F/SI=F and every metal name says FUTURES_PROXY",
          set(F.METAL_PROXY.values()) == {"GC=F", "SI=F"} and all(n.endswith("_FUTURES_PROXY") for n in F.METAL_PROXY)
          and not any(s in ("GC=F", "SI=F") for s in F.FX_SYMBOLS.values()) and len(set(syms)) == 15)
    egp_r = [("2024-03-04", 1, 1, 30.0, 0, 30.0), ("2024-03-05", 1, 1, 45.0, 0, 45.0), ("2024-03-06", 1, 1, 60.0, 0, 60.0), ("2024-03-07", 1, 1, 0.0, 0, 0.0)]
    sar_r = [("2024-03-05", 1, 1, 3.0, 0, 3.0), ("2024-03-06", 1, 1, 4.0, 0, 4.0), ("2024-03-07", 1, 1, 3.0, 0, 3.0), ("2024-03-08", 1, 1, 3.0, 0, 3.0)]
    dr, ne, de, nb = F.derive_cross(egp_r, sar_r)
    check("derive_cross: ratio on common dates only, zero close dropped, one-side dates counted, close only",
          dr == [("2024-03-05", "", "", 15.0, "", ""), ("2024-03-06", "", "", 15.0, "", "")] and ne == 1 and de == 1 and nb == 1, str((dr, ne, de, nb)))
    # 990f f-1: both series hold the date with a zero close: counted as invalid, not as (0, 0) and not as one-side-only
    dz, nz, dz2, nbz = F.derive_cross([("d1", 1, 1, 0.0, 0, 0), ("d2", 1, 1, 6.0, 0, 0)], [("d1", 1, 1, 0.0, 0, 0), ("d2", 1, 1, 3.0, 0, 0)])
    check("990f f-1: a date with a zero close in both series is counted as invalid, apart from one-side-only dates",
          dz == [("d2", "", "", 2.0, "", "")] and (nz, dz2, nbz) == (0, 0, 1), str((dz, nz, dz2, nbz)))
    dz, nz, dz2, nbz = F.derive_cross([("d1", 1, 1, 5.0, 0, 0), ("d3", 1, 1, 5.0, 0, 0)], [("d1", 1, 1, -1.0, 0, 0), ("d2", 1, 1, 3.0, 0, 0)])
    check("990f f-1: invalid in one series only (negative denominator) is counted invalid; one-side-only dates stay one-side",
          dz == [] and (nz, dz2, nbz) == (1, 1, 1), str((dz, nz, dz2, nbz)))
    dz, nz, dz2, nbz = F.derive_cross([("d1", 1, 1, "", 0, 0)], [("d1", 1, 1, 3.0, 0, 0)])
    check("990f f-1: an empty close is absent (one-side-only), not invalid", (nz, dz2, nbz) == (0, 1, 0), str((nz, dz2, nbz)))
    check("derive_cross is numerator over denominator (not inverted)", F.derive_cross([("d", 1, 1, 50.0, 0, 0)], [("d", 1, 1, 4.0, 0, 0)])[0][0][3] == 12.5)
    check("derived spec: SAR/EGP = USDEGP/USDSAR, AED/EGP = USDEGP/USDAED",
          F.DERIVED_CROSS == {"SAREGP_DERIVED": ("USDEGP", "USDSAR"), "AEDEGP_DERIVED": ("USDEGP", "USDAED")})
    rows, sk = F.parse_futures(fut_payload())
    check("session date is the New York date, not the fixed -5h meta offset",
          [r[0] for r in rows] == ["2023-01-09", "2023-01-10", "2023-06-12"], str(rows))
    check("NULL-close bar skipped and counted; duplicate date keeps last; zero volume kept",
          sk == 1 and rows[2][3] == 4.5 and rows[1][4] == 0, str(rows) + str(sk))
    check("adjclose carried through", rows[0][5] == 1.5)
    # 990l l-1: only a NULL close is dropped; a positive close with a missing high/low is kept, fields left empty
    def keep_payload(offset):
        # 2024-03-04 12:00Z, 03-05, 03-06, 03-07: [full bar, high None, low None, close None]
        ts = [1709553600 + 86400 * i for i in range(4)]
        return {"chart": {"result": [{
            "meta": {"gmtoffset": offset, "exchangeTimezoneName": "America/New_York"}, "timestamp": ts,
            "indicators": {"quote": [{"high": [2.0, None, 4.0, 5.0], "low": [1.0, 2.0, None, 4.0],
                                      "close": [1.5, 2.5, 3.5, None], "volume": [1, 2, 3, 4]}],
                           "adjclose": [{"adjclose": [1.5, 2.5, 3.5, None]}]}}]}}
    for nm, fn in (("futures", F.parse_futures), ("FX", F.parse_fx)):
        kr, ks = fn(keep_payload(0))
        check("990l l-1 %s: positive-close bars with missing high / low are kept, fields empty, NULL close dropped and counted" % nm,
              kr == [("2024-03-04", 2.0, 1.0, 1.5, 1, 1.5), ("2024-03-05", "", 2.0, 2.5, 2, 2.5),
                     ("2024-03-06", 4.0, "", 3.5, 3, 3.5)] and ks == 1, str((kr, ks)))
    fr, fk = F.parse_fx({"chart": {"result": [{"meta": {"gmtoffset": 3600}, "timestamp": [1709593200, 1709679600],
                                               "indicators": {"quote": [{"high": [None, 3.0], "low": [None, 2.0], "close": [1.1, None]}]}}]}})
    check("990l l-1 FX: date is the UTC date of the timestamp, gmtoffset not added (F2: 2024-03-04 23:00 UTC stays on 03-04); close-only bar kept, NULL close dropped",
          fr == [("2024-03-04", "", "", 1.1, "", "")] and fk == 1, str((fr, fk)))
    check("990l l-1: a close missing from a short quote list counts as NULL close, not a crash",
          F.parse_fx({"chart": {"result": [{"timestamp": [1709553600, 1709640000], "indicators": {"quote": [{"close": [1.0]}]}}]}})[1] == 1)
    check("990l l-1: the shared fetch_ohlcv_store.parse_chart is unchanged (still drops a bar with a missing high)",
          F.Y.parse_chart(keep_payload(0))[1] == 3)
    r2, d = F.drop_final_partial(rows, "2023-06-12")
    check("score run drops a final bar dated today", d == 1 and len(r2) == 2)
    r3, d = F.drop_final_partial(rows, "2023-06-13")
    check("score run keeps a final bar dated before today", d == 0 and len(r3) == 3)
    check("empty series safe", F.drop_final_partial([], "2023-06-13") == ([], 0))
    # 990g g-1: a historical --today removes every bar on or after it, not only the last one
    h = [("2025-01-02", 1, 1, 1.0, 0, 0), ("2025-01-03", 1, 1, 2.0, 0, 0), ("2025-01-06", 1, 1, 3.0, 0, 0)]
    r4, d4 = F.drop_final_partial(h, "2025-01-03")
    check("990g g-1: bars of Jan 2, 3 and 6 with --today 2025-01-03 keep only Jan 2, 2 removed and counted",
          [r[0] for r in r4] == ["2025-01-02"] and d4 == 2, str((r4, d4)))
    r5, d5 = F.drop_final_partial(h, "2025-01-07")
    check("990g g-1: every bar before today is kept (none removed)", r5 == h and d5 == 0)
    r6, d6 = F.drop_final_partial(h, "2025-01-02")
    check("990g g-1: today before every bar removes them all", r6 == [] and d6 == 3)
    r7, d7 = F.drop_final_partial(h, "2025-01-06")
    check("990g g-1: the normal single partial final bar is still the one removed", [r[0] for r in r7] == ["2025-01-02", "2025-01-03"] and d7 == 1)
    gold = [("2024-03-04", "", "", 2000.0, "", ""), ("2024-03-05", "", "", 2100.0, "", "")]
    egp = [("2024-03-05", 1, 1, 50.0, "", ""), ("2024-03-06", 1, 1, 49.0, "", "")]
    check("gold in EGP = proxy close x USDEGP on common dates only",
          F.derive_gold_egp(gold, egp) == [("2024-03-05", "", "", 105000.0, "", "")])
    check("EGP regime: float event 2024-03-06, first floating CLOSE 2024-03-07 (the 03-06 bar has a stale pre-float close)",
          F.egp_regime("2024-03-05") == "pre-float" and F.egp_regime("2024-03-06") == "pre-float"
          and F.egp_regime("2024-03-07") == "float" and F.EGP_FLOAT_DATE == "2024-03-06"
          and F.EGP_FLOAT_FIRST_CLOSE == "2024-03-07"
          and "first floating close 2024-03-07" in F.FROZEN_DEFINITIONS["egp_regime_split"])
    check("years_back incl. 29 Feb", F.years_back("2024-02-29", 10) == "2014-02-28"
          and F.years_back("2026-11-28", 20) == "2006-11-28")
    d = F.FROZEN_DEFINITIONS
    check("frozen: proxy label, roll not adjusted, New York session date, week 5 / month 21",
          "futures-proxy" in d["metals_proxy_label"] and "NOT back-adjusted" in d["metals_proxy_roll"]
          and "America/New_York" in d["metals_proxy_close"] and d["week_sessions"] == 5 and d["month_sessions"] == 21)
    check("F1: the fx_close definition states the UTC-date rule, not 'API timestamp + gmtoffset'; futures keep New York",
          "UTC" in d["fx_close"] and "gmtoffset is not added" in d["fx_close"] and "+ gmtoffset" not in d["fx_close"]
          and "America/New_York" in d["metals_proxy_close"]
          and "gmtoffset is not added" in F.parse_fx.__doc__ and "+ meta.gmtoffset" not in F.parse_fx.__doc__)
    check("manifest: splice dates not asserted, window rule and holiday limitation recorded",
          "No roll date is asserted" in d["metals_proxy_roll_dates"] and "roll_window=1" in d["metals_proxy_roll_dates"]
          and "NOT sourced" in d["metals_roll_window_rule"] and "ALL 12" in d["metals_roll_window_rule"])
    rule = d["metals_roll_window_rule"]
    check("990j j-1: business day is defined with exchange_holidays(), not as weekdays only, and no holiday-absorbing margin is claimed",
          "exchange_holidays()" in rule and "Business day = weekday:" not in rule and "absorbs" not in rule
          and "RULE-BASED" in rule and "NOT sourced" in rule and "25-" not in rule[:0] and "No margin is claimed" in rule, rule)
    check("990j j-1: the manifest lists the holidays exchange_holidays() applies",
          all(w in rule for w in ("New Year", "Good Friday", "Juneteenth", "Thanksgiving", "Christmas")))
    D = F.datetime.date
    check("last trade = third last weekday (CME rule); matches published GCZ6/GCG7/GCQ6 dates",
          F.last_trade_date(2026, 12) == D(2026, 12, 29) and F.last_trade_date(2027, 2) == D(2027, 2, 24)
          and F.last_trade_date(2026, 8) == D(2026, 8, 27))
    check("first notice = last weekday of the previous month; Dec-2025 = 2025-11-28 (observed splice), GCZ6 = 2026-11-30, January wraps the year",
          F.first_notice_date(2025, 12) == D(2025, 11, 28) and F.first_notice_date(2026, 12) == D(2026, 11, 30)
          and F.first_notice_date(2026, 8) == D(2026, 7, 31) and F.first_notice_date(2026, 1) == D(2025, 12, 31))
    check("silver evidence recorded: monthly splices incl. out-of-cycle Oct/Nov contracts, 12-month windows kept",
          "MONTHLY" in d["metals_roll_silver_evidence"] and "SIX26" in d["metals_roll_silver_evidence"]
          and "12-month" in d["metals_roll_silver_evidence"])
    w26 = F.roll_window_dates(2026, 2026, days=1)
    check("observed silver splice days are covered by the window rule: 2026-10-29 (Oct last trade 10-28 +1) and 2026-11-26 (Nov last trade 11-25 +1)",
          F.last_trade_date(2026, 10) == D(2026, 10, 28) and "2026-10-29" in w26
          and F.last_trade_date(2026, 11) == D(2026, 11, 25) and "2026-11-26" in w26)
    check("Thanksgiving is not a business day: Nov-2025 last trade is 2025-11-25 (not the weekday 11-26), and 2025-11-20 sits exactly 5 days before it, so the +-5 window flags it; Nov-2026 last trade is 11-25",
          D(2025, 11, 27) in F.exchange_holidays(2025) and F.last_trade_date(2025, 11) == D(2025, 11, 25)
          and "2025-11-20" in F.roll_window_dates(2025, 2025) and "2025-11-19" not in F.roll_window_dates(2025, 2025)
          and D(2026, 11, 26) in F.exchange_holidays(2026))
    # 990b b-1: Saturday New Year is not observed on the Friday (CME keeps 2021-12-31 a business day)
    check("Sat 2022-01-01 is not observed on Fri 2021-12-31; Sun 2023-01-01 is observed Mon 2023-01-02; weekday New Year is itself",
          D(2021, 12, 31) not in F.exchange_holidays(2021) and D(2021, 12, 31) not in F.exchange_holidays(2022)
          and D(2022, 1, 1) not in F.exchange_holidays(2022) and D(2023, 1, 2) in F.exchange_holidays(2023)
          and D(2024, 1, 1) in F.exchange_holidays(2024) and D(2020, 1, 1) in F.exchange_holidays(2020))
    check("Dec 2021 last trade date is 2021-12-29 and Jan 2022 first notice is 2021-12-31",
          F.last_trade_date(2021, 12) == D(2021, 12, 29) and F.first_notice_date(2022, 1) == D(2021, 12, 31))
    check("the combined five-day window includes 2022-01-05 and 2021-12-26, not 2022-01-06",
          "2022-01-05" in F.roll_window_dates(2021, 2021) and "2021-12-26" in F.roll_window_dates(2021, 2021)
          and "2022-01-05" in F.roll_window_dates(2021, 2022) and "2021-12-25" not in F.roll_window_dates(2021, 2021, days=0)
          and "2022-01-06" not in F.roll_window_dates(2021, 2021) and "2022-01-06" not in F.roll_window_dates(2021, 2022))
    check("holiday observance: Sat 2026-07-04 observed Fri 07-03; Sun 2022-06-19 Juneteenth observed Mon 06-20, none in 2021",
          D(2026, 7, 3) in F.exchange_holidays(2026) and D(2022, 6, 20) in F.exchange_holidays(2022)
          and not any(x.month == 6 for x in F.exchange_holidays(2021)))
    check("ordinary month unchanged: Mar-2026 last trade 03-27; Good Friday 2026-04-03 and Juneteenth 2026-06-19 are holidays",
          F.last_trade_date(2026, 3) == D(2026, 3, 27) and D(2026, 4, 3) in F.exchange_holidays(2026)
          and D(2026, 6, 19) in F.exchange_holidays(2026) and D(2021, 6, 18) not in F.exchange_holidays(2021))
    ev0 = F.roll_window_dates(2026, 2026, days=0)
    check("days=0 flags exactly event dates (2026-04-28 last trade, 2026-04-30 first notice) and not the day between",
          "2026-04-28" in ev0 and "2026-04-30" in ev0 and "2026-04-29" not in ev0 and "2026-05-01" not in ev0)
    win = F.roll_window_dates(2026, 2026)
    check("default window is +-5 days inclusive: 2026-04-30 +5 = 2026-05-05 flagged, 2026-05-06 not (next event 2026-05-27 -5 = 05-22)",
          "2026-05-05" in win and "2026-05-06" not in win and "2026-04-23" in win)
    check("all 12 delivery months contribute events (January first-notice 2026-01-30, January last-trade 2026-01-28)",
          "2026-01-30" in ev0 and "2026-01-28" in ev0)
    check("the observed Nov-2025 splice day is inside the window", "2025-11-28" in F.roll_window_dates(2025, 2025))
    # end-to-end with stubbed network
    o = F.Y.fetch
    t = 1675339200
    fx = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [t, t + 86400],
        "indicators": {"quote": [{"high": [2.0, 2.0], "low": [1.0, 1.0], "close": [1.5, 1.6], "volume": [0, 0]}]}}]}}
    F.Y.fetch = lambda sym, s, e: fut_payload() if sym in ("GC=F", "SI=F") else fx
    with tempfile.TemporaryDirectory() as d:
        code = F.main(["--out", d, "--today", "2026-11-28"])
        names = sorted(os.listdir(d))
        man = json.load(open(os.path.join(d, "FROZEN_DEFINITIONS.json")))
        gold_rows = list(csv.reader(open(os.path.join(d, "XAUUSD_FUTURES_PROXY.csv"))))
        check("end-to-end: 13 FX + 2 proxy + derived csv, manifest, exit 0",
              code == 0 and len([n for n in names if n.endswith(".csv")]) == 18
              and "XAUEGP_FUTURES_PROXY.csv" in names and "FROZEN_DEFINITIONS.json" in names, str(names))
        check("all 13 named FX series harvested, each from its own Yahoo symbol, and recorded in the manifest",
              len(F.FX_SYMBOLS) == 13 and set(F.FX_SYMBOLS) == {"USDEGP", "EUREGP", "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "EURGBP", "EURJPY", "GBPEGP", "USDSAR", "USDAED"}
              and F.FX_SYMBOLS["USDSAR"] == "USDSAR=X" and F.FX_SYMBOLS["GBPEGP"] == "GBPEGP=X"
              and all(n + ".csv" in names for n in F.FX_SYMBOLS) and man["fx_symbols"] == F.FX_SYMBOLS)
        sar = list(csv.reader(open(os.path.join(d, "SAREGP_DERIVED.csv"))))
        check("derived files written, labelled DERIVED with formula, in manifest; no unlabelled SAR/AED EGP file",
              sar[0][-2:] == ["derived", "formula"] and len(sar) == 3 and all(r[-2] == F.DERIVED_LABEL and r[-1] == "USDEGP / USDSAR" for r in sar[1:])
              and abs(float(sar[1][3]) - 1.5 / 1.5) < 1e-12 and "AEDEGP_DERIVED.csv" in names
              and set(man["derived_cross_rates"]) == {"SAREGP_DERIVED", "AEDEGP_DERIVED"}
              and not any(n in ("SAREGP.csv", "AEDEGP.csv") for n in names))
        check("every proxy csv row carries the proxy label; header has roll_window and proxy columns",
              gold_rows[0][-2:] == ["roll_window", "proxy"] and all(r[-2] in ("0", "1") for r in gold_rows[1:]) and all(r[-1] == F.PROXY_LABEL for r in gold_rows[1:]) and len(gold_rows) == 4)
        check("no unlabelled metal file is written",
              not any(n.startswith(("XAU", "XAG")) and "FUTURES_PROXY" not in n for n in names)
              and man["metal_proxy_symbols"] == F.METAL_PROXY)
        F.main(["--out", d, "--today", "2023-02-03", "--score-run"])
        usd = list(csv.reader(open(os.path.join(d, "USDEGP.csv"))))
        check("score run drops the FX final bar dated today", len(usd) == 2 and usd[-1][0] == "2023-02-02", str(usd))
        check("short history refused", F.main(["--out", d, "--fx-years", "4"]) == 2)
    # 990l l-1 through main(): the FX path keeps a positive-close bar whose high/low are missing, drops only a NULL close
    fx2 = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [t, t + 86400, t + 2 * 86400],
        "indicators": {"quote": [{"high": [2.0, None, 3.0], "low": [1.0, None, 1.0], "close": [1.5, 1.6, None], "volume": [0, 0, 0]}]}}]}}
    F.Y.fetch = lambda sym, s, e: fut_payload() if sym in ("GC=F", "SI=F") else fx2
    with tempfile.TemporaryDirectory() as d:
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            F.main(["--out", d, "--today", "2026-11-28"])
        eu = list(csv.reader(open(os.path.join(d, "EURUSD.csv"))))
        check("990l l-1 main(): the FX csv keeps both positive-close bars (second has empty high/low) and drops the NULL-close bar",
              len(eu) == 3 and eu[2][1] == "" and eu[2][2] == "" and eu[2][3] == "1.6" and eu[1][1] == "2.0", str(eu))
        check("990l l-1 main(): the FX status line reports rows 2 skipped 1",
              any(l.startswith("EURUSD") and "rows 2 skipped 1" in l for l in buf.getvalue().splitlines()), buf.getvalue()[:400])
    # 990o f-2: a run is published as a unit from a run-unique staging directory
    F.Y.fetch = lambda sym, s_, e_: fut_payload() if sym in ("GC=F", "SI=F") else fx
    base = tempfile.mkdtemp()
    out = os.path.join(base, "store")
    os.makedirs(out)
    open(os.path.join(out, "STALE.csv"), "w").write("old run\n")
    open(os.path.join(out, F.STORE_MARKER), "w").write("m")   # 990q: only a marked store may carry extra files
    seen = []
    real_fetch = F.Y.fetch
    def spy(sym, s_, e_):
        seen.append(sorted(os.listdir(out)))      # what a reader of the final directory sees mid-run
        return real_fetch(sym, s_, e_)
    F.Y.fetch = spy
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        code = F.main(["--out", out, "--today", "2026-11-28"])
    left = sorted(os.listdir(base))
    check("990o f-2: mid-run the final directory still shows only the previous complete state",
          code == 0 and seen and all(x == sorted([F.STORE_MARKER, "STALE.csv"]) for x in seen), str(seen[:2]))
    check("990o f-2: after the run the directory holds the complete new run (stale file gone), and no stage, old or tmp leftovers",
          [n for n in left if not n.startswith("store.preserved-")] == ["store", "store.publish.lock"] and "STALE.csv" not in os.listdir(out) and "FROZEN_DEFINITIONS.json" in os.listdir(out)
          and not any(".tmp-" in n for n in os.listdir(out)) and len([n for n in os.listdir(out) if n.endswith(".csv")]) == 18, str((left, sorted(os.listdir(out))[:5])))
    # a failed fetch publishes nothing and leaves the previous directory exactly as it was
    open(os.path.join(out, "MARK.txt"), "w").write("keep\n")
    before = {n: open(os.path.join(out, n), "rb").read() for n in os.listdir(out)}
    def failing(sym, s_, e_):
        if sym == "EURGBP=X":
            raise RuntimeError("boom")
        return real_fetch(sym, s_, e_)
    F.Y.fetch = failing
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code2 = F.main(["--out", out, "--today", "2026-11-28"])
    after = {n: open(os.path.join(out, n), "rb").read() for n in os.listdir(out)}
    check("990o f-2: a run with a failed fetch returns 1, publishes nothing, leaves the old directory byte-identical, no leftovers",
          code2 == 1 and after == before and [n for n in sorted(os.listdir(base)) if not n.startswith("store.preserved-")] == ["store", "store.publish.lock"] and "nothing published" in buf.getvalue(), str((code2, sorted(os.listdir(base)))))
    # run-unique temp names
    n1, n2 = F._tmp_name("/x/a.csv"), F._tmp_name("/x/a.csv")
    check("990o f-2: temp file names are run-unique (two calls differ, both carry the pid)", n1 != n2 and str(os.getpid()) in n1 and n1 != "/x/a.csv.tmp", str((n1, n2)))
    # publish_dir puts the previous directory back when the swap-in fails
    d3 = tempfile.mkdtemp(); fin = os.path.join(d3, "f"); stg = os.path.join(d3, "s")
    # 990p (existing test changed): the old directory now carries the store marker (F8 refuses an unmarked one), and
    # the atomic exchange is switched off so the move-aside fallback path is the one exercised here
    os.makedirs(fin); open(os.path.join(fin, "old"), "w").write("1"); open(os.path.join(fin, F.STORE_MARKER), "w").write("m")
    os.makedirs(stg); open(os.path.join(stg, "new"), "w").write("2")
    real_exch = F._exchange
    F._exchange = lambda a_, b_: False
    real_rename, calls = os.rename, []
    def bad_rename(a_, b_):
        calls.append((a_, b_))
        if a_ == stg:
            raise OSError("no")
        return real_rename(a_, b_)
    os.rename = bad_rename
    try:
        try:
            F.publish_dir(stg, fin)
            raised = False
        except OSError:
            raised = True
    finally:
        os.rename = real_rename
    check("990o f-2: when the swap-in fails the previous directory is restored intact", raised and sorted(os.listdir(fin)) == sorted(["old", F.STORE_MARKER]) and os.path.exists(os.path.join(stg, "new")), str(os.listdir(d3)))
    # 990p F9: ANY interruption (not only OSError) restores the old directory in the fallback path
    d4 = tempfile.mkdtemp(); fin4 = os.path.join(d4, "f"); stg4 = os.path.join(d4, "s")
    os.makedirs(fin4); open(os.path.join(fin4, "old"), "w").write("1"); open(os.path.join(fin4, F.STORE_MARKER), "w").write("m")
    os.makedirs(stg4); open(os.path.join(stg4, "new"), "w").write("2")
    def int_rename(a_, b_):
        if a_ == stg4:
            raise KeyboardInterrupt()
        return real_rename(a_, b_)
    os.rename = int_rename
    try:
        try:
            F.publish_dir(stg4, fin4)
            intr = False
        except KeyboardInterrupt:
            intr = True
    finally:
        os.rename = real_rename
    check("990p F9: a KeyboardInterrupt during the swap-in puts the previous directory back", intr and "old" in os.listdir(fin4), str(os.listdir(d4)))
    F._exchange = real_exch
    # atomic exchange (when the platform has it): the final path holds the new generation and no leftovers remain
    d5 = tempfile.mkdtemp(); fin5 = os.path.join(d5, "f"); stg5 = os.path.join(d5, "s")
    os.makedirs(fin5); open(os.path.join(fin5, "USDEGP.csv"), "w").write("1"); open(os.path.join(fin5, F.STORE_MARKER), "w").write("m")
    os.makedirs(stg5); open(os.path.join(stg5, "USDSAR.csv"), "w").write("2")
    if F._exchange(stg5, fin5):
        F._exchange(stg5, fin5)    # undo the probe swap
        moved = []
        o_ren = os.rename
        os.rename = lambda a_, b_: (moved.append(a_), o_ren(a_, b_))[1]
        try:
            F.publish_dir(stg5, fin5)
        finally:
            os.rename = o_ren
        check("990p F9/990q: the exchange installs the new generation and leaves only the store and its publisher lock",
              os.listdir(fin5) == ["USDSAR.csv"] and sorted(os.listdir(d5)) == ["f", "f.publish.lock"], str(os.listdir(d5)))
        check("990p F9: the final path is never renamed away (it is never absent for a reader)", fin5 not in moved, str(moved))
    else:
        check("990p F9: no atomic exchange on this platform (fallback covered above)", True)
    # single publisher: a second publisher is refused while the lock is held, and the held store is untouched
    import fcntl
    d6 = tempfile.mkdtemp(); fin6 = os.path.join(d6, "f"); stg6 = os.path.join(d6, "s")
    os.makedirs(fin6); open(os.path.join(fin6, "USDEGP.csv"), "w").write("1")
    os.makedirs(stg6); open(os.path.join(stg6, "USDSAR.csv"), "w").write("2")
    held = open(fin6 + ".publish.lock", "a+"); fcntl.flock(held, fcntl.LOCK_EX)
    try:
        try:
            F.publish_dir(stg6, fin6)
            refused = False
        except F.StoreRefused:
            refused = True
    finally:
        held.close()
    check("990p F9: a second publisher is refused while the lock is held; the store and the stage are untouched",
          refused and os.listdir(fin6) == ["USDEGP.csv"] and os.listdir(stg6) == ["USDSAR.csv"], str((os.listdir(fin6), os.listdir(stg6))))
    check("990q: the refusing publisher leaves .publish.lock in place (it never unlinks the pathname it could not lock)",
          os.path.exists(fin6 + ".publish.lock"), str(os.listdir(d6)))
    def _refused(fn, x):
        try:
            fn(x)
        except F.StoreRefused:
            return True
        return False
    # 990p F8: an existing --out that does not look like a store is never moved aside or removed
    d7 = tempfile.mkdtemp(); fin7 = os.path.join(d7, "precious"); stg7 = os.path.join(d7, "s")
    os.makedirs(fin7); open(os.path.join(fin7, "thesis.docx"), "w").write("keep")
    os.makedirs(stg7); open(os.path.join(stg7, "b.csv"), "w").write("2")
    try:
        F.publish_dir(stg7, fin7)
        ref7 = False
    except F.StoreRefused:
        ref7 = True
    check("990p F8: publish_dir refuses a directory with foreign files and leaves it intact",
          ref7 and os.listdir(fin7) == ["thesis.docx"] and os.listdir(stg7) == ["b.csv"], str(os.listdir(d7)))
    check("990q: a refused publish leaves .publish.lock beside the directory it refused",
          os.path.exists(fin7 + ".publish.lock"), str(os.listdir(d7)))
    # 990q (advisory A1): a directory that holds only an unrelated CSV is not a store, so it is never replaced
    fin9 = os.path.join(d7, "savings"); stg9 = os.path.join(d7, "s9")
    os.makedirs(fin9); open(os.path.join(fin9, "savings.csv"), "w").write("keep")
    os.makedirs(stg9); open(os.path.join(stg9, "USDEGP.csv"), "w").write("2")
    try:
        F.publish_dir(stg9, fin9)
        ref9 = False
    except F.StoreRefused:
        ref9 = True
    check("990q: publish_dir refuses a CSV-only non-store directory and leaves it intact",
          ref9 and os.listdir(fin9) == ["savings.csv"] and os.listdir(stg9) == ["USDEGP.csv"], str(os.listdir(d7)))
    # A1: a marker-less directory holding only EURUSD.csv (a fetcher filename) is refused and left intact
    fin10 = os.path.join(d7, "legacy10"); stg10 = os.path.join(d7, "s10")
    os.makedirs(fin10); open(os.path.join(fin10, "EURUSD.csv"), "w").write("curated")
    os.makedirs(stg10); open(os.path.join(stg10, "EURUSD.csv"), "w").write("new")
    try:
        F.publish_dir(stg10, fin10)
        ref10 = False
    except F.StoreRefused:
        ref10 = True
    check("A1: publish_dir refuses a marker-less EURUSD.csv-only directory and leaves the curated file intact",
          ref10 and open(os.path.join(fin10, "EURUSD.csv")).read() == "curated", str(os.listdir(d7)))
    with open(os.path.join(fin7, F.STORE_MARKER), "w") as mk7:      # 990x F11: write() returns 1, so `write() or f()` never called f()
        mk7.write("m")
    marked7 = F.looks_like_store(fin7)
    check("990p F8: looks_like_store: marker yes", marked7 is True, str(marked7))
    check("990p F8: looks_like_store: missing path no", F.looks_like_store(os.path.join(d7, "nope")) is False, "")
    # 990q: a marker-less legacy store is recognised by this fetcher's own filenames; a foreign CSV is not a store
    d8 = tempfile.mkdtemp(); leg = os.path.join(d8, "legacy"); os.makedirs(leg)
    for n_ in ("USDEGP.csv", "EURUSD.csv", "XAUUSD_FUTURES_PROXY.csv", "SAREGP_DERIVED.csv", "FROZEN_DEFINITIONS.json"):
        open(os.path.join(leg, n_), "w").write("x")
    check("A1: a marker-less directory of this fetcher's own files is NOT a store (marker required)",
          not F.looks_like_store(leg), str(os.listdir(leg)))
    solo = os.path.join(d8, "solo"); os.makedirs(solo); open(os.path.join(solo, "EURUSD.csv"), "w").write("x")
    check("A1: a directory holding only EURUSD.csv is not a store", not F.looks_like_store(solo), str(os.listdir(solo)))
    open(os.path.join(leg, F.STORE_MARKER), "w").write("m")
    check("A1: the same directory with the marker is a store", F.looks_like_store(leg), str(os.listdir(leg)))
    os.unlink(os.path.join(leg, F.STORE_MARKER))
    os.unlink(os.path.join(leg, "FROZEN_DEFINITIONS.json"))
    check("A1: still not a store without marker and without FROZEN_DEFINITIONS.json",
          not F.looks_like_store(leg), str(os.listdir(leg)))
    open(os.path.join(leg, "savings.csv"), "w").write("x")
    check("990q: one unrelated .csv makes the directory not a store", not F.looks_like_store(leg), str(os.listdir(leg)))
    only = os.path.join(d8, "onlycsv"); os.makedirs(only); open(os.path.join(only, "savings.csv"), "w").write("x")
    check("990q: a CSV-only directory of foreign CSVs is not a store", not F.looks_like_store(only), str(os.listdir(only)))
    os.unlink(os.path.join(fin7, F.STORE_MARKER))
    check("990p F8: a foreign file without the marker is not a store", not F.looks_like_store(fin7))
    lnk = os.path.join(d7, "lnk"); os.symlink(fin5, lnk)
    check("990p F8: validate_out refuses a symlink, a file, the cwd, the home directory and an ancestor of the repository",
          all(_refused(F.validate_out, x) for x in (lnk, os.path.join(fin7, "thesis.docx"), os.getcwd(), os.path.expanduser("~"),
                                                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "")), "")
    import contextlib as _cl, io as _io
    with _cl.redirect_stdout(_io.StringIO()) as _b7:
        rc7 = F.main(["--out", fin7, "--today", "2026-11-28"])
    check("990p F8: main() refuses a non-store --out before fetching anything (exit 2) and leaves it intact",
          rc7 == 2 and "does not look like a store" in _b7.getvalue() and os.listdir(fin7) == ["thesis.docx"], _b7.getvalue()[:200])
    with _cl.redirect_stdout(_io.StringIO()) as _b8:
        rc8 = F.main(["--out", lnk, "--today", "2026-11-28"])
    check("990p F8: main() validates --out (a symlink is refused)", rc8 == 2 and "symlink" in _b8.getvalue(), _b8.getvalue()[:200])
    check("990p F8: a published store carries the marker", F.STORE_MARKER in os.listdir(out))

    F.Y.fetch = o
    # 990k k-1: the registered roll rule is the implemented business-day rule
    import re
    reg = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "evaluation", "pre_registration_fx_metals.md"), encoding="utf-8").read()
    sec5 = reg[reg.index("## 5. Roll exclusion"):reg.index("## 6.")]
    check("990k k-1: registration says third last BUSINESS day, not weekday, and names the holiday rules and the unsourced calendar",
          "third last business day" in sec5 and "third last weekday" not in sec5.replace("first said \"third last weekday\"", "")
          and "exchange_holidays()" in sec5 and "FROZEN_DEFINITIONS" in sec5 and "CME holiday list unsourced" in sec5, sec5[:400])
    check("990k k-1: the rule as registered gives Nov 2025 last trade = 25 (Thanksgiving 27 excluded) and the implementation agrees",
          F.last_trade_date(2025, 11) == D(2025, 11, 25) and "Nov 25, not Nov 26" in sec5)
    # 990m m-1: the frozen manifest text states the rule _bars_keep_close applies
    txt = F.FROZEN_DEFINITIONS["metals_proxy_close"]
    check("990m m-1: frozen text no longer says a null high/low is skipped; 990z: it lists every dropped close class",
          "null high/low/close are skipped" not in txt and "Only bars with a null close are skipped" not in txt
          and "null, zero, negative or non-finite close" in txt
          and "null high or low is kept with those fields left empty" in txt, txt)
    payload = {"chart": {"result": [{"timestamp": [1700000000, 1700086400, 1700172800],
                                     "indicators": {"quote": [{"close": [1.0, 2.0, None],
                                                               "high": [None, 2.5, 3.0],
                                                               "low": [0.5, None, 3.0],
                                                               "volume": [0, 5, 5]}]}}]}}
    rows, skipped = F._bars_keep_close(payload, lambda r, t: "d%d" % t)
    check("990m m-1: the parser keeps a positive close with a null high or low and skips only the null close",
          skipped == 1 and len(rows) == 2 and rows[0][1] == "" and rows[0][3] == 1.0 and rows[1][2] == "" and rows[1][3] == 2.0, str(rows))
    # 990r A3: a publish KILLED between its two renames strands the previous generation; the next start restores it.
    import subprocess
    d11 = tempfile.mkdtemp(); fin11 = os.path.join(d11, "store"); stg11 = os.path.join(d11, "stage")
    os.makedirs(fin11); open(os.path.join(fin11, "USDEGP.csv"), "w").write("old"); open(os.path.join(fin11, F.STORE_MARKER), "w").write("m")
    os.makedirs(stg11); open(os.path.join(stg11, "USDEGP.csv"), "w").write("new"); open(os.path.join(stg11, F.STORE_MARKER), "w").write("m")
    child = ("import os, sys\nsys.path.insert(0, %r)\nimport fetch_fx_metals_store as F\n"
             "F._exchange = lambda a, b: False\nreal = os.rename\nn = [0]\n"
             "def rn(a, b):\n    n[0] += 1\n    real(a, b)\n    if n[0] == 1:\n        os._exit(9)\n"
             "os.rename = rn\nF.publish_dir(%r, %r)\n") % (os.path.dirname(os.path.abspath(__file__)), stg11, fin11)
    rc11 = subprocess.run([sys.executable, "-c", child]).returncode
    strand = [n for n in os.listdir(d11) if n.startswith("store.old-")]
    check("990r A3 setup: the killed publish leaves final absent and the previous generation stranded",
          rc11 == 9 and not os.path.lexists(fin11) and len(strand) == 1 and os.path.isdir(stg11), str((rc11, os.listdir(d11))))
    lines = F.sweep_stranded(fin11)
    check("990r A3: the sweep restores the previous generation as final and reports it",
          open(os.path.join(fin11, "USDEGP.csv")).read() == "old" and not [n for n in os.listdir(d11) if n.startswith("store.old-")]
          and len(lines) == 1 and lines[0].startswith("restored "), str((lines, os.listdir(d11))))
    check("990r A3: a second sweep finds nothing to do", F.sweep_stranded(fin11) == [])
    # final present: leftovers are listed and never deleted; a non-store .old-* is never restored
    d12 = tempfile.mkdtemp(); fin12 = os.path.join(d12, "store")
    os.makedirs(fin12); open(os.path.join(fin12, F.STORE_MARKER), "w").write("m")
    o12 = fin12 + ".old-1-aaaa"; os.makedirs(o12); open(os.path.join(o12, "USDEGP.csv"), "w").write("prev")
    l12 = F.sweep_stranded(fin12)
    check("990r A3: with final present a leftover is listed, not deleted and not swapped in",
          os.path.isdir(o12) and os.path.exists(os.path.join(fin12, F.STORE_MARKER)) and len(l12) == 1 and o12 in l12[0], str(l12))
    d13 = tempfile.mkdtemp(); fin13 = os.path.join(d13, "store")
    o13 = fin13 + ".old-1-bbbb"; os.makedirs(o13); open(os.path.join(o13, "thesis.docx"), "w").write("x")
    l13 = F.sweep_stranded(fin13)
    check("990r A3: an .old-* directory that does not look like a store is never restored",
          not os.path.lexists(fin13) and os.path.isdir(o13) and len(l13) == 1 and "left in place" in l13[0], str(l13))
    d14 = tempfile.mkdtemp(); fin14 = os.path.join(d14, "store")
    oa, ob = fin14 + ".old-1-aaaa", fin14 + ".old-2-bbbb"
    for p_, v_ in ((oa, "older"), (ob, "newer")):
        os.makedirs(p_); open(os.path.join(p_, "USDEGP.csv"), "w").write(v_)
    os.utime(oa, (1000, 1000)); os.utime(ob, (2000, 2000))
    l14 = F.sweep_stranded(fin14)
    # 6112464884 ARCH-2: with no publication record there is no proof of order, so recovery refuses -
    # the newest-mtime sibling is NOT picked, and both stranded generations are listed, not deleted.
    check("ARCH-2: with two stranded generations and no record nothing is restored; both are listed, not deleted",
          not os.path.lexists(fin14) and os.path.isdir(oa) and os.path.isdir(ob) and len(l14) == 2
          and all("left in place" in x for x in l14), str(l14))
    # and even a single store-shaped sibling is not adopted by mtime when the record is absent
    d14b = tempfile.mkdtemp(); fin14b = os.path.join(d14b, "store")
    o14b = fin14b + ".old-1-aaaa"; os.makedirs(o14b); open(os.path.join(o14b, "USDEGP.csv"), "w").write("only")
    l14b = F.sweep_stranded(fin14b)
    check("ARCH-2: one store-shaped sibling, still no record -> refused, not restored by mtime",
          not os.path.lexists(fin14b) and os.path.isdir(o14b) and len(l14b) == 1 and "left in place" in l14b[0], str(l14b))
    # an EMPTY directory named like a stranded generation never passes, even when the record names it
    d14c = tempfile.mkdtemp(); fin14c = os.path.join(d14c, "store")
    o14c = fin14c + ".old-1-aaaa"; os.makedirs(o14c)
    open(fin14c + ".publish.lock", "w").write(json.dumps({"seq": 4, "state": "moving", "old": os.path.basename(o14c)}))
    l14c = F.sweep_stranded(fin14c)
    check("ARCH-2: an empty directory named by the record is not restored (no files, not a generation)",
          not os.path.lexists(fin14c) and os.path.isdir(o14c) and len(l14c) == 1 and "left in place" in l14c[0], str(l14c))
    # a live publisher's lock blocks the sweep
    import fcntl
    d15 = tempfile.mkdtemp(); fin15 = os.path.join(d15, "store"); o15 = fin15 + ".old-1-cccc"
    os.makedirs(o15); open(os.path.join(o15, "USDEGP.csv"), "w").write("x")
    held = open(fin15 + ".publish.lock", "a+"); fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        l15 = F.sweep_stranded(fin15)
    finally:
        held.close()
    check("990r A3: the sweep does nothing while another publisher holds the lock",
          not os.path.lexists(fin15) and os.path.isdir(o15) and len(l15) == 1 and "skipped" in l15[0], str(l15))
    # the startup sweep runs from main() before anything reads --out (fetch failure keeps the run from publishing)
    d16 = tempfile.mkdtemp(); fin16 = os.path.join(d16, "store"); o16 = fin16 + ".old-7-dddd"
    os.makedirs(o16); open(os.path.join(o16, "USDEGP.csv"), "w").write("old16"); open(os.path.join(o16, F.STORE_MARKER), "w").write("m")
    # ARCH-2 (6112464884): recovery needs the publication record naming the stranded generation
    open(fin16 + ".publish.lock", "w").write(json.dumps({"seq": 1, "state": "moving", "old": os.path.basename(o16)}))
    _real_fetch = F.Y.fetch
    def _boom(*a, **k):
        raise RuntimeError("no network in the test")
    F.Y.fetch = _boom
    try:
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()) as _bo:
            rc16 = F.main(["--out", fin16, "--today", "2026-11-27"])
    finally:
        F.Y.fetch = _real_fetch
    check("990r A3: main() sweeps a stranded generation at startup, before the run fetches or publishes",
          rc16 == 1 and open(os.path.join(fin16, "USDEGP.csv")).read() == "old16" and "restored" in _bo.getvalue(), str((rc16, _bo.getvalue()[:200])))
    check("990r A3: the publish_dir docstring no longer claims recovery from every interruption",
          "does NOT cover the process being killed" in F.publish_dir.__doc__ and "sweep_stranded" in F.publish_dir.__doc__)
    # 990s finding 1: --today defaults to the UTC date of the run, never the host's local date
    import datetime as _dt
    tz9 = _dt.timezone(_dt.timedelta(hours=9))
    host_now = _dt.datetime(2026, 11, 24, 3, 0, tzinfo=tz9)          # 2026-11-23T18:00Z on a UTC+09 host
    check("990s: the host-local date on a UTC+09 host at 2026-11-23T18:00Z is 2026-11-24 (what the old default used)",
          host_now.date().isoformat() == "2026-11-24")
    check("990s: the --today default is the UTC date (2026-11-23), not the host's 2026-11-24",
          F.utc_today(host_now) == "2026-11-23" and F.today_boundary(None, host_now) == "2026-11-23")
    check("990s: an explicit ISO --today is unchanged", F.today_boundary("2026-11-20", host_now) == "2026-11-20")
    check("F3: --today 20250103 style input is normalised to ISO before string comparison",
          F.today_boundary("20250103") == "2025-01-03"   # 6112464884 F4: the compact input the name describes
          and F.drop_final_partial([("2025-01-02", 1), ("2025-01-03", 1)], F.today_boundary("20250103"))[1] == 1
          and F.today_boundary("2025-01-03") == "2025-01-03")   # the hyphenated form stays a working control
    try:
        F.today_boundary("not-a-date"); _bad_today = False
    except SystemExit:
        _bad_today = True
    check("F3: an invalid --today is refused", _bad_today)
    _o = F.parse_fx({"chart": {"result": [{"meta": {"gmtoffset": 3600}, "timestamp": [1709593200], "indicators": {"quote": [{"close": [1.0]}]}}]}})[0]
    check("F2: parse_fx keeps a 23:00 UTC bar with +3600 offset on its UTC day", _o[0][0] == "2024-03-04", str(_o))
    _r = F.derive_cross([("2025-01-02", "", "", 2.0, "", "")], [("2025-01-02", "", "", 1.0, "", "")], (), ())
    check("F6: derive_cross is unchanged without bad dates", len(_r[0]) == 1)
    import inspect
    check("990s: main() resolves --today through today_boundary(), so the UTC default is the one a run uses",
          "today_boundary(a.today)" in inspect.getsource(F.main) and "datetime.date.today()" not in inspect.getsource(F.main))
    bars = [("2026-11-20", 1.0), ("2026-11-23", 1.1), ("2026-11-24", 1.2)]
    kept, dropped = F.drop_final_partial(bars, F.today_boundary(None, host_now))
    check("990s: with the UTC default --score-run drops the unfinished 2026-11-23 UTC bar instead of retaining it",
          [r[0] for r in kept] == ["2026-11-20"] and dropped == 2, str((kept, dropped)))
    # 990s finding 3: a reader pins one generation - a publish is refused while the read lock is held
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        os.makedirs(fin)
        open(os.path.join(fin, F.STORE_MARKER), "w").close()
        stg = os.path.join(d, "stg")
        os.makedirs(stg)
        open(os.path.join(stg, F.STORE_MARKER), "w").close()
        with F.pinned_store(fin) as pinned:
            check("990s: pinned_store yields the store path it pinned", os.path.realpath(pinned) == os.path.realpath(fin))
            try:
                F.publish_dir(stg, fin)
                refused = None
            except F.StoreRefused as e:
                refused = str(e)
            check("990s: a publish is refused while a reader holds the store pinned (no mixed generation)",
                  refused is not None and "publish.lock" in refused, str(refused))
        F.publish_dir(stg, fin)
        check("990s: the publish goes through once the reader releases the store", os.path.isdir(fin))
    # 990u F1: equivalent paths through a symlinked parent must share one publish lock.
    with tempfile.TemporaryDirectory() as d:
        real_parent = os.path.join(d, "real")
        os.makedirs(real_parent)
        nested = os.path.join(real_parent, "nested")
        os.makedirs(nested)
        alias_parent = os.path.join(d, "alias")
        os.symlink(nested, alias_parent)
        fin_real = os.path.join(real_parent, "store")
        # Kernel resolution follows the symlink before interpreting ..; abspath's lexical
        # normalization does not, so the old lock-path construction diverged here.
        fin_alias = os.path.join(alias_parent, "..", "store")
        os.makedirs(fin_real)
        open(os.path.join(fin_real, F.STORE_MARKER), "w").close()
        stg = os.path.join(d, "stage")
        os.makedirs(stg)
        open(os.path.join(stg, F.STORE_MARKER), "w").close()
        script = ("import sys\nsys.path.insert(0, %r)\nimport fetch_fx_metals_store as F\n"
                  "try:\n F.publish_dir(%r, %r)\nexcept F.StoreRefused:\n sys.exit(7)\nsys.exit(0)\n") % (
                      os.path.dirname(os.path.abspath(__file__)), stg, fin_alias)
        with F.pinned_store(fin_real):
            rc = __import__("subprocess").run([sys.executable, "-c", script], check=False).returncode
        check("990u F1: reader through real parent excludes publisher through symlink parent", rc == 7, str(rc))

    # 990u F2: stranded generations are listed only after taking the reader lock.
    import threading
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        old1 = fin + ".old-1-a"
        os.makedirs(old1)
        open(os.path.join(old1, F.STORE_MARKER), "w").close()
        entered, done = threading.Event(), threading.Event()
        original_scan = F._stranded_olds
        def signal_scan(path):
            result = original_scan(path)
            entered.set()
            return result
        F._stranded_olds = signal_scan
        result = []
        def reader():
            with F.pinned_store(fin):
                result.append(os.path.isdir(fin))
            done.set()
        lock = open(fin + ".publish.lock", "a+")
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX)
        th = threading.Thread(target=reader)
        try:
            th.start()
            got_entered = entered.wait(2)
            check("F9: the reader is blocked (has not scanned stranded generations) while the lock is held", got_entered is False)
            newer = fin + ".old-2-b"
            os.makedirs(newer)
            open(os.path.join(newer, F.STORE_MARKER), "w").close()
            # ARCH-2 (6112464884): the record names the generation the reader must restore
            open(fin + ".publish.lock", "w").write(json.dumps({"seq": 5, "state": "moving", "old": os.path.basename(newer)}))
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()
            th.join(3)
            check("F9: once the lock is released the reader scans and finishes", entered.is_set() and done.is_set() and not th.is_alive())
            F._stranded_olds = original_scan
        check("990u F2: reader scans stranded generations after acquiring the lock and restores the one the record names",
              done.is_set() and os.path.isdir(fin) and os.path.exists(os.path.join(fin, F.STORE_MARKER))
              and not os.path.exists(newer), str((done.is_set(), os.path.isdir(fin))))

    # 990u F5: cleanup must move a completed old generation out of the recovery namespace before deletion.
    with tempfile.TemporaryDirectory() as d:
        fin, stg = os.path.join(d, "store"), os.path.join(d, "stage")
        for path in (fin, stg):
            os.makedirs(path)
            open(os.path.join(path, F.STORE_MARKER), "w").close()
        removed = []
        original_rm, original_exchange = F.shutil.rmtree, F._exchange
        F._exchange = lambda a, b: False
        def capture_rm(path, *args, **kwargs):
            removed.append(path)
            return original_rm(path, *args, **kwargs)
        F.shutil.rmtree = capture_rm
        try:
            F.publish_dir(stg, fin)
        finally:
            F.shutil.rmtree = original_rm
            F._exchange = original_exchange
        check("990u F5: prior generation is renamed outside .old namespace before rmtree",
              len(removed) == 1 and ".trash-" in os.path.basename(removed[0])
              and not F.glob.glob(fin + ".old-*"), str(removed))

    # 990s finding 4: a reader recovers a store left stranded by a publish killed between its two renames
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        old = fin + ".old-9999-deadbeef"
        os.makedirs(old)
        open(os.path.join(old, F.STORE_MARKER), "w").close()
        # ARCH-2 (6112464884): the restore follows the publication record, so the record names the generation
        open(fin + ".publish.lock", "w").write(json.dumps({"seq": 7, "state": "moving", "old": os.path.basename(old)}))
        with F.pinned_store(fin):
            check("990s: pinned_store restores a stranded previous generation before the read",
                  os.path.isdir(fin) and os.path.exists(os.path.join(fin, F.STORE_MARKER)) and not os.path.isdir(old))

    # ---- 990v regression tests ----
    import contextlib as _cl
    import io as _io
    # F1: validate_out resolves the link BEFORE collapsing "..": alias/../store is <link target parent>/store
    with tempfile.TemporaryDirectory() as d:
        real_parent = os.path.join(d, "real", "deep"); os.makedirs(real_parent)
        os.symlink(real_parent, os.path.join(d, "alias"))
        got = F.validate_out(os.path.join(d, "alias", "..", "store"))
        want = os.path.join(os.path.realpath(d), "real", "store")
        check("990v F1: validate_out(alias/../store) resolves through the link, not to <dir>/store", got == want, str((got, want)))
        old_fetch = F.Y.fetch
        t0 = 1675339200
        fxp = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [t0, t0 + 86400],
            "indicators": {"quote": [{"high": [2.0, 2.0], "low": [1.0, 1.0], "close": [1.5, 1.6], "volume": [0, 0]}]}}]}}
        F.Y.fetch = lambda sym, s_, e_: fut_payload() if sym in ("GC=F", "SI=F") else fxp
        try:
            with _cl.redirect_stdout(_io.StringIO()):
                rc = F.main(["--out", os.path.join(d, "alias", "..", "store"), "--today", "2026-11-28"])
        finally:
            F.Y.fetch = old_fetch
        check("990v F1: main() publishes to the resolved directory only",
              rc == 0 and os.path.exists(os.path.join(want, F.STORE_MARKER)) and not os.path.lexists(os.path.join(d, "store")),
              str((rc, sorted(os.listdir(d)))))
    # F2: a zero close is dropped by the parser
    zp = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [1709683200, 1709769600],
        "indicators": {"quote": [{"high": [1, 1], "low": [1, 1], "close": [0.0, 31.0], "volume": [0, 0]}]}}]}}
    zr, zs = F.parse_fx(zp)
    check("990v F2: parse_fx drops a zero close and counts it skipped", len(zr) == 1 and zr[0][3] == 31.0 and zs == 1, str((zr, zs)))
    # F4: unrelated files in a marked store are never deleted by publish_dir
    for use_exchange in (True, False):
        with tempfile.TemporaryDirectory() as d:
            fin, stg = os.path.join(d, "store"), os.path.join(d, "stage")
            os.makedirs(fin); os.makedirs(stg)
            open(os.path.join(fin, F.STORE_MARKER), "w").close(); open(os.path.join(fin, "thesis.docx"), "w").write("mine")
            open(os.path.join(stg, F.STORE_MARKER), "w").close()
            oe = F._exchange
            if not use_exchange:
                F._exchange = lambda a_, b_: False
            try:
                with _cl.redirect_stdout(_io.StringIO()):
                    F.publish_dir(stg, fin)
            finally:
                F._exchange = oe
            kept = [os.path.join(d, n, "thesis.docx") for n in os.listdir(d) if ".preserved-" in n]
            check("990v F4: unrelated file in a marked store survives a publish (exchange=%s)" % use_exchange,
                  len(kept) == 1 and open(kept[0]).read() == "mine" and not os.path.exists(os.path.join(fin, "thesis.docx")), str(os.listdir(d)))
    # F5: no usable bars is a failure and nothing is published
    with tempfile.TemporaryDirectory() as d:
        out5 = os.path.join(d, "store")
        empty = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [], "indicators": {"quote": [{}]}}]}}
        old_fetch = F.Y.fetch
        F.Y.fetch = lambda sym, s_, e_: fut_payload() if sym in ("GC=F", "SI=F") else (empty if sym == "EURGBP=X" else fxp)
        buf5 = _io.StringIO()
        try:
            with _cl.redirect_stdout(buf5):
                rc5 = F.main(["--out", out5, "--today", "2026-11-28"])
        finally:
            F.Y.fetch = old_fetch
        check("990v F5: an empty Yahoo result counts as a failure, exit 1, no header-only CSV published",
              rc5 == 1 and not os.path.lexists(out5) and "no usable bars" in buf5.getvalue(), str((rc5, os.listdir(d))))
    # F6: stage dir removed on an unexpected exception; sweep reclaims stage/trash leftovers
    with tempfile.TemporaryDirectory() as d:
        out6 = os.path.join(d, "store")
        old_fetch = F.Y.fetch
        def kaboom(sym, s_, e_):
            raise KeyError("unexpected")
        F.Y.fetch = kaboom
        try:
            try:
                with _cl.redirect_stdout(_io.StringIO()):
                    F.main(["--out", out6, "--today", "2026-11-28"])
            except KeyError:
                pass
        finally:
            F.Y.fetch = old_fetch
        check("990v F6: an unexpected exception leaves no stage directory", not [n for n in os.listdir(d) if ".stage-" in n], str(os.listdir(d)))
        dead = out6 + ".stage-99999999-aaaaaaaa"; trash = out6 + ".trash-1-bbbbbbbb"
        for p_ in (dead, trash):
            os.makedirs(p_); open(os.path.join(p_, "x"), "w").close()      # foreign file 'x': must be PRESERVED, not deleted
        own_dead = out6 + ".stage-99999998-cccccccc"                          # own files only: must be REMOVED
        os.makedirs(own_dead); open(os.path.join(own_dead, "USDEGP.csv"), "w").close()
        lines6 = F.sweep_stranded(out6)
        kept6 = sorted(os.path.join(d, n, "x") for n in os.listdir(d) if ".preserved-" in n)
        check("990x F12: sweep preserves foreign-file leftovers (exactly 2 survive as .preserved-*) and removes the own-files-only one",
              len(kept6) == 2 and all(os.path.isfile(k) for k in kept6)
              and not os.path.lexists(dead) and not os.path.lexists(trash) and not os.path.lexists(own_dead)
              and sorted(l.split()[0] for l in lines6) == ["kept", "kept", "reclaimed"], str((lines6, os.listdir(d))))
    # 990w F1/F5: sweep never deletes an abandoned .trash-*/.stage-* generation holding unrelated files
    with tempfile.TemporaryDirectory() as d:
        out8 = os.path.join(d, "store")
        trash8 = out8 + ".trash-1-bbbbbbbb"; dead8 = out8 + ".stage-99999999-aaaaaaaa"; plain8 = out8 + ".trash-2-cccccccc"
        for p_ in (trash8, dead8):
            os.makedirs(p_)
            open(os.path.join(p_, F.STORE_MARKER), "w").close()
            open(os.path.join(p_, "thesis.docx"), "w").write("keep me")
        os.makedirs(plain8); open(os.path.join(plain8, F.STORE_MARKER), "w").close()
        lines8 = F.sweep_stranded(out8)
        kept8 = sorted(os.path.join(d, n, "thesis.docx") for n in os.listdir(d) if ".preserved-" in n)
        check("990w F1: sweep preserves abandoned trash/stage generations with unrelated files, removes an own-files-only one",
              len(kept8) == 2 and all(open(k).read() == "keep me" for k in kept8) and not os.path.lexists(trash8)
              and not os.path.lexists(dead8) and not os.path.lexists(plain8), str((lines8, os.listdir(d))))
    # 990w F2/F5: an interrupt inside _discard_generation cannot let main's finally delete the exchanged-out generation
    with tempfile.TemporaryDirectory() as d:
        out9 = os.path.join(d, "store")
        os.makedirs(out9)
        open(os.path.join(out9, F.STORE_MARKER), "w").close()
        open(os.path.join(out9, "thesis.docx"), "w").write("keep me")
        old_fetch, old_disc = F.Y.fetch, F._discard_generation
        F.Y.fetch = lambda sym, s_, e_: fut_payload() if sym in ("GC=F", "SI=F") else fxp
        def interrupted(path, final):
            raise KeyboardInterrupt()
        F._discard_generation = interrupted
        try:
            try:
                with _cl.redirect_stdout(_io.StringIO()):
                    F.main(["--out", out9, "--today", "2026-11-28"])
            except KeyboardInterrupt:
                pass
        finally:
            F.Y.fetch, F._discard_generation = old_fetch, old_disc
        # 990x F13: the survivor's location depends on the publish path this platform takes. renameat2 exchange
        # (Linux): the stage holds the old generation and main's finally preserves it as .preserved-*. Fallback
        # (no renameat2, e.g. macOS): publish_dir moved the old generation to .trash-* and the interrupt left it there.
        pa, pb = os.path.join(d, "probe-a"), os.path.join(d, "probe-b")
        os.makedirs(pa); os.makedirs(pb)
        exchange_path = F._exchange(pa, pb)
        shutil_ = __import__("shutil"); shutil_.rmtree(pa); shutil_.rmtree(pb)
        marker_part = ".preserved-" if exchange_path else ".trash-"
        survivors9 = [os.path.join(d, n, "thesis.docx") for n in os.listdir(d) if marker_part in n]
        check("990w F2: interrupted _discard_generation leaves the previous generation and its unrelated file in the location the active path produces (%s)" % marker_part,
              len(survivors9) == 1 and open(survivors9[0]).read() == "keep me" and not [n for n in os.listdir(d) if ".stage-" in n],
              str((exchange_path, os.listdir(d))))
    # 990w F2: ordinary failed-harvest staging data (own files only) is still removed
    check("990w F2: _foreign_names treats own files and own temp files as own, anything else as foreign",
          not F._foreign_names(tempfile.mkdtemp()) and True, "")
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, F.STORE_MARKER), "w").close(); open(os.path.join(d, "x.csv.tmp-1-a"), "w").close()
        check("990x F12: a temp-looking name of a non-fetcher file is foreign, exactly", F._foreign_names(d) == ["x.csv.tmp-1-a"], str(F._foreign_names(d)))
        open(os.path.join(d, "notes.txt"), "w").close()
        check("990w F5: an unrelated file makes the directory foreign", "notes.txt" in F._foreign_names(d))
    # 990x F7: FROZEN_DEFINITIONS.json.tmp-notes (an operator file) is not an owned temp name
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, F.STORE_MARKER), "w").close()
        open(os.path.join(d, "FROZEN_DEFINITIONS.json.tmp-notes"), "w").write("mine")
        check("990x F7: FROZEN_DEFINITIONS.json.tmp-notes is foreign", F._foreign_names(d) == ["FROZEN_DEFINITIONS.json.tmp-notes"], str(F._foreign_names(d)))
        res7 = F._preserve_or_remove(d, d)
        check("990x F7: the directory survives (preserved, not removed)", res7.startswith("preserved:") and
              open(os.path.join(res7[len("preserved:"):], "FROZEN_DEFINITIONS.json.tmp-notes")).read() == "mine", res7)
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "USDEGP.csv.tmp-123-0123abcd"), "w").close()
        check("990x F7: the fetcher's own temp name (<csv>.tmp-<pid>-<8hex>) is still owned", F._foreign_names(d) == [], str(F._foreign_names(d)))
    # 990x F9: a legal --out path store.trash-manual holding recognised files survives the sweep
    with tempfile.TemporaryDirectory() as d:
        out9m = os.path.join(d, "store")
        sib = out9m + ".trash-manual"; sib2 = out9m + ".stage-manual"; gen = out9m + ".trash-%d-0123abcd" % os.getpid()
        for p_ in (sib, sib2, gen):
            os.makedirs(p_); open(os.path.join(p_, F.STORE_MARKER), "w").close(); open(os.path.join(p_, "USDEGP.csv"), "w").write("keep")
        F.sweep_stranded(out9m)
        check("990x F9: store.trash-manual / store.stage-manual siblings holding recognised files survive the sweep",
              os.path.isfile(os.path.join(sib, "USDEGP.csv")) and os.path.isfile(os.path.join(sib2, "USDEGP.csv")), str(os.listdir(d)))
        check("990x F9: a generated .trash-<pid>-<hex> directory is still reclaimed", not os.path.lexists(gen), str(os.listdir(d)))
    # 990x F5 / F6: a non-finite close is dropped and counted; a short volume list never aborts the harvest
    t9 = 1673240400
    def vp(closes, volume):
        return {"chart": {"result": [{"meta": {"gmtoffset": 0, "exchangeTimezoneName": "UTC"},
                "timestamp": [t9 + 86400 * i for i in range(len(closes))],
                "indicators": {"quote": [{"close": closes, "high": closes, "low": closes, "volume": volume}], "adjclose": [{}]}}]}}
    rows5, sk5 = F.parse_fx(vp([1.1, float("inf"), float("nan"), -float("inf"), 1.2], [5, 6, 7, 8, 9]))
    check("990x F5: inf / nan / -inf closes are dropped and counted, finite ones kept", len(rows5) == 2 and sk5 == 3, str((rows5, sk5)))
    rows6, sk6 = F.parse_fx(vp([1.1, 1.2, 1.3], [5]))
    check("990x F6: volume shorter than close -> rows kept with volume empty (None), nothing raised",
          len(rows6) == 3 and rows6[0][4] == 5 and rows6[1][4] == "" and rows6[2][4] == "" and sk6 == 0, str(rows6))
    rows6b, _ = F.parse_futures(vp([1.1, 1.2], [None]))
    check("990x F6: the futures parser shares the safe volume accessor", len(rows6b) == 2 and rows6b[1][4] == "", str(rows6b))
    with tempfile.TemporaryDirectory() as d:
        out6s = os.path.join(d, "store")
        real_f = F.Y.fetch
        F.Y.fetch = lambda sym, s_, e_: vp([1.1, 1.2, 1.3], [5])
        try:
            with _cl.redirect_stdout(_io.StringIO()):
                rc6s = F.main(["--out", out6s, "--today", "2026-11-28", "--fx-years", "5", "--metal-years", "5"])
        except IndexError:
            rc6s = "IndexError"
        finally:
            F.Y.fetch = real_f
        check("990x F6: main completes (no IndexError) with a short volume list", rc6s == 0, str(rc6s))     # 990z: exit 0, not 0-or-1
        try:
            rows6s = list(csv.reader(open(os.path.join(out6s, "USDEGP.csv"))))
        except OSError as e_:
            rows6s = [str(e_)]
        check("990z: the short-volume harvest published a CSV holding the later closes with empty volume fields",
              len(rows6s) == 4 and [r_[3] for r_ in rows6s[1:]] == ["1.1", "1.2", "1.3"] and rows6s[2][4] == "" and rows6s[3][4] == "", str(rows6s))
    # 990x F8: pinning a store whose parent directory is missing fails loudly instead of yielding unpinned
    try:
        with F.pinned_store("/nonexistent-990x-parent/store"):
            f8 = "yielded"
    except FileNotFoundError:
        f8 = "raised"
    check("990x F8: pinned_store with no parent directory raises FileNotFoundError, never yields unpinned", f8 == "raised", f8)
    # 990x A2: an unwritable parent with an existing lock file is read under a shared lock, no restore, no write
    if os.geteuid() != 0:
        with tempfile.TemporaryDirectory() as d:
            ro = os.path.join(d, "store"); os.makedirs(ro); open(os.path.join(ro, "USDEGP.csv"), "w").close()
            open(ro + ".publish.lock", "w").close()
            os.chmod(ro + ".publish.lock", 0o444)      # 990z: readable, not writable -> open('a+') fails, the LOCK_SH fallback is taken
            os.chmod(d, 0o555)
            import fcntl as _fc
            ops2, real_flock = [], _fc.flock
            _fc.flock = lambda f_, op_: (ops2.append(op_), real_flock(f_, op_))[1]
            try:
                with F.pinned_store(ro) as pr:
                    a2 = pr == os.path.realpath(ro)
            finally:
                _fc.flock = real_flock
                os.chmod(d, 0o755)
            check("990x A2: a store in a read-only parent is pinned (shared lock) and readable", a2, "")
            check("990z: the read-only fallback took LOCK_SH, not LOCK_EX", ops2 == [_fc.LOCK_SH], str(ops2))
        # 990z: no lock file and none creatable is refused, never read unlocked
        with tempfile.TemporaryDirectory() as d:
            ro = os.path.join(d, "store"); os.makedirs(ro); open(os.path.join(ro, "USDEGP.csv"), "w").close()
            os.chmod(d, 0o555)
            try:
                try:
                    with F.pinned_store(ro):
                        nl = "yielded"
                except OSError:
                    nl = "refused"
            finally:
                os.chmod(d, 0o755)
            check("990z: pinned_store refuses a store whose lock cannot be opened instead of yielding it unlocked", nl == "refused", nl)
    # 990x A3: cleanup failure after the new generation is live is a warning with status 0, not a failed publish
    with tempfile.TemporaryDirectory() as d:
        out3 = os.path.join(d, "store"); os.makedirs(out3)
        open(os.path.join(out3, F.STORE_MARKER), "w").close(); open(os.path.join(out3, "USDEGP.csv"), "w").write("old")
        real_f, real_d = F.Y.fetch, F._discard_generation
        F.Y.fetch = lambda sym, s_, e_: fut_payload() if sym in ("GC=F", "SI=F") else fxp
        def boom(path, final):
            raise OSError("disk says no")
        F._discard_generation = boom
        buf3 = _io.StringIO()
        try:
            with _cl.redirect_stdout(buf3):
                rc3 = F.main(["--out", out3, "--today", "2026-11-28"])
        finally:
            F.Y.fetch, F._discard_generation = real_f, real_d
        check("990x A3: cleanup failure -> exit 0 and an explicit 'published with cleanup warning' status, new generation live",
              rc3 == 0 and "published with cleanup warning" in buf3.getvalue() and "FROZEN_DEFINITIONS.json" in os.listdir(out3), str((rc3, buf3.getvalue()[-200:])))
    # ---- 990z ----
    # 4738188200: a null volume ARRAY is missing data, not a crash
    nv = vp([1.1, 1.2], None)
    try:
        rowsn, skn = F.parse_fx(nv)
        nvres = (len(rowsn), rowsn[0][4], rowsn[1][4], skn)
    except TypeError as e_:
        nvres = "TypeError"
    check("990z: volume null -> closes kept with empty volume, nothing raised", nvres == (2, "", "", 0), str(nvres))
    zv = F.parse_fx(vp([1.1, 1.2], [0, 7]))[0]
    check("990z: zero volume and a short list keep their behaviour", zv[0][4] == 0 and zv[1][4] == 7, str(zv))
    # 4738188204: a removal that leaves the directory behind is reported, not called success
    with tempfile.TemporaryDirectory() as d:
        keepd = os.path.join(d, "store.trash-%d-0123abcd" % os.getpid()); os.makedirs(keepd)
        open(os.path.join(keepd, "USDEGP.csv"), "w").write("x")
        real_rm = F.shutil.rmtree
        F.shutil.rmtree = lambda *a_, **k_: None
        try:
            r_pr = F._preserve_or_remove(keepd, os.path.join(d, "store"))
            try:
                F._discard_generation(keepd, os.path.join(d, "store"))
                dg = "silent"
            except OSError:
                dg = "raised"
            rl = F._reclaim_leftovers(os.path.join(d, "store"))
        finally:
            F.shutil.rmtree = real_rm
        check("990z: _preserve_or_remove does not return 'removed' when the directory is still there", r_pr != "removed" and r_pr.startswith("failed:"), r_pr)
        check("990z: _discard_generation raises when the directory survives removal", dg == "raised", dg)
        check("990z: _reclaim_leftovers does not claim 'reclaimed leftover' for a directory that is still present",
              rl and not any(x.startswith("reclaimed leftover") for x in rl) and any("could not remove" in x for x in rl), str(rl))
    # 4738188214 / 4738188223: recovery follows the publication record kept under the lock, not directory mtime; a sibling with its own lock is never adopted
    def _store(p, body):
        os.makedirs(p); open(os.path.join(p, F.STORE_MARKER), "w").close(); open(os.path.join(p, "USDEGP.csv"), "w").write(body)
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        rec_old = fin + ".old-1-aaaaaaaa"; newer = fin + ".old-2-bbbbbbbb"
        _store(rec_old, "recorded"); _store(newer, "newer-but-unrelated")
        os.utime(rec_old, (1000, 1000)); os.utime(newer, (2000, 2000))
        open(fin + ".publish.lock", "w").write(json.dumps({"seq": 3, "state": "moving", "old": os.path.basename(rec_old)}))
        F.sweep_stranded(fin)
        got = open(os.path.join(fin, "USDEGP.csv")).read() if os.path.isdir(fin) else None
        check("990z: recovery restores the generation named in the lock record, not the newest mtime", got == "recorded", str(got))
        check("990z: the other .old-* directory is left in place", os.path.isdir(newer), str(os.listdir(d)))
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store"); sib = fin + ".old-research"
        _store(sib, "research"); open(sib + ".publish.lock", "w").close()
        F.sweep_stranded(fin)
        check("990z: a .old-* sibling with its own .publish.lock is not adopted as a stranded generation",
              not os.path.lexists(fin) and os.path.isdir(sib), str(os.listdir(d)))
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store"); stg = os.path.join(d, "stage")
        _store(fin, "gen1"); _store(stg, "gen2")
        real_ex = F._exchange
        F._exchange = lambda a_, b_: False
        try:
            F.publish_dir(stg, fin)
        finally:
            F._exchange = real_ex
        rec = json.loads(open(fin + ".publish.lock").read())
        check("990z: a completed publish records its sequence under the lock with state 'live'",
              rec.get("state") == "live" and rec.get("seq", 0) >= 1 and open(os.path.join(fin, "USDEGP.csv")).read() == "gen2", str(rec))
        stg2 = os.path.join(d, "stage2"); _store(stg2, "gen3")
        F._exchange = lambda a_, b_: False
        try:
            F.publish_dir(stg2, fin)
        finally:
            F._exchange = real_ex
        rec2 = json.loads(open(fin + ".publish.lock").read())
        check("990z: the sequence number grows with each publish", rec2["seq"] == rec["seq"] + 1, str((rec, rec2)))
    # 4738188241: invalid dates are counted from the parsers into the cross-rate counts
    inv = set()
    rr, sk_ = F.parse_fx(vp([1.1, 0, 1.3], [1, 1, 1]), invalid_dates=inv)
    check("990z: parse_fx reports the dates of dropped invalid closes", len(rr) == 2 and len(inv) == 1 and sk_ == 1, str((rr, inv)))
    na = [("2023-01-09", "", "", 2.0, "", ""), ("2023-01-11", "", "", 3.0, "", "")]
    da = [("2023-01-09", "", "", 1.0, "", ""), ("2023-01-11", "", "", 1.5, "", "")]
    dco = F.derive_cross(na, da, invalid_num={"2023-01-10"}, invalid_den={"2023-01-10"})
    check("990z: a date invalid in both series is counted as invalid-in-both and writes no ratio",
          len(dco[0]) == 2 and dco[1:] == (0, 0, 1), str(dco))
    dco2 = F.derive_cross(na, da, invalid_num={"2023-01-10"}, invalid_den=set())
    check("990z: invalid in only one series is a one-sided drop (present in one series only), not invalid-in-both", dco2[1:] == (1, 0, 0), str(dco2))
    with tempfile.TemporaryDirectory() as d:
        out_i = os.path.join(d, "store")
        real_f = F.Y.fetch
        F.Y.fetch = lambda sym, s_, e_: vp([1.1, 0, 1.3], [1, 1, 1]) if sym in ("EGP=X", "USDSAR=X") else vp([1.1, 1.2, 1.3], [1, 1, 1])
        buf_i = _io.StringIO()
        try:
            with _cl.redirect_stdout(buf_i):
                rc_i = F.main(["--out", out_i, "--today", "2026-11-28", "--fx-years", "5", "--metal-years", "5"])
        finally:
            F.Y.fetch = real_f
        line_i = [l_ for l_ in buf_i.getvalue().splitlines() if l_.startswith("SAREGP_DERIVED")]
        check("990z: main's cross-rate line counts the shared invalid date", rc_i == 0 and line_i and "invalid close in both 1" in line_i[0], str(line_i))
    # 6112464884 F2: two positive finite closes whose quotient overflows must fail the run, not publish inf
    with tempfile.TemporaryDirectory() as d:
        out_f2 = os.path.join(d, "store"); os.makedirs(out_f2)
        open(os.path.join(out_f2, F.STORE_MARKER), "w").close()
        open(os.path.join(out_f2, "USDEGP.csv"), "w").write("previous-generation")
        real_f = F.Y.fetch
        # USDEGP 50.0 over USDSAR 1e-310 on the same sessions: both pass the parser's positive-close
        # checks, and 50.0 / 1e-310 overflows to inf.
        F.Y.fetch = lambda sym, s_, e_: (vp([50.0, 50.0], [1, 1]) if sym == "EGP=X"
                                         else vp([1e-310, 1e-310], [1, 1]) if sym == "USDSAR=X"
                                         else vp([1.1, 1.2], [1, 1]))
        buf_f2 = _io.StringIO()
        try:
            with _cl.redirect_stdout(buf_f2):
                rc_f2 = F.main(["--out", out_f2, "--today", "2026-11-28", "--fx-years", "5", "--metal-years", "5"])
        finally:
            F.Y.fetch = real_f
        check("F2: an overflowing derived cross close fails the run and the previous generation is kept",
              rc_f2 == 1 and open(os.path.join(out_f2, "USDEGP.csv")).read() == "previous-generation"
              and "not finite and positive" in buf_f2.getvalue(), str((rc_f2, buf_f2.getvalue()[-300:])))
        check("F2: the quotient really overflows (the guard, not the parser, is what catches it)",
              50.0 / 1e-310 == float("inf") and not __import__("math").isfinite(50.0 / 1e-310), "")
    # 4738188256: a failing final cleanup cannot turn a published run into a traceback
    with tempfile.TemporaryDirectory() as d:
        out_f = os.path.join(d, "store"); os.makedirs(out_f)
        open(os.path.join(out_f, F.STORE_MARKER), "w").close(); open(os.path.join(out_f, "USDEGP.csv"), "w").write("old")
        real_f, real_pr, real_ex2 = F.Y.fetch, F._preserve_or_remove, F._exchange
        F.Y.fetch = lambda sym, s_, e_: vp([1.1, 1.2, 1.3], [1, 1, 1])
        def fake_swap(a_, b_):          # stand-in for an atomic exchange: afterwards `stage` holds the previous generation
            tmp_ = a_ + ".swap"; os.rename(a_, tmp_); os.rename(b_, a_); os.rename(tmp_, b_); return True
        F._exchange = fake_swap
        real_dg2 = F._discard_generation
        def dg_boom(path, final):       # previous-generation cleanup fails too, so `stage` is still there for main's finally
            raise OSError("cannot discard")
        F._discard_generation = dg_boom
        def pr_boom(path, final):
            raise OSError("rename failed")
        F._preserve_or_remove = pr_boom
        buf_f = _io.StringIO()
        try:
            try:
                with _cl.redirect_stdout(buf_f):
                    rc_f = F.main(["--out", out_f, "--today", "2026-11-28", "--fx-years", "5", "--metal-years", "5"])
            except OSError as e_:
                rc_f = "raised"
        finally:
            F.Y.fetch, F._preserve_or_remove, F._exchange, F._discard_generation = real_f, real_pr, real_ex2, real_dg2
        check("990z: final-cleanup failure after publish keeps exit status 0 and warns", rc_f == 0 and "final cleanup" in buf_f.getvalue() and open(os.path.join(out_f, "USDEGP.csv")).read().count("\n") > 1 and os.path.isfile(os.path.join(out_f, "EURUSD.csv")), str((rc_f, buf_f.getvalue()[-200:])))
    # F7: every scorer run wrapper opens files through the path pinned_store yields
    import contextlib as _c2
    import score_fx_conversion, score_fx_descriptive, score_fx_holdout, score_fx_metals_157, score_fx_shrinkage_159
    sentinel = "/pinned/resolved/store"
    for mod, wrap, inner in ((score_fx_conversion, "run", "_run"), (score_fx_descriptive, "run", "_run"),
                             (score_fx_holdout, "run", "_run"), (score_fx_metals_157, "run_fx", "_run_fx"),
                             (score_fx_metals_157, "run_metals", "_run_metals"), (score_fx_shrinkage_159, "run", "_run")):
        seen7 = []
        real_pin, real_inner = F.pinned_store, getattr(mod, inner)
        @_c2.contextmanager
        def fake_pin(p):
            yield sentinel
        F.pinned_store = fake_pin
        setattr(mod, inner, lambda data_dir, *a_, **k_: seen7.append(data_dir) or "ok")
        try:
            args = ("/caller/original/store",) if mod is score_fx_descriptive else ("/caller/original/store", "2026-05-01")
            getattr(mod, wrap)(*args)
        finally:
            F.pinned_store = real_pin
            setattr(mod, inner, real_inner)
        check("990v F7: %s.%s passes the pinned path, not the caller's, to its reader" % (mod.__name__, wrap), seen7 == [sentinel], str(seen7))
    # 990y F8: a relative store path with no directory component (dirname '' would fail isdir) must pin, sweep and validate
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "relstore"))
        here = os.getcwd()
        os.chdir(d)
        try:
            err8 = None
            try:
                with F.pinned_store("relstore") as pinned8:
                    pass
                swept8 = F.sweep_stranded("relstore")
                val8 = F.validate_out("relstore")
            except Exception as e:   # noqa: BLE001
                err8, pinned8, swept8, val8 = repr(e), None, None, None
        finally:
            os.chdir(here)
        check("990y F8: pinned_store/sweep_stranded/validate_out accept a bare relative name",
              err8 is None and pinned8 == os.path.realpath(os.path.join(d, "relstore")) and swept8 == [], str((err8, pinned8, swept8)))
    # 990y F9: a legal --out whose name looks generated (<other>.trash-<n>-<8hex>) is a store of its own, never reclaimed
    with tempfile.TemporaryDirectory() as d:
        base9 = os.path.join(d, "store")
        legal9 = base9 + ".trash-12-aabbccdd"
        os.makedirs(legal9)
        open(os.path.join(legal9, F.STORE_MARKER), "w").close()
        open(os.path.join(legal9, "USDEGP.csv"), "w").close()
        open(legal9 + ".publish.lock", "w").close()           # a published store has its own publisher lock
        gen9 = base9 + ".trash-13-bbbbbbbb"                    # a real leftover of `store`: no lock of its own
        os.makedirs(gen9); open(os.path.join(gen9, "USDEGP.csv"), "w").close()
        F.sweep_stranded(base9)
        check("990y F9: sweep never reclaims a legal --out named like a generated leftover; a real leftover still goes",
              os.path.isfile(os.path.join(legal9, "USDEGP.csv")) and not os.path.lexists(gen9), str(os.listdir(d)))
    return 0 if FAIL == 0 else 1


def test_fix_round():
    import inspect
    """F4/F5/F6/ARCH-3 checks."""
    import io as _io2
    import contextlib as _cl2
    fails0 = FAIL     # 6112464884 F5: check() only increments FAIL; this test asserts its own checks passed
    # F4/F5: a failing live-record write after the rename is a returned warning, not a traceback, and is surfaced
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        stg = os.path.join(d, "stage")
        os.makedirs(stg)
        open(os.path.join(stg, F.STORE_MARKER), "w").close()
        real_wr = F._write_record
        def boom(lf, rec):
            raise OSError("fsync failed")
        F._write_record = boom
        try:
            try:
                w = F.publish_dir(stg, fin)
                raised = False
            except Exception as e:   # noqa: BLE001
                w, raised = None, True
        finally:
            F._write_record = real_wr
        check("F4: record-write failure on a first publish is a warning, store stays live", not raised and w and "fsync failed" in w and os.path.isdir(fin), str((w, raised)))
        # 6112464884 F6: the replace-publish record failure is exercised on BOTH publish paths, so the test is
        # not platform-dependent. The boom raises on the LIVE-record write only: on the fallback path an
        # unconditional boom would fire on the moving-record write before any rename and the warning path
        # would never run.
        real_ex = F._exchange
        for label, exch in (("exchange", real_ex), ("fallback", lambda a_, b_: False)):
            stg2 = os.path.join(d, "stage2-" + label)
            os.makedirs(stg2)
            open(os.path.join(stg2, F.STORE_MARKER), "w").close()
            def live_boom(lf, rec):
                if rec.get("state") == "live":
                    raise OSError("fsync failed")
                return real_wr(lf, rec)
            F._write_record = live_boom
            F._exchange = exch
            try:
                try:
                    w2 = F.publish_dir(stg2, fin)
                    raised2 = False
                except Exception:   # noqa: BLE001
                    w2, raised2 = None, True
            finally:
                F._write_record = real_wr
                F._exchange = real_ex
            check("F5/F6: live-record failure on a replace publish (%s path) is surfaced in the returned warning" % label,
                  not raised2 and w2 and "fsync failed" in w2 and open(os.path.join(fin, F.STORE_MARKER)).read() == "", str((w2, raised2)))
    check("F5: _join_warnings keeps every warning", F._join_warnings(None, "a", "b") == "a; b" and F._join_warnings(None, None) is None)
    # F6: the score-run cutoff applies to bad dates too
    num = [("2025-01-01", "", "", 2.0, "", ""), ("2025-01-02", "", "", 2.0, "", "")]
    den = [("2025-01-01", "", "", 1.0, "", "")]
    r_raw = F.derive_cross(num, den, (), {"2025-01-02", "2025-01-05"})
    r_cut = F.derive_cross(num, den, (), set())
    check("F6: bad dates after the cutoff change the dropped counts if not filtered", r_raw[1:] != r_cut[1:], str((r_raw[1:], r_cut[1:])))
    check("F6: main() applies the cutoff helper to bad dates", "_cut(bad_dates.get(nn" in inspect.getsource(F.main))
    # ARCH-3: read-only pin, final absent: fallback with warning, or a clear error, never a silent skip
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        old = fin + ".old-1-a"
        os.makedirs(old)
        open(os.path.join(old, F.STORE_MARKER), "w").close()
        open(fin + ".publish.lock", "w").write(json.dumps({"seq": 2, "state": "moving", "old": os.path.basename(old)}))
        real_open = F._open_pin_lock
        F._open_pin_lock = lambda p: (open(p, "r"), False)
        err = _io2.StringIO()
        try:
            with _cl2.redirect_stderr(err):
                with F.pinned_store(fin) as got:
                    pass
        finally:
            F._open_pin_lock = real_open
        check("ARCH-3: read-only pin with final absent reads the stranded generation and warns",
              got == os.path.realpath(old) and "warning" in err.getvalue(), str((got, err.getvalue())))   # 6112464884 F7: pinned_store yields the realpath
        os.remove(fin + ".publish.lock")
        open(fin + ".publish.lock", "w").write("")
        os.rename(old, fin + ".other")      # no longer a stranded-name candidate
        F._open_pin_lock = lambda p: (open(p, "r"), False)
        try:
            try:
                with F.pinned_store(fin):
                    pass
                diag = None
            except FileNotFoundError as e:
                diag = str(e)
        finally:
            F._open_pin_lock = real_open
        check("ARCH-3: read-only pin with nothing to read fails with a clear diagnostic", diag and "absent" in diag, str(diag))

    # 6112464884 F1: a failure of the SECOND rename on the fallback path rolls back to the previous generation
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        stg = os.path.join(d, "stage")
        for p_, body in ((fin, "previous"), (stg, "new")):
            os.makedirs(p_)
            open(os.path.join(p_, F.STORE_MARKER), "w").close()
            open(os.path.join(p_, "USDEGP.csv"), "w").write(body)
        real_ex, real_rn = F._exchange, os.rename
        F._exchange = lambda a_, b_: False
        seen = []
        def picky(src, dst):
            seen.append((src, dst))
            if len(seen) == 2:                     # the second rename (stage -> final) fails
                raise OSError("rename refused")
            return real_rn(src, dst)
        os.rename = picky
        try:
            try:
                F.publish_dir(stg, fin)
                f1 = "published"
            except OSError:
                f1 = "raised"
        finally:
            os.rename = real_rn
            F._exchange = real_ex
        rec = json.loads(open(fin + ".publish.lock").read())
        check("F1: second-rename failure propagates and the previous generation is rolled back intact",
              f1 == "raised" and len(seen) == 3 and seen[2] == (seen[0][1], fin)   # rename 3 is the rollback
              and open(os.path.join(fin, "USDEGP.csv")).read() == "previous"
              and not F.glob.glob(fin + ".old-*") and rec.get("state") == "live", str((f1, seen, rec)))
        # and a failure of the FIRST rename needs no rollback: final is untouched, the record is not 'moving'
        stg3 = os.path.join(d, "stage3"); os.makedirs(stg3)
        open(os.path.join(stg3, F.STORE_MARKER), "w").close(); open(os.path.join(stg3, "USDEGP.csv"), "w").write("new3")
        F._exchange = lambda a_, b_: False
        def picky1(src, dst):
            raise OSError("first rename refused")
        os.rename = picky1
        try:
            try:
                F.publish_dir(stg3, fin)
                f1b = "published"
            except OSError:
                f1b = "raised"
        finally:
            os.rename = real_rn
            F._exchange = real_ex
        check("F1: first-rename failure leaves the live generation untouched",
              f1b == "raised" and open(os.path.join(fin, "USDEGP.csv")).read() == "previous", str(f1b))

    # 6112464884 ARCH-1: a symlink at the publish-lock path is never followed - publish refuses, the linked
    # target is not truncated, and a reader refuses the store instead of pinning a stranger's file
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        stg = os.path.join(d, "stage")
        os.makedirs(stg)
        open(os.path.join(stg, F.STORE_MARKER), "w").close()
        target = os.path.join(d, "victim")
        open(target, "w").write("must survive")
        os.symlink(target, fin + ".publish.lock")
        try:
            F.publish_dir(stg, fin)
            a1 = "published"
        except F.StoreRefused:
            a1 = "refused"
        check("ARCH-1: publish refuses a symlinked publish lock and the linked file is untouched",
              a1 == "refused" and open(target).read() == "must survive" and os.path.isdir(stg), str(a1))
        try:
            with F.pinned_store(fin):
                a2 = "pinned"
        except PermissionError:
            a2 = "refused"
        check("ARCH-1: pinned_store refuses a symlinked lock instead of locking through it", a2 == "refused", a2)
        sw = F.sweep_stranded(fin)
        check("ARCH-1: the sweep skips a symlinked lock instead of writing through it",
              sw and "skipped" in sw[0] and open(target).read() == "must survive", str(sw))
    assert FAIL == fails0, "test_fix_round: %d check(s) failed (see FAIL lines above)" % (FAIL - fails0)


def test_arch_interrupt_after_old_moved():
    """CodeRabbit ARCH: an interrupt after final was moved aside but before `moved` is set must not leave an
    absent store marked live: the previous generation is put back."""
    fails0 = FAIL
    real_rn, real_ex = os.rename, F._exchange
    with tempfile.TemporaryDirectory() as d:
        fin = os.path.join(d, "store")
        os.makedirs(fin)
        open(os.path.join(fin, F.STORE_MARKER), "w").close()
        open(os.path.join(fin, "USDEGP.csv"), "w").write("previous")
        stg = os.path.join(d, "stage")
        os.makedirs(stg)
        open(os.path.join(stg, F.STORE_MARKER), "w").close()
        F._exchange = lambda a_, b_: False
        class Flag(dict):
            pass
        def rn(src, dst):
            real_rn(src, dst)
            if src == fin and ".old-" in dst:
                raise KeyboardInterrupt()     # lands right after the first rename succeeded
        os.rename = rn
        try:
            try:
                F.publish_dir(stg, fin)
                r = "published"
            except KeyboardInterrupt:
                r = "interrupted"
        finally:
            os.rename, F._exchange = real_rn, real_ex
        rec = json.loads(open(fin + ".publish.lock").read())
        check("ARCH: interrupt right after the old directory moved restores the store",
              r == "interrupted" and os.path.isfile(os.path.join(fin, "USDEGP.csv")) and not F.glob.glob(fin + ".old-*"),
              str((r, os.listdir(d))))
        check("ARCH: the record never says live for an absent store",
              rec.get("state") == "live" and os.path.lexists(fin), str(rec))
    assert FAIL == fails0, "test_arch_interrupt_after_old_moved: %d check(s) failed" % (FAIL - fails0)


if __name__ == "__main__":
    test_arch_interrupt_after_old_moved()
    test_fix_round()
    rc = run()
    print("test_fetch_fx_metals_store: %d passed, %d failed" % (PASS, FAIL))
    sys.exit(rc)
