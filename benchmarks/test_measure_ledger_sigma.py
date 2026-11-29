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
        out = os.path.join(tempfile.mkdtemp(), "o.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = M.main(["--ledger", "x", "--archive", "y", "--json", out])
    finally:
        M.E.load_ledger_rows = saved
    text = buf.getvalue()
    ex = json.load(open(out))["excluded"]
    check("991c c-3: report counts the loader exclusion plus the measurement one (excluded 2) and lists both",
          rc == 0 and "excluded 2" in text and "excluded row: POUL.CA 2026-11-12: loader: sweep has no positive finite sigma" in text
          and "excluded row: TINY d: non-finite derived" in text, text)
    check("991c c-3: the JSON excluded list carries the loader row first, in (ticker, as_of, reason) form",
          ex[0] == ["POUL.CA", "2026-11-12", "loader: sweep has no positive finite sigma"] and len(ex) == 2 and ex[1][0] == "TINY", str(ex))


def main():
    for t in (test_measure, test_stats, test_991a, test_991b, test_991c_loader_exclusions):
        t()
    print("test_measure_ledger_sigma: %d passed, %d failed" % (C["pass"], C["fail"]))
    return 1 if C["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
