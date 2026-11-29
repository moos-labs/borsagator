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


def main():
    test_up_share_unavailable()
    test_stats()
    test_date_table()
    print("test_characterise_ewma94_contribution_dates: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
