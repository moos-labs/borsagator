#!/usr/bin/env python3
"""Tests for scripts/score_day_k_calibration_190.py (INS-IMPROVE-190). Stdlib only,
fixed synthetic rows."""
import contextlib
import io
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_day_k_calibration_190 as M  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


K = M.ens_mod.V2_BAND_K["day"]
# side sigmas tuple: (all, up, down, n_up, n_down, fallback)
S0 = (0.01, 0.012, 0.008, 20, 20, [])


def frow(real, s=S0, mult=1.0):
    return {"real": real, "s": s, "mult": mult, "k": K, "tag": "A.CA 2024-01-01 day"}


def test_grid_and_halves():
    check("grid is 0.80..1.60 step 0.05 (17 values)", M.GRID[0] == 0.8 and M.GRID[-1] == 1.6 and len(M.GRID) == 17
          and all(abs((b - a) - 0.05) < 1e-9 for a, b in zip(M.GRID, M.GRID[1:])), str(M.GRID))
    u1, d1 = M.day_halves(S0, K, 1.0, 1.0)
    u2, d2 = M.day_halves(S0, K, 1.0, 1.5)
    check("m_day scales both halves of the asymmetric band linearly",
          abs(u2 - 1.5 * u1) < 1e-12 and abs(d2 - 1.5 * d1) < 1e-12, str((u1, d1, u2, d2)))
    check("up half uses sigma_up and down half sigma_down", u1 > d1 > 0, str((u1, d1)))
    expect_up = K * 0.012 * 100
    check("day half = k x sigma x sqrt(1) x mult x 100 at m = 1", abs(u1 - expect_up) < 1e-9, str((u1, expect_up)))


def test_fit_rule():
    check("no rows: no fit", M.fit_m([]) == (None, {}))
    tight = [frow(0.0) for _ in range(5)]
    check("real always 0 picks the narrowest m (grid edge 0.80)", M.fit_m(tight)[0] == 0.8)
    wide = [frow(50.0) for _ in range(5)]
    check("real far outside picks the widest m (grid edge 1.60)", M.fit_m(wide)[0] == 1.6)
    orig = M.mean_is
    try:
        M.mean_is = lambda rows, m: 1.0
        check("all tied: m closest to 1 is 1.00", M.fit_m([frow(0.0)])[0] == 1.0)
        M.mean_is = lambda rows, m: 5.0 if m not in (0.95, 1.05) else 0.0
        check("tie between 0.95 and 1.05 (equal distance from 1): the smaller m", M.fit_m([frow(0.0)])[0] == 0.95)
        M.mean_is = lambda rows, m: 0.0 if m in (0.9, 1.1) else 5.0
        check("tie between 0.90 and 1.10 goes to the smaller", M.fit_m([frow(0.0)])[0] == 0.9)
        M.mean_is = lambda rows, m: 0.0 if m in (0.85, 1.05) else 5.0
        check("tie between 0.85 and 1.05: the one closest to 1", M.fit_m([frow(0.0)])[0] == 1.05)
    finally:
        M.mean_is = orig
    u, d = M.day_halves(S0, K, 1.0, 1.0)
    check("mean interval score of one inside row is the band width (up + down)",
          abs(M.mean_is([frow(0.0), frow(0.0)], 1.0) - (u + d)) < 1e-9, str(M.mean_is([frow(0.0)], 1.0)))
    m, table = M.fit_m([frow(0.5), frow(-0.4), frow(3.0)])
    check("fit returns the minimiser of the table", table[m] == min(table.values()))


def test_fit_rows_exclusions():
    rows = [{"horizon": "day", "ticker": "A", "as_of": "2024-01-01", "cell": 1, "real": 0.1, "mult": 1.0},
            {"horizon": "day", "ticker": "B", "as_of": "2024-01-01", "cell": 2, "real": 0.1, "mult": 1.0},
            {"horizon": "week", "ticker": "A", "as_of": "2024-01-01", "cell": 1, "real": 0.1, "mult": 1.0}]
    out, ex = M.fit_rows(rows, {(1, "2024-01-01", "A"): S0, (2, "2024-01-01", "B"): None})
    check("week rows never enter the day fit; a capture under 60 bars is listed",
          len(out) == 1 and len(ex) == 1 and "B 2024-01-01 day" in ex[0] and "under 60 valid bars" in ex[0], str((out, ex)))


def test_1006m_m4_nonfinite_real():
    base = {"horizon": "day", "as_of": "2024-01-01", "cell": 1, "mult": 1.0}
    rows = [dict(base, ticker="A", real=0.1), dict(base, ticker="B", real=float("inf")),
            dict(base, ticker="C", real=float("nan")), dict(base, ticker="D", real="Infinity"),
            dict(base, ticker="E", real=None), dict(base, ticker="F", real=-float("inf")), dict(base, ticker="G", real=True)]
    sig = {(1, "2024-01-01", t): S0 for t in "ABCDEFG"}
    out, ex = M.fit_rows(rows, sig)
    check("m-4: only the finite move is a fit row", [r["tag"] for r in out] == ["A 2024-01-01 day"], str(out))
    check("m-4: each non-finite or missing move is listed with its reason",
          len(ex) == 6 and all("missing or non-finite realised move" in e for e in ex)
          and all(any("%s 2024-01-01 day" % t in e for e in ex) for t in "BCDEFG"), str(ex))
    m_fin, _ = M.fit_m(out)
    check("m-4: the fit over the finite rows is not tied at 1.0 by an infinite objective", out and all(
        M.mean_is(out, g) < float("inf") for g in M.GRID))
    def prow(t, real):
        return {"ticker": t, "as_of": "2026-01-01", "horizon": "day", "cell": 91, "real": real, "mult": 1.0,
                "v2_sigma": 0.01, "naive_half": 2.0}
    srows = [prow("A", 0.5), prow("B", float("inf")), prow("C", float("nan"))]
    want = {(t, "2026-01-01", "day") for t in "ABC"}
    pairs, dropped = M.score_pairs(srows, want, {(91, "2026-01-01", t): S0 for t in "ABC"}, 0.85)
    check("m-4: score_pairs scores the finite row and lists the others",
          [p["ticker"] for p in pairs] == ["A"]
          and sum("B 2026-01-01 day: missing or non-finite realised move" in d or "C 2026-01-01 day: missing or non-finite realised move" in d for d in dropped) == 2,
          str((pairs, dropped)))
    # the artifact: a non-finite value fails loudly and leaves no file with an Infinity token
    o_caps, o_build, o_fm = M.caps_in, M.R.build_rows, M.fit_m
    M.caps_in = lambda roots, lo, hi, rejects=None: []
    M.R.build_rows = lambda c, c2: ([], [])
    M.fit_m = lambda fr: (1.0, {0.85: float("inf")})
    try:
        with tempfile.TemporaryDirectory() as d:
            mf = os.path.join(d, "m.json")
            err = None
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    M.main(["fit", "--captures", d, "--m-file", mf])
            except ValueError as e:
                err = e
            check("m-4: a non-finite table value raises and no artifact is written", err is not None and not os.path.exists(mf), str(err))
    finally:
        M.caps_in, M.R.build_rows, M.fit_m = o_caps, o_build, o_fm


def test_score_pairs():
    def row(t, a, h="day", v2=0.01, real=0.5, cell=91):
        return {"ticker": t, "as_of": a, "horizon": h, "cell": cell, "real": real, "mult": 1.0,
                "v2_sigma": v2, "naive_half": 2.0}
    rows = [row("A", "2026-01-01"), row("B", "2026-01-01"), row("C", "2026-01-01", v2=0),
            row("A", "2026-01-01", h="week"), row("D", "2026-01-01", cell=92), row("E", "2026-01-01")]
    want = {("A", "2026-01-01", "day"), ("B", "2026-01-01", "day"), ("C", "2026-01-01", "day"),
            ("D", "2026-01-01", "day")}
    pairs, dropped = M.score_pairs(rows, want, {(91, "2026-01-01", "A"): S0, (91, "2026-01-01", "B"): S0, (92, "2026-01-01", "D"): None}, 0.85)
    check("only in-set day rows with v2_sigma and bars are scored", [p["ticker"] for p in pairs] == ["A", "B"], str(pairs))
    check("a day row outside the 179 set is not scored and is listed",
          "E" not in [p["ticker"] for p in pairs] and any("outside the 179 row set: E 2026-01-01 day" in d for d in dropped), str(dropped))
    check("the dropped rows are each listed with a reason",
          not any("week" in d for d in dropped)     # week rows are outside D1, never listed or scored
          and any("excluded row C 2026-01-01 day: missing or zero v2_sigma" in d for d in dropped)
          and any("excluded row D 2026-01-01 day: under 60 valid bars" in d for d in dropped), str(dropped))
    u, d = M.day_halves(S0, K, 1.0, 0.85)
    check("the scored arm half widths are the m-scaled asymmetric halves",
          abs(pairs[0]["half_up"] - u) < 1e-12 and abs(pairs[0]["half_down"] - d) < 1e-12)
    v2 = M.R.half_pct(0.01, "day", K, 1.0)
    check("the frozen v2 half is untouched by m_day", abs(pairs[0]["half_v2"] - v2) < 1e-12)
    check("above/below flags follow the arm edges", pairs[0]["above"] == (0.5 > u) and pairs[0]["below"] is False)


def test_refusals():
    buf = io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        mf = os.path.join(d, "m.json")
        with contextlib.redirect_stdout(buf):
            r1 = M.main(["fit", "--captures", d, "--m-file", mf, "--reps", "10"])
            r2 = M.main(["fit", "--captures", d, "--m-file", mf, "--seed", "3"])
            r3 = M.main(["score", "--captures", d])
            json.dump({"m_day": None}, open(mf, "w"))
            r4 = M.main(["score", "--captures", d, "--m-file", mf])
    out = buf.getvalue()
    check("reps and seed refused", r1 == 2 and r2 == 2)
    check("score needs --m-file", r3 == 2 and "--m-file is required" in out)
    check("score refuses a fit with no m_day", r4 == 2 and "no m_day" in out)
    check("cell ranges are the fit 1-47 and score 91-102", M.FIT_CELLS == (1, 47) and M.SCORE_CELLS == (91, 102))


def test_caps_in_ranges_before_dedup():
    with tempfile.TemporaryDirectory() as root:
        def cap(run, cutoff, tk):
            d = os.path.join(root, "2026-01-01", run, cutoff, tk)
            os.makedirs(os.path.join(d, "digest"))
            for f in ("manifest.json", "realised.json"):
                open(os.path.join(d, f), "w").write("{}")
            open(os.path.join(d, "digest", "ensemble.json"), "w").write(json.dumps({"base_date": "2025-01-01"}))
            return d
        c40 = cap("x-cell40", "2025-01-01", "A")
        cap("x-cell95", "2025-01-01", "A")      # lexically later rerun, other range
        fit = M.caps_in([root], 1, 47)
        sc = M.caps_in([root], 91, 102)
        check("a cell-95 capture does not hide the cell-40 capture in the fit range", fit == [c40], str(fit))
        check("the score range sees only its own capture", len(sc) == 1 and "cell95" in sc[0], str(sc))
        check("cells 48-90 are in neither range", M.caps_in([root], 48, 90) == [])


def test_1006a_f8_empty_fit_writes_artifact():
    with tempfile.TemporaryDirectory() as d:
        mf = os.path.join(d, "m.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = M.main(["fit", "--captures", d, "--m-file", mf])
        ok = os.path.exists(mf)
        art = json.load(open(mf)) if ok else {}
        check("1006a F8: an empty fit returns 0 and writes the counts-only artifact (no KeyError)",
              rc == 0 and ok and art.get("m_day") is None and art.get("rows") == 0 and art.get("table") == {},
              "%r %s" % (rc, buf.getvalue()[-200:]))


def test_1006d_d1_sigmas_keyed_by_capture_identity():
    """d-1: two captures in one cell carry distinct sigmas; neither overwrites the other."""
    S1 = (0.02, 0.024, 0.016, 20, 20, [])
    rows = [{"horizon": "day", "ticker": "A", "as_of": "2026-01-01", "cell": 91, "real": 0.1, "mult": 1.0, "v2_sigma": 0.01, "naive_half": 2.0},
            {"horizon": "day", "ticker": "B", "as_of": "2026-01-01", "cell": 91, "real": 0.1, "mult": 1.0, "v2_sigma": 0.01, "naive_half": 2.0}]
    sig = {(91, "2026-01-01", "A"): S0, (91, "2026-01-01", "B"): S1}
    out, ex = M.fit_rows(rows, sig)
    check("d-1: fit rows take each capture's own sigmas", [t["s"] for t in out] == [S0, S1] and ex == [], str(out))
    want = {("A", "2026-01-01", "day"), ("B", "2026-01-01", "day")}
    pairs, dropped = M.score_pairs(rows, want, sig, 1.0)
    ua, _ = M.day_halves(S0, K, 1.0, 1.0)
    ub, _ = M.day_halves(S1, K, 1.0, 1.0)
    check("d-1: scored halves differ per capture and match each capture's own sigmas",
          len(pairs) == 2 and abs(pairs[0]["half_up"] - ua) < 1e-12 and abs(pairs[1]["half_up"] - ub) < 1e-12 and ua != ub, str(pairs))
    # a missing key for one of two same-cell captures drops only that one
    out2, ex2 = M.fit_rows(rows, {(91, "2026-01-01", "A"): S0})
    check("d-1: a capture with no sigmas is listed alone, its same-cell neighbour still enters",
          len(out2) == 1 and len(ex2) == 1 and "B 2026-01-01 day" in ex2[0], str((out2, ex2)))


def test_1006d_d2_non_object_ensemble_is_missing():
    with tempfile.TemporaryDirectory() as root:
        d = os.path.join(root, "2026-01-01", "x-cell40", "2025-01-01", "A")
        os.makedirs(os.path.join(d, "digest"))
        for f in ("manifest.json", "realised.json"):
            open(os.path.join(d, f), "w").write("{}")
        open(os.path.join(d, "digest", "ensemble.json"), "w").write("[1, 2]")
        mf = os.path.join(root, "m.json")
        buf = io.StringIO()
        err = None
        try:
            with contextlib.redirect_stdout(buf):
                rc = M.main(["fit", "--captures", root, "--m-file", mf])
        except AttributeError as e:
            rc, err = None, e
        check("d-2: a list-valued ensemble.json does not abort the run (counts only, artifact written)",
              err is None and rc == 0 and os.path.exists(mf), "%r %r" % (rc, err))


def test_1006d_d1_main_wires_the_capture_keys():
    """d-1: main stores sigmas under AS.cap_key and the fit finds them again through AS.row_key."""
    with tempfile.TemporaryDirectory() as root:
        d = os.path.join(root, "2026-01-01", "x-cell40", "2025-01-01", "A")
        os.makedirs(os.path.join(d, "digest"))
        for f in ("manifest.json", "realised.json"):
            open(os.path.join(d, f), "w").write("{}")
        open(os.path.join(d, "digest", "ensemble.json"), "w").write(json.dumps({"base_date": "2025-01-01"}))
        cell = M.A.cell_number(d)
        row = {"horizon": "day", "ticker": "A", "as_of": "2025-01-01", "cell": cell, "real": 0.1, "mult": 1.0,
               "v2_sigma": 0.01, "naive_half": 2.0}
        saved = (M.R.build_rows, M.AS.side_sigmas, M.R.read_ohlc)
        M.R.build_rows = lambda a, b: ([row], [])
        M.AS.side_sigmas = lambda ohlc: S0
        M.R.read_ohlc = lambda cap, base: []
        try:
            mf = os.path.join(root, "m.json")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = M.main(["fit", "--captures", root, "--m-file", mf])
            art = json.load(open(mf))
        finally:
            M.R.build_rows, M.AS.side_sigmas, M.R.read_ohlc = saved
        check("d-1: the fit finds the capture's sigmas through main's keys (1 row, no exclusion)", rc == 0 and art.get("rows") == 1, str((rc, art.get("rows"))))


def test_1006q_f7_canonical_base_date():
    with tempfile.TemporaryDirectory() as root:
        cap = os.path.join(root, "2026-01-01", "x-cell91", "2025-01-01", "A")
        os.makedirs(os.path.join(cap, "digest"))
        for f in ("manifest.json", "realised.json"):
            open(os.path.join(cap, f), "w").write("{}")
        json.dump({"base_date": " 2025-08-15 "}, open(os.path.join(cap, "digest", "ensemble.json"), "w"))
        mf = os.path.join(root, "m.json")
        json.dump({"m_day": 1.0}, open(mf, "w"))
        seen = []
        saved = (M.AS.side_sigmas, M.R.read_ohlc, M.R.build_rows, M.S.evaluate)
        M.AS.side_sigmas = lambda bars: S0
        M.R.read_ohlc = lambda c, base: seen.append(base) or []
        row = {"horizon":"day", "ticker":"A", "as_of":"2025-01-01", "cell":91, "real":0.1, "mult":1.0, "v2_sigma":0.01, "naive_half":2.0}
        M.R.build_rows = lambda a,b: ([row], [])
        _res = {"n": 1, "cutoffs": 1, "tickers": 1, "cov_qrf": 0.9, "cov_qrf_ci_cutoff": [0.8, 1.0], "rs_qrf": 0.1,
                "rs_qrf_ci_cutoff": [0.0, 0.2], "cov_v2": 0.9, "rs_v2": 0.1, "delta": 0.0, "delta_ci_cutoff": [0.0, 0.0]}
        M.S.evaluate = lambda *a, **k: {"day": dict(_res)}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = M.main(["score", "--captures", root, "--m-file", mf])
        finally:
            M.AS.side_sigmas, M.R.read_ohlc, M.R.build_rows, M.S.evaluate = saved
        check("1006q F7: padded date is canonicalised before OHLC load", rc == 0 and seen == ["2025-08-15"], str((rc, seen)))


def test_1006f_f6_outside_rows_listed():
    class Stop(Exception):
        pass
    def boom(*a, **k):
        raise Stop()
    with tempfile.TemporaryDirectory() as root:
        d = os.path.join(root, "2026-01-01", "x-cell91", "2025-01-01", "ZZZ")
        os.makedirs(os.path.join(d, "digest"))
        for f in ("manifest.json", "realised.json"):
            open(os.path.join(d, f), "w").write("{}")
        json.dump({"base_date": "2025-01-01"}, open(os.path.join(d, "digest", "ensemble.json"), "w"))
        cell = M.A.cell_number(d)
        row = {"horizon": "day", "ticker": "ZZZ", "as_of": "2025-01-01", "cell": cell, "real": 0.1, "mult": 1.0,
               "v2_sigma": 0.01, "naive_half": 2.0}
        mf = os.path.join(root, "m.json")
        json.dump({"m_day": 1.0}, open(mf, "w"))
        saved = (M.R.build_rows, M.AS.side_sigmas, M.R.read_ohlc, M.S.evaluate)
        M.R.build_rows = lambda a, b: ([row], [])
        M.AS.side_sigmas = lambda ohlc: S0
        M.R.read_ohlc = lambda cap, base: []
        M.S.evaluate = boom
        buf = io.StringIO()
        try:
            try:
                with contextlib.redirect_stdout(buf):
                    M.main(["score", "--captures", root, "--m-file", mf])
            except Stop:
                pass
        finally:
            M.R.build_rows, M.AS.side_sigmas, M.R.read_ohlc, M.S.evaluate = saved
        out = buf.getvalue()
        check("f-6: a day row outside the 179 set is listed with its reason, not silently dropped",
              "OUTSIDE THE 179 ROW SET" in out and "outside the 179 row set: ZZZ 2025-01-01 day" in out, out[-500:])
        check("f-6: it is not counted as an exclusion", "exclusions=0" in out, out[-500:])


def _mk_nested(root, cell=91):
    """worker-runs/<date>/run-cell<N>/backtest/<cutoff>/<TICKER>: a third directory level."""
    cap = os.path.join(root, "worker-runs", "2026-02-13", "run-cell%d" % cell, "backtest", "2025-08-15", "AAA")
    os.makedirs(os.path.join(cap, "digest"))
    for n in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(cap, n), "w").write("{}")
    return cap


def test_1006p_caps_in_recursive_and_rejects():
    with tempfile.TemporaryDirectory() as root:
        cap = _mk_nested(root)
        got = M.caps_in([root], 91, 102)
        check("1006p B15: the day-k caps_in finds a nested worker-runs capture", got == [cap], str(got))
        os.remove(os.path.join(cap, "digest", "ensemble.json"))
        rej = []
        got = M.caps_in([root], 91, 102, rej)
        check("1006p B16: caps_in takes a rejects list and names the incomplete capture and its reason",
              got == [] and len(rej) == 1 and "digest/ensemble.json" in rej[0], str(rej))

def test_1006p_b16_main_lists_rejects():
    with tempfile.TemporaryDirectory() as root:
        for cell in (40, 91):      # fit reads cells 1-47, score reads 91-102
            cap = os.path.join(root, "run-cell%d" % cell, "2025-08-15", "AAA")
            os.makedirs(cap)
            open(os.path.join(cap, "realised.json"), "w").write("{}")     # no manifest, no digest/ensemble.json
        mf = os.path.join(root, "m.json")
        open(mf, "w").write(json.dumps({"m_day": 1.0}))
        o_build = M.R.build_rows
        M.R.build_rows = lambda c, c2: ([], [])
        try:
            for mode in ("fit", "score"):
                open(mf, "w").write(json.dumps({"m_day": 1.0}))
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    M.main([mode, "--captures", root, "--m-file", mf])
                check("1006p B16: %s EXCLUSIONS lists the capture with no digest/manifest and the reason" % mode,
                      "excluded: incomplete capture" in buf.getvalue() and "AAA" in buf.getvalue()
                      and "digest/ensemble.json" in buf.getvalue(), buf.getvalue()[:500])
        finally:
            M.R.build_rows = o_build


def test_1006u_f8_only_day_gaps_are_d1_exclusions():
    class Stop(Exception):
        pass
    def boom(*a, **k):
        raise Stop()
    for mode, cellname in (("fit", "x-cell40"), ("score", "x-cell91")):
        with tempfile.TemporaryDirectory() as root:
            d = os.path.join(root, "2026-01-01", cellname, "2025-01-01", "ZZZ")
            os.makedirs(os.path.join(d, "digest"))
            for f in ("manifest.json", "realised.json"):
                open(os.path.join(d, f), "w").write("{}")
            json.dump({"base_date": "2025-01-01"}, open(os.path.join(d, "digest", "ensemble.json"), "w"))
            cell = M.A.cell_number(d)
            row = {"horizon": "day", "ticker": "ZZZ", "as_of": "2025-01-01", "cell": cell, "real": 0.1, "mult": 1.0,
                   "v2_sigma": 0.01, "naive_half": 2.0}
            gaps = ["ZZZ 2025-01-01 week: no matured row (pending, 2 sessions available)",
                    "ZZZ 2025-01-01 month: no matured row (pending, 2 sessions available)",
                    "YYY 2025-01-01 day: no matured row (pending, 0 sessions available)"]
            mf = os.path.join(root, "m.json")
            json.dump({"m_day": 1.0}, open(mf, "w"))
            saved = (M.R.build_rows, M.AS.side_sigmas, M.R.read_ohlc, M.S.evaluate)
            M.R.build_rows = lambda a, b: ([row], list(gaps))
            M.AS.side_sigmas = lambda ohlc: S0
            M.R.read_ohlc = lambda cap, base: []
            M.S.evaluate = boom
            buf = io.StringIO()
            try:
                try:
                    with contextlib.redirect_stdout(buf):
                        M.main([mode, "--captures", root, "--m-file", mf])
                except Stop:
                    pass
            finally:
                M.R.build_rows, M.AS.side_sigmas, M.R.read_ohlc, M.S.evaluate = saved
            out = buf.getvalue()
            check("1006u F8 %s: week/month gaps are not D1 exclusions" % mode,
                  "ZZZ 2025-01-01 week" not in out and "ZZZ 2025-01-01 month" not in out, out[-600:])
            check("1006u F8 %s: the day-horizon gap is still an exclusion" % mode,
                  "excluded: YYY 2025-01-01 day: no matured row" in out and "exclusions=1" in out, out[-600:])


def main():
    test_1006u_f8_only_day_gaps_are_d1_exclusions()
    test_1006q_f7_canonical_base_date()     # 1006r 4735943595: invoked from main()
    test_1006p_b16_main_lists_rejects()

    test_1006p_caps_in_recursive_and_rejects()
    test_1006f_f6_outside_rows_listed()
    test_1006a_f8_empty_fit_writes_artifact()
    for fn in (test_grid_and_halves, test_fit_rule, test_fit_rows_exclusions, test_1006m_m4_nonfinite_real, test_score_pairs,
               test_refusals, test_caps_in_ranges_before_dedup, test_1006d_d1_sigmas_keyed_by_capture_identity,
               test_1006d_d2_non_object_ensemble_is_missing, test_1006d_d1_main_wires_the_capture_keys):
        fn()
    print("test_score_day_k_calibration_190: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
