#!/usr/bin/env python3
"""Tests for benchmarks/reconcile_ewma94_sign.py (INS-IMPROVE-170). Fixed
synthetic inputs, stdlib only. __main__ guard deliberate."""
import importlib.util
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
C = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    C["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


spec = importlib.util.spec_from_file_location("rec", os.path.join(HERE, "reconcile_ewma94_sign.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["rec"] = M
spec.loader.exec_module(M)
K = M.K


def row(t, d, real, mult=1.0, naive=2.0, h="day", se=0.01, s60=0.02, v2=0.02):
    return {"ticker": t, "as_of": d, "horizon": h, "real": real, "naive_half": naive,
            "mult": mult, "v2_sigma": v2, "sig": {"ewma94": se, "s60": s60}}


def test_995f_nonfinite_real_skipped():
    nan, inf = float("nan"), float("inf")
    rows = [row("A", "d1", 1.0), row("B", "d1", nan), row("C", "d1", inf), row("D", "d1", None), row("E", "d1", -inf)]
    for naive in ("row", "s60"):
        for mult in (True, False):
            got = [p["ticker"] for p in M.variant_pairs(rows, naive, mult)]
            check("995f: only the finite realised move is paired (%s, mult %s)" % (naive, mult), got == ["A"], str(got))
    sm = M.summary(M.variant_pairs(rows, "row", True))
    check("995f: summary is not poisoned: rows 1, coverage from the finite row, skills defined or None by the finite rule",
          sm["rows"] == 1 and sm["cov_ch"] in (0.0, 1.0) and sm["rs_ch"] is not None, str(sm))


def test_variants():
    r = [row("A", "d1", 1.0, mult=1.5)]
    pm = M.variant_pairs(r, "row", True)[0]
    p1 = M.variant_pairs(r, "row", False)[0]
    half_m = K * 0.01 * 1.5 * 100
    half_1 = K * 0.01 * 100
    check("mult on widens challenger band", pm["in_ch"] is (1.0 <= half_m) and p1["in_ch"] is (1.0 <= half_1))
    big = M.variant_pairs([row("A", "d1", half_m - 0.01, mult=1.5)], "row", True)[0]
    off = M.variant_pairs([row("A", "d1", half_m - 0.01, mult=1.5)], "row", False)[0]
    check("mult flag changes coverage on a boundary row", big["in_ch"] is True and off["in_ch"] is False)
    nr = M.variant_pairs([row("A", "d1", 0.0, naive=5.0)], "row", True)[0]["is_naive"]
    ns = M.variant_pairs([row("A", "d1", 0.0, naive=5.0)], "s60", True)[0]["is_naive"]
    check("row naive uses the row half, s60 naive the 1.2816 formula", abs(nr - 10.0) < 1e-9 and abs(ns - 2 * 1.2816 * 0.02 * 100) < 1e-9, str((nr, ns)))
    check("non-day rows and rows without sigma dropped",
          M.variant_pairs([row("A", "d1", 1, h="week"), row("B", "d1", 1, se=None), row("C", "d1", 1, v2=None)], "row", True) == [])


def test_summary_and_keys():
    p = M.variant_pairs([row("A", "d1", 1.0), row("B", "d1", 1.0), row("C", "d2", 1.0)], "row", True)
    s = M.summary(p)
    check("counts rows clusters tickers", (s["rows"], s["clusters"], s["tickers"]) == (3, 2, 3), str(s))
    check("ticker key maps . to _", M.tkey("COMI.CA") == "COMI_CA" and M.tkey("NVDA") == "NVDA")
    check("empty summary has no skill", M.summary([])["rs_ch"] is None)


def test_995a_part_b_empty_post_regime():
    import contextlib
    import io
    saved = (M.S.screen_pairs, M.S.load)
    M.S.load = lambda h, x: {}
    M.S.screen_pairs = lambda by, regime=None: {"ewma94": []}
    try:
        pb = M.part_b("h", ["A"])
    finally:
        M.S.screen_pairs, M.S.load = saved
    check("empty post-regime set: part_b returns with no date range", pb["as_of_range"] is None and pb["all"]["rows"] == 0 and pb["cell_tickers_only"]["rows"] == 0, str(pb))
    # non-empty keeps the range; the cell-ticker subset can be empty on its own
    pairs = [{"ticker": "A", "horizon": "day", "as_of": "2024-02-01", "real": 1.0, "in_ch": True, "in_v2": True, "is_ch": 1.0, "is_naive": 1.0, "is_v2": 1.0},
             {"ticker": "A", "horizon": "day", "as_of": "2024-01-02", "real": 1.0, "in_ch": True, "in_v2": True, "is_ch": 1.0, "is_naive": 1.0, "is_v2": 1.0}]
    M.S.load = lambda h, x: {}
    M.S.screen_pairs = lambda by, regime=None: {"ewma94": pairs}
    try:
        pb2 = M.part_b("h", ["Z"])
    finally:
        M.S.screen_pairs, M.S.load = saved
    check("non-empty: range kept, empty cell subset reported", pb2["as_of_range"] == ["2024-01-02", "2024-02-01"] and pb2["cell_tickers_only"]["rows"] == 0, str(pb2))
    # main renders the None range without indexing into it
    import tempfile
    rows_saved = (M.E.select_captures, M.R.build_rows, M.part_b)
    M.E.select_captures = lambda c, lo, hi: ([], [])
    M.R.build_rows = lambda k, r: ([], [])
    M.part_b = lambda h, t: {"all": M.summary([]), "cell_tickers_only": M.summary([]), "as_of_range": None}
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = M.main(["--captures", "x", "--history", "y"])
    finally:
        M.E.select_captures, M.R.build_rows, M.part_b = rows_saved
    check("main prints the empty range", rc == 0 and "none: no post-regime pairs" in buf.getvalue(), buf.getvalue()[:300])


def test_995c_ratio_mean_missing():
    check("no rows: None, not 0", M.ratio_mean([]) is None)
    check("rows without v2 sigma or s60: None", M.ratio_mean([row("A", "d", 1.0, v2=0.0), row("B", "d", 1.0, s60=0.0)]) is None)
    check("mean over the rows that have both", abs(M.ratio_mean([row("A", "d", 1.0, v2=0.03, s60=0.02), row("B", "d", 1.0, v2=0.01, s60=0.02)]) - 1.0) < 1e-12)
    pa = M.part_a([])
    check("part_a carries None", pa["v2sigma_over_s60_mean"] is None)
    import contextlib
    import io
    saved = (M.E.select_captures, M.R.build_rows, M.part_b)
    M.E.select_captures = lambda c, lo, hi: ([], [])
    M.R.build_rows = lambda k, r: ([], [])
    M.part_b = lambda h, t: {"all": M.summary([]), "cell_tickers_only": M.summary([]), "as_of_range": None}
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            M.main(["--captures", "x", "--history", "y"])
    finally:
        M.E.select_captures, M.R.build_rows, M.part_b = saved
    check("text says MISSING, not 0.000000", "MISSING" in buf.getvalue() and "0.000000" not in buf.getvalue(), buf.getvalue())


def test_guard():
    check("refuses cells above 90", M.main(["--captures", "x", "--history", "y", "--max-cell", "91"]) == 2)


def test_995d_d1_d2():
    z = row("A", "d1", 1.0, s60=0.0)
    check("d-1: a row with s60 0.0 still scores in the row-naive variants (no s60 needed)",
          len(M.variant_pairs([z], "row", True)) == 1 and len(M.variant_pairs([z], "row", False)) == 1)
    check("d-1: the s60 naive still drops it (it reads s60)", M.variant_pairs([z], "s60", True) == [])
    check("d-1: a missing s60 behaves the same", len(M.variant_pairs([row("A", "d1", 1.0, s60=None)], "row", True)) == 1
          and M.variant_pairs([row("A", "d1", 1.0, s60=None)], "s60", True) == [])
    pa = M.part_a([z, row("B", "d1", 1.0)])
    check("d-1: the row baseline population is larger than the s60 one (2 vs 1)",
          pa["variants"]["naive=row,mult=True"]["rows"] == 2 and pa["variants"]["naive=s60,mult=True"]["rows"] == 1, str(pa["variants"]))
    big = row("X", "d1", 1.0, v2=0.02, s60=1e-320)   # ratio 2e318 overflows to inf; every other value finite
    m, bad, why = M.ratio_stats([big, row("B", "d1", 1.0, v2=0.03, s60=0.02)])
    check("d-2: an overflowing ratio is excluded and counted; the mean is over the finite one",
          bad == 1 and why is None and abs(m - 1.5) < 1e-12, str((m, bad, why)))
    m2, bad2, why2 = M.ratio_stats([big])
    check("d-2: only non-finite ratios: mean None with a reason", m2 is None and bad2 == 1 and why2 == "no finite ratio", str((m2, bad2, why2)))
    m3, bad3, why3 = M.ratio_stats([row("A", "d", 1.0, v2=1e308, s60=1.0), row("B", "d", 1.0, v2=1e308, s60=1.0)])
    check("d-2: a mean that overflows is None with a reason", m3 is None and bad3 == 0 and "overflows" in why3, str((m3, bad3, why3)))
    import contextlib, io, tempfile
    saved = (M.E.select_captures, M.R.build_rows, M.part_b)
    M.E.select_captures = lambda c, lo, hi: ([], [])
    M.R.build_rows = lambda k, r: ([big, row("B", "d1", 1.0, v2=0.03, s60=0.02)], [])
    M.part_b = lambda h, t: {"all": M.summary([]), "cell_tickers_only": M.summary([]), "as_of_range": None}
    try:
        with tempfile.TemporaryDirectory() as d:
            jp = os.path.join(d, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                M.main(["--captures", "x", "--history", "y", "--json", jp])
            txt = open(jp).read()
    finally:
        M.E.select_captures, M.R.build_rows, M.part_b = saved
    import json as _j
    doc = _j.loads(txt, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    check("d-2: the JSON has no Infinity/NaN and carries the count", doc["part_a"]["v2sigma_over_s60_nonfinite_excluded"] == 1
          and abs(doc["part_a"]["v2sigma_over_s60_mean"] - 1.5) < 1e-12, txt[:200])
    check("d-2: the text states the excluded count", "non-finite v2 sigma / s60 ratio, excluded from the mean: 1" in buf.getvalue(), buf.getvalue())


def test_995e_finite_skill():
    def pr(n, c, v):
        return {"is_naive": n, "is_ch": c, "is_v2": v, "in_ch": True, "in_v2": True, "in_naive": True, "ticker": "A", "as_of": "d"}
    fin = [pr(2.0, 1.0, 1.5), pr(2.0, 1.0, 1.5)]
    check("995e e-1: finite sums give the A.range_skill value unchanged",
          M.finite_skill(fin, "ch") == M.A.range_skill(fin, "ch") == 0.5 and M.finite_skill(fin, "v2") == M.A.range_skill(fin, "v2"))
    check("995e e-1: no pairs or a zero naive loss stay None",
          M.finite_skill([], "ch") is None and M.finite_skill([pr(0.0, 1.0, 1.0)], "ch") is None)
    den = [pr(1e308, 1.0, 1.0), pr(1e308, 1.0, 1.0)]     # the naive sum overflows
    raw = M.A.range_skill(den, "ch")
    # 995g g-1: A.range_skill now guards the sums itself (was the finite, misleading 1.0)
    check("995e e-1: an overflowed DENOMINATOR is None (raw A.range_skill is now None too, 995g)",
          raw is None and M.finite_skill(den, "ch") is None)
    num = [pr(1.0, 1e308, 1.0), pr(1.0, 1e308, 1.0)]     # the challenger sum overflows
    check("995e e-1: an overflowed NUMERATOR is None", M.finite_skill(num, "ch") is None and M.finite_skill(num, "v2") is not None)
    nan = [pr(1.0, float("nan"), 1.0)]
    check("995e e-1: a NaN score is None", M.finite_skill(nan, "ch") is None)
    s = M.summary(num)
    check("995e e-1: summary carries None for the overflowed skill only", s["rs_ch"] is None and s["rs_v2"] is not None, str(s))
    import json as _j
    check("995e e-1: the summary serialises as strict JSON", _j.dumps(M.summary(den), allow_nan=False) is not None)


def test_995g_dropped_rows_listed():
    import replay_ewma94_day as E
    nan = float("nan")
    rows = [row("A", "d1", 1.0), row("B", "d1", nan), row("C", "d1", None), row("D", "d1", 1.0, v2=None),
            row("E", "d1", 1.0, se=None), row("F", "d1", 1e308), row("G", "d1", 1.0, h="week")]
    for i, r in enumerate(rows):
        r["cell"] = i + 1
    sk = []
    got = M.variant_pairs(rows, "row", True, sk)
    want = [("B", "missing or non-finite realised move"), ("C", "missing or non-finite realised move"),
            ("D", "no usable v2 sigma"), ("E", "no usable ewma94 sigma (fewer than 25 returns)")]
    check("995g: every dropped day row is listed with its reason and cell (the week row is out of scope, not a drop)",
          [(x["ticker"], x["reason"]) for x in sk if x["ticker"] != "F"] == want and all(x["cell"] for x in sk), str(sk))
    check("995g: an overflowed interval score is listed as 'non-finite interval score'",
          [x["reason"] for x in sk if x["ticker"] == "F"] == ["non-finite interval score"] and [p["ticker"] for p in got] == ["A"], str((sk, got)))
    # the two paths agree on what was dropped, and why
    pairs, excluded, other = E.score_rows(rows)
    canon = sorted((x["ticker"], x["reason"]) for x in excluded)
    mine = sorted((x["ticker"], x["reason"]) for x in sk)
    check("995g: the canonical path and variant_pairs drop the same rows for the same reasons",
          canon == mine and sorted(p["ticker"] for p in pairs) == ["A"], str((canon, mine)))
    both = [row("I", "d1", 1.0, v2=None, se=None), row("J", "d1", None, v2=None, se=None)]
    skb = []
    M.variant_pairs(both, "row", True, skb)
    check("995g: with several causes the first in the canonical order is listed (realised, then v2, then ewma94), same as the canonical path",
          [(x["ticker"], x["reason"]) for x in skb] == [("I", "no usable v2 sigma"), ("J", "missing or non-finite realised move")]
          and [(x["ticker"], x["reason"]) for x in E.score_rows(both)[1]] == [(x["ticker"], x["reason"]) for x in skb], str(skb))
    s60 = []
    M.variant_pairs([row("H", "d1", 1.0, s60=None)], "s60", True, s60)
    rw = []
    M.variant_pairs([row("H", "d1", 1.0, s60=None)], "row", True, rw)
    check("995g: a missing s60 is listed for the s60 naive only", [x["reason"] for x in s60] == ["no usable s60 (the s60 naive reads it)"] and rw == [], str((s60, rw)))
    check("995g: the skipped out-list is optional (default call unchanged)", len(M.variant_pairs(rows, "row", True)) == 1)
    pa = M.part_a(rows)
    check("995g: part_a carries the dropped rows per variant (JSON-serialisable)",
          len(pa["dropped"]["naive=row,mult=True"]) == 5 and len(pa["dropped"]) == 4, str(pa["dropped"].keys()))

def test_995h_builder_gaps_reported():
    import io
    import contextlib
    import tempfile
    import json as _j
    saved = (M.E.select_captures, M.R.build_rows, M.part_b)
    M.E.select_captures = lambda c, lo, hi: (["capA", "capB"], [])
    gaps = ["capA: realised ticker 'COMI' != ensemble ticker 'ETEL' - skipped", "capB: scoring failed: boom"]
    M.R.build_rows = lambda k, r: ([], list(gaps))
    M.part_b = lambda h, t: {"all": M.summary([]), "cell_tickers_only": M.summary([]), "as_of_range": None}
    jp = os.path.join(tempfile.mkdtemp(), "o.json")
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            M.main(["--captures", "x", "--history", "y", "--json", jp])
        M.R.build_rows = lambda k, r: ([], [])
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            M.main(["--captures", "x", "--history", "y"])
    finally:
        M.E.select_captures, M.R.build_rows, M.part_b = saved
    out = buf.getvalue()
    check("995h: every builder gap is printed with its reason, in order, with a count",
          "BUILDER GAPS (build_rows, in-range captures): 2" in out
          and out.index(gaps[0]) < out.index(gaps[1]), out[-400:])
    check("995h: the JSON carries the same messages", _j.load(open(jp))["build_gaps"] == gaps)
    check("995h: no gaps prints a zero count and no entries", "BUILDER GAPS (build_rows, in-range captures): 0" in buf2.getvalue()
          and buf2.getvalue().rstrip().endswith(": 0"), buf2.getvalue()[-200:])



def test_995n_part_b_uses_scored_tickers():
    import contextlib, io
    rows = [row("A", "d1", 1.0), row("B", "d1", 1.0, se=None),          # B: no usable ewma94 sigma, dropped
            row("C", "d1", 1.0, v2=None),                                # C: no usable v2 sigma, dropped
            row("D", "d1", 1.0, s60=None),                               # D: scored by the row-naive population
            row("E", "d1", 1.0, h="week"),
            row("F", "d1", 1.0, mult=1e308)]                              # F: scored only with multiplier 1.0 (the multiplied score overflows)                               # E: not a day row (filtered before)
    got = []
    saved = (M.E.select_captures, M.R.build_rows, M.part_b)
    M.E.select_captures = lambda c, lo, hi: ([], [])
    M.R.build_rows = lambda k, r: (list(rows), [])
    def fake_b(h, t):
        got.append(list(t))
        return {"all": M.summary([]), "cell_tickers_only": M.summary([]), "as_of_range": None}
    M.part_b = fake_b
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            M.main(["--captures", "x", "--history", "y"])
    finally:
        M.E.select_captures, M.R.build_rows, M.part_b = saved
    check("995n n-1: Part B receives exactly the scored Part A tickers (sorted)", got == [["A", "D"]] and not M.variant_pairs([rows[-1]], "row", True) and len(M.variant_pairs([rows[-1]], "row", False)) == 1, str(got))


def test_995p_f1_f2():
    import contextlib
    import io
    import json
    import tempfile
    # F1: a screen pair with a non-finite interval score is dropped and listed; the aggregate skill stays defined
    good = {"ticker": "A", "horizon": "day", "as_of": "2024-02-01", "real": 1.0, "in_ch": True, "in_v2": True, "is_ch": 1.0, "is_naive": 2.0, "is_v2": 1.5}
    bad_real = dict(good, ticker="B", as_of="2024-02-02", is_ch=float("inf"), is_v2=float("inf"), is_naive=float("inf"))
    bad_is = dict(good, ticker="C", as_of="2024-02-03", is_v2=float("nan"))
    bad_ch = dict(good, ticker="D", as_of="2024-02-04", is_ch=float("nan"))
    bad_nv = dict(good, ticker="E", as_of="2024-02-05", is_naive=float("inf"))
    saved = (M.S.screen_pairs, M.S.load)
    M.S.load = lambda h, x: {}
    M.S.screen_pairs = lambda by, regime=None: {"ewma94": [good, bad_real, bad_is, bad_ch, bad_nv]}
    try:
        pb = M.part_b("h", ["A", "B", "C", "D", "E"])
    finally:
        M.S.screen_pairs, M.S.load = saved
    check("995p F1: only the finite pair is counted and its skill is defined",
          pb["all"]["rows"] == 1 and pb["all"]["rs_ch"] is not None and pb["cell_tickers_only"]["rows"] == 1, str(pb["all"]))
    check("995p F1: the four non-finite pairs (each score alone, and all) are listed with ticker, as_of and reason",
          sorted((x["ticker"], x["as_of"]) for x in pb["dropped_pairs"]) == [("B", "2024-02-02"), ("C", "2024-02-03"), ("D", "2024-02-04"), ("E", "2024-02-05")]
          and all("non-finite" in x["reason"] for x in pb["dropped_pairs"]), str(pb["dropped_pairs"]))
    check("995p F1: the date range covers the kept pairs only", pb["as_of_range"] == ["2024-02-01", "2024-02-01"], str(pb["as_of_range"]))
    # F2: in-range exclusions are kept and listed in the text and JSON reports; range-filter exclusions are not
    rs = (M.E.select_captures, M.R.build_rows, M.part_b)
    M.E.select_captures = lambda c, lo, hi: ([], [("/c/2026-11-20/AAA", "missing realised.json"),
                                                  ("/c/2026-11-20/BBB", "superseded by a later in-range rerun /c/2026-11-21/BBB"),
                                                  ("/c/x/CCC", "cell 3 below min-cell 48"), ("/c/x/DDD", "unnumbered capture")])
    M.R.build_rows = lambda k, r: ([], [])
    M.part_b = lambda h, t: {"all": M.summary([]), "cell_tickers_only": M.summary([]), "as_of_range": None, "dropped_pairs": []}
    try:
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = M.main(["--captures", "x", "--history", "y", "--json", out])
            js = json.load(open(out))
    finally:
        M.E.select_captures, M.R.build_rows, M.part_b = rs
    txt = buf.getvalue()
    check("995p F2: the text report lists the two in-range exclusions with reasons and not the range-filter ones",
          rc == 0 and "IN-RANGE CAPTURES NOT SCORED (select_captures): 2" in txt and "AAA: missing realised.json" in txt
          and "BBB: superseded" in txt and "CCC" not in txt and "DDD" not in txt, txt[-500:])
    check("995p F2: the JSON report carries the same list",
          [(x["path"].rsplit("/", 1)[-1], x["reason"].split(" ")[0]) for x in js["in_range_captures_not_scored"]] == [("AAA", "missing"), ("BBB", "superseded")],
          str(js.get("in_range_captures_not_scored")))


def main():
    test_995p_f1_f2()
    test_995n_part_b_uses_scored_tickers()
    test_995g_dropped_rows_listed()
    test_995h_builder_gaps_reported()
    test_995d_d1_d2()
    test_995e_finite_skill()
    for t in (test_995f_nonfinite_real_skipped, test_variants, test_summary_and_keys, test_995a_part_b_empty_post_regime, test_995c_ratio_mean_missing, test_guard):
        t()
    print("test_reconcile_ewma94_sign: %d passed, %d failed" % (C["pass"], C["fail"]))
    return 1 if C["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
