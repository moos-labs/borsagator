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
    range and not listed). d-3: a plain-string (repaired, still scored) is NOT counted or listed as excluded."""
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
    note = "cap-repaired: realised window rebuilt to 21 sessions from price.csv"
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
    p, d = M.hybrid_pairs([row()], want, cen, {1: None})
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
    test_1004c_max_cell_applies_before_dedup()
    test_1004d_exclusions_and_repairs()
    test_1004f_unusable_base_date_listed()
    print("test_score_hybrid_qrf_asymmetric_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1006c_c2_repairs_apart():
    import contextlib, io
    class _Stop(Exception):
        pass
    gaps = ["/r/cell91/2025-08-15/AAA: realised window rebuilt to 21 sessions from price.csv",
            "/r/cell91/2025-08-15/BBB: scoring failed: x"]
    saved = (M.A.find_captures, M.AS.build, M.S.evaluate)
    _seen = {}

    def _fc(roots, mc=None, xc=None, rejects=None):
        # 1006o follow-up: the 1004e pattern - find_captures receives a rejects list
        _seen["rejects"] = rejects
        if rejects is not None:
            rejects.append("incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json")
        return ["/r/cell91/2025-08-15/AAA"]
    M.A.find_captures = _fc
    M.AS.build = lambda caps: ([], gaps, {})
    def stop(*a, **k):
        raise _Stop()
    M.S.evaluate = stop
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                M.main(["--captures", "x"])
            except _Stop:
                pass
    finally:
        M.A.find_captures, M.AS.build, M.S.evaluate = saved
    out = buf.getvalue()
    ok = ("exclusions=2" in out and "REPAIRS (rows still scored, listed separately from exclusions): 1" in out
          and "repaired: " + gaps[0] in out and "excluded: " + gaps[1] in out and "excluded: " + gaps[0] not in out
          and _seen.get("rejects") is not None
          and "excluded: incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json" in out)
    print(("ok" if ok else "FAIL") + ": 1006c c-2: a rebuilt window is a repair, not an exclusion", "" if ok else out[-700:])
    assert ok


def test_1006s_f6_stale_centres_provenance():
    """1006s F6: the report prints STALE INPUT and the json carries stale_centres while the centres
    artifact's README marks it STALE."""
    import contextlib, io, json, tempfile
    HQ = getattr(M, "HQ", M)
    class _Res(dict):
        def __missing__(self, k):
            return (None, None) if k.endswith("_cutoff") else (0 if k in ("n", "cutoffs", "tickers") else None)
    saved = (M.A.find_captures if hasattr(M, "A") else None, M.R.build_rows, M.S.evaluate, HQ.load_centres)
    with tempfile.TemporaryDirectory() as d:
        js = os.path.join(d, "out.json")
        stale_readme = os.path.join(d, "stale.md")
        open(stale_readme, "w").write("# x\n## STALE after 1005i i-2 (r21 denominator)\n")
        clean_readme = os.path.join(d, "clean.md")
        open(clean_readme, "w").write("# x\nfine\n")
        check("1006s F6: a STALE heading marks the centres stale", HQ.centres_stale(stale_readme) is True)
        check("1006s F6: a README without it is not stale", HQ.centres_stale(clean_readme) is False)
        check("1006s F6: an unreadable README is treated stale (provenance unknown)",
              HQ.centres_stale(os.path.join(d, "missing.md")) is True)
        buf = io.StringIO()
        _fc0 = HQ.A.find_captures
        HQ.A.find_captures = lambda roots, mc=None, xc=None, rejects=None: []
        M.R.build_rows = lambda caps, c2: ([], [])
        M.S.evaluate = lambda pairs, reps, seed: {h: _Res() for h in M.HORIZONS}
        _mlc = M.load_centres
        HQ.load_centres = lambda: {}
        M.load_centres = lambda: {}
        try:
            with contextlib.redirect_stdout(buf):
                rc = M.main(["--captures", "x", "--json", js])
        finally:
            M.R.build_rows, M.S.evaluate, HQ.load_centres = saved[1], saved[2], saved[3]
            M.load_centres = _mlc
            HQ.A.find_captures = _fc0
        out = buf.getvalue()
        check("1006s F6: main returns 0 in the stubbed run", rc == 0, out[-300:])
        check("1006s F6: a STALE INPUT line is printed", "STALE INPUT" in out, out[:300])
        data = json.load(open(js)) if os.path.exists(js) else {}
        check("1006s F6: the report json carries stale_centres true", data.get("stale_centres") is True, str(list(data)))


if __name__ == "__main__":
    test_1006s_f6_stale_centres_provenance()
    test_1006c_c2_repairs_apart()
    sys.exit(main())
