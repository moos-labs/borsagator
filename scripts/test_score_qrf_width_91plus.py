#!/usr/bin/env python3
"""Tests for scripts/score_qrf_width_91plus.py on fixed synthetic inputs."""
import contextlib
import io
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


def row(t, a, h, real, sigma=0.02):
    return {"ticker": t, "as_of": a, "horizon": h, "real": real, "v2_sigma": sigma,
            "mult": 1.0, "naive_half": 0.03}


def test_band_arithmetic():
    orig = W.S.scored_vector
    W.S.scored_vector = lambda store, t, a, c, d, p: ([0.0], None) if t != "BAD" else (None, "no vector")
    try:
        rows = [row("AAA", "2025-08-15", "day", 0.011), row("BBB", "2025-08-15", "day", 0.05),
                row("CCC", "2025-08-15", "day", -0.025),
                row("NVDA", "2025-08-15", "day", 0.0), row("BAD", "2025-08-15", "day", 0.0),
                row("ZER", "2025-08-15", "day", 0.0, sigma=0)]
        want = {(t, "2025-08-15", "day") for t in ("AAA", "BBB", "CCC", "BAD", "ZER")}
        # 1006a F10: the cached entry is reused only with the fingerprint of its inputs
        pool = {"day": [("2025-08-01", [0.0], 1.0)]}
        fp = W.S.fingerprint([([0.0], 1.0)], 100, {t: [0.0] for t in ("AAA", "BBB", "CCC")})
        cache = {"2025-08-15 day": {"n": 1, "fp": fp, "q": {t: [-0.02, 0.01, 0.04] for t in ("AAA", "BBB", "CCC")}}}
        pa, pb, dropped, info = W.band_pairs(rows, want, pool, None, None, None, None, cache=cache)
    finally:
        W.S.scored_vector = orig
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
    check("fit info", info == {"2025-08-15 day": 1})
    check("mean ratio", abs(W.mean_ratio(pa, "day") - 0.03 / a["AAA"]["half_v2"]) < 1e-12)
    check("mean ratio none", W.mean_ratio(pa, "week") is None)


def test_asymmetric_asks_half_from_width_not_centre():
    orig = W.S.scored_vector
    W.S.scored_vector = lambda *a: ([0.0], None)
    try:
        fp = W.S.fingerprint([([0.0], 1.0)], 100, {"AAA": [0.0]})
        cache = {"2025-08-15 week": {"n": 1, "fp": fp, "q": {"AAA": [-0.01, 0.00, 0.05]}}}
        pa, pb, _, _ = W.band_pairs([row("AAA", "2025-08-15", "week", -0.029)],
                                    {("AAA", "2025-08-15", "week")}, {"week": [("2025-08-01", [0.0], 1.0)]}, None, None, None, None, cache=cache)
    finally:
        W.S.scored_vector = orig
    check("half 0.03", abs(pa[0]["half_qrf"] - 0.03) < 1e-12)
    check("a band [-0.03,0.03] misses -0.031-ish? centre 0 -> covers -0.029", pa[0]["in_ch"] is True)
    check("b covers -0.029", pb[0]["in_ch"] is True)


def test_1006a_f10_cache_fingerprint():
    orig = W.S.scored_vector
    W.S.scored_vector = lambda *a: ([0.0], None)
    fits = []
    oq = W.Q.QRF
    class Cnt(oq):
        def __init__(self, n_trees=100, **kw):
            fits.append(1)
            super().__init__(n_trees=3, **kw)
    W.Q.QRF = Cnt
    try:
        pool = {"day": [("2025-08-01", [0.0], 1.0), ("2025-08-02", [1.0], 2.0)]}
        pool2 = {"day": [("2025-08-01", [0.0], 5.0), ("2025-08-02", [1.0], 6.0)]}
        cache = {}
        rows, want = [row("AAA", "2025-08-15", "day", 0.01)], {("AAA", "2025-08-15", "day")}
        W.band_pairs(rows, want, pool, None, None, None, None, cache=cache)
        W.band_pairs(rows, want, pool, None, None, None, None, cache=cache)
        same = len(fits)
        W.band_pairs(rows, want, pool2, None, None, None, None, cache=cache)
    finally:
        W.Q.QRF = oq
        W.S.scored_vector = orig
    check("1006a F10: unchanged inputs reuse the cache", same == 1, str(fits))
    check("1006a F10: same training count but changed labels refits", len(fits) == 2, str(fits))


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


def test_1006g_g2_width_upper_bound_before_dedup():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        def cap(run):
            dd = os.path.join(root, "2026-01-01", run, "2025-01-01", "A")
            os.makedirs(os.path.join(dd, "digest"))
            for f in ("manifest.json", "realised.json"):
                open(os.path.join(dd, f), "w").write("{}")
            open(os.path.join(dd, "digest", "ensemble.json"), "w").write("{}")
            return dd
        c102, c103 = cap("x-cell102"), cap("x-cell103")
        seen = []
        class Stop(Exception):
            pass
        def stop(a, b, *rest):
            seen.append(list(a))
            raise Stop()
        saved = (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.R.build_rows)
        W.S.RM.load_decisions = lambda p: ({}, 0)
        W.Q.load_cpi = lambda p, s=None: {}
        W.S.DC.load_counts = lambda p: {}
        W.R.build_rows = stop
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    W.main(["--captures", root, "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"])
                except Stop:
                    pass
        finally:
            (W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts, W.R.build_rows) = saved
    check("1006g g-2: width passes the cell-102 capture, not the lexically later cell-103 one", seen == [[c102]], str(seen))


def _mk_nested(root, cell=91):
    """worker-runs/<date>/run-cell<N>/backtest/<cutoff>/<TICKER>: a third directory level."""
    cap = os.path.join(root, "worker-runs", "2026-02-13", "run-cell%d" % cell, "backtest", "2025-08-15", "AAA")
    os.makedirs(os.path.join(cap, "digest"))
    for n in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(cap, n), "w").write("{}")
    return cap


def test_1006p_caps_in_recursive():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        cap = _mk_nested(root)
        got = W.S.caps_in([root], 91, 102)
        check("1006p #6: the width scorer's caps_in finds a nested worker-runs capture", got == [cap], str(got))

def test_1006p_b12_repairs_apart():
    seen = {}
    def build_rows(caps, refs, repairs=None, **kw):
        seen["repairs"] = repairs
        if repairs is not None:
            repairs.append("/x/c: realised window rebuilt from price.csv")
            return [], ["/x/d: no price file"]
        return [], ["/x/c: realised window rebuilt from price.csv", "/x/d: no price file"]
    patches = [(W.S.RM, "load_decisions", lambda p: ([], 0)), (W.Q, "load_cpi", lambda p, s=None: []),
               (W.S.DC, "load_counts", lambda p: {}), (W.S, "caps_in", lambda *a, **k: ["/x/c"]),
               (W.R, "build_rows", build_rows), (W.S, "training_pool", lambda *a, **k: ({}, {})),
               (W, "band_pairs", lambda *a, **k: ([], [], [], {}))]
    saved = [(o, k, getattr(o, k)) for o, k, _ in patches]
    for o, k, v in patches:
        setattr(o, k, v)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            W.main(["--captures", "x", "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"])
    finally:
        for o, k, v in saved:
            setattr(o, k, v)
    out = buf.getvalue()
    check("1006p B12: main passes a repairs list to build_rows", isinstance(seen.get("repairs"), list), str(seen))
    check("1006p B12: a rebuilt-window notice is a repair, not an exclusion (its row still enters the statistics)",
          "excluded: /x/c: realised window rebuilt" not in out and "exclusions=1" in out and "REPAIRS" in out, out[:600])


def test_main_reports_incomplete_capture_rejects():
    import json, tempfile
    from unittest import mock
    with tempfile.TemporaryDirectory() as d:
        cap=os.path.join(d,"run-cell91","2025-08-15","A")
        os.makedirs(os.path.join(cap,"digest"))
        open(os.path.join(cap,"realised.json"),"w").write("{}")
        open(os.path.join(cap,"digest","ensemble.json"),"w").write("{}")
        rows_path=os.path.join(d,"rows.json")
        json.dump({"rows": []},open(rows_path,"w"))
        args=["--captures",d,"--store",d,"--harvest",d,"--decisions",d,"--cpi",d]
        with mock.patch.object(W.S.RM,"load_decisions",return_value=([],[])), mock.patch.object(W.Q,"load_cpi",return_value=[]), mock.patch.object(W.S.DC,"load_counts",return_value={}), mock.patch.object(W,"ROWS_JSON",rows_path):
            out=io.StringIO()
            # 1006s F9: a failure inside W.main is not suppressed: an exception fails the test.
            with contextlib.redirect_stdout(out): rc=W.main(args)
        check("1006q F9: width lists incomplete capture reason", "incomplete capture" in out.getvalue(), out.getvalue())
        check("1006s F9: W.main returns normally with an int return code", isinstance(rc,int) or rc is None, repr(rc))


if __name__ == "__main__":
    test_1006p_b12_repairs_apart()
    test_main_reports_incomplete_capture_rejects()
    test_1006p_caps_in_recursive()
    test_1006g_g2_width_upper_bound_before_dedup()
    test_quantiles()
    test_band_arithmetic()
    test_asymmetric_asks_half_from_width_not_centre()
    test_1006a_f10_cache_fingerprint()
    test_guards()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
