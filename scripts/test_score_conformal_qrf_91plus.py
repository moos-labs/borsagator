#!/usr/bin/env python3
"""Tests for scripts/score_conformal_qrf_91plus.py on fixed synthetic inputs."""
import contextlib
import io
import json
import os
import sys
import tempfile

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


def test_1005a_7_same_calibration_rows():
    orig = C.RA.q_for
    seen = []
    def fake_q(a, rows):
        seen.append(sorted((r["ticker"], r["real"]) for r in rows))
        return (1.0, 0.2)
    C.RA.q_for = fake_q
    try:
        tg = [row("A", "2025-08-15", "day", 1.0)]
        cen = {("A", "2025-08-15", "day"): 0.5}
        hist_raw = [row("H1", "2024-01-31", "day", 0.01), row("Z", "2024-01-31", "day", 0.02)]
        hist_res = [dict(row("H1", "2024-01-31", "day", -0.04))]   # Z has no centre: no residual row
        C.band_pairs(tg, cen, hist_raw, hist_res)
    finally:
        C.RA.q_for = orig
    check("1005a-7: arm (a) calibrates on the residual row only", seen[0] == [("H1", -0.04)], str(seen))
    check("1005a-7: the reference arm calibrates on the same row keys, keeping the original real",
          seen[1] == [("H1", 0.01)], str(seen))


def test_1005a_6_resumable():
    cache = {"2025-08-15 day": {"n": 12, "c": {"A": 0.1}, "fp": "F1"}}
    check("1005a-6: a cached fit plus an un-fittable row does not block the resume",
          C.group_resumable(cache, "2025-08-15", "day", ["A"], "F1") is True)
    check("1005a-6: a fittable ticker with no cached centre still blocks",
          C.group_resumable(cache, "2025-08-15", "day", ["A", "B"], "F1") is False)
    check("1005a-6: no cache entry for a fittable group blocks", C.group_resumable({}, "2025-08-15", "day", ["A"], "F1") is False)
    check("1005a-6: a group with nothing fittable has nothing to fit", C.group_resumable({}, "2025-08-15", "day", [], "F1") is True)


def test_1005b_3_resumable_checks_fingerprint():
    cache = {"2025-08-15 day": {"n": 12, "c": {"A": 0.1}, "fp": "OLD"}}
    check("1005b-3: a stale-fingerprint entry is not resumable (S.centres would refit it)",
          C.group_resumable(cache, "2025-08-15", "day", ["A"], "NEW") is False)
    check("1005b-3: an entry with no fingerprint is not resumable",
          C.group_resumable({"2025-08-15 day": {"n": 12, "c": {"A": 0.1}}}, "2025-08-15", "day", ["A"], "NEW") is False)
    # the budget guard's fingerprint is the one S.centres stores
    orig = C.S.scored_vector
    C.S.scored_vector = lambda store, t, a, c, d, p: ([1.0, 2.0], None) if t != "BAD" else (None, "no vector")
    try:
        pool = {"day": [("2025-08-14", [1.0], 1.0), ("2025-08-16", [1.0], 9.0)]}
        sub = [{"ticker": "A", "v2_sigma": 0.02}, {"ticker": "BAD", "v2_sigma": 0.02}, {"ticker": "Z", "v2_sigma": 0}]
        fp = C.S.fingerprint([([1.0], 1.0)], 100, {"A": [1.0, 2.0]})
        ok_cache = {"2025-08-15 day": {"n": 1, "c": {"A": 0.1}, "fp": fp}}
        check("1005b-3: the guard recomputes the same fingerprint S.centres uses (training rows up to the cutoff, fittable tickers only)",
              C._group_resumable_now(ok_cache, "2025-08-15", "day", sub, pool, "s", {}, [], []) is True)
        pool2 = {"day": [("2025-08-14", [1.0], 2.0), ("2025-08-16", [1.0], 9.0)]}
        check("1005b-3: changed training labels make the same entry non-resumable",
              C._group_resumable_now(ok_cache, "2025-08-15", "day", sub, pool2, "s", {}, [], []) is False)
    finally:
        C.S.scored_vector = orig


def test_1005b_5_repairs_are_not_exclusions():
    gaps = [C.S.R.RebuildNote("/c/A: realised window rebuilt to 21 sessions from price.csv"), "/c/B: scoring failed: boom",
            "/c/C: no usable pre-cutoff OHLC history"]
    rep, excl = C.split_gaps(gaps)
    check("1005b-5: the rebuilt-window gap is a repair, the other two are exclusions",
          rep == [gaps[0]] and excl == gaps[1:], str((rep, excl)))
    plain = "/cap/realised window rebuilt/x: scoring failed: boom"
    rep2, excl2 = C.split_gaps([plain])
    check("1004k F1: a marker-text capture path is an exclusion, not a repair", rep2 == [] and excl2 == [plain], str((rep2, excl2)))
    check("1005b-5: no gaps gives no repairs and no exclusions", C.split_gaps([]) == ([], []))


def test_guards():
    for argv in (["--reps", "100"], ["--seed", "1"], ["--min-cell", "1"], ["--max-cell", "103"]):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = C.main(["--captures", "x", "--hist-captures", "x", "--store", "x", "--harvest", "x",
                         "--decisions", "x", "--cpi", "x"] + argv)
        check("guard %s refused" % argv, rc == 2 and "refusing" in buf.getvalue(), buf.getvalue())
    # 1005d F7: --budget without --cache would lose every fit while saying the cache was saved
    import contextlib, io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = C.main(["--captures", "x", "--hist-captures", "x", "--store", "x", "--harvest", "x",
                     "--decisions", "x", "--cpi", "x", "--budget", "5"])
    check("1005d F7: --budget without --cache is refused before any work",
          rc == 2 and "refusing: --budget needs --cache" in buf.getvalue(), buf.getvalue())


def test_1005f_f2_no_sigma_rows_reach_centres():
    import score_qrf_centre_91plus as SC
    want = {("A", "2024-01-31", "day"), ("B", "2024-01-31", "day")}
    trows = [row("A", "2024-01-31", "day", 0.01, sigma=None), row("B", "2024-01-31", "day", 0.02),
             row("Z", "2024-01-31", "day", 0.02)]
    hrows = [row("A", "2024-01-02", "day", 0.01, sigma=None), row("B", "2024-01-02", "day", 0.02)]
    targets, hist = C.select_rows(trows, hrows, want)
    check("1005f f-2: a target row with no sigma is kept (only the 179-set filter applies)",
          [r["ticker"] for r in targets] == ["A", "B"], str(targets))
    check("1005f f-2: a history row with no sigma is kept", len(hist) == 2, str(hist))
    o_sv = SC.scored_vector
    SC.scored_vector = lambda *a: (None, "no feature row (test stub)")
    try:
        pairs, dropped, _ = SC.centres(targets + hist, {}, None, {}, {}, {})
    finally:
        SC.scored_vector = o_sv
    check("1005f f-2: S.centres reports each no-sigma row in its exclusion drops",
          sum("missing or zero v2_sigma" in d for d in dropped) == 2 and pairs == [], str((pairs, dropped)))
    check("1005f f-2: rows with a sigma are not mislabelled as sigma drops",
          sum("test stub" in d for d in dropped) == 2, str(dropped))
    centre = {("B", "2024-01-31", "day"): 0.0}
    res = C.residual_rows(hist, {("B", "2024-01-02", "day"): 0.0})
    pa, pr, _ = C.band_pairs(targets, centre, hist, res)
    check("1005f f-2: band_pairs skips the no-sigma target (it has no centre) without a KeyError",
          all(p["ticker"] == "B" for p in pa), str(pa))


def test_1005_f5_usable_history():
    def row(tk, a, h):
        return {"ticker": tk, "as_of": a, "horizon": h}
    targets = [row("T", "2026-03-10", "day"), row("T", "2026-03-20", "day"), row("T", "2026-03-20", "week")]
    hist = [row("H1", "2026-02-13", "day"),   # == 03-20 minus 35 d: usable (boundary)
            row("H2", "2026-02-14", "day"),   # one day later: no target can use it
            row("H3", "2026-02-12", "day"),
            row("H4", "2026-02-14", "week"),  # week last target 03-20, same cut: unusable
            row("H5", "2026-02-13", "week"),
            row("H6", "2025-01-01", "month"),  # no month target: nothing to feed
            row("H7", "2026-03-01", "day")]
    kept, pruned = C.usable_history(targets, hist)
    check("1005 f-5: rows at or before latest target cutoff - 35 d are kept (boundary included)",
          [r["ticker"] for r in kept] == ["H1", "H3", "H5"], str(kept))
    check("1005 f-5: later rows and rows of a horizon with no target are pruned",
          [r["ticker"] for r in pruned] == ["H2", "H4", "H6", "H7"], str(pruned))
    check("1005 f-5: no target keeps nothing", C.usable_history([], hist)[0] == [])
    check("1005 f-5: inputs not mutated", len(hist) == 7 and len(targets) == 3)


def test_1005r_conformal_records_rejected_rows():
    rej = [("AAA.CA", "2024-01-02", ("d5", "r21")), ("BBB.CA", "2024-01-03", ("r21",))]
    names = ("S.RM.load_decisions", "Q.load_cpi", "S.DC.load_counts", "A.find_captures", "R.build_rows",
             "S.training_pool", "S.evaluate")
    def get(n):
        o = C
        for part in n.split("."):
            o = getattr(o, part)
        return o
    def put(n, v):
        o = C
        parts = n.split(".")
        for part in parts[:-1]:
            o = getattr(o, part)
        setattr(o, parts[-1], v)
    saved = {n: get(n) for n in names}
    saved_bp, saved_sr = C.band_pairs, C.select_rows
    res1 = {"n": 0, "cutoffs": 0, "tickers": 0, "cov_qrf": None, "cov_qrf_ci_cutoff": [None, None], "rs_qrf": None,
            "rs_qrf_ci_cutoff": [None, None], "cov_v2": None, "rs_v2": None, "delta": None, "delta_ci_cutoff": [None, None]}
    def pool(store, counts, dec, cpi, rejected=None):
        if rejected is not None:
            rejected.extend(rej)
        return {}, {}
    stubs = {"S.RM.load_decisions": lambda p: ({}, 0), "Q.load_cpi": lambda p, s=None: {},
             "S.DC.load_counts": lambda p: {}, "A.find_captures": lambda c, lo, hi: [],
             "R.build_rows": lambda a, b: ([], []), "S.training_pool": pool,
             "S.evaluate": lambda pairs, reps, seed: {h: dict(res1) for h in C.HORIZONS}}
    buf = io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        out_json = os.path.join(d, "o.json")
        try:
            for n, v in stubs.items():
                put(n, v)
            C.select_rows = lambda t, h, w: ([], [])
            with open(C.ROWS_JSON, encoding="utf-8") as _f:
                want = sorted({(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(_f)["rows"]})
            first = want[0]
            C.band_pairs = lambda *a, **k: ([{"ticker": first[0], "as_of": first[1], "horizon": first[2]}], [], {})
            with contextlib.redirect_stdout(buf):
                C.main(["--captures", "x", "--hist-captures", "x", "--store", "x", "--harvest", "x",
                        "--decisions", "x", "--cpi", "x", "--json", out_json])
        finally:
            for n, v in saved.items():
                put(n, v)
            C.band_pairs, C.select_rows = saved_bp, saved_sr
        doc = json.load(open(out_json))
    out = buf.getvalue()
    check("1005r conformal: the rejected rows are printed with a count and each listed",
          "REJECTED FOR UNDEFINED FEATURES (every one listed: ticker, date, missing): 2" in out
          and "AAA.CA 2024-01-02: undefined d5,r21" in out and "BBB.CA 2024-01-03: undefined r21" in out, out[-900:])
    miss = [list(k) for k in want[1:]]
    check("1005r-review r-4: the registered keys with no scored row are saved under not_scored (all but the scored one)",
          doc.get("not_scored") == miss and len(miss) == len(want) - 1 and len(miss) > 0, str(doc.get("not_scored"))[:200])
    check("1005r-review r-4: they are printed before the statistics, the scored key is not listed",
          "TARGET KEYS NOT SCORED (registered, no scored row; every one listed): %d" % len(miss) in out
          and "not scored from the 179 set: %s %s %s" % want[1] in out
          and "not scored from the 179 set: %s %s %s" % first not in out
          and out.index("TARGET KEYS NOT SCORED") < out.index("ARM (a)"), out[:300])
    check("1005r conformal: the rejected rows are in the JSON",
          doc.get("training_rejected") == [["AAA.CA", "2024-01-02", ["d5", "r21"]], ["BBB.CA", "2024-01-03", ["r21"]]],
          str(doc.get("training_rejected")))


if __name__ == "__main__":
    test_residual_rows()
    test_band_pairs_with_fixed_q()
    test_1005a_7_same_calibration_rows()
    test_1005a_6_resumable()
    test_1005b_3_resumable_checks_fingerprint()
    test_1005b_5_repairs_are_not_exclusions()
    test_guards()
    test_1005f_f2_no_sigma_rows_reach_centres()
    test_1005_f5_usable_history()
    test_1005r_conformal_records_rejected_rows()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
