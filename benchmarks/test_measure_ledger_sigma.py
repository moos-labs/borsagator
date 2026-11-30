#!/usr/bin/env python3
"""Tests for measure_ledger_sigma.py (INS-IMPROVE-168c). Fixed synthetic
inputs. __main__ guard deliberate."""
import importlib.util
import math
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


def test_994u_f01_none_band_excluded_not_aborting():
    ex = []
    none_row = row("X", -1.0, 1.0, 0.01); none_row["pub_lo"] = none_row["pub_hi"] = None
    good = row("G", -1.15, 1.15, 0.01)
    try:
        ms = M.measure([none_row, good], ex)
    except TypeError as e:
        ms = None
        check("994u F01: None band does not raise TypeError", False, str(e))
    if ms is not None:
        check("994u F01: None-band row excluded with reason, run continues",
              [m["ticker"] for m in ms] == ["G"] and len(ex) == 1 and ex[0][0] == "X", str((ms, ex)))


def test_994b_median():
    mk = lambda r: {"recomputed": 1.0, "implied": 1.0, "rel": r, "ratio": 1.0}
    check("even count: average of both middle values (0.0 and 0.5 give 0.25)", abs(M.stats([mk(0.5), mk(0.0)])["rel_median"] - 0.25) < 1e-15)
    check("even count of four: middle pair averaged", abs(M.stats([mk(0.0), mk(0.0008), mk(0.0016), mk(0.5)])["rel_median"] - 0.0012) < 1e-15)
    check("odd count keeps the middle value", M.stats([mk(0.9), mk(0.1), mk(0.3)])["rel_median"] == 0.3)
    check("single row", M.stats([mk(0.2)])["rel_median"] == 0.2)


def test_994a_excluded_before_stats():
    ex = []
    good = row("G", -1.15, 1.15, 0.01)
    zero = row("Z", 1.0, 1.0, 0.01)
    inv = row("I", 1.15, -1.15, 0.01)
    inf_ = row("F", -1.0, float("inf"), 0.01)
    nan_rec = row("N", -1.15, 1.15, float("nan"))
    ms = M.measure([good, zero, inv, inf_, nan_rec], ex)
    check("only the valid row is kept", [m["ticker"] for m in ms] == ["G"], str(ms))
    check("every excluded row listed with its reason",
          sorted(e[0] for e in ex) == ["F", "I", "N", "Z"]
          and dict((e[0], e[2]) for e in ex)["Z"].startswith("implied sigma not positive")
          and dict((e[0], e[2]) for e in ex)["I"].startswith("implied sigma not positive")
          and dict((e[0], e[2]) for e in ex)["F"] == "implied sigma not finite"
          and dict((e[0], e[2]) for e in ex)["N"] == "recomputed sigma not finite", str(ex))
    s = M.stats(ms)      # used to raise TypeError on a None rel
    check("stats completes with a zero-width row in the input", s["rows"] == 1 and s["rel_mean"] == s["rel_max"], str(s))
    check("no exclusion list, same kept rows", [m["ticker"] for m in M.measure([good, zero])] == ["G"])
    check("a width just above zero is kept", len(M.measure([row("T", -1e-9, 1e-9, 0.01)])) == 1)


def test_994a_json_has_no_nan_tokens():
    import json
    import tempfile
    big = row("B", -1e308, 1e308, 0.01)   # 994x N1: half-width overflows, so measure() rejects it (implied sigma not finite) before stats()
    ms = M.measure([big, row("G", -1.15, 1.15, 0.01)])
    res = {"all": M.stats(ms)}
    clean = M.finite_or_none({"summary": res, "rows": ms, "x": float("nan"), "y": [float("inf"), 1.0]})
    text = json.dumps(clean, allow_nan=False)
    check("finite_or_none output is strict JSON", "NaN" not in text and "Infinity" not in text and json.loads(text)["x"] is None and json.loads(text)["y"] == [None, 1.0], text[:200])
    # end to end through main(): a fake loader returns a zero-width row and a good row
    saved = M.E.load_ledger_rows
    M.E.load_ledger_rows = lambda l, a: ([row("G", -1.15, 1.15, 0.01), row("Z", 2.0, 2.0, 0.01)], [], [], [])
    try:
        out = os.path.join(tempfile.mkdtemp(), "o.json")
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = M.main(["--ledger", "x", "--archive", "y", "--json", out])
        d = json.loads(open(out).read(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    finally:
        M.E.load_ledger_rows = saved
    check("main completes, writes strict JSON, lists the excluded row",
          rc == 0 and d["excluded"] == [["Z", "d", "implied sigma not positive (zero-width or inverted published band)", "s"]]
          and d["summary"]["all"]["rows"] == 1 and "EXCLUDED rows (1)" in buf.getvalue() and "Z d:" in buf.getvalue())


def test_994c_loader_exclusions_reported():
    import tempfile
    import io
    import contextlib
    import json
    saved = M.E.load_ledger_rows
    bad = [{"ticker": "L", "as_of": "e", "cell": None, "reason": "missing or non-finite band or realised move"}]
    M.E.load_ledger_rows = lambda l, a: ([row("G", -1.15, 1.15, 0.01), row("Z", 2.0, 2.0, 0.01)], bad, [], [])
    try:
        out = os.path.join(tempfile.mkdtemp(), "o.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = M.main(["--ledger", "x", "--archive", "y", "--json", out])
        d = json.loads(open(out).read())
    finally:
        M.E.load_ledger_rows = saved
    txt = buf.getvalue()
    check("994c-1: the loader exclusion is in the JSON, before the measurement's",
          rc == 0 and d["excluded"][0] == ["L", "e", "missing or non-finite band or realised move", None]
          and len(d["excluded"]) == 2, str(d["excluded"]))
    check("994c-1: the text report counts and lists both", "EXCLUDED rows (2)" in txt and "L e: missing or non-finite band" in txt, txt[-400:])
    # only loader exclusions, no measured exclusion: the report must not claim zero
    M.E.load_ledger_rows = lambda l, a: ([row("G", -1.15, 1.15, 0.01)], bad, [], [])
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            M.main(["--ledger", "x", "--archive", "y"])
    finally:
        M.E.load_ledger_rows = saved
    check("994c-1: a loader-only exclusion is not reported as zero", "EXCLUDED rows (1)" in buf.getvalue())


def test_994c_allow_nan_false_is_a_real_guard():
    import tempfile
    """Survivor from 994a: dropping allow_nan=False in main()'s json.dump. With finite_or_none
    replaced by the identity (the first line of defence removed), a NaN that reaches the dump must
    raise ValueError; without allow_nan=False it would be written as a bare NaN token."""
    import io
    import contextlib
    saved = (M.E.load_ledger_rows, M.finite_or_none)
    bad = [{"ticker": "L", "as_of": "e", "cell": None, "reason": float("nan")}]
    M.E.load_ledger_rows = lambda l, a: ([row("G", -1.15, 1.15, 0.01)], bad, [], [])
    M.finite_or_none = lambda x: x
    raised = None
    out = os.path.join(tempfile.mkdtemp(), "o.json")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            M.main(["--ledger", "x", "--archive", "y", "--json", out])
    except ValueError as e:
        raised = e
    finally:
        M.E.load_ledger_rows, M.finite_or_none = saved
    check("994c: with finite_or_none removed, a NaN at the dump is refused by allow_nan=False", raised is not None, repr(raised))
    text = open(out).read() if os.path.exists(out) else ""
    check("994c: and no NaN token reached the file", "NaN" not in text, text[:100])

def test_994k_findings():
    import contextlib, io
    # k-2: a row with no usable sigma is recorded with its identity and a reason
    ex = []
    ms = M.measure([row("A", -1.15, 1.15, 0.02), row("B", -1, 1, 0.02, se=None), row("C", -1, 1, None),
                    row("D", -1, 1, 0.02, se=0.0)], ex)
    check("994k k-2: only the usable row is measured", [m["ticker"] for m in ms] == ["A"], str(ms))
    why = {t: w for t, _d, w, _s in ex}
    check("994k k-2: the three skipped rows are recorded with identity and a reason",
          set(why) == {"B", "C", "D"} and "ewma94" in why["B"] and "v2 sigma" in why["C"] and "ewma94" in why["D"], str(ex))
    check("994k k-2: without the out-list nothing changes", M.measure([row("B", -1, 1, 0.02, se=None)]) == [])
    saved = M.E.load_ledger_rows
    M.E.load_ledger_rows = lambda l, a: ([row("A", -1.15, 1.15, 0.02), row("B", -1, 1, 0.02, se=None)], [], [], [])
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            M.main(["--ledger", "x", "--archive", "y"])
    finally:
        M.E.load_ledger_rows = saved
    check("994k k-2: the report lists the excluded row and counts it", "EXCLUDED rows (1)" in buf.getvalue() and "B d: no usable ewma94" in buf.getvalue(), buf.getvalue()[-300:])
    # k-1: the zero-centre group is described as centre-only, not as calibration status
    check("994k k-1: the report calls the split centre-only and does not call a zero centre uncalibrated",
          "centre-only" in buf.getvalue() and "uncalibrated band" not in buf.getvalue().replace("calibrated and uncalibrated rows both possible", ""), buf.getvalue()[:400])
    src = open(os.path.join(HERE, "measure_ledger_sigma.py"), encoding="utf-8").read()
    check("994k k-1: the module doc states a zero centre is not an uncalibrated band", "NOT\nan uncalibrated band" in src)



def test_994x_findings():
    import io
    import contextlib
    import json
    import tempfile
    # F2: centre does not overflow
    m = M.measure([row("C", 1e308, 1.1e308, 0.01), row("S", -1.15, 1.15, 0.01)])
    c = {x["ticker"]: x["centre"] for x in m}
    check("994x F2: centre of 1e308/1.1e308 is finite ~1.05e308, symmetric band centre 0",
          "C" in c and math.isfinite(c["C"]) and abs(c["C"] - 1.05e308) < 1e303 and c["S"] == 0.0, str(c))
    # F3: same ticker and as_of, different sweeps, print distinctly
    ex = []
    M.measure([dict(row("P", -1, 1, None), sweep="sweepA"), dict(row("P", -1, 1, None), sweep="sweepB")], ex)
    lines = M.text_lines([], [], [], {"all": {"rows": 0}, "centre_zero": {"rows": 0}, "centre_nonzero": {"rows": 0}, "mult_counts": {}}, ex)
    ex_lines = [l for l in lines if l.startswith("  P d:")]
    check("994x F3: two exclusions for one ticker/as_of with different sweeps print distinctly",
          len(ex_lines) == 2 and len(set(ex_lines)) == 2 and "sweepA" in ex_lines[0] and "sweepB" in ex_lines[1], str(lines))
    # N1: a derived overflow (rel_mean sum) through main() is written as null
    huge = lambda t: row(t, -K * 100.0, K * 100.0, 1e308, se=0.01)   # implied sigma 1.0, rel ~1e308 each, finite
    saved = M.E.load_ledger_rows
    M.E.load_ledger_rows = lambda l, a: ([huge("H1"), huge("H2")], [], [], [])
    try:
        out = os.path.join(tempfile.mkdtemp(), "o.json")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = M.main(["--ledger", "x", "--archive", "y", "--json", out])
        d = json.loads(open(out).read(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    finally:
        M.E.load_ledger_rows = saved
    acc = [r for r in d["rows"]]
    check("994x N1: both rows accepted with finite rel, derived statistic non-finite, written as null",
          rc == 0 and len(acc) == 2 and all(math.isfinite(r["rel"]) for r in acc)
          and d["summary"]["all"]["rel_mean"] is None, str(d["summary"]["all"]))


def main():
    test_994x_findings()
    for t in (test_994c_loader_exclusions_reported, test_994c_allow_nan_false_is_a_real_guard, test_994k_findings):
        t()
    for t in (test_measure, test_stats, test_994b_median, test_994a_excluded_before_stats, test_994a_json_has_no_nan_tokens, test_994u_f01_none_band_excluded_not_aborting):
        t()
    print("test_measure_ledger_sigma: %d passed, %d failed" % (C["pass"], C["fail"]))
    return 1 if C["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
