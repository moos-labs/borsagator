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


if __name__ == "__main__":
    test_residual_rows()
    test_band_pairs_with_fixed_q()
    test_guards()
    print("passed %d failed %d" % (PASSED, FAILED))
    sys.exit(1 if FAILED else 0)
