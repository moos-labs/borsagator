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


def _v1_tree(root):
    """A cell91 tree: AAA complete, BBB incomplete (no realised.json), plus an incomplete capture
    in cell103 (out of range). Returns (bad in-range dir, out-of-range dir)."""
    def cap(cell, ticker, files):
        dp = os.path.join(root, "cell%d" % cell, "2025-08-15", ticker)
        os.makedirs(os.path.join(dp, "digest"))
        for n in files:
            open(os.path.join(dp, n), "w").write("{}")
        return dp
    cap(91, "AAA", ["manifest.json", "realised.json", "digest/ensemble.json"])
    bad = cap(91, "BBB", ["manifest.json", "digest/ensemble.json"])
    out = cap(103, "CCC", ["manifest.json", "digest/ensemble.json"])
    return bad, out


def test_1005v_v1_incomplete_capture_listed():
    import contextlib, io, tempfile
    with tempfile.TemporaryDirectory() as root:
        bad, far = _v1_tree(root)
        class _Stop(Exception):
            pass
        def stop(*a, **k):
            raise _Stop()
        saved = (H.L.build_rows, H.hybrid_pairs, H.S.evaluate)
        H.L.build_rows = lambda caps, c2: ([], [])
        H.hybrid_pairs = lambda rows, want: ([], [])
        H.S.evaluate = stop
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                try:
                    H.main(["--captures", root])
                except _Stop:
                    pass
        finally:
            H.L.build_rows, H.hybrid_pairs, H.S.evaluate = saved
        out = buf.getvalue()
    check("1005v v-1: an incomplete in-range capture appears in the exclusion report with its reason",
          "excluded: incomplete capture %s: missing realised.json" % bad in out, out[-700:])
    check("1005v v-1: it is counted in exclusions and the complete capture is the one scored",
          "captures=1 " in out and "exclusions=1" in out, out[-700:])
    check("1005v v-1: an out-of-range incomplete capture is not listed", far not in out, out[-700:])


def main():
    test_1005v_v1_incomplete_capture_listed()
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
    # 1005k k-2: three matured rows without sigma_har are three exclusions, not six.
    _rows3 = [row(har=None, a="2025-08-1%d" % n) for n in (5, 6, 7)]
    _want3 = {("AAA", "2025-08-1%d" % n, "day") for n in (5, 6, 7)}
    _p3, _d3 = H.hybrid_pairs(_rows3, _want3)
    _gaps3 = ["cap day: log-HAR under 120 obs, row excluded"] * 3 + ["cap2: no price file", "cap3: realised window rebuilt (n)"]
    _rep3, _ex3 = H.S.gap_report(H.drop_har_duplicates(_gaps3), _d3)
    check("1005k k-2: three rejected rows are counted once each (3 HAR lines), the unrelated failure stays",
          len([e for e in _ex3 if "log-HAR" in e]) == 3 and "excluded: cap2: no price file" in _ex3 and len(_ex3) == 4, str(_ex3))
    check("1005k k-2: the repair message is kept as a repair", _rep3 == ["cap3: realised window rebuilt (n)"], str(_rep3))
    # refusals
    check("refuses other reps", H.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", H.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", H.main(["--captures", "x", "--max-cell", "103"]) == 2)
    # 1005i i-3/i-4: a rebuilt-window note is a repair (kept, scored), not an exclusion.
    import contextlib, io, json as _json, tempfile
    _saved = [(obj, getattr(obj, attr)) for obj, attr in [(H.A,"find_captures"),(H.L,"build_rows"),(H,"hybrid_pairs")]]
    H.A.find_captures = lambda *a, **k: []
    H.L.build_rows = lambda caps, c2: ([], ["x: realised window rebuilt (n)", "y: no price file", "cap day: log-HAR under 120 obs, row excluded"])
    H.hybrid_pairs = lambda rows, want: ([], ["excluded row z: missing or zero v2_sigma", "excluded row w: log-HAR under 120 obs"])
    try:
        with tempfile.TemporaryDirectory() as _d:
            _jp = os.path.join(_d, "o.json")
            _buf = io.StringIO()
            with contextlib.redirect_stdout(_buf):
                _rc = H.main(["--captures", "x", "--json", _jp])
            _out, _js = _buf.getvalue(), _json.load(open(_jp))
    finally:
        for (_o, _a), _v in zip([(H.A,"find_captures"),(H.L,"build_rows"),(H,"hybrid_pairs")], _saved):
            setattr(_o, _a, _v[1])
    check("1005k k-5 park_har: teardown restores the original callables, not the saved pairs",
          all(getattr(_o, _a) is _v[1] and callable(_v[1]) for (_o, _a), _v in zip([(H.A,"find_captures"),(H.L,"build_rows"),(H,"hybrid_pairs")], _saved)))
    check("1005i i-3/4 (park_har): the repair is printed apart and not counted as an exclusion",
          _rc == 0 and "exclusions=3" in _out and "repaired: x: realised window rebuilt (n)" in _out
          and "excluded: x: realised window rebuilt" not in _out and "excluded: y: no price file" in _out, _out[:500])
    check("1005i i-3/4 (park_har): the JSON carries repairs apart from excluded",
          _js["repairs"] == ["x: realised window rebuilt (n)"] and not any("rebuilt" in e for e in _js["excluded"])
          and "excluded: y: no price file" in _js["excluded"])
    print("test_score_hybrid_park_har_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
