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


def test_1004c_max_cell_applies_before_dedup():
    """c-1: cells 100 and 103 hold the same (cutoff, ticker); the scored range is 91-102. The in-range
    capture must reach the row builder; cell 103 must not win the dedup and then be filtered away."""
    import tempfile
    d = tempfile.mkdtemp()
    for root, cell in (("a", 100), ("z", 103)):
        pth = os.path.join(d, root + "-cell%d" % cell, "2025-08-15", "AAA")
        os.makedirs(os.path.join(pth, "digest"))
        for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(pth, f), "w").write("{}")
    seen = {}
    class Stop(Exception):
        pass
    def spy(caps, *a, **k):
        seen["caps"] = list(caps)
        raise Stop()
    o = M.R.build_rows
    M.R.build_rows = spy
    try:
        M.main(["--captures", d, "--min-cell", "91", "--max-cell", "102"])
    except Stop:
        pass
    finally:
        M.R.build_rows = o
    check("1004c c-1: the in-range cell-100 capture reaches the builder (cell 103 did not win the dedup)",
          len(seen.get("caps", [])) == 1 and "a-cell100" in seen["caps"][0], str(seen))


def test_1004d_exclusions_and_repairs():
    """d-2: an in-range capture missing manifest.json is listed in EXCLUSIONS with its reason (cell 103 is out of
    range and not listed). d-3: a RebuildNote (repaired, still scored) is NOT counted or listed as excluded."""
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    for cell, tk, files in ((100, "AAA", ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json"))),
                            (101, "BBB", ("realised.json", os.path.join("digest", "ensemble.json"))),
                            (103, "CCC", ("realised.json", os.path.join("digest", "ensemble.json")))):
        pth = os.path.join(d, "a-cell%d" % cell, "2025-08-15", tk)
        os.makedirs(os.path.join(pth, "digest"))
        for f in files:
            open(os.path.join(pth, f), "w").write("{}")
    note = M.R.RebuildNote("cap-repaired: realised window rebuilt to 21 sessions from price.csv")
    plain = "cap-gone: no realised rows"

    class Stop(Exception):
        pass

    def stop(*a, **k):
        raise Stop()
    saved = (M.S.evaluate, M.R.build_rows)
    M.S.evaluate = stop
    M.R.build_rows = lambda caps, refs: ([], [note, plain])
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                M.main(["--captures", d, "--min-cell", "91", "--max-cell", "102"])
            except Stop:
                pass
    finally:
        M.S.evaluate, M.R.build_rows = saved
    out = buf.getvalue()
    # JSON-enabled run: evaluation completes and the serialised lists keep repairs and exclusions apart
    import json
    jp = os.path.join(d, "o.json")
    M.R.build_rows = lambda caps, refs: ([], [note, plain])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = M.main(["--captures", d, "--min-cell", "91", "--max-cell", "102", "--json", jp])
    finally:
        M.R.build_rows = saved[1]
    js = json.load(open(jp))
    ex_txt = "\n".join(js["excluded"])
    check("1004d JSON: main completes", rc == 0, str(rc))
    check("1004d JSON: the repair stays in 'repairs' and is not in 'excluded'",
          js["repairs"] == [str(note)] and str(note) not in ex_txt, str((js["repairs"], js["excluded"])))
    check("1004d JSON: the ordinary exclusions (plain gap, missing-manifest capture) stay in 'excluded'",
          "excluded: " + plain in js["excluded"] and any("a-cell101" in e and "missing manifest.json" in e for e in js["excluded"])
          and len(js["excluded"]) == 2, str(js["excluded"]))
    check("1004d d-2: the in-range capture without manifest.json is listed with its reason",
          "excluded: incomplete capture" in out and "a-cell101" in out and "missing manifest.json" in out, out)
    check("1004d d-2: the out-of-range cell-103 capture is not listed", "cell103" not in out, out)
    check("1004d d-3: the plain gap is an exclusion and the repair is not",
          "excluded: " + plain in out and "excluded: " + str(note) not in out, out)
    check("1004d d-3: exclusion count = 1 missing-manifest capture + 1 plain gap (the repair is not counted)",
          "exclusions=2" in out, out)
    check("1004d d-3: the repair is listed apart, with its own count",
          "REPAIRS (rows still scored, listed separately from exclusions): 1" in out and "repaired: " + str(note) in out, out)


def main():
    test_1004c_max_cell_applies_before_dedup()
    test_1004d_exclusions_and_repairs()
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
    # 1003b: a zero park60 (60 valid flat bars) is excluded with its own reason (same text as 1006d d-4)
    p, d = M.hybrid_pairs([row(park=0.0, real=0.5)], want, cen)
    check("1003b: park60 0.0 is excluded with its own reason, not scored", p == [] and len(d) == 1
          and d[0].endswith("zero park60 sigma (60 valid bars, every high-low range zero)")
          and "excluded row" in d[0], str((p, d)))
    check("1003b: the zero-sigma reason does not say under 60 valid bars", "under 60" not in d[0], d[0])
    check("1003a: park60 None still says under 60 valid bars",
          "under 60 valid bars" in M.hybrid_pairs([row(park=None)], want, cen)[1][0])
    p, d = M.hybrid_pairs([row(park=None)], want, cen)
    check("missing park60 listed", p == [] and "park60" in d[0])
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
    # 1005k k-3 (ported in the 1004 merge-forward): the stale status of the stored centres is carried into the output and the JSON.
    import contextlib, io, json as _json, tempfile
    _items = [(M.A,"find_captures"),(M.R,"build_rows"),(M,"load_centres"),(M,"hybrid_pairs")]
    _saved = [(o, getattr(o, a)) for o, a in _items]
    M.A.find_captures = lambda *a, **k: []
    M.R.build_rows = lambda caps, c2: ([], [])
    M.load_centres = lambda *a, **k: {}
    M.hybrid_pairs = lambda rows, want, centres: ([], [])
    try:
        with tempfile.TemporaryDirectory() as _d:
            _jp = os.path.join(_d, "o.json")
            _buf = io.StringIO()
            with contextlib.redirect_stdout(_buf):
                M.main(["--captures", "x", "--json", _jp])
            _out, _js = _buf.getvalue(), _json.load(open(_jp))
    finally:
        for (_o, _a), _v in zip(_items, _saved):
            setattr(_o, _a, _v[1])
    check("1005k k-3 (qrf_parkinson): a STALE INPUT line naming the centres follows the counts",
          "STALE INPUT: the q50 centres" in _out and _out.index("COUNTS") < _out.index("STALE INPUT") < _out.index("EXCLUSIONS"), _out[:400])
    check("1005k k-3 (qrf_parkinson): the JSON carries stale_centres", isinstance(_js.get("stale_centres"), str) and "STALE" in _js["stale_centres"])
    with tempfile.TemporaryDirectory() as _d2:
        _rm = os.path.join(_d2, "README.md")
        open(_rm, "w").write("# x\n\n## STALE after something\n\ntext\n")
        _marked = M.centres_stale_note(_rm)
        open(_rm, "w").write("# x\n\nregenerated, current\n")
        _clean = M.centres_stale_note(_rm)
        _gone = M.centres_stale_note(os.path.join(_d2, "missing.md"))
    check("1005k k-3 (qrf_parkinson): a STALE heading gives the note, none without it, an unreadable README counts as stale",
          isinstance(_marked, str) and _clean is None and isinstance(_gone, str) and "unreadable" in _gone, str((_marked, _clean, _gone)))
    print("test_score_hybrid_qrf_parkinson_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
