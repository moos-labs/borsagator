#!/usr/bin/env python3
"""Tests for scripts/score_conformal_qrf_91plus.py on fixed synthetic inputs."""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_conformal_qrf_91plus as C  # noqa: E402

PASSED = FAILED = 0


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL: %s %s" % (name, detail))


def row(t, a, h, real, sigma=0.02):
    return {"ticker": t, "as_of": a, "horizon": h, "real": real, "v2_sigma": sigma,
            "mult": 1.0, "naive_half": 0.03}


def test_residual_rows():
    hist = [row("A", "2024-01-31", "day", 0.020), row("B", "2024-01-31", "day", -0.010),
            row("C", "2024-01-31", "day", 0.0)]
    cen = {("A", "2024-01-31", "day"): 0.005, ("B", "2024-01-31", "day"): -0.010}
    res = C.residual_rows(hist, cen)
    check("row without a centre is skipped", [r["ticker"] for r in res] == ["A", "B"])
    check("residual is real minus centre", abs(res[0]["real"] - 0.015) < 1e-12 and res[1]["real"] == 0.0)
    check("source row not mutated", hist[0]["real"] == 0.020)
    s = C.RA.score_of(res[0])
    half = C.RA._half_v2(hist[0])
    check("ACI score is |residual| / half_v2", abs(s - 0.015 / half) < 1e-12, str(s))


def test_band_pairs_with_fixed_q():
    orig = C.RA.q_for
    calls = []

    def fake_q(a, rows):
        calls.append((a, len(rows)))
        return (0.5, 0.21) if rows and rows[0].get("res") else (2.0, 0.19)
    C.RA.q_for = fake_q
    try:
        tg = [row("A", "2025-08-15", "day", 3.0), row("B", "2025-08-15", "day", -2.0),
              row("C", "2025-08-15", "day", 0.0)]
        cen = {("A", "2025-08-15", "day"): 3.0, ("B", "2025-08-15", "day"): 0.0}
        hist_raw = [dict(row("H", "2024-01-31", "day", 0.01))]
        hist_res = [dict(row("H", "2024-01-31", "day", 0.01), res=1)]
        pa, pr, info = C.band_pairs(tg, cen, hist_raw, hist_res)
    finally:
        C.RA.q_for = orig
    v2 = C.R.half_pct(0.02, "day", C.ens_mod.V2_BAND_K["day"], 1.0)
    check("row without a centre not scored", len(pa) == 2 and len(pr) == 2)
    check("q looked up once per cutoff and horizon", len(calls) == 2, str(calls))
    a = {p["ticker"]: p for p in pa}
    r = {p["ticker"]: p for p in pr}
    check("arm a q from residual history", a["A"]["q"] == 0.5 and info["2025-08-15 day"]["alpha_a"] == 0.21)
    check("arm r q from raw history", r["A"]["q"] == 2.0 and info["2025-08-15 day"]["alpha_r"] == 0.19)
    check("arm a centre is the QRF centre", a["A"]["centre"] == 3.0 and a["B"]["centre"] == 0.0)
    check("arm r centre is zero", r["A"]["centre"] == 0.0)
    # A: real 0.010 on centre 0.010: covered by any band; B: real -0.030 vs 0.5*v2 around 0
    check("arm a coverage uses c +/- q*half", a["A"]["in_ch"] is True and a["B"]["in_ch"] == (2.0 <= 0.5 * v2))
    check("arm r coverage uses +/- q*half around 0", r["B"]["in_ch"] == (2.0 <= 2.0 * v2))
    check("v2 coverage unchanged by q", a["B"]["in_v2"] == (2.0 <= v2) and r["B"]["in_v2"] == a["B"]["in_v2"])
    check("fixture separates arms on B", a["B"]["in_ch"] != r["B"]["in_ch"], str((v2, a["B"], r["B"])))


def test_1006a_f5_f6_f7():
    # F5: NVDA has no disclosure file: S.scored_vector gives None, it is never cached
    orig = C.S.scored_vector
    C.S.scored_vector = lambda store, tk, a, c, d, p: ((None, "no disclosure file") if tk == "NVDA" else ([1.0], ""))
    try:
        sub = [row("A", "2025-08-15", "day", 0.0), row("NVDA", "2025-08-15", "day", 0.0)]
        pool = {"day": [("2025-01-01", [1.0], 0.1)]}
        fp = C.S.fingerprint([([1.0], 0.1)], 100, {"A": [1.0]})
        cache = {"2025-08-15 day": {"n": 1, "fp": fp, "c": {"A": 0.1}}}
        check("1006a F5: a group with every fittable row cached is complete although NVDA is not",
              C.cache_complete(cache, "2025-08-15", "day", sub, "s", {}, [], [], pool) is True)
        check("1006a F5: a fittable row missing from the cache is incomplete",
              C.cache_complete({"2025-08-15 day": {"n": 1, "fp": fp, "c": {}}}, "2025-08-15", "day", sub, "s", {}, [], [], pool) is False)
        check("1006a F5: no entry is incomplete",
              C.cache_complete({}, "2025-08-15", "day", sub, "s", {}, [], [], pool) is False)
        # 1006b-5: a stale entry (wrong fingerprint, or none) holding every ticker is incomplete
        check("1006b-5: an entry with a stale fingerprint is incomplete (budget gate exits before the fit)",
              C.cache_complete({"2025-08-15 day": {"n": 1, "fp": "stale", "c": {"A": 0.1}}}, "2025-08-15", "day", sub, "s", {}, [], [], pool) is False)
        check("1006b-5: an old cache entry with no fingerprint is incomplete",
              C.cache_complete({"2025-08-15 day": {"n": 1, "c": {"A": 0.1}}}, "2025-08-15", "day", sub, "s", {}, [], [], pool) is False)
        check("1006b-5: changed training rows make the same entry incomplete",
              C.cache_complete(cache, "2025-08-15", "day", sub, "s", {}, [], [], {"day": [("2025-01-01", [1.0], 0.9)]}) is False)
    finally:
        C.S.scored_vector = orig
    # F6: q_r sees only history rows with a fitted centre
    seen = []
    orig_q = C.RA.q_for
    C.RA.q_for = lambda a, rows: seen.append(sorted(r["ticker"] for r in rows)) or (1.0, 0.2)
    try:
        h_raw = [row("H1", "2024-01-31", "day", 0.01), row("H2", "2024-01-31", "day", 0.01)]
        h_res = [row("H1", "2024-01-31", "day", 0.0)]
        C.band_pairs([row("A", "2025-08-15", "day", 0.0)], {("A", "2025-08-15", "day"): 0.0}, h_raw, h_res)
    finally:
        C.RA.q_for = orig_q
    check("1006a F6: both q lookups use only the fitted-centre history rows",
          seen == [["H1"], ["H1"]], str(seen))
    # F7
    gaps = ["/c/A: realised window rebuilt to 21 sessions from price.csv", "/c/B: scoring failed: boom"]
    rep, excl = C.split_gaps(gaps)
    check("1006a F7: the rebuilt-window gap is a repair, the other an exclusion",
          rep == [gaps[0]] and excl == [gaps[1]], str((rep, excl)))


def test_guards():
    for argv in (["--reps", "100"], ["--seed", "1"], ["--min-cell", "1"], ["--max-cell", "103"]):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = C.main(["--captures", "x", "--hist-captures", "x", "--store", "x", "--harvest", "x",
                         "--decisions", "x", "--cpi", "x"] + argv)
        check("guard %s refused" % argv, rc == 2 and "refusing" in buf.getvalue(), buf.getvalue())


def test_1006f_f5_bounds_before_dedup():
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    caps = {}
    for root, cell in (("a", 91), ("z", 103)):
        pth = os.path.join(d, root + "-cell%d" % cell, "2025-08-15", "AAA")
        os.makedirs(os.path.join(pth, "digest"))
        for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(pth, f), "w").write("{}")
        caps[cell] = pth
    hd = tempfile.mkdtemp()
    hcaps = {}
    for root, cell in (("a", 40), ("z", 95)):
        pth = os.path.join(hd, root + "-cell%d" % cell, "2025-01-15", "AAA")
        os.makedirs(os.path.join(pth, "digest"))
        for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(pth, f), "w").write("{}")
        hcaps[cell] = pth
    seen = []

    class Stop(Exception):
        pass

    def fake_rows(a, b):
        seen.append(list(a))
        if len(seen) == 2:
            raise Stop()
        return [], []
    saved = (C.R.build_rows, C.S.RM.load_decisions, C.Q.load_cpi, C.S.DC.load_counts)
    C.R.build_rows, C.S.RM.load_decisions = fake_rows, (lambda p: ([], []))
    C.Q.load_cpi, C.S.DC.load_counts = (lambda p: []), (lambda p: {})
    try:
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                C.main(["--captures", d, "--hist-captures", hd, "--store", "x", "--harvest", "x",
                        "--decisions", "x", "--cpi", "x"])
        except Stop:
            pass
    finally:
        C.R.build_rows, C.S.RM.load_decisions, C.Q.load_cpi, C.S.DC.load_counts = saved
    check("f-5: the cell91 target capture survives a later cell103 rerun", seen and seen[0] == [caps[91]], str(seen))
    check("f-5: the cell40 history capture survives a later cell95 rerun (history cells 1-90)",
          len(seen) == 2 and seen[1] == [hcaps[40]], str(seen))


def test_1006o_o11_group_without_training_rows_is_complete():
    """1006o o-11: with no matured training rows S.centres stores nothing for the group, so the
    group can never satisfy a cache-entry requirement; --budget used to exit 3 there forever."""
    check("1006o o-11: an empty training pool is complete, not permanently incomplete",
          C.cache_complete({}, "2025-08-15", "1d", [], None, None, None, None, {"1d": []}) is True)


if __name__ == "__main__":
    test_1006o_o11_group_without_training_rows_is_complete()
    test_1006f_f5_bounds_before_dedup()
    test_residual_rows()
    test_band_pairs_with_fixed_q()
    test_guards()
    test_1006a_f5_f6_f7()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
