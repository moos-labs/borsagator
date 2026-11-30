#!/usr/bin/env python3
"""Tests for benchmarks/characterise_ewma94_contribution_dates.py
(INS-IMPROVE-169). Fixed synthetic inputs, stdlib only, main guard."""
import importlib.util
import json
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


spec = importlib.util.spec_from_file_location("cd", os.path.join(HERE, "characterise_ewma94_contribution_dates.py"))
C = importlib.util.module_from_spec(spec)
sys.modules["cd"] = C
spec.loader.exec_module(C)


def bars(closes, start=1):
    return [("2026-01-%02d" % (start + i), c, c, c, c) for i, c in enumerate(closes)]


def test_stats():
    series = [("2026-01-%02d" % (i + 1), 100.0 * (1.01 ** i)) for i in range(25)]
    mv, vol = C.index_stats(series, "2026-01-21")
    check("index move is next-session close over cutoff close", abs(mv - 1.0) < 1e-9, str(mv))
    check("constant growth gives zero vol20", vol is not None and vol < 1e-9, str(vol))
    check("20th prior return not available at index 19", C.index_stats(series, "2026-01-20")[1] is None)
    check("exactly 21 closes give vol20 at index 20", C.index_stats(series, "2026-01-21")[1] is not None)
    check("last session has no move", C.index_stats(series, "2026-01-25")[0] is None)
    check("non-session date gives None", C.index_stats(series, "2025-01-01") == (None, None))
    # varying returns: vol20 is the population stdev of exactly the last 20 log returns
    cl = [100.0]
    for i in range(24):
        cl.append(cl[-1] * (1.0 + (0.05 if i < 4 else 0.01 * (1 if i % 2 else -1))))
    ser = [("2026-01-%02d" % (i + 1), c) for i, c in enumerate(cl)]
    rets = [math.log(cl[j] / cl[j - 1]) for j in range(1, 25)]
    last = rets[0:20]   # cutoff at index 20: the 20 returns ending there
    mu = sum(last) / 20.0
    want = math.sqrt(sum((x - mu) ** 2 for x in last) / 20.0)
    got = C.index_stats(ser, "2026-01-21")[1]
    check("vol20 uses exactly the 20 returns ending at the cutoff", abs(got - want) < 1e-12, str((got, want)))
    by_t = {"A_CA": bars([10, 11, 12]), "B_CA": bars([10, 9, 9]), "NVDA": bars([10, 20, 20])}
    xs, n = C.xs_mean_abs(by_t, "2026-01-01")
    check("cross-sectional mean abs, .CA series only", n == 2 and abs(xs - 0.5 * (10.0 + 10.0)) < 1e-9, str((xs, n)))
    # 1025b b-1: both filename forms (COMI.CA and COMI_CA) count, a non-.CA ticker never does
    dot = {"A.CA": bars([10, 11, 12]), "B.CA": bars([10, 9, 9]), "NVDA": bars([10, 20, 20])}
    mix = {"A.CA": bars([10, 11, 12]), "B_CA": bars([10, 9, 9]), "XCA": bars([10, 20, 20])}
    xd, nd = C.xs_mean_abs(dot, "2026-01-01")
    xm, nm = C.xs_mean_abs(mix, "2026-01-01")
    check("1025b b-1: a directory of only dot-suffixed .CA tickers reports xs_n=2, not 0", nd == 2 and abs(xd - 10.0) < 1e-9, str((xd, nd)))
    check("1025b b-1: mixed dot and underscore forms both count; 'XCA' (no separator) does not", nm == 2 and abs(xm - 10.0) < 1e-9, str((xm, nm)))
    # 1025c c-1: an overflowing ratio gives an unavailable mean, never inf in the JSON
    ov = {"A_CA": bars([0.5, 1e308, 1e308]), "B_CA": bars([10, 11, 12])}
    xo, no = C.xs_mean_abs(ov, "2026-01-01")
    check("1025c c-1: a next close of 1e308 after 0.5 makes the mean unavailable (None), series count kept", xo is None and no == 2, str((xo, no)))
    row_ov = {"xs_mean_abs": xo}
    check("1025c c-1: unavailable mean prints n/a and serialises as strict-JSON null",
          C._f(xo, 2) == "n/a" and json.loads(json.dumps(row_ov, allow_nan=False))["xs_mean_abs"] is None)
    tbl, _tot = C.date_table([{"ticker": "A_CA", "as_of": "2026-01-01", "is_naive": 5.0, "is_ch": 3.0}], ov, [("2026-01-01", 1.0)])
    check("1025c c-1: date_table rows with an overflowed mean serialise as strict JSON (null) and the summary still works",
          json.loads(json.dumps(tbl, allow_nan=False))[0]["xs_mean_abs"] is None and C.summary(tbl, tbl)["xs_mean_abs"] is None)
    xn, nn = C.xs_mean_abs({"A_CA": bars([float("inf"), float("inf"), 1.0])}, "2026-01-01")
    check("1025c c-1: a NaN mean (inf over inf) is unavailable too", xn is None and nn == 1, str((xn, nn)))
    xf, nf = C.xs_mean_abs({"A_CA": bars([10, 11, 12]), "B_CA": bars([10, 9, 9])}, "2026-01-01")
    check("1025c c-1: a finite mean is unchanged", xf is not None and abs(xf - 10.0) < 1e-9 and nf == 2, str((xf, nf)))
    check("date with no next bar for a series drops it", C.xs_mean_abs(by_t, "2026-01-03") == (None, 0))
    check("median odd and even", C.median([3, 1, 2]) == 2 and C.median([4, 1, 2, 3]) == 2.5 and C.median([None]) is None)
    big = 1.5e308
    check("1025d d-1: the median of two finite endpoints near 1.5e308 is finite and exact (halved first)",
          C.median([big, big]) == big and C.median([1.0, big, big, big]) == big and math.isfinite(C.median([big, big])))
    check("1025d d-1: an even count still averages the middle pair", C.median([1.0, 2.0, 3.0, 5.0]) == 2.5 and C.median([-big, big]) == 0.0)
    check("1025d d-1: a non-finite middle pair is unavailable, not Infinity",
          C.median([float("inf"), float("inf")]) is None)
    check("percentile rank counts <= the value", C.pct_rank(2, [1, 2, 3, 4]) == 0.5)


def test_date_table():
    pairs = [{"ticker": "A", "as_of": "2026-01-02", "is_naive": 5.0, "is_ch": 3.0},
             {"ticker": "B", "as_of": "2026-01-02", "is_naive": 4.0, "is_ch": 4.5},
             {"ticker": "A", "as_of": "2026-01-03", "is_naive": 2.0, "is_ch": 3.0}]
    by_t = {"A_CA": bars([10, 10.1, 10.2, 10.3]), "B_CA": bars([10, 10.1, 10.2, 10.3])}
    series = [("2026-01-%02d" % (i + 1), 100.0 + i) for i in range(5)]
    t, total = C.date_table(pairs, by_t, series)
    check("total contribution is the sum of IS(naive) - IS(model)", abs(total - (2.0 - 0.5 - 1.0)) < 1e-12, str(total))
    check("sorted by contribution, largest first", [r["date"] for r in t] == ["2026-01-02", "2026-01-03"])
    r0 = t[0]
    check("date contribution, rows, tickers", abs(r0["contribution"] - 1.5) < 1e-12 and r0["n_rows"] == 2 and r0["n_tickers"] == 2)
    check("share is the date's part of the total", abs(r0["share"] - 1.5 / 0.5) < 1e-12)
    check("top row share is the largest row over the date total", abs(r0["top_row_share"] - 2.0 / 1.5) < 1e-12 and r0["top_ticker"] == "A")
    check("index move joined at the cutoff date", abs(r0["egx30_move"] - 100.0 * (102.0 / 101.0 - 1.0)) < 1e-9)
    check("negative-contribution date sorted last", t[-1]["contribution"] < 0)


def test_up_share_unavailable():
    rows = [{"n_rows": 1, "xs_mean_abs": 1.0, "egx30_vol20": None, "egx30_move": None, "top_row_share": 1.0},
            {"n_rows": 1, "xs_mean_abs": 1.0, "egx30_vol20": None, "egx30_move": None, "top_row_share": 1.0}]
    st = C.summary(rows, None)
    check("1025a d-1: no observed index move gives an unavailable up-share (None), not 0.0", st["egx30_up_share"] is None and st["with_index"] == 0, str(st))
    check("1025a d-1: None prints as n/a", C._f(st["egx30_up_share"], 2) == "n/a")
    rows[0]["egx30_move"] = 1.0
    rows.append(dict(rows[1], egx30_move=-1.0))
    st = C.summary(rows, None)
    check("1025a d-1: with observations the fraction is kept (1 up of 2 observed = 0.5)", abs(st["egx30_up_share"] - 0.5) < 1e-12 and st["with_index"] == 2, str(st))


def test_1025g_nonfinite_differences():
    import contextlib
    import io
    import tempfile
    inf = float("inf")
    pairs = [{"ticker": "A", "as_of": "2026-01-02", "is_naive": 5.0, "is_ch": 3.0},
             {"ticker": "B", "as_of": "2026-01-02", "is_naive": inf, "is_ch": inf},      # inf - inf = NaN
             {"ticker": "C", "as_of": "2026-01-03", "is_naive": inf, "is_ch": 1.0},      # inf
             {"ticker": "D", "as_of": "2026-01-03", "is_naive": 1.0, "is_ch": inf},      # -inf
             {"ticker": "E", "as_of": "2026-01-04", "is_naive": 2.0, "is_ch": 3.0}]
    series = [("2026-01-%02d" % (i + 1), 100.0 + i) for i in range(6)]
    ex = []
    t, total = C.date_table(pairs, {}, series, ex)
    check("1025g g-1: non-finite differences are not summed: total is the finite rows only (2.0 - 1.0)", total == 1.0, str(total))
    check("1025g g-1: every excluded row is listed with ticker, date and reason",
          [(x[0], x[1]) for x in ex] == [("B", "2026-01-02"), ("C", "2026-01-03"), ("D", "2026-01-03")]
          and all("non-finite score difference" in x[2] for x in ex), str(ex))
    check("1025g g-1: the date contribution excludes them, a date with only excluded rows has no table row",
          [r["date"] for r in t] == ["2026-01-02", "2026-01-04"] and t[0]["contribution"] == 2.0 and t[0]["n_rows"] == 1, str(t))
    check("1025g g-1: the table and total serialise strictly",
          bool(json.dumps({"t": t, "total": total}, allow_nan=False)))
    t2, tot2 = C.date_table(pairs[:1] + pairs[4:], {}, series)
    check("1025g g-1: with no non-finite row the result is unchanged and excluded is optional", tot2 == 1.0 and len(t2) == 2)
    # end to end: main prints the exclusions and writes strict JSON
    saved = (C.S.load, C.S.screen_pairs, C.load_index)
    d = tempfile.mkdtemp()
    out = os.path.join(d, "o.json")
    pr = [dict(p, horizon=C.HORIZON, regime="post") for p in pairs]
    C.S.load = lambda h, c: {}
    C.S.screen_pairs = lambda by_t: {C.MODEL: pr}
    C.load_index = lambda: series
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = C.main(["--history", d, "--json", out])
    finally:
        C.S.load, C.S.screen_pairs, C.load_index = saved
    txt = open(out).read()
    def no_const(c):
        raise ValueError(c)
    try:
        data = json.loads(txt, parse_constant=no_const)
    except ValueError:
        data = None
    o = buf.getvalue()
    check("1025g g-1: main prints the count and each excluded row, and the total is finite",
          rc == 0 and "EXCLUDED rows (score difference not finite, not summed): 3" in o and "excluded row: B 2026-01-02" in o
          and "excluded row: C 2026-01-03" in o and "excluded row: D 2026-01-03" in o and "nan" not in o.lower().replace("finance", ""), o)
    check("1025g g-1: the --json payload has no NaN/Infinity literal, lists the excluded rows and a finite total",
          data is not None and data["total_contribution"] == 1.0 and len(data["excluded_rows"]) == 3
          and "NaN" not in txt and "Infinity" not in txt, txt[:300])
    # a non-finite value that still reaches the payload (a finite-row sum that overflows) raises and leaves no file
    big = 1.5e308
    pr2 = [dict(pairs[0], is_naive=big, is_ch=0.0, horizon=C.HORIZON, regime="post"),
           dict(pairs[0], ticker="Z", is_naive=big, is_ch=0.0, horizon=C.HORIZON, regime="post")]
    C.S.load, C.S.screen_pairs, C.load_index = (lambda h, c: {}), (lambda by_t: {C.MODEL: pr2}), (lambda: series)
    out2 = os.path.join(d, "o2.json")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                C.main(["--history", d, "--json", out2])
                raised = False
            except (ValueError, OverflowError):
                raised = True
    finally:
        C.S.load, C.S.screen_pairs, C.load_index = saved
    # the review's real chain (no screen_pairs stub): a 121-bar history of alternating 0.50/0.51 closes, a cutoff
    # close of 0.50 and a next close of 1e308 gives inf for BOTH interval scores through screen_band_models
    import datetime
    d0 = datetime.date(2022, 1, 3)
    cl = [0.50 if i % 2 == 0 else 0.51 for i in range(121)]
    cl[119], cl[120] = 0.50, 1e308
    hist = {"X_CA": [((d0 + datetime.timedelta(days=i)).isoformat(), c, c, c, c) for i, c in enumerate(cl)]}
    real = C.S.screen_pairs(hist)[C.MODEL]
    check("1025g g-1 chain: the real scorer gives inf - inf for that history",
          len(real) == 1 and math.isinf(real[0]["is_naive"]) and math.isinf(real[0]["is_ch"]), str(real))
    series2 = [((d0 + datetime.timedelta(days=i)).isoformat(), 100.0 + i) for i in range(130)]
    saved2 = (C.S.load, C.load_index)
    C.S.load, C.load_index = (lambda h, c: hist), (lambda: series2)
    out3 = os.path.join(d, "o3.json")
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = C.main(["--history", d, "--json", out3])
    finally:
        C.S.load, C.load_index = saved2
    txt3 = open(out3).read()
    check("1025g g-1 chain: main excludes the row (listed), total 0, and the JSON has no NaN/Infinity",
          rc == 0 and "EXCLUDED rows (score difference not finite, not summed): 1" in buf.getvalue()
          and "excluded row: X_CA 2022-05-02" in buf.getvalue() and "NaN" not in txt3 and "Infinity" not in txt3
          and json.loads(txt3)["total_contribution"] == 0, buf.getvalue() + txt3[:200])
    check("1025g g-1: an overflowing finite-row sum raises before any file is written (no NaN/Infinity on disk)",
          raised and not os.path.exists(out2))


def main():
    test_1025g_nonfinite_differences()
    test_up_share_unavailable()
    test_stats()
    test_date_table()
    print("test_characterise_ewma94_contribution_dates: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
