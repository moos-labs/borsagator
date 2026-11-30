#!/usr/bin/env python3
"""Tests for measure_ledger_sigma.py (INS-IMPROVE-168c). Fixed synthetic
inputs. __main__ guard deliberate."""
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


spec = importlib.util.spec_from_file_location("ms", os.path.join(HERE, "measure_ledger_sigma.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["ms"] = M
spec.loader.exec_module(M)
K = M.K


def row(t, lo, hi, rec, mult=1.0, se=0.01):
    return {"ticker": t, "as_of": "d", "sweep": "s", "mult": mult, "v2_sigma": rec,
            "sig": {"ewma94": se}, "pub_lo": lo, "pub_hi": hi}


def test_measure():
    half = K * 0.02 * 1.5 * 100
    m = M.measure([row("A", -half, half, 0.02, mult=1.5)])[0]
    check("implied sigma recovers the sigma when band is uncalibrated", abs(m["implied"] - 0.02) < 1e-12 and abs(m["rel"]) < 1e-12, str(m))
    h2 = 1.25 * half
    m2 = M.measure([row("B", 1.0 - h2, 1.0 + h2, 0.02, mult=1.5)])[0]
    check("calibrated band: ratio 1.25, centre 1.0", abs(m2["ratio"] - 1.25) < 1e-9 and abs(m2["centre"] - 1.0) < 1e-9, str(m2))
    check("rel diff = |rec - implied| / implied", abs(m2["rel"] - 0.2) < 1e-9, str(m2["rel"]))
    check("rows without v2 or ewma sigma skipped", M.measure([row("C", -1, 1, None), row("D", -1, 1, 0.02, se=None)]) == [])


def test_991i_i1_overflow_safe_stats():
    import json
    rows = [row("A", -1.15e-306, 1.15e-306, 1.0), row("B", -1.15e-306, 1.15e-306, 1.0)]
    ms = M.measure(rows, [])
    check("991i i-1: both huge-rel rows pass measure", len(ms) == 2 and all(m["rel"] > 9e307 for m in ms), str(ms))
    st = M.stats(ms)
    ok = all(__import__("math").isfinite(v) for v in st.values() if isinstance(v, float))
    check("991i i-1: every aggregate is finite (mean and the even-population median did not overflow)", ok, str(st))
    check("991i i-1: rel mean and median equal the common value", abs(st["rel_mean"] / ms[0]["rel"] - 1) < 1e-12 and abs(st["rel_median"] / ms[0]["rel"] - 1) < 1e-12, str(st))
    try:
        json.dumps({"all": st}, allow_nan=False)
        strict = True
    except ValueError:
        strict = False
    check("991i i-1: the stats serialise as strict JSON", strict)
    big = M.measure([row("A", -1e305, 1e305, 1.5e308), row("B", -1e305, 1e305, 1.5e308)], [])
    sb = M.stats(big)
    check("991i i-1: the absolute-difference mean is overflow-safe too", len(big) == 2 and __import__("math").isfinite(sb["abs_mean"]), str(sb))
    ms3 = M.measure([row("A", -1.0, 1.0, 1.0), row("B", -2.0, 2.0, 1.0), row("C", -4.0, 4.0, 1.0)], [])
    odd = M.stats(ms3)
    rel = sorted(m["rel"] for m in ms3)
    check("991i i-1: an odd population keeps the middle value and the plain mean",
          odd["rel_median"] == rel[1] and abs(odd["rel_mean"] - sum(rel) / 3) < 1e-9, str(odd))


def test_stats():
    ms = M.measure([row("A", -1.15, 1.15, 0.01), row("B", -2.3, 2.3, 0.01)])
    s = M.stats(ms)
    k100 = K * 100
    i1, i2 = 1.15 / k100, 2.3 / k100
    check("stats counts and max abs", s["rows"] == 2 and abs(s["abs_max"] - max(abs(0.01 - i1), abs(0.01 - i2))) < 1e-12, str(s))
    check("rel_gt_10pct counts only rows over 10 percent", s["rel_gt_10pct"] == 1, str(s))
    check("empty stats", M.stats([]) == {"rows": 0})


def test_991a():
    ex = []
    ms = M.measure([row("Z", 0.0, 0.0, 0.01), row("N", -1, float("nan"), 0.01), row("A", -1.15, 1.15, 0.01)], ex)
    check("991a: zero-width and NaN bands are excluded with reasons", len(ms) == 1 and [e[0] for e in ex] == ["Z", "N"] and "zero-width" in ex[0][2] and "non-finite" in ex[1][2], str((ms, ex)))
    check("991a: stats no longer crashes on the surviving rows", M.stats(ms)["rows"] == 1)
    check("991a: measure still works without the out-param", len(M.measure([row("Z", 0.0, 0.0, 0.01)])) == 0)
    # even population: median averages the middle pair
    k100 = K * 100
    def mk(rel):  # implied = rec/(1+rel) -> rel diff = rel
        half = k100 * 0.01 / (1 + rel)
        return row("R%g" % rel, -half, half, 0.01)
    ms4 = M.measure([mk(0.01), mk(0.02), mk(0.04), mk(0.08)])
    s4 = M.stats(ms4)
    exp = (ms4[1]["rel"] + ms4[2]["rel"]) / 2
    check("991a: even-population rel_median is the mean of the middle pair", abs(s4["rel_median"] - exp) < 1e-12 and abs(s4["rel_median"] - ms4[2]["rel"]) > 1e-6, str(s4))
    ms3 = M.measure([mk(0.01), mk(0.02), mk(0.04)])
    check("991a: odd-population rel_median is the middle value", abs(M.stats(ms3)["rel_median"] - ms3[1]["rel"]) < 1e-12)


def test_991b():
    import json
    exc = []
    ok = M.measure([row("OK", -1.15, 1.15, 0.01), row("TINY", -1.15, 1.15, 1e-320)], exc)
    check("991b: a tiny recomputed sigma whose ratio is infinite is excluded with a reason, the finite row is kept",
          [m["ticker"] for m in ok] == ["OK"] and len(exc) == 1 and exc[0][0] == "TINY" and "non-finite derived" in exc[0][2], str((ok, exc)))
    json.dumps({"rows": ok, "excluded": exc}, allow_nan=False)
    check("991b: ordinary finite measurement unchanged (ratio and rel)",
          abs(ok[0]["ratio"] - (1.15 / (K * 100.0 * 0.01))) < 1e-12)
    check("991b: the module no longer says a zero centre means no calibration",
          "no calibration layer" not in M.__doc__ and "band_calibration.applied" in M.__doc__)


def test_991c_loader_exclusions():
    """991c c-3: the loader's own exclusions appear in the report and the JSON, with the measurement-stage ones."""
    import contextlib, io, json, tempfile
    saved = M.E.load_ledger_rows
    M.E.load_ledger_rows = lambda lp, ar: ([row("OK", -1.15, 1.15, 0.01), row("TINY", -1.15, 1.15, 1e-320)],
                                            [{"ticker": "POUL.CA", "as_of": "2026-11-12", "cell": None,
                                              "reason": "sweep has no positive finite sigma"}], [], 0)
    try:
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = M.main(["--ledger", "x", "--archive", "y", "--json", out])
            text = buf.getvalue()
            ex = json.load(open(out))["excluded"]
    finally:
        M.E.load_ledger_rows = saved
    check("991c c-3: report counts the loader exclusion plus the measurement one (excluded 2) and lists both",
          rc == 0 and "excluded 2" in text and "excluded row: POUL.CA 2026-11-12: loader: sweep has no positive finite sigma" in text
          and "excluded row: TINY d: non-finite derived" in text, text)
    check("991c c-3: the JSON excluded list carries the loader row first, in (ticker, as_of, reason) form",
          ex[0] == ["POUL.CA", "2026-11-12", "loader: sweep has no positive finite sigma"] and len(ex) == 2 and ex[1][0] == "TINY", str(ex))


def test_991s_loader_exclusion_json_safe():
    """991s F3: a loader exclusion whose identity is a non-finite float (a NaN ticker, an infinite as_of) is
    normalised to None, and the export is strict JSON written only after it serialised."""
    import contextlib, io, json, tempfile
    saved = M.E.load_ledger_rows
    M.E.load_ledger_rows = lambda lp, ar: ([], [{"ticker": float("nan"), "as_of": float("inf"),
                                                 "cell": None, "reason": "non-finite identity"}], [], 0)
    try:
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = M.main(["--ledger", "x", "--archive", "y", "--json", out])
            raw = open(out).read()
            ex = json.loads(raw)["excluded"]
    finally:
        M.E.load_ledger_rows = saved
    check("991s F3: a NaN ticker and infinite as_of reach the JSON as null, not NaN/Infinity",
          rc == 0 and ex == [[None, None, "loader: non-finite identity"]] and "NaN" not in raw
          and "Infinity" not in raw, str((rc, raw)))


def test_991j_f1_extreme_band():
    import math
    big = 1.5e308
    rec = big / (K * 1.0 * 100.0)
    ms = M.measure([row("X", -big, big, rec)])
    check("991j F1: a finite 1.5e308 band is kept (half-width and centre computed halving first)",
          len(ms) == 1 and ms[0]["centre"] == 0.0 and math.isfinite(ms[0]["implied"]), str(ms))
    ex = []
    ms2 = M.measure([row("Y", 1e308, 1.5e308, 1.0), row("Z", -1e308, 1.5e308, 1.0)], ex)
    off = [m for m in ms2 if m["ticker"] == "Z"]
    # 991u B12: require the Z row to be present before checking its centre; 'not off or ...' passed vacuously without it
    check("991j F1: the centre of 1e308 and 1.5e308 is finite (no overflow to inf)",
          all(math.isfinite(m["centre"]) for m in ms2) and len(off) == 1 and abs(off[0]["centre"] - 0.25e308) < 1e293, str((ms2, ex)))
    ex3 = []
    ms3 = M.measure([row("N", float("-inf"), float("inf"), 1.0), row("M", float("nan"), 1.0, 1.0)], ex3)
    check("991j F1: infinite or NaN bands are still excluded with a reason, none reaches the centre",
          ms3 == [] and len(ex3) == 2, str((ms3, ex3)))


def test_991k_f2_mean_overflow():
    import math
    M_ = 1.7976931348623157e308
    xs = [M_] * 18
    r = M._mean(xs)
    check("991k F2: 18 values at DBL_MAX give a finite mean equal to DBL_MAX", math.isfinite(r) and abs(r / M_ - 1) < 1e-12, str(r))
    mix = [M_, -M_, M_] * 6
    check("991k F2: mixed signs near DBL_MAX stay finite", math.isfinite(M._mean(mix)) and abs(M._mean(mix) / (M_ / 3) - 1) < 1e-12, str(M._mean(mix)))
    check("991k F2: ordinary inputs give the same value as the plain form", M._mean([1.0, 2.0, 4.0]) == sum(x / 3 for x in [1.0, 2.0, 4.0]))
    sk = [1.0] + [-M_] * 17
    check("991k F2: one small value among huge negatives stays finite (scale by the largest magnitude)",
          math.isfinite(M._mean(sk)) and abs(M._mean(sk) / (-M_ / 18 * 17) - 1) < 1e-12, str(M._mean(sk)))
    check("991k F2: all zeros give zero", M._mean([0.0, 0.0]) == 0.0)
    st = M.stats(M.measure([row("R%d" % i, -1e305, 1e305, 1.5e308) for i in range(18)], []))
    import json
    json.dumps(st, allow_nan=False)
    check("991k F2: stats over 18 extreme rows serialise as strict JSON", st["rows"] == 18)


def test_991u_b8_sweep_mult():
    # 991u B8: the implied sigma is divided by the sweep's own multiplier; the loader's mult is 1.0 on
    # late-cutoff rows and would overstate the implied sigma.
    r = row("L", -3.0, 3.0, 1.0)
    r["mult"] = 1.0
    r["sweep_mult"] = 1.5
    ms = M.measure([r])
    check("991u B8: implied sigma uses the sweep's actual multiplier",
          len(ms) == 1 and abs(ms[0]["implied"] - 3.0 / (K * 1.5 * 100.0)) < 1e-15
          and ms[0]["sweep_mult"] == 1.5 and ms[0]["mult"] == 1.0, str(ms))
    ms2 = M.measure([row("N", -3.0, 3.0, 1.0)])
    check("991u B8: a loader row without sweep_mult falls back to mult",
          len(ms2) == 1 and abs(ms2[0]["implied"] - 3.0 / (K * 1.0 * 100.0)) < 1e-15, str(ms2))


def test_991u_b11_json_safe_recursive():
    check("991u B11: _json_safe sanitises nested lists and dicts",
          M._json_safe({"a": [float("nan"), {"b": float("inf")}], "c": (1.0, float("-inf"))})
          == {"a": [None, {"b": None}], "c": [1.0, None]}, str(M._json_safe({"a": [float("nan")]})))
    check("991u B11: ordinary values pass through unchanged",
          M._json_safe(["T", "d", "reason"]) == ["T", "d", "reason"] and M._json_safe(1.5) == 1.5)


def main():
    test_991u_b8_sweep_mult()
    test_991u_b11_json_safe_recursive()
    test_991s_loader_exclusion_json_safe()
    test_991j_f1_extreme_band()
    test_991k_f2_mean_overflow()
    for t in (test_measure, test_stats, test_991i_i1_overflow_safe_stats, test_991a, test_991b, test_991c_loader_exclusions):
        t()
    print("test_measure_ledger_sigma: %d passed, %d failed" % (C["pass"], C["fail"]))
    return 1 if C["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
