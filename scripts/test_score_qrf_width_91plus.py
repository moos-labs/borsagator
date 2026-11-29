#!/usr/bin/env python3
"""Tests for scripts/score_qrf_width_91plus.py on fixed synthetic inputs."""
import contextlib
import io
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_qrf_width_91plus as W  # noqa: E402

PASSED = FAILED = 0


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL: %s %s" % (name, detail))


def tiny_model():
    X = [[float(i % 7), float(i % 3)] for i in range(60)]
    y = [((i * 37) % 23) / 10.0 - 1.0 for i in range(60)]
    return W.Q.QRF(n_trees=10, seed=5).fit(X, y)


def test_quantiles():
    m = tiny_model()
    for x in ([1.0, 2.0], [5.0, 0.0], [3.0, 1.0]):
        got = W.quantiles(m, x, (0.1, 0.5, 0.9))
        want = [m.quantile(x, q) for q in (0.1, 0.5, 0.9)]
        check("quantiles equal QRF.quantile %s" % x, got == want, "%s %s" % (got, want))
        check("quantiles ordered", got[0] <= got[1] <= got[2])


class FakeQRF:
    """Records every fit; no real model."""
    fits = []

    def __init__(self, n_trees=100, seed=0, **kw):
        self.n_trees, self.seed = n_trees, seed

    def fit(self, X, y):
        FakeQRF.fits.append({"X": [list(v) for v in X], "y": list(y), "n_trees": self.n_trees})
        self.y = list(y)
        return self


def row(t, a, h, real, sigma=0.02):
    return {"ticker": t, "as_of": a, "horizon": h, "real": real, "v2_sigma": sigma,
            "mult": 1.0, "naive_half": 0.03}


def test_band_arithmetic():
    orig, oq, oqf = W.S.scored_vector, W.quantiles, W.Q.QRF
    W.S.scored_vector = lambda store, t, a, c, d, p: ([0.0], None) if t != "BAD" else (None, "no vector")
    W.quantiles = lambda model, x, qs: [-0.02, 0.01, 0.04]    # 1005a-14: fitted through the stub, not a pre-filled cache
    W.Q.QRF = FakeQRF
    try:
        rows = [row("AAA", "2025-08-15", "day", 0.011), row("BBB", "2025-08-15", "day", 0.05),
                row("CCC", "2025-08-15", "day", -0.025),
                row("NVDA", "2025-08-15", "day", 0.0), row("BAD", "2025-08-15", "day", 0.0),
                row("ZER", "2025-08-15", "day", 0.0, sigma=0)]
        want = {(t, "2025-08-15", "day") for t in ("AAA", "BBB", "CCC", "BAD", "ZER")}
        pool = {"day": [("2025-08-01", [0.0], 0.1)] * 9}
        pa, pb, dropped, info = W.band_pairs(rows, want, pool, None, None, None, None, cache={})
    finally:
        W.S.scored_vector, W.quantiles, W.Q.QRF = orig, oq, oqf
    check("three usable rows", len(pa) == 3 and len(pb) == 3, "%d %d" % (len(pa), len(pb)))
    check("half is (q90-q10)/2", all(abs(p["half_qrf"] - 0.03) < 1e-12 for p in pa))
    check("arm a centre is q50", all(p["centre"] == 0.01 for p in pa))
    check("arm b centre is zero", all(p["centre"] == 0.0 for p in pb))
    a = {p["ticker"]: p for p in pa}
    b = {p["ticker"]: p for p in pb}
    check("a covers 0.011 in [-0.02,0.04]", a["AAA"]["in_ch"] is True)
    check("a misses 0.05", a["BBB"]["in_ch"] is False)
    check("b covers 0.011 in [-0.03,0.03]", b["AAA"]["in_ch"] is True)
    check("a misses -0.025 (band starts -0.02)", a["CCC"]["in_ch"] is False)
    check("b covers -0.025", b["CCC"]["in_ch"] is True)
    check("b misses 0.05", b["BBB"]["in_ch"] is False)
    check("a/b share v2 half", a["AAA"]["half_v2"] == b["AAA"]["half_v2"] and a["AAA"]["half_v2"] > 0)
    check("outside row set listed", any("outside the 179 row set: NVDA" in d for d in dropped))
    check("unscorable listed", any("BAD" in d and "no vector" in d for d in dropped))
    check("zero sigma listed", any("ZER" in d and "v2_sigma" in d for d in dropped))
    check("fit info", info == {"2025-08-15 day": 9})
    check("mean ratio", abs(W.mean_ratio(pa, "day") - 0.03 / a["AAA"]["half_v2"]) < 1e-12)
    check("mean ratio none", W.mean_ratio(pa, "week") is None)


def test_asymmetric_asks_half_from_width_not_centre():
    orig, oq, oqf = W.S.scored_vector, W.quantiles, W.Q.QRF
    W.S.scored_vector = lambda *a: ([0.0], None)
    W.quantiles = lambda model, x, qs: [-0.01, 0.00, 0.05]
    W.Q.QRF = FakeQRF
    try:
        pa, pb, _, _ = W.band_pairs([row("AAA", "2025-08-15", "week", -0.029)],
                                    {("AAA", "2025-08-15", "week")},
                                    {"week": [("2025-08-01", [0.0], 0.1)]}, None, None, None, None, cache={})
    finally:
        W.S.scored_vector, W.quantiles, W.Q.QRF = orig, oq, oqf
    check("half 0.03", abs(pa[0]["half_qrf"] - 0.03) < 1e-12)
    check("a band [-0.03,0.03] misses -0.031-ish? centre 0 -> covers -0.029", pa[0]["in_ch"] is True)
    check("b covers -0.029", pb[0]["in_ch"] is True)


def test_1005a_14_cache_miss_fit():
    orig, oq, oqf = W.S.scored_vector, W.quantiles, W.Q.QRF
    W.S.scored_vector = lambda store, t, a, c, d, p: ([1.0], None)
    W.quantiles = lambda model, x, qs: [min(model.y), sum(model.y) / len(model.y), max(model.y)]
    W.Q.QRF = FakeQRF
    FakeQRF.fits.clear()
    try:
        # maturities before, on and after the cutoff 2025-08-15
        pool = {"day": [("2025-08-14", [1.0], 1.0), ("2025-08-15", [1.0], 3.0), ("2025-08-16", [1.0], 100.0)]}
        rows = [row("AAA", "2025-08-15", "day", 0.01), row("BBB", "2025-08-15", "day", 0.02)]
        want = {("AAA", "2025-08-15", "day"), ("BBB", "2025-08-15", "day")}
        cache = {}
        pa, _, _, info = W.band_pairs(rows, want, pool, None, None, None, None, cache=cache)
        check("1005a-14: the cache miss fits once for both tickers", len(FakeQRF.fits) == 1, str(len(FakeQRF.fits)))
        check("1005a-14: the fit includes the before and on-cutoff rows and excludes the later one",
              FakeQRF.fits[0]["y"] == [1.0, 3.0], str(FakeQRF.fits[0]["y"]))
        check("1005a-14: both tickers are scored from that fit and the training count is 2",
              len(pa) == 2 and info == {"2025-08-15 day": 2}, str((len(pa), info)))
        W.band_pairs(rows, want, pool, None, None, None, None, cache=cache)
        check("1005a-14: a second call reuses the cache (no new fit)", len(FakeQRF.fits) == 1, str(len(FakeQRF.fits)))
        # 1005a-12: a changed training input must not reuse the old quantiles
        pool2 = {"day": [("2025-08-14", [1.0], 1.0), ("2025-08-15", [1.0], 7.0), ("2025-08-16", [1.0], 100.0)]}
        pa2, _, _, _ = W.band_pairs(rows, want, pool2, None, None, None, None, cache=cache)
        check("1005a-12: changed training labels trigger a refit", len(FakeQRF.fits) == 2 and FakeQRF.fits[1]["y"] == [1.0, 7.0],
              str([f["y"] for f in FakeQRF.fits]))
        check("1005a-12: the old quantiles are not reported", abs(pa2[0]["centre"] - 4.0) < 1e-12 and abs(pa[0]["centre"] - 2.0) < 1e-12,
              str((pa[0]["centre"], pa2[0]["centre"])))
        # a changed prediction vector is also a mismatch
        W.S.scored_vector = lambda store, t, a, c, d, p: ([2.0], None)
        W.band_pairs(rows, want, pool2, None, None, None, None, cache=cache)
        check("1005a-12: a changed prediction vector triggers a refit", len(FakeQRF.fits) == 3, str(len(FakeQRF.fits)))
        # an old cache entry with no fingerprint is rebuilt, not trusted
        old = {"2025-08-15 day": {"n": 2, "q": {"AAA": [-9.0, -9.0, -9.0], "BBB": [-9.0, -9.0, -9.0]}}}
        n0 = len(FakeQRF.fits)
        pa3, _, _, _ = W.band_pairs(rows, want, pool2, None, None, None, None, cache=old)
        check("1005a-12: an entry without a fingerprint is rebuilt", len(FakeQRF.fits) == n0 + 1 and pa3[0]["centre"] != -9.0)
    finally:
        W.S.scored_vector, W.quantiles, W.Q.QRF = orig, oq, oqf


def test_1005b_7_fit_info_is_this_runs_keys():
    orig, oq, oqf = W.S.scored_vector, W.quantiles, W.Q.QRF
    W.S.scored_vector = lambda store, t, a, c, d, p: ([1.0], None)
    W.quantiles = lambda model, x, qs: [0.0, 0.5, 1.0]
    W.Q.QRF = FakeQRF
    FakeQRF.fits.clear()
    try:
        pool = {"day": [("2025-08-14", [1.0], 1.0)]}
        rows = [row("AAA", "2025-08-15", "day", 0.01)]
        want = {("AAA", "2025-08-15", "day")}
        # a --cache file can hold other runs' entries
        cache = {"2020-01-01 week": {"n": 99, "q": {}, "fp": "old"}}
        _, _, _, info = W.band_pairs(rows, want, pool, None, None, None, None, cache=cache)
    finally:
        W.S.scored_vector, W.quantiles, W.Q.QRF = orig, oq, oqf
    check("1005b-7: fit info reports this run's key only, not another run's cache entry",
          info == {"2025-08-15 day": 1}, str(info))
    check("1005b-7: the other run's entry stays in the cache object", "2020-01-01 week" in cache)


def test_guards():
    for argv in (["--reps", "100"], ["--seed", "1"], ["--min-cell", "1"]):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = W.main(["--captures", "x", "--store", "x", "--harvest", "x",
                             "--decisions", "x", "--cpi", "x"] + argv)
        except SystemExit as e:
            rc = e.code
        check("guard %s refused" % argv, rc not in (0, None) or "refusing" in buf.getvalue(),
              "%r %r" % (rc, buf.getvalue()))


def test_1005f_f4_repairs_not_exclusions():
    gaps = ["POUL 2025-01-02 day: realised window rebuilt from the bars", "NVDA 2025-01-02 day: no capture"]
    saved = (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.A.find_captures, W.R.build_rows,
             W.S.training_pool, W.band_pairs, W.S.evaluate)
    class _Stop(Exception):
        pass
    def stop(*a, **k):
        raise _Stop()
    W.S.RM.load_decisions = lambda p: ({}, 0)
    W.Q.load_cpi = lambda p, s=None: {}
    W.S.DC.load_counts = lambda p: {}
    W.A.find_captures = lambda c, lo, hi: []
    W.R.build_rows = lambda a, b: ([], list(gaps))
    W.S.training_pool = lambda *a: ({}, {})
    W.band_pairs = lambda *a, **k: ([], [], ["excluded row X: missing"], {})
    W.S.evaluate = stop
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                W.main(["--captures", "x", "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"])
            except _Stop:
                pass
    finally:
        (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.A.find_captures, W.R.build_rows,
         W.S.training_pool, W.band_pairs, W.S.evaluate) = saved
    out = buf.getvalue()
    check("1005f f-4: width counts two exclusions (the true gap and the dropped row) and one repair",
          "exclusions=2" in out and "REPAIRS (rows kept and scored; not exclusions): 1" in out, out)
    check("1005f f-4: the repair is not listed as excluded", "excluded: POUL" not in out and "repaired: POUL" in out, out)


def test_1005v_v4_repair_only_for_scored_rows():
    kept = "/x/cell91/2025-08-15/AAA.CA: realised window rebuilt to 21 sessions from price.csv"
    gone = "/x/cell91/2025-08-15/BBB.CA: realised window rebuilt to 21 sessions from price.csv"
    pairs = [{"ticker": "AAA.CA", "as_of": "2025-08-15", "horizon": "day"}]
    check("v-4: a repaired capture with a scored row keeps its notice",
          W.scored_repairs([kept, gone], pairs) == [kept], str(W.scored_repairs([kept, gone], pairs)))
    check("v-4: a notice that names no capture path is kept",
          W.scored_repairs(["POUL x: realised window rebuilt"], []) == ["POUL x: realised window rebuilt"])
    saved = (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.A.find_captures, W.R.build_rows,
             W.S.training_pool, W.band_pairs, W.S.evaluate)
    class _Stop(Exception):
        pass
    def stop(*a, **k):
        raise _Stop()
    W.S.RM.load_decisions = lambda p: ({}, 0)
    W.Q.load_cpi = lambda p, s=None: {}
    W.S.DC.load_counts = lambda p: {}
    W.A.find_captures = lambda c, lo, hi: []
    W.R.build_rows = lambda a, b: ([], [kept, gone])
    W.S.training_pool = lambda *a: ({}, {})
    W.band_pairs = lambda *a, **k: (pairs, [], ["excluded row BBB.CA 2025-08-15 day: no training rows"], {})
    W.S.evaluate = stop
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                W.main(["--captures", "x", "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"])
            except _Stop:
                pass
    finally:
        (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.A.find_captures, W.R.build_rows,
         W.S.training_pool, W.band_pairs, W.S.evaluate) = saved
    out = buf.getvalue()
    check("v-4: main prints one repair (the scored AAA capture) and none for the dropped BBB capture",
          "REPAIRS (rows kept and scored; not exclusions): 1" in out and "repaired: %s" % kept in out and "repaired: %s" % gone not in out, out)
    check("v-4: the dropped capture is still an exclusion", "excluded row BBB.CA 2025-08-15 day" in out and "exclusions=1" in out, out)


def test_1005r_width_records_rejected_rows():
    import tempfile
    rej = [("AAA.CA", "2024-01-02", ("d5", "r21")), ("BBB.CA", "2024-01-03", ("r21",))]
    saved = (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.A.find_captures, W.R.build_rows,
             W.S.training_pool, W.band_pairs, W.S.evaluate, W.mean_ratio)
    res1 = {"n": 0, "cutoffs": 0, "tickers": 0, "cov_qrf": None, "cov_qrf_ci_cutoff": [None, None], "rs_qrf": None,
            "rs_qrf_ci_cutoff": [None, None], "cov_v2": None, "rs_v2": None, "delta": None, "delta_ci_cutoff": [None, None]}
    def pool(store, counts, dec, cpi, rejected=None):
        if rejected is not None:
            rejected.extend(rej)
        return {}, {}
    W.S.RM.load_decisions = lambda p: ({}, 0)
    W.Q.load_cpi = lambda p, s=None: {}
    W.S.DC.load_counts = lambda p: {}
    W.A.find_captures = lambda c, lo, hi: []
    W.R.build_rows = lambda a, b: ([], [])
    W.S.training_pool = pool
    W.band_pairs = lambda *a, **k: ([], [], [], {})
    W.S.evaluate = lambda pairs, reps, seed: {h: dict(res1) for h in W.HORIZONS}
    W.mean_ratio = lambda pairs, h: None
    buf = io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        out_json = os.path.join(d, "o.json")
        try:
            with contextlib.redirect_stdout(buf):
                W.main(["--captures", "x", "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x",
                        "--json", out_json])
        finally:
            (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.A.find_captures, W.R.build_rows,
             W.S.training_pool, W.band_pairs, W.S.evaluate, W.mean_ratio) = saved
        doc = json.load(open(out_json))
    out = buf.getvalue()
    check("1005r width: the rejected rows are printed with a count and each listed",
          "REJECTED FOR UNDEFINED FEATURES (every one listed: ticker, date, missing): 2" in out
          and "AAA.CA 2024-01-02: undefined d5,r21" in out and "BBB.CA 2024-01-03: undefined r21" in out, out[-900:])
    check("1005r width: the rejected rows are in the JSON",
          doc.get("training_rejected") == [["AAA.CA", "2024-01-02", ["d5", "r21"]], ["BBB.CA", "2024-01-03", ["r21"]]],
          str(doc.get("training_rejected")))


if __name__ == "__main__":
    test_quantiles()
    test_band_arithmetic()
    test_asymmetric_asks_half_from_width_not_centre()
    test_1005a_14_cache_miss_fit()
    test_1005b_7_fit_info_is_this_runs_keys()
    test_guards()
    test_1005f_f4_repairs_not_exclusions()
    test_1005v_v4_repair_only_for_scored_rows()
    test_1005r_width_records_rejected_rows()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
