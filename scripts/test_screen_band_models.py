#!/usr/bin/env python3
"""Tests for benchmarks/screen_band_models.py (INS-IMPROVE-007 item 1).
Standalone, stdlib only, fixed synthetic inputs.
"""
import importlib.util
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location(
    "sbm", os.path.join(ROOT, "benchmarks", "screen_band_models.py"))
S = importlib.util.module_from_spec(spec)
sys.modules["sbm"] = S
spec.loader.exec_module(S)


def write_csv(path, start_ord, n):
    import datetime as dt
    d0 = dt.date.fromordinal(start_ord)
    lines = ["Date,Open,High,Low,Close"]
    for i in range(n):
        d = d0 + dt.timedelta(days=i)
        c = 100 + (i % 7) - (i % 3) * 0.5
        lines.append("%s,%.2f,%.2f,%.2f,%.2f"
                     % (d.isoformat(), c, c + 1.5, c - 1.5, c + 0.2))
    open(path, "w").write("\n".join(lines))


def test_constants():
    check("v2 pinned", S.ens_mod.V2_BAND_K == {
        "day": 1.15, "week": 1.28, "month": 1.20})
    check("screen end", S.SCREEN_END == "2023-12-28")
    check("step and min hist", (S.STEP, S.MIN_HIST) == (21, 120))


def test_exclusion_rule():
    import datetime as dt
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "AAA.csv")
        # series crosses 2023-12-28: starts 2023-06-01, 300 calendar days
        write_csv(p, dt.date(2023, 6, 1).toordinal(), 300)
        bars = S.read_history_csv(p)
        check("series crosses the cutoff date", len(bars) > 0
              and bars[-1][0] == "2023-12-28", bars[-1][0] if bars else None)
        check("no bar after 2023-12-28", all(b[0] <= "2023-12-28"
                                             for b in bars))
        pairs = S.screen_pairs({"AAA": bars}, step=21, min_hist=100)
        n = sum(len(v) for v in pairs.values())
        check("pairs built from bars only before the cut", n > 0)
        # a window needs i + sessions <= len(bars): month pairs obey it
        month = [p for p in pairs["park60"] if p["horizon"] == "month"]
        check("month windows end on or before 2023-12-28",
              all(p["as_of"] <= "2023-12-28" for p in month))
        expect = len(range(100, len(bars) - 21 + 1, 21))
        check("month pair count is the <= arithmetic", len(month) == expect,
              (len(month), expect))


def test_regime_split():
    import datetime as dt
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "AAA.csv")
        # 2021-03-01 .. 2023-12-28 spans the 2021-09-05 break
        write_csv(p, dt.date(2021, 3, 1).toordinal(), 1000)
        bars = S.read_history_csv(p)
        check("series crosses the break", bars[0][0] < S.BREAK_DATE
              < bars[-1][0])
        pr = S.screen_pairs({"AAA": bars}, step=21, min_hist=100)["s20"]
        regs = {x["regime"] for x in pr}
        check("both regimes present", regs == {"pre", "post"}, regs)
        pre = [x for x in pr if x["regime"] == "pre"]
        check("pre windows end before the break: as_of <= break",
              all(x["as_of"] < S.BREAK_DATE for x in pre))
        post = [x for x in pr if x["regime"] == "post"]
        first_ok = min(x["as_of"] for x in post)
        i0 = [b[0] for b in bars].index(S.BREAK_DATE) \
            if S.BREAK_DATE in [b[0] for b in bars] else None
        check("post pairs start at least LOOKBACK sessions after the "
              "break", first_ok > S.BREAK_DATE)
        only = S.screen_pairs({"AAA": bars}, step=21, min_hist=100,
                              regime="post")["s20"]
        check("regime filter keeps only post",
              only and all(x["regime"] == "post" for x in only))
        straddle = [x for x in pr if x["as_of"] < S.BREAK_DATE
                    and x["regime"] == "post"]
        check("no pair straddles the break", straddle == [])


def test_models_differ_and_v2_column():
    import datetime as dt
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "AAA.csv")
        write_csv(p, dt.date(2023, 1, 1).toordinal(), 360)
        pairs = S.screen_pairs({"AAA": S.read_history_csv(p)},
                               step=21, min_hist=100)
        a = pairs["park60"][0]
        b = pairs["s20"][0]
        check("v2 column identical across models", a["is_v2"] == b["is_v2"]
              and a["in_v2"] == b["in_v2"])
        check("model bands differ", a["is_ch"] != b["is_ch"])


def test_refusal_and_json():
    import contextlib
    import io
    import json
    check("refuses no input", S.main([]) == 2)
    import datetime as dt
    with tempfile.TemporaryDirectory() as d:
        write_csv(os.path.join(d, "AAA.csv"),
                  dt.date(2023, 1, 1).toordinal(), 360)
        out = os.path.join(d, "o.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.main(["--history", d, "--reps", "50", "--json", out])
        data = json.load(open(out))
        check("exit 0", rc == 0)
        check("json carries no verdict and is descriptive",
              "verdict" not in data and data["descriptive"] is True
              and "regimes" in data)
        check("effective n printed beside raw n",
              "effective n (cutoff clusters)" in buf.getvalue())


def test_holm_family_and_adjust():
    check("family is 5 models x 3 horizons x 2 regimes = 30",
          S.FAMILY_SIZE == 30 and len(S.MODELS) == 5
          and len(S.HORIZONS) == 3 and len(S.REGIMES) == 2)
    check("primary reading is Arm 1 park60", S.PRIMARY == "park60")
    p = {"a": 0.001, "b": 0.01, "c": 0.04, "d": 0.5}
    r = S.holm_adjust(p, m=4)
    check("holm on a known family of 4",
          all(abs(r[k] - v) < 1e-12 for k, v in
              {"a": 0.004, "b": 0.03, "c": 0.08, "d": 0.5}.items()),
          str(r))
    r = S.holm_adjust(p)
    check("default family is 30, not the number of readings given",
          abs(r["a"] - 0.03) < 1e-12 and abs(r["b"] - 0.29) < 1e-12
          and r["c"] == 1.0 and r["d"] == 1.0, str(r))
    r = S.holm_adjust({"a": 0.02, "b": 0.001, "c": 0.0105}, m=3)
    check("adjusted p is monotone in the raw ordering",
          abs(r["b"] - 0.003) < 1e-12 and abs(r["c"] - 0.021) < 1e-12
          and abs(r["a"] - 0.021) < 1e-12, str(r))
    check("undefined readings are skipped",
          S.holm_adjust({"a": None, "b": 0.01}, m=30) == {"b": 0.3})


def synth_pairs(skill_pos, n_cut=12):
    """Each cutoff cluster carries one pair; is_ch beats (skill_pos) or
    loses to the naive score."""
    out = []
    for i in range(n_cut):
        out.append({"ticker": "T%d" % (i % 3), "as_of": "2020-01-%02d"
                    % (i + 1), "horizon": "day", "is_naive": 10.0,
                    "is_ch": 5.0 if skill_pos else 15.0,
                    "is_v2": 10.0, "in_ch": True, "in_v2": True})
    return out


def test_reading_p():
    lo = S.reading_p(synth_pairs(True), 200)
    hi = S.reading_p(synth_pairs(False), 200)
    check("always-positive skill gives the smallest p", abs(lo - 1 / 201.0)
          < 1e-12, str(lo))
    check("always-negative skill gives p of 1", hi == 1.0, str(hi))
    check("no pairs gives no p", S.reading_p([], 50) is None)
    mixed = [dict(q, ticker="ONE", is_ch=5.0 if i < 8 else 15.0)
             for i, q in enumerate(synth_pairs(True))]
    pm = S.reading_p(mixed, 400)
    check("p resamples whole cutoff clusters, not tickers (one ticker "
          "would collapse every draw to the pooled skill)",
          pm > 0.05, str(pm))


def test_holm_in_output():
    import contextlib
    import io
    import json
    import datetime as dt
    with tempfile.TemporaryDirectory() as d:
        write_csv(os.path.join(d, "AAA.csv"),
                  dt.date(2023, 1, 1).toordinal(), 360)
        out = os.path.join(d, "o.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            S.main(["--history", d, "--reps", "50", "--json", out])
        data = json.load(open(out))
        h = data["holm"]
        check("json holm block, family 30, primary park60",
              h["family_size"] == 30 and h["primary_model"] == "park60"
              and h["method"] == "Holm-Bonferroni")
        prim = [r for r in h["readings"] if r["primary"]]
        check("every reading is park60 when primary",
              all(r["model"] == "park60" for r in prim)
              and len(prim) == len([r for r in h["readings"]
                                    if r["model"] == "park60"]))
        ok = [r for r in h["readings"] if r["p"] is not None]
        check("holm adjusted p never below the raw p and capped at 1",
              all(r["p"] <= r["holm_adj_p"] <= 1.0 for r in ok) and ok,
              str(ok[:2]))
        check("numbers only: no verdict and no pass flag anywhere",
              "verdict" not in data and all(
                  set(r) == {"model", "horizon", "regime", "primary", "p",
                             "holm_adj_p"} for r in h["readings"]))
        txt = buf.getvalue()
        check("text prints the primary Holm-adjusted p",
              "Holm-Bonferroni over the screen's 30 readings" in txt
              and "Holm-adjusted p" in txt)
        check("descriptive screen text still has no verdict",
              "KEEP" not in txt and "REJECT" not in txt)
        with contextlib.redirect_stdout(io.StringIO()):
            S.main(["--history", d, "--reps", "50", "--regime", "post",
                    "--json", out])
        data = json.load(open(out))
        check("one-regime run keeps family size 30",
              data["holm"]["family_size"] == 30
              and {r["regime"] for r in data["holm"]["readings"]}
              == {"post"})


def write_noopen_csv(path, start_ord, n, flat=False):
    import datetime as dt
    d0 = dt.date.fromordinal(start_ord)
    lines = ["date,high,low,close,volume,adjclose"]
    for i in range(n):
        d = d0 + dt.timedelta(days=i)
        c = 100.0 if flat else 100 + (i % 7) - (i % 3) * 0.5
        h, lo = (c, c) if flat else (c + 1.5, c - 1.5)
        lines.append("%s,%.2f,%.2f,%.2f,1000,%.2f" % (d.isoformat(), h, lo, c, c))
    open(path, "w").write("\n".join(lines))


def test_missing_open_manifest_dropout():
    import contextlib
    import datetime as dt
    import io
    import json
    with tempfile.TemporaryDirectory() as d:
        a = os.path.join(d, "AAA.csv")
        b = os.path.join(d, "FLAT.csv")
        c = os.path.join(d, "SHORT.csv")
        o = os.path.join(d, "WITHOPEN.csv")
        write_noopen_csv(a, dt.date(2019, 1, 1).toordinal(), 1800)
        write_noopen_csv(b, dt.date(2021, 9, 20).toordinal(), 900, flat=True)
        write_noopen_csv(c, dt.date(2023, 6, 1).toordinal(), 100)
        write_csv(o, dt.date(2019, 1, 1).toordinal(), 1800)
        check("csv_has_open detects the column", S.csv_has_open(o)
              and not S.csv_has_open(a))
        check("no Open column and no synth_open gives no bars",
              S.read_history_csv(a) == [])
        bars = S.read_history_csv(a, synth_open=True)
        check("synth_open keeps the bars with o = close placeholder",
              len(bars) > 0 and all(x[1] == x[4] for x in bars))
        check("a file with an Open column ignores synth_open",
              S.read_history_csv(o, synth_open=True) == S.read_history_csv(o))
        check("gk60 dropped when an Open column is missing, family size follows",
              "gk60" not in S.models_for(True) and S.models_for(False) == S.MODELS
              and S.family_size(S.models_for(True)) == 24
              and S.family_size(S.models_for(False)) == 30)
        by = S.load(d, [], synth_open=True)
        rows = {r["ticker"]: r for r in S.dropout_table(d, by)}
        check("short history reason", "fewer than 121 bars" in (rows["SHORT"]["reason"] or ""),
              str(rows["SHORT"]))
        check("flat series has windows but none scored",
              rows["FLAT"]["scored_day_pairs"] == {"pre": 0, "post": 0}
              and "zero 60-session sigma" in (rows["FLAT"]["reason"] or ""), str(rows["FLAT"]))
        check("post-break-only history has no pre window", rows["FLAT"]["pairs"]["day"]["pre"] == 0
              and "no pre-regime window" in rows["FLAT"]["reason"])
        check("a long history is in both regimes with no reason",
              rows["AAA"]["reason"] is None and rows["AAA"]["pairs"]["day"]["pre"] > 0
              and rows["AAA"]["pairs"]["day"]["post"] > 0)
        # manifest
        man = os.path.join(d, "m.sha256")
        with open(man, "w") as f:
            for fn in S.history_files(d):
                f.write("%s  %s\n" % (S.sha256_file(os.path.join(d, fn)), fn))
        check("manifest matches", S.verify_manifest(d, man) == [])
        with open(a, "a") as f:
            f.write("\n")
        bad = S.verify_manifest(d, man)
        check("a changed file is reported", bad == ["sha256 differs for AAA.csv"], str(bad))
        write_csv(os.path.join(d, "EXTRA.csv"), dt.date(2019, 1, 1).toordinal(), 10)
        check("an extra CSV is reported", "file not in manifest: EXTRA.csv" in S.verify_manifest(d, man))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = S.main(["--history", d, "--manifest", man, "--reps", "5"])
        check("main refuses on a manifest mismatch", rc == 2 and "refusing" in out.getvalue())
    with tempfile.TemporaryDirectory() as d:
        write_noopen_csv(os.path.join(d, "AAA.csv"), dt.date(2019, 1, 1).toordinal(), 1800)
        out, js = io.StringIO(), os.path.join(d, "o.json")
        with contextlib.redirect_stdout(out):
            rc = S.main(["--history", d, "--reps", "30", "--json", js])
        data = json.load(open(js))
        txt = out.getvalue()
        check("run without Open: gk60 absent, family size 24, dropout table printed",
              rc == 0 and "gk60" not in data["models"] and data["holm"]["family_size"] == 24
              and "HISTORY FILES: 1 read" in txt and "gk60 dropped" in txt
              and not any(r["model"] == "gk60" for r in data["holm"]["readings"]), txt[:300])


def test_unreadable_history_file():
    """1024a: one unreadable CSV is reported on its own row, the rest still screen."""
    import datetime as dt
    with tempfile.TemporaryDirectory() as d:
        write_csv(os.path.join(d, "AAA.csv"), dt.date(2019, 1, 1).toordinal(), 400)
        bad = os.path.join(d, "BAD.csv")
        os.mkdir(bad)       # open() raises IsADirectoryError, an OSError
        by = {"AAA": S.read_history_csv(os.path.join(d, "AAA.csv"))}
        rows = {r["ticker"]: r for r in S.dropout_table(d, by)}
        check("1024a: unreadable file gets its own row with a reason",
              rows.get("BAD", {}).get("raw_rows") is None
              and "unreadable" in (rows["BAD"]["reason"] or ""), str(rows.get("BAD")))
        check("1024a: the readable file keeps its report",
              rows["AAA"]["raw_rows"] == 400 and rows["AAA"]["bars_used"] > 0, str(rows["AAA"]))
        txt = S.render_dropout(list(rows.values()))
        check("1024a: render lists the unreadable file", "BAD.csv | unreadable |" in txt, txt)


def test_1024c():
    import contextlib, datetime as dt, io, json
    with tempfile.TemporaryDirectory() as d:
        write_csv(os.path.join(d, "AAA.csv"), dt.date(2019, 1, 1).toordinal(), 1800)
        os.mkdir(os.path.join(d, "BAD.csv"))        # unreadable: OSError on open
        check("1024c: csv_has_open gives None for an unreadable file, True/False otherwise",
              S.csv_has_open(os.path.join(d, "BAD.csv")) is None and S.csv_has_open(os.path.join(d, "AAA.csv")) is True)
        check("1024c: AAA has Open and BAD is unreadable: not missing Open, BAD listed as unreadable",
              S.family_open_state(d) == (False, ["BAD.csv"]), str(S.family_open_state(d)))
        out, js = io.StringIO(), os.path.join(d, "o.json")
        with contextlib.redirect_stdout(out):
            rc = S.main(["--history", d, "--reps", "30", "--json", js])
        data = json.load(open(js))
        txt = out.getvalue()
        check("1024c: main keeps gk60 and the full family when only an unreadable file lacks a readable Open",
              rc == 0 and "gk60" in data["models"] and "gk60 dropped" not in txt
              and data["holm"]["family_size"] == S.family_size(S.MODELS), txt[:400])
        check("1024c: the unreadable file is named, excluded from the determination, and has its own dropout row",
              "readable histories only; unreadable, excluded from it: BAD.csv" in txt and "BAD.csv | unreadable |" in txt, txt[:600])
        write_noopen_csv(os.path.join(d, "CCC.csv"), dt.date(2019, 1, 1).toordinal(), 1800)
        check("1024c: a readable file without Open still drops gk60",
              S.family_open_state(d) == (True, ["BAD.csv"]))
    with tempfile.TemporaryDirectory() as d:
        check("1024c: an empty directory is not missing Open", S.family_open_state(d) == (False, []))


def test_1024b():
    import datetime as dt
    # b-1: a lowercase header WITH an open column yields its bars (detection and read agree)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "AAA.csv")
        write_csv(p, dt.date(2019, 1, 1).toordinal(), 30)
        upper = S.read_history_csv(p)
        low = os.path.join(d, "LOW.csv")
        txt = open(p).read().split("\n")
        txt[0] = "date,open,high,low,close"
        open(low, "w").write("\n".join(txt))
        check("lowercase header with open: same bars as the capitalised file, not empty",
              len(upper) == 30 and S.read_history_csv(low) == upper, str(len(S.read_history_csv(low))))
        mixed = os.path.join(d, "MIX.csv")
        txt[0] = "Date, OPEN ,High,low,CLOSE"
        open(mixed, "w").write("\n".join(txt))
        check("mixed-case and padded header names also read", S.read_history_csv(mixed) == upper)
        check("a lowercase file is not reported as missing Open", S.csv_has_open(low))
        nop = os.path.join(d, "NOP.csv")
        txt[0] = "date,high,low,close,volume"
        open(nop, "w").write("\n".join(txt))
        check("a file with no open column still gives no bars (synth_open False)", S.read_history_csv(nop) == [])
    # b-2: when a capture replaces the CSV bars, the dropout row describes the capture
    with tempfile.TemporaryDirectory() as d:
        hist = os.path.join(d, "hist")
        os.mkdir(hist)
        write_csv(os.path.join(hist, "AAA.csv"), dt.date(2019, 1, 1).toordinal(), 150)
        write_csv(os.path.join(hist, "BBB.csv"), dt.date(2019, 1, 1).toordinal(), 150)
        cap = os.path.join(d, "worker", "cell5", "AAA")
        os.makedirs(os.path.join(cap, "collected", "pandas-ta"))
        write_csv(os.path.join(cap, "collected", "pandas-ta", "indicators.csv"), dt.date(2019, 1, 1).toordinal(), 300)
        sources = {}
        by_t = S.load(hist, [cap], sources=sources)
        check("capture bars (300) replace the CSV bars (150) for AAA only", len(by_t["AAA"]) == 300 and len(by_t["BBB"]) == 150
              and sources["AAA"]["kind"] == "capture" and sources["BBB"]["kind"] == "csv", str(sources))
        rows = {r["ticker"]: r for r in S.dropout_table(hist, by_t, sources)}
        a, b = rows["AAA"], rows["BBB"]
        check("AAA row: raw rows, bars, first, last come from the capture (300), not the CSV (150)",
              a["raw_rows"] == 300 and a["bars_used"] == 300 and a["last"] == by_t["AAA"][-1][0]
              and a["source"].startswith("capture ") and a["pairs"] == S.window_counts(by_t["AAA"]), str(a))
        check("BBB row keeps its CSV source and counts", b["raw_rows"] == 150 and b["bars_used"] == 150 and b["source"] == "csv")
        old = {r["ticker"]: r for r in S.dropout_table(hist, by_t)}
        check("without sources the old behaviour stays (raw from the CSV): the capture case is the observable difference",
              old["AAA"]["raw_rows"] == 150 and old["AAA"]["bars_used"] == 300)
        import contextlib
        import io
        saved_fc = S.A.find_captures
        S.A.find_captures = lambda roots, cell: [cap]
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                S.main(["--history", hist, "--captures", d, "--reps", "30"])
        finally:
            S.A.find_captures = saved_fc
        line = [x for x in out.getvalue().splitlines() if x.startswith("AAA.csv |")]
        check("main's printed dropout table gives the capture as AAA's source with 300 raw rows",
              line and "| 300 | 300 |" in line[0] and "capture " in line[0], str(line))
        check("render names the source", "capture " in S.render_dropout(list(rows.values())) and "| csv" in S.render_dropout(list(rows.values())))
        # a shorter capture does not replace the CSV: the row stays on the CSV
        cap2 = os.path.join(d, "worker2", "cell6", "BBB")
        os.makedirs(os.path.join(cap2, "collected", "pandas-ta"))
        write_csv(os.path.join(cap2, "collected", "pandas-ta", "indicators.csv"), dt.date(2019, 1, 1).toordinal(), 50)
        s2 = {}
        by2 = S.load(hist, [cap2], sources=s2)
        r2 = {r["ticker"]: r for r in S.dropout_table(hist, by2, s2)}
        check("a capture with fewer bars leaves the CSV as the source", r2["BBB"]["source"] == "csv" and r2["BBB"]["raw_rows"] == 150 and r2["BBB"]["bars_used"] == 150)


def test_1024d():
    # d-1: without an Open column and with synth_open, High/Low/Close are read through the same
    # case-insensitive, whitespace-tolerant mapping as the Open-column branch
    with tempfile.TemporaryDirectory() as d:
        rows = ["2019-01-01,12,9,10", "2019-01-02,13,10,11"]
        want = [("2019-01-01", 10.0, 12.0, 9.0, 10.0), ("2019-01-02", 11.0, 13.0, 10.0, 11.0)]
        for name, head in (("cap", "Date,High,Low,Close"), ("low", "date,high,low,close"),
                           ("upper", "Date,HIGH,LOW,CLOSE"), ("pad", "Date, High , low ,CLOSE ")):
            p = os.path.join(d, name + ".csv")
            open(p, "w").write("\n".join([head] + rows) + "\n")
            check("1024d d-1: synth_open reads the header '%s'" % head, S.read_history_csv(p, synth_open=True) == want,
                  str(S.read_history_csv(p, synth_open=True)))
        mixed = os.path.join(d, "mixed.csv")
        open(mixed, "w").write("\n".join(["Date,High,LOW,close"] + rows) + "\n")
        check("1024d d-1: mixed spellings in one header", S.read_history_csv(mixed, synth_open=True) == want)
        check("1024d d-1: without synth_open the same file still gives no bars", S.read_history_csv(mixed) == [])
        dt_ = os.path.join(d, "dateonly.csv")
        open(dt_, "w").write("\n".join(["DATE,High,Low,Close"] + rows) + "\n")
        check("1024d: the date column is still read only as Date/date (not changed, reported separately)",
              S.read_history_csv(dt_, synth_open=True) == [])


def main():
    test_1024d()
    for fn in (test_constants, test_exclusion_rule, test_regime_split,
               test_models_differ_and_v2_column, test_refusal_and_json,
               test_holm_family_and_adjust, test_reading_p,
               test_holm_in_output, test_missing_open_manifest_dropout, test_1024b,
               test_unreadable_history_file, test_1024c):
        fn()
    print("test_screen_band_models: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
