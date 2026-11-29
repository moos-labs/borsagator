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


def test_guards():
    for argv in (["--reps", "100"], ["--seed", "1"], ["--min-cell", "1"], ["--max-cell", "103"]):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = C.main(["--captures", "x", "--hist-captures", "x", "--store", "x", "--harvest", "x",
                         "--decisions", "x", "--cpi", "x"] + argv)
        check("guard %s refused" % argv, rc == 2 and "refusing" in buf.getvalue(), buf.getvalue())


def test_986b_f3_budget_needs_cache():
    import contextlib
    import io
    base = ["--captures", "x", "--hist-captures", "x", "--store", "x", "--harvest", "x",
            "--decisions", "x", "--cpi", "x"]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = C.main(base + ["--budget", "5"])
    check("986b F3: --budget without --cache is refused before any fit",
          rc == 2 and "--budget needs --cache" in buf.getvalue(), buf.getvalue())
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            rc2 = C.main(base + ["--budget", "5", "--cache", "/nonexistent-dir/c.json"])
        except BaseException:
            rc2 = "went past the guard"
    check("986b F3: with --cache the guard does not fire", "--budget needs --cache" not in buf.getvalue())


def test_986b_f4_unscored_keys():
    want = {("A", "2026-01-01", "day"), ("A", "2026-01-01", "week"), ("B", "2026-01-01", "day")}
    pairs = [{"ticker": "A", "as_of": "2026-01-01", "horizon": "day"}]
    check("986b F4: requested keys with no scored row are listed (week of A, day of B)",
          C.unscored_keys(want, pairs) == [("A", "2026-01-01", "week"), ("B", "2026-01-01", "day")], str(C.unscored_keys(want, pairs)))
    check("986b F4: a timestamped as_of still matches its date key",
          C.unscored_keys({("A", "2026-01-01", "day")}, [{"ticker": "A", "as_of": "2026-01-01T00:00:00", "horizon": "day"}]) == [])
    check("986b F4: everything scored gives an empty list", C.unscored_keys(set(), pairs) == [])


def test_986a_g1_split_gaps():
    note = C.R.RebuildNote("/c/1: realised window rebuilt to 21 sessions from price.csv")
    plain_same_words = "/c/2: realised window rebuilt to 21 sessions from price.csv"
    fail = "/c/3: scoring failed: boom"
    nohist = "/c/4: no usable pre-cutoff OHLC history"
    rebuilt, removed = C.split_gaps([note, plain_same_words, fail, nohist])
    check("986a G1: a rebuild note is told apart by record type, not wording",
          rebuilt == [note] and removed == [plain_same_words, fail, nohist], str((rebuilt, removed)))
    check("986a G1: the note keeps its text for printing", str(rebuilt[0]) == str(note) and isinstance(rebuilt[0], str))
    # 986f D: trigger a rebuild through build_rows itself and test the type of what it returns
    R = C.R
    saved = (R.price_reference, R.A._stage, R._extend_realised, R.bs.score_capture, R.bs.load_json, R.read_ohlc, R.sigmas)
    R.price_reference = lambda dirs: {}
    R.A._stage = lambda cap, v, tmp: tmp
    R._extend_realised = lambda staged, prices: True
    R.bs.score_capture = lambda staged: ([], [])
    R.bs.load_json = lambda p: {}
    R.read_ohlc = lambda cap, base: None
    R.sigmas = lambda ohlc: {"s60": None}
    try:
        rows_b, gaps_b = R.build_rows(["/cap/c1"])
    finally:
        (R.price_reference, R.A._stage, R._extend_realised, R.bs.score_capture, R.bs.load_json, R.read_ohlc, R.sigmas) = saved
    notes_b = [g for g in gaps_b if "realised window rebuilt to 21 sessions from price.csv" in g]
    check("986f D: build_rows returns its rebuild note as a RebuildNote, with the wording",
          len(notes_b) == 1 and isinstance(notes_b[0], R.RebuildNote) and str(notes_b[0]) == "/cap/c1: realised window rebuilt to 21 sessions from price.csv", str(gaps_b))
    check("986f D: the other gap in that run (no usable history) stays a plain string",
          any(not isinstance(g, R.RebuildNote) and "no usable pre-cutoff" in g for g in gaps_b), str(gaps_b))
    r2, x2 = C.split_gaps([])
    check("986a G1: empty input", r2 == [] and x2 == [])


def test_986a_g6_reference_arm_same_history():
    seen = []

    def fake_q(a, rows):
        seen.append(sorted(r["ticker"] for r in rows))
        return (1.0, 0.2)
    orig = C.RA.q_for
    C.RA.q_for = fake_q
    try:
        tg = [row("A", "2025-08-15", "day", 0.0)]
        cen = {("A", "2025-08-15", "day"): 0.0, ("H1", "2024-01-31", "day"): 0.001}
        hist_raw = [row("H1", "2024-01-31", "day", 0.01), row("H2", "2024-01-31", "day", 0.02)]
        hist_res = C.residual_rows(hist_raw, cen)
        C.band_pairs(tg, cen, hist_raw, hist_res)
    finally:
        C.RA.q_for = orig
    check("986a G6: arm (a) and the reference arm calibrate on the same centred rows",
          seen == [["H1"], ["H1"]], str(seen))


def test_986a_g5_budget_blocks():
    S = C.S
    orig = S.scored_vector
    S.scored_vector = lambda store, t, a, c, d, p: ((None, "no vector") if t == "BAD" else ([0.5], None))
    pool = {"day": [("2025-08-01", [float(i)], 0.1 * i) for i in range(5)], "week": [], "month": []}
    tr = list(pool["day"])
    tid = S.train_identity([(v, y) for (m, v, y) in tr], 100)
    sub = [row("AAA", "2025-08-15", "day", 0.01), row("BAD", "2025-08-15", "day", 0.01),
           row("ZER", "2025-08-15", "day", 0.01, sigma=0)]
    full = {"2025-08-15 day": {"n": 5, "id": tid, "c": {"AAA": 1.0}, "xs": {"AAA": S.vector_identity([0.5])}}}
    try:
        check("986a G5: a finished cache does not block when rows are unscorable (no centre is ever cached for them)",
              C.budget_blocks(sub, "2025-08-15", "day", pool, None, None, None, None, full) is False)
        check("986a G5: an unfinished cache still blocks",
              C.budget_blocks(sub, "2025-08-15", "day", pool, None, None, None, None, {}) is True)
        check("986a G5: only unscorable rows: complete with no cache key",
              C.budget_blocks(sub[1:], "2025-08-15", "day", pool, None, None, None, None, {}) is False)
        check("986a G5: no training rows for the key: complete",
              C.budget_blocks([row("AAA", "2025-08-15", "week", 0.01)], "2025-08-15", "week", pool, None, None, None, None, {}) is False)
    finally:
        S.scored_vector = orig


def test_986c_p1_committed_reports_carry_the_reconciliation():
    import json
    d = os.path.join(HERE, "..", "docs", "conformal_qrf_91plus")
    js = json.load(open(os.path.join(d, "score_conformal_91_102.json"), encoding="utf-8"))
    txt = open(os.path.join(d, "score_conformal_91_102.txt"), encoding="utf-8").read().split("\n")
    check("986c P1: committed JSON has not_scored, empty (30 of 30 scored)", js.get("not_scored") == [], str(js.keys()))
    check("986c P1: JSON key order matches the scorer (not_scored right after excluded)",
          list(js)[:4] == ["descriptive", "excluded", "not_scored", "rebuilt_captures"], str(list(js)[:5]))
    check("986c P1: txt says 30 of 30 scored", any("scored=30 of 30 in the 179 set" in l for l in txt))
    want = "NOT SCORED from the 179 set (scope, not row removals): 0"
    pos = [n for n, l in enumerate(txt) if l == want]
    reb = [n for n, l in enumerate(txt) if l.startswith("REBUILT CAPTURES")]
    check("986c P1: txt has the zero-count NOT SCORED section directly before REBUILT CAPTURES",
          len(pos) == 1 and len(reb) == 1 and pos[0] + 1 == reb[0], str((pos, reb)))
    src = open(C.__file__, encoding="utf-8").read()
    check("986c P1: the section text is the one the current scorer prints",
          'print("NOT SCORED from the 179 set (scope, not row removals): %d" % len(unscored))' in src)



def test_986e_c_upper_bounds_before_dedup():
    import contextlib
    import io
    import tempfile
    def cap(root, run, cell, tk="AAA.CA"):
        d = os.path.join(root, "%s-cell%d" % (run, cell), "2026-01-01", tk)
        os.makedirs(os.path.join(d, "digest"))
        for fn in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(d, fn), "w").write("{}")
        return d
    class Stop(Exception):
        pass
    with tempfile.TemporaryDirectory() as troot, tempfile.TemporaryDirectory() as hroot:
        t91, _t103 = cap(troot, "run-a", 91), cap(troot, "run-z", 103)
        h90, _h103 = cap(hroot, "run-a", 90), cap(hroot, "run-z", 103)
        seen = []
        def fake_build(caps, *a, **k):
            seen.append(list(caps))
            if len(seen) == 2:
                raise Stop()
            return [], []
        saved = (C.R.build_rows, C.S.RM.load_decisions, C.Q.load_cpi, C.S.DC.load_counts)
        C.R.build_rows = fake_build
        C.S.RM.load_decisions = lambda p: ([], 0)
        C.Q.load_cpi = lambda p: []
        C.S.DC.load_counts = lambda p: {}
        try:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    C.main(["--captures", troot, "--hist-captures", hroot, "--store", "/x", "--harvest", "/x", "--decisions", "/x", "--cpi", "/x"])
            except Stop:
                pass
        finally:
            C.R.build_rows, C.S.RM.load_decisions, C.Q.load_cpi, C.S.DC.load_counts = saved
        check("986e C: the target set keeps cell 91 (z-cell103 no longer wins the dedup and is filtered away)",
              len(seen) == 2 and seen[0] == [t91], str(seen))
        check("986e C: the history set keeps cell 90 (the cell-103 rerun does not displace it)",
              len(seen) == 2 and seen[1] == [h90], str(seen))


def test_986_2_rebuilt_wording():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "scripts", "score_conformal_qrf_91plus.py"), encoding="utf-8").read()
    docs = {n: open(os.path.join(root, "docs", "conformal_qrf_91plus", n), encoding="utf-8").read()
            for n in ("README.md", "score_conformal_91_102.txt")}
    check("986-2: the script no longer claims rebuilds are kept in history and calibration",
          "kept in history and calibration" not in src and "stays in\n    the history and the calibration" not in src)
    check("986-2: the script heading and split_gaps docstring say completed rebuilds, eligibility checks, not calibration inclusions",
          "completed rebuilds whose rows" in src and "remain subject to eligibility checks" in src
          and "not calibration inclusions" in src and "remain subject to the eligibility checks" in (C.split_gaps.__doc__ or ""))
    check("986-2: the committed README and report heading carry the same wording",
          "kept in history and calibration" not in docs["score_conformal_91_102.txt"]
          and "completed rebuilds whose rows remain subject to eligibility checks, not calibration inclusions" in docs["score_conformal_91_102.txt"]
          and "stay in the history and in the calibration" not in docs["README.md"]
          and "not calibration inclusions" in docs["README.md"])


if __name__ == "__main__":
    test_986_2_rebuilt_wording()
    test_986e_c_upper_bounds_before_dedup()
    test_residual_rows()
    test_band_pairs_with_fixed_q()
    test_guards()
    test_986a_g1_split_gaps()
    test_986b_f3_budget_needs_cache()
    test_986b_f4_unscored_keys()
    test_986a_g6_reference_arm_same_history()
    test_986a_g5_budget_blocks()
    test_986c_p1_committed_reports_carry_the_reconciliation()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
