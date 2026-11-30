#!/usr/bin/env python3
"""Tests for scripts/score_hybrid_qrf_asymmetric_91plus.py (INS-IMPROVE-186). Stdlib only,
fixed synthetic rows."""
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_hybrid_qrf_asymmetric_91plus as M  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def row(h="day", real=0.0, v2=0.02, t="AAA"):
    return {"cell": 1, "ticker": t, "as_of": "2025-08-15", "horizon": h, "real": real, "mult": 1.0,
            "v2_sigma": v2, "naive_half": 3.0}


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
    o = M.AS.build
    M.AS.build = spy
    try:
        M.main(["--captures", d, "--min-cell", "91", "--max-cell", "102"])
    except Stop:
        pass
    finally:
        M.AS.build = o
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
    note = M.S.R.RebuildNote("cap-repaired: realised window rebuilt to 21 sessions from price.csv")
    plain = "cap-gone: no realised rows"

    class Stop(Exception):
        pass

    def stop(*a, **k):
        raise Stop()
    saved = (M.S.evaluate, M.AS.build)
    M.S.evaluate = stop
    M.AS.build = lambda caps: ([], [note, plain], {})
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                M.main(["--captures", d, "--min-cell", "91", "--max-cell", "102"])
            except Stop:
                pass
    finally:
        M.S.evaluate, M.AS.build = saved
    out = buf.getvalue()
    check("1004d d-2: the in-range capture without manifest.json is listed with its reason",
          "excluded: incomplete capture" in out and "a-cell101" in out and "missing manifest.json" in out, out)
    check("1004d d-2: the out-of-range cell-103 capture is not listed", "cell103" not in out, out)
    check("1004d d-3: the plain gap is an exclusion and the repair is not",
          "excluded: " + plain in out and "excluded: " + str(note) not in out, out)
    check("1004d d-3: exclusion count = 1 missing-manifest capture + 1 plain gap (the repair is not counted)",
          "exclusions=2" in out, out)
    check("1004d d-3: the repair is listed apart, with its own count",
          "REPAIRS (rows still scored, listed separately from exclusions): 1" in out and "repaired: " + str(note) in out, out)


def test_1004f_unusable_base_date_listed():
    """f-3: a capture whose ensemble has no usable base_date is listed as an exclusion before any statistic, and
    never reaches read_ohlc with an empty cutoff (R.build_rows rejects it upstream; AS.build keeps that gap)."""
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    pth = os.path.join(d, "a-cell91", "2025-08-15", "AAA")
    os.makedirs(os.path.join(pth, "digest"))
    for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(pth, f), "w").write("{}")
    reads = []
    class Stop(Exception):
        pass
    def fake_eval(*a, **k):
        raise Stop()
    saved = (M.AS.R.build_rows, M.AS.bs.load_json, M.AS.R.read_ohlc, M.S.evaluate)
    gap = "%s: ensemble.json has no usable base_date (None), no pre-cutoff OHLC history" % pth
    M.AS.R.build_rows = lambda cs, refs: ([], [gap])
    M.AS.bs.load_json = lambda path: {"date": "2025-08-15"}
    M.AS.R.read_ohlc = lambda cap, base: (reads.append(base), [])[1]
    M.S.evaluate = fake_eval
    buf = io.StringIO()
    try:
        try:
            with contextlib.redirect_stdout(buf):
                M.main(["--captures", d])
        except Stop:
            pass
    finally:
        M.AS.R.build_rows, M.AS.bs.load_json, M.AS.R.read_ohlc, M.S.evaluate = saved
    text = buf.getvalue()
    check("1004f f-3: read_ohlc is never called with an empty cutoff", reads == [], str(reads))
    check("1004f f-3: the capture is an exclusion with the real build_rows reason, listed once, counted",
          text.count("excluded: " + gap) == 1 and "exclusions=1" in text, text[-700:])


def main():
    test_1004f_unusable_base_date_listed()
    test_1004c_max_cell_applies_before_dedup()
    test_1004d_exclusions_and_repairs()
    want = {("AAA", "2025-08-15", h) for h in ("day", "week", "month")}
    cen = {("AAA", "2025-08-15", h): 0.5 for h in ("day", "week", "month")}
    sg = {(1, "2025-08-15", "AAA"): (0.02, 0.03, 0.01, 30, 30, [])}
    up, dn = 1.15 * 0.03 * 100, 1.15 * 0.01 * 100   # 3.45, 1.15
    for h, sq in (("day", 1), ("week", 5), ("month", 21)):
        k = M.ens_mod.V2_BAND_K[h]
        p = M.hybrid_pairs([row(h)], want, cen, sg)[0][0]
        check("upper half %s" % h, abs(p["half_up"] - k * 0.03 * math.sqrt(sq) * 100) < 1e-9)
        check("lower half %s" % h, abs(p["half_down"] - k * 0.01 * math.sqrt(sq) * 100) < 1e-9)
        check("centre is stored q50 %s" % h, p["centre"] == 0.5)
    # interval [0.5-1.15, 0.5+3.45] = [-0.65, 3.95]
    xs = (3.9, 4.0, -0.6, -0.7, 0.0)
    ps = [M.hybrid_pairs([row(real=x)], want, cen, sg)[0][0] for x in xs]
    check("coverage about the centre", [q["in_ch"] for q in ps] == [True, False, True, False, True],
          str([q["in_ch"] for q in ps]))
    check("above is beyond centre+upper", [q["above"] for q in ps] == [False, True, False, False, False])
    check("below is beyond centre-lower", [q["below"] for q in ps] == [False, False, False, True, False])
    check("Winkler in-interval is the width", abs(ps[4]["is_ch"] - (up + dn)) < 1e-9)
    check("Winkler miss above is width + 10 x distance", abs(ps[1]["is_ch"] - (up + dn + 10 * (4.0 - 3.95))) < 1e-9,
          str(ps[1]["is_ch"]))
    check("Winkler miss below is width + 10 x distance", abs(ps[3]["is_ch"] - (up + dn + 10 * (-0.65 + 0.7))) < 1e-9)
    ev = [M.hybrid_pairs([row(real=x)], want, cen, sg)[0][0] for x in (2.3, 2.4, -2.3, -2.4)]
    check("v2 column symmetric about 0 with v2_sigma", [q["in_v2"] for q in ev] == [True, False, True, False])
    check("v2 above/below shares", [q["above_v2"] for q in ev] == [False, True, False, False]
          and [q["below_v2"] for q in ev] == [False, False, False, True])
    p0 = M.hybrid_pairs([row()], want, cen, sg)[0][0]
    pu = M.hybrid_pairs([row(real=0.5 + p0["half_up"])], want, cen, sg)[0][0]
    pl = M.hybrid_pairs([row(real=0.5 - p0["half_down"])], want, cen, sg)[0][0]
    check("a move exactly on the upper edge is inside", pu["in_ch"] is True and pu["above"] is False)
    check("a move exactly on the lower edge is inside", pl["in_ch"] is True and pl["below"] is False)
    z = {k: 0.0 for k in cen}
    zs = [M.hybrid_pairs([row(real=x)], want, z, sg)[0][0] for x in (3.4, 3.5, -1.1, -1.2)]
    check("centre 0 gives the pure asymmetric band",
          [q["in_ch"] for q in zs] == [True, False, True, False], str([q["in_ch"] for q in zs]))
    p, d = M.hybrid_pairs([row()], want, {}, sg)
    check("missing centre listed", p == [] and "no stored QRF centre" in d[0])
    p, d = M.hybrid_pairs([row()], want, cen, {M.AS.row_key(row()): None})
    check("under 60 bars listed", p == [] and "valid bars" in d[0])
    p, d = M.hybrid_pairs([row(v2=0)], want, cen, sg)
    check("zero v2_sigma listed", p == [] and "v2_sigma" in d[0])
    p, d = M.hybrid_pairs([row(t="ZZZ")], want, cen, sg)
    check("outside row set listed", p == [] and "outside" in d[0])
    cs = M.load_centres()
    check("stored centres are arm (a): 30 rows, 21 non-zero", len(cs) == 30 and sum(1 for v in cs.values() if v != 0.0) == 21)
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    # 1005k k-3 (ported in the 1004 merge-forward): the stale status of the stored centres is carried into the output and the JSON.
    import contextlib, io, json as _json, tempfile
    _items = [(M.A,"find_captures"),(M.AS,"build"),(M,"load_centres"),(M,"hybrid_pairs")]
    _saved = [(o, getattr(o, a)) for o, a in _items]
    M.A.find_captures = lambda *a, **k: []
    M.AS.build = lambda caps: ([], [], {})
    M.load_centres = lambda *a, **k: {}
    M.hybrid_pairs = lambda rows, want, centres, sig: ([], [])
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
    check("1005k k-3 (qrf_asymmetric): a STALE INPUT line naming the centres follows the counts",
          "STALE INPUT: the q50 centres" in _out and _out.index("COUNTS") < _out.index("STALE INPUT") < _out.index("EXCLUSIONS"), _out[:400])
    check("1005k k-3 (qrf_asymmetric): the JSON carries stale_centres", isinstance(_js.get("stale_centres"), str) and "STALE" in _js["stale_centres"])
    with tempfile.TemporaryDirectory() as _d2:
        _rm = os.path.join(_d2, "README.md")
        open(_rm, "w").write("# x\n\n## STALE after something\n\ntext\n")
        _marked = M.HQ.centres_stale_note(_rm)
        open(_rm, "w").write("# x\n\nregenerated, current\n")
        _clean = M.HQ.centres_stale_note(_rm)
        _gone = M.HQ.centres_stale_note(os.path.join(_d2, "missing.md"))
    check("1005k k-3 (qrf_asymmetric): a STALE heading gives the note, none without it, an unreadable README counts as stale",
          isinstance(_marked, str) and _clean is None and isinstance(_gone, str) and "unreadable" in _gone, str((_marked, _clean, _gone)))
    print("test_score_hybrid_qrf_asymmetric_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
