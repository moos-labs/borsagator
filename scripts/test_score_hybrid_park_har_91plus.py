#!/usr/bin/env python3
"""Tests for scripts/score_hybrid_park_har_91plus.py (INS-IMPROVE-183). Stdlib only,
fixed synthetic rows."""
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_hybrid_park_har_91plus as H  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def row(h="day", har=0.02, v2=0.02, real=1.0, mult=1.0, t="AAA", a="2025-08-15"):
    return {"ticker": t, "as_of": a, "horizon": h, "real": real, "mult": mult,
            "v2_sigma": v2, "sigma_har": har, "naive_half": 3.0}


def main():
    want = {("AAA", "2025-08-15", h) for h in ("day", "week", "month")}
    sess = {"day": 1, "week": 5, "month": 21}
    # k is frozen v2's per horizon
    for h in sess:
        p, d = H.hybrid_pairs([row(h, har=0.02, v2=0.02)], want)
        exp = H.ens_mod.V2_BAND_K[h] * 0.02 * math.sqrt(sess[h]) * 100
        check("k frozen v2 half %s" % h, len(p) == 1 and abs(p[0]["half_har"] - exp) < 1e-9, str(p))
        check("equal sigma gives equal half %s" % h, abs(p[0]["half_har"] - p[0]["half_v2"]) < 1e-12)
    # HAR sigma drives the arm, v2_sigma drives v2 column
    p, d = H.hybrid_pairs([row("day", har=0.04, v2=0.02)], want)
    check("arm half uses sigma_har", abs(p[0]["half_har"] - 2 * p[0]["half_v2"]) < 1e-9)
    # risk multiplier applied to both
    p, d = H.hybrid_pairs([row("day", har=0.02, v2=0.02, mult=1.5)], want)
    check("mult applied", abs(p[0]["half_har"] - 1.15 * 0.02 * 1.5 * 100) < 1e-9)
    # coverage flags: half = 2.3 pp
    p, d = H.hybrid_pairs([row("day", real=2.2), row("day", real=2.5, t="AAA", a="2025-08-15"), row("day", real=-2.2)], want)
    check("coverage inside/outside", [x["in_ch"] for x in p] == [True, False, True], str(p))
    # exclusions listed
    p, d = H.hybrid_pairs([row(har=None)], want)
    check("missing sigma_har listed", p == [] and len(d) == 1 and "log-HAR" in d[0], str(d))
    p, d = H.hybrid_pairs([row(v2=0)], want)
    check("zero v2_sigma listed", p == [] and "v2_sigma" in d[0])
    p, d = H.hybrid_pairs([row(t="ZZZ")], want)
    check("row outside set listed", p == [] and "outside" in d[0])
    # refusals
    check("refuses other reps", H.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", H.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", H.main(["--captures", "x", "--max-cell", "103"]) == 2)
    print("test_score_hybrid_park_har_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1006c_c1_bounds_before_dedup():
    import tempfile, contextlib, io
    with tempfile.TemporaryDirectory() as root:
        def cap(run, cutoff, tk):
            dd = os.path.join(root, "2026-01-01", run, cutoff, tk)
            os.makedirs(os.path.join(dd, "digest"))
            for f in ("manifest.json", "realised.json"):
                open(os.path.join(dd, f), "w").write("{}")
            open(os.path.join(dd, "digest", "ensemble.json"), "w").write("{}")
            return dd
        c91 = cap("a-cell91", "2025-08-15", "A")
        cap("z-cell103", "2025-08-15", "A")
        seen = []
        o = H.L.build_rows
        H.L.build_rows = lambda caps, c2: (seen.append(list(caps)) or ([], []))
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    H.main(["--captures", root])
                except Exception:
                    pass
        finally:
            H.L.build_rows = o
        ok = seen == [[c91]]
        print(("ok" if ok else "FAIL") + ": 1006c c-1: a later cell-103 rerun does not hide the cell-91 capture", "" if ok else seen)
        assert ok


def test_1006d_d3_repairs_apart():
    import contextlib, io, json, tempfile
    class _Stop(Exception):
        pass
    gaps = ["/r/cell91/2025-08-15/AAA: realised window rebuilt to 21 sessions from price.csv",
            "/r/cell91/2025-08-15/BBB: scoring failed: x"]
    saved = (H.AS.caps_in, H.L.build_rows)
    H.AS.caps_in = lambda roots, lo, hi: ["/r/cell91/2025-08-15/AAA"]
    H.L.build_rows = lambda caps, c2: ([], gaps)
    res = {h: {"n": 0, "cutoffs": 0, "tickers": 0, "cov_qrf": None, "cov_qrf_ci_cutoff": [None, None],
               "rs_qrf": None, "rs_qrf_ci_cutoff": [None, None], "cov_v2": None, "rs_v2": None,
               "delta": None, "delta_ci_cutoff": [None, None]} for h in ("day", "week", "month")}
    so = H.S.evaluate
    H.S.evaluate = lambda pairs, reps, seed: res
    buf = io.StringIO()
    jp = os.path.join(tempfile.mkdtemp(), "o.json")
    try:
        with contextlib.redirect_stdout(buf):
            H.main(["--captures", "x", "--json", jp])
    finally:
        H.AS.caps_in, H.L.build_rows = saved
        H.S.evaluate = so
    out = buf.getvalue()
    art = json.load(open(jp))
    ok = ("exclusions=1" in out and "REPAIRS (rows still scored, listed separately from exclusions): 1" in out
          and "repaired: " + gaps[0] in out and "excluded: " + gaps[1] in out and "excluded: " + gaps[0] not in out
          and art.get("repairs") == [gaps[0]] and art.get("excluded") == ["excluded: " + gaps[1]])
    print(("ok" if ok else "FAIL") + ": 1006d d-3: a rebuilt window is a repair in text and JSON, not an exclusion", "" if ok else out[-700:])
    assert ok


if __name__ == "__main__":
    test_1006c_c1_bounds_before_dedup()
    test_1006d_d3_repairs_apart()
    sys.exit(main())
