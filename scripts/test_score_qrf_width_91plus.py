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


def mkpool(h, n=9, m="2025-08-01"):
    """training pool: n rows maturing on `m` (<= the 2025-08-15 cutoff)."""
    return {h: [(m, [float(i)], 0.01 * i) for i in range(n)]}


def mkcache(pool, a, h, qs, vec=(0.0,), n_trees=100):
    """a cache entry carrying the identity this code would store."""
    tr = [(v, y) for (m, v, y) in pool[h] if m <= a]
    tid = W.S.train_identity(tr, n_trees, extra=[W.QLO, W.QMID, W.QHI])
    return {"%s %s" % (a, h): {"n": len(tr), "id": tid, "q": dict(qs),
                               "xs": {t: W.S.vector_identity(list(vec)) for t in qs}}}


def test_band_arithmetic():
    orig = W.S.scored_vector
    W.S.scored_vector = lambda store, t, a, c, d, p: ([0.0], None) if t != "BAD" else (None, "no vector")
    try:
        rows = [row("AAA", "2025-08-15", "day", 0.011), row("BBB", "2025-08-15", "day", 0.05),
                row("CCC", "2025-08-15", "day", -0.025),
                row("NVDA", "2025-08-15", "day", 0.0), row("BAD", "2025-08-15", "day", 0.0),
                row("ZER", "2025-08-15", "day", 0.0, sigma=0)]
        want = {(t, "2025-08-15", "day") for t in ("AAA", "BBB", "CCC", "BAD", "ZER")}
        pool = mkpool("day")
        cache = mkcache(pool, "2025-08-15", "day", {t: [-0.02, 0.01, 0.04] for t in ("AAA", "BBB", "CCC")})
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
    check("fit info", info == {"2025-08-15 day": 9})
    check("mean ratio", abs(W.mean_ratio(pa, "day") - 0.03 / a["AAA"]["half_v2"]) < 1e-12)
    check("mean ratio none", W.mean_ratio(pa, "week") is None)


def test_asymmetric_asks_half_from_width_not_centre():
    orig = W.S.scored_vector
    W.S.scored_vector = lambda *a: ([0.0], None)
    try:
        pool = mkpool("week", n=1)
        cache = mkcache(pool, "2025-08-15", "week", {"AAA": [-0.01, 0.00, 0.05]})
        pa, pb, _, _ = W.band_pairs([row("AAA", "2025-08-15", "week", -0.029)],
                                    {("AAA", "2025-08-15", "week")}, pool, None, None, None, None, cache=cache)
    finally:
        W.S.scored_vector = orig
    check("half 0.03", abs(pa[0]["half_qrf"] - 0.03) < 1e-12)
    check("a band [-0.03,0.03] misses -0.031-ish? centre 0 -> covers -0.029", pa[0]["in_ch"] is True)
    check("b covers -0.029", pb[0]["in_ch"] is True)


def test_986a_g8_cache_identity():
    """Cached quantiles are reused only when the training data, the current
    scored vector and the model settings match."""
    orig_sv, orig_q = W.S.scored_vector, W.Q.QRF
    fits = []

    class Fake:
        def __init__(self, n_trees=100, seed=0, **kw):
            self.n_trees = n_trees
            fits.append(n_trees)

        def fit(self, X, y):
            return self

    orig_quant = W.quantiles
    W.quantiles = lambda model, x, qs: [x[0] - 0.01, x[0], x[0] + 0.01]
    W.Q.QRF = Fake
    vec = {"v": [0.5]}
    W.S.scored_vector = lambda store, t, a, c, d, p: (list(vec["v"]), None)
    r = [row("AAA", "2025-08-15", "day", 0.01)]
    want = {("AAA", "2025-08-15", "day")}
    pool = mkpool("day")
    try:
        cache = {}
        pa, _, _, _ = W.band_pairs(r, want, pool, None, None, None, None, cache=cache)
        check("986a G8: first call fits once and stores the identity",
              len(fits) == 1 and cache["2025-08-15 day"].get("id") and cache["2025-08-15 day"]["xs"].get("AAA"), str(cache))
        c0 = pa[0]["centre"]
        W.band_pairs(r, want, pool, None, None, None, None, cache=cache)
        check("986a G8: unchanged inputs resume without a refit", len(fits) == 1, str(fits))
        vec["v"] = [0.9]
        pa2, _, _, _ = W.band_pairs(r, want, pool, None, None, None, None, cache=cache)
        check("986a G8: a corrected scored vector invalidates the entry and is refitted",
              len(fits) == 2 and pa2[0]["centre"] == 0.9 and c0 == 0.5, str((fits, pa2[0]["centre"])))
        pool2 = {"day": pool["day"] + [("2025-08-02", [9.0], 0.5)]}
        W.band_pairs(r, want, pool2, None, None, None, None, cache=cache)
        check("986a G8: a changed training row invalidates the entry", len(fits) == 3, str(fits))
        W.band_pairs(r, want, pool2, None, None, None, None, n_trees=5, cache=cache)
        check("986a G8: other model settings (n_trees) invalidate the entry", len(fits) == 4 and fits[-1] == 5, str(fits))
        W.band_pairs(r, want, pool, None, None, None, None, cache=cache)   # entry back on the 100-tree identity
        n_before, q0 = len(fits), W.QLO
        W.QLO = 0.2
        try:
            W.band_pairs(r, want, pool, None, None, None, None, cache=cache)
        finally:
            W.QLO = q0
        check("986a G8: other quantile levels invalidate the entry", len(fits) == n_before + 1, str(fits))
        legacy = {"2025-08-15 day": {"n": 9, "q": {"AAA": [-9.0, -9.0, -9.0]}}}
        pa3, _, _, _ = W.band_pairs(r, want, pool, None, None, None, None, cache=legacy)
        check("986a G8: an entry with no fingerprints is never reused", len(fits) == 7 and pa3[0]["centre"] == 0.9, str((fits, pa3[0]["centre"])))
        bad = mkcache(pool, "2025-08-15", "day", {"AAA": [-9.0, -9.0, -9.0]}, vec=(0.9,))
        del bad["2025-08-15 day"]["xs"]
        pa4, _, _, _ = W.band_pairs(r, want, pool, None, None, None, None, cache=bad)
        check("986a G8: an entry whose vector fingerprint is missing is refitted", len(fits) == 8 and pa4[0]["centre"] == 0.9)
    finally:
        W.S.scored_vector, W.Q.QRF, W.quantiles = orig_sv, orig_q, orig_quant


def test_986d_p4_cell_bounds_before_dedup():
    import tempfile
    seen = []
    class Stop(Exception):
        pass
    def fake_build(caps, *a, **k):
        seen.append(list(caps))
        raise Stop()
    with tempfile.TemporaryDirectory() as root:
        d = {}
        for run, cell in (("run-a", 91), ("run-z", 103)):
            p = os.path.join(root, "%s-cell%d" % (run, cell), "2026-01-01", "AAA.CA")
            os.makedirs(os.path.join(p, "digest"))
            for fn in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
                open(os.path.join(p, fn), "w").write("{}")
            d[cell] = p
        saved = (W.R.build_rows, W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts)
        W.R.build_rows = fake_build
        W.S.RM.load_decisions = lambda p: ([], 0)
        W.Q.load_cpi = lambda p: []
        W.S.DC.load_counts = lambda p: {}
        try:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    W.main(["--captures", root, "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"])
            except Stop:
                pass
        finally:
            W.R.build_rows, W.S.RM.load_decisions, W.Q.load_cpi, W.S.DC.load_counts = saved
        check("986d P4: the width scorer scores the cell91 capture, not nothing", seen == [[d[91]]], str(seen))


def test_986j_j2_fit_info_is_this_runs_keys():
    orig = W.S.scored_vector
    W.S.scored_vector = lambda store, t, a, c, d, p: ([0.0], None)
    try:
        rows = [row("AAA", "2025-08-15", "day", 0.011)]
        want = {("AAA", "2025-08-15", "day")}
        pool = mkpool("day")
        cache = mkcache(pool, "2025-08-15", "day", {"AAA": [-0.02, 0.01, 0.04]})
        cache["2020-01-01 week"] = {"n": 99, "q": {}, "fp": "other-run"}
        n_live = cache["2025-08-15 day"]["n"]
        _, _, _, info = W.band_pairs(rows, want, pool, None, None, None, None, cache=cache)
    finally:
        W.S.scored_vector = orig
    check("986j J2: fit info holds only this run's key, not the stale cache entry",
          info == {"2025-08-15 day": n_live}, str(info))
    check("986j J2: the inactive entry stays in the cache for resume", cache.get("2020-01-01 week", {}).get("n") == 99)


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


def test_986b_f5_split_gaps():
    note = W.R.RebuildNote("/c/1: realised window rebuilt to 21 sessions from price.csv")
    same_words = "/c/2: realised window rebuilt to 21 sessions from price.csv"
    fail = "/c/3: scoring failed: boom"
    rebuilt, removed = W.split_gaps([note, same_words, fail])
    check("986b F5: rebuild notes are split from removals by record type", rebuilt == [note] and removed == [same_words, fail], str((rebuilt, removed)))
    ex = ["excluded: %s" % g for g in removed]
    check("986b F5: a rebuild note never reaches the exclusion list", not any("/c/1" in e for e in ex))
    check("986b F5: the script builds ex from the removed list (source check)",
          "rebuilt, removed = split_gaps(gaps)" in open(W.__file__, encoding="utf-8").read())


def test_986f_a_readme_names_producing_revision():
    here = os.path.dirname(os.path.abspath(__file__))
    txt = open(os.path.join(here, "..", "docs", "qrf_width_91plus", "README.md"), encoding="utf-8").read()
    src = txt.split("Two arms")[0]   # the Source paragraph
    check("986f A: the Source line names the producing commit in full", "3c8b0d756e9559aec5afba62ff015a3f5129aeb8" in src, src[:200])
    check("986f A: the Source line says the artifacts predate the r21 correction and names that commit",
          "predate the r21 correction" in src and "06555b0e18765138904fa54edf662d9d82bc1493" in src, src[:300])
    check("986f A: it says a re-run at the current head does not reproduce the committed numbers",
          "does NOT reproduce the committed numbers" in src)


if __name__ == "__main__":
    test_986f_a_readme_names_producing_revision()
    test_quantiles()
    test_band_arithmetic()
    test_asymmetric_asks_half_from_width_not_centre()
    test_986a_g8_cache_identity()
    test_986d_p4_cell_bounds_before_dedup()
    test_986j_j2_fit_info_is_this_runs_keys()
    test_guards()
    test_986b_f5_split_gaps()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
