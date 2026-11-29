#!/usr/bin/env python3
"""Tests for scripts/score_hybrid_qrf_parkinson_91plus.py (INS-IMPROVE-185). Stdlib only,
fixed synthetic rows."""
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_hybrid_qrf_parkinson_91plus as M  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def row(h="day", real=0.0, park=0.02, v2=0.03, t="AAA"):
    return {"ticker": t, "as_of": "2025-08-15", "horizon": h, "real": real, "mult": 1.0,
            "v2_sigma": v2, "sig": {"park60": park}, "naive_half": 3.0}


def main():
    want = {("AAA", "2025-08-15", h) for h in ("day", "week", "month")}
    cen = {("AAA", "2025-08-15", h): 0.5 for h in ("day", "week", "month")}
    sess = {"day": 1, "week": 5, "month": 21}
    for h in sess:
        p, d = M.hybrid_pairs([row(h)], want, cen)
        k = M.ens_mod.V2_BAND_K[h]
        check("half uses frozen v2 k and park60 %s" % h,
              abs(p[0]["half_park"] - k * 0.02 * math.sqrt(sess[h]) * 100) < 1e-9, str(p))
        check("v2 half uses v2_sigma %s" % h,
              abs(p[0]["half_v2"] - k * 0.03 * math.sqrt(sess[h]) * 100) < 1e-9)
        check("centre is the stored q50 %s" % h, p[0]["centre"] == 0.5)
    half = 1.15 * 0.02 * 100  # 2.3
    # centre 0.5: interval [-1.8, 2.8]
    ps = [M.hybrid_pairs([row(real=x)], want, cen)[0][0] for x in (2.8, 2.9, -1.8, -1.9, 0.0)]
    check("coverage is about the centre, edges inclusive",
          [q["in_ch"] for q in ps] == [True, False, True, False, True], str([q["in_ch"] for q in ps]))
    check("Winkler about the centre", abs(ps[4]["is_ch"] - 2 * half) < 1e-9
          and abs(ps[1]["is_ch"] - (2 * half + 10 * (2.9 - 2.8))) < 1e-9, str(ps[1]["is_ch"]))
    check("v2 column is centred at 0 with half about 3.45", [q["in_v2"] for q in
          [M.hybrid_pairs([row(real=x)], want, cen)[0][0] for x in (3.4, 3.5, -3.4, -3.5)]]
          == [True, False, True, False])
    p, d = M.hybrid_pairs([row(real=3.0)], want, {k: 0.0 for k in cen})
    check("centre 0 gives symmetric test", p[0]["in_ch"] is False and abs(p[0]["is_ch"] - (2 * half + 10 * (3.0 - half))) < 1e-9, str(p))
    p, d = M.hybrid_pairs([row()], want, {})
    check("missing centre listed", p == [] and "no stored QRF centre" in d[0], str(d))
    p, d = M.hybrid_pairs([row(park=None)], want, cen)
    check("missing park60 listed", p == [] and "park60" in d[0])
    p, d = M.hybrid_pairs([row(park=0.0, real=0.2)], want, cen)
    check("1005a-8: a valid zero park60 sigma (60 flat bars) is scored, not excluded",
          len(p) == 1 and d == [] and p[0]["half_park"] == 0.0 and p[0]["in_ch"] is False, str((p, d)))
    p, d = M.hybrid_pairs([row(v2=0)], want, cen)
    check("zero v2_sigma listed", p == [] and "v2_sigma" in d[0])
    p, d = M.hybrid_pairs([row(t="ZZZ")], want, cen)
    check("outside row set listed", p == [] and "outside" in d[0])
    cs = M.load_centres()
    check("stored centres load for 30 rows", len(cs) == 30 and all(isinstance(v, float) for v in cs.values()))
    check("stored centres are the arm (a) QRF medians, not zeros", sum(1 for v in cs.values() if v != 0.0) == 21)
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    # 1005i i-3/i-4: a rebuilt-window note is a repair (kept, scored), not an exclusion.
    import contextlib, io, json as _json, tempfile
    _saved = [(obj, getattr(obj, attr)) for obj, attr in [(M.A,"find_captures"),(M.R,"build_rows"),(M,"load_centres"),(M,"hybrid_pairs")]]
    M.A.find_captures = lambda *a, **k: []
    M.R.build_rows = lambda caps, c2: ([], ["x: realised window rebuilt (n)", "y: no price file"])
    M.load_centres = lambda *a, **k: {}
    M.hybrid_pairs = lambda rows, want, centres: ([], ["excluded row z: missing or zero v2_sigma"])
    try:
        with tempfile.TemporaryDirectory() as _d:
            _jp = os.path.join(_d, "o.json")
            _buf = io.StringIO()
            with contextlib.redirect_stdout(_buf):
                _rc = M.main(["--captures", "x", "--json", _jp])
            _out, _js = _buf.getvalue(), _json.load(open(_jp))
    finally:
        for (_o, _a), _v in zip([(M.A,"find_captures"),(M.R,"build_rows"),(M,"load_centres"),(M,"hybrid_pairs")], _saved):
            setattr(_o, _a, _v[1])
    check("1005k k-6 qrf_parkinson: teardown restores the original callables, not the saved pairs",
          all(getattr(_o, _a) is _v[1] and callable(_v[1]) for (_o, _a), _v in zip([(M.A,"find_captures"),(M.R,"build_rows"),(M,"load_centres"),(M,"hybrid_pairs")], _saved)))
    check("1005i i-3/4 (qrf_parkinson): the repair is printed apart and not counted as an exclusion",
          _rc == 0 and "exclusions=2" in _out and "repaired: x: realised window rebuilt (n)" in _out
          and "excluded: x: realised window rebuilt" not in _out and "excluded: y: no price file" in _out, _out[:500])
    check("1005i i-3/4 (qrf_parkinson): the JSON carries repairs apart from excluded",
          _js["repairs"] == ["x: realised window rebuilt (n)"] and not any("rebuilt" in e for e in _js["excluded"])
          and "excluded: y: no price file" in _js["excluded"])
    # 1005k k-3: the stale status of the stored centres is carried into the output and the JSON.
    check("1005k k-3 (qrf_parkinson): the printed counts are followed by a STALE INPUT line naming the centres",
          "STALE INPUT: the q50 centres" in _out and _out.index("COUNTS") < _out.index("STALE INPUT") < _out.index("EXCLUSIONS"), _out[:400])
    check("1005k k-3 (qrf_parkinson): the JSON carries stale_centres", isinstance(_js.get("stale_centres"), str) and "STALE" in _js["stale_centres"])
    with tempfile.TemporaryDirectory() as _d2:
        _rm = os.path.join(_d2, "README.md")
        open(_rm, "w").write("# x\n\n## STALE after something\n\ntext\n")
        _marked = M.centres_stale_note(_rm)
        open(_rm, "w").write("# x\n\nregenerated, current\n")
        _clean = M.centres_stale_note(_rm)
        _gone = M.centres_stale_note(os.path.join(_d2, "missing.md"))
    check("1005k k-3 (qrf_parkinson): a STALE heading gives the note, a README without it gives none, an unreadable one counts as stale",
          isinstance(_marked, str) and _clean is None and isinstance(_gone, str) and "unreadable" in _gone, str((_marked, _clean, _gone)))
    print("test_score_hybrid_qrf_parkinson_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
