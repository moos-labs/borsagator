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
          js["repaired"] == [str(note)] and str(note) not in ex_txt, str((js["repaired"], js["excluded"])))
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
    p, d = M.hybrid_pairs([row(park=None)], want, cen)
    check("1006d d-4: a missing park60 keeps the under-60-bars reason", p == [] and "under 60 valid bars" in d[0], str(d))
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
    test_1004c_max_cell_applies_before_dedup()
    test_1004d_exclusions_and_repairs()
    print("test_score_hybrid_qrf_parkinson_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1006c_c3_repairs_apart():
    import contextlib, io
    class _Stop(Exception):
        pass
    gaps = ["/r/cell91/2025-08-15/AAA: realised window rebuilt to 21 sessions from price.csv",
            "/r/cell91/2025-08-15/BBB: scoring failed: x"]
    saved = (M.A.find_captures, M.R.build_rows, M.S.evaluate)
    _seen = {}

    def _fc(roots, mc=None, xc=None, rejects=None):
        # 1006o follow-up: the 1004e pattern - find_captures receives a rejects list
        _seen["rejects"] = rejects
        if rejects is not None:
            rejects.append("incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json")
        return ["/r/cell91/2025-08-15/AAA"]
    M.A.find_captures = _fc
    M.R.build_rows = lambda caps, c2: ([], gaps)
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
        M.A.find_captures, M.R.build_rows, M.S.evaluate = saved
    out = buf.getvalue()
    ok = ("exclusions=2" in out and "REPAIRS (rows still scored, listed separately from exclusions): 1" in out
          and "repaired: " + gaps[0] in out and "excluded: " + gaps[1] in out and "excluded: " + gaps[0] not in out
          and _seen.get("rejects") is not None
          and "excluded: incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json" in out)
    print(("ok" if ok else "FAIL") + ": 1006c c-3: a rebuilt window is a repair, not an exclusion", "" if ok else out[-700:])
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


def test_1006t_f6_json_repairs_apart():
    """1006t F6: run main WITH --json past S.evaluate and assert the repairs/excluded separation in the
    json dump (the merge-base coverage that the stubbed-raise test lost)."""
    import contextlib, io, json, tempfile
    HQ = getattr(M, "HQ", M)
    class _Res(dict):
        def __missing__(self, k):
            return (None, None) if k.endswith("_cutoff") else (0 if k in ("n", "cutoffs", "tickers") else None)
    gaps = ["/r/cell91/2025-08-15/AAA: realised window rebuilt to 21 sessions from price.csv",
            "/r/cell91/2025-08-15/BBB: scoring failed: x"]
    saved = (M.R.build_rows, M.S.evaluate, HQ.load_centres, M.load_centres, HQ.A.find_captures)
    with tempfile.TemporaryDirectory() as d:
        js = os.path.join(d, "out.json")
        def _fc(roots, mc=None, xc=None, rejects=None):
            if rejects is not None:
                rejects.append("incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json")
            return ["/r/cell91/2025-08-15/AAA"]
        HQ.A.find_captures = _fc
        M.R.build_rows = lambda caps, c2: ([], gaps)
        M.S.evaluate = lambda pairs, reps, seed: {h: _Res() for h in M.HORIZONS}
        HQ.load_centres = lambda: {}
        M.load_centres = lambda: {}
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = M.main(["--captures", "x", "--json", js])
        finally:
            M.R.build_rows, M.S.evaluate, HQ.load_centres, M.load_centres, HQ.A.find_captures = saved
        data = json.load(open(js)) if os.path.exists(js) else {}
        check("1006t F6: main with --json returns 0", rc == 0, str(rc))
        check("1006t F6: json repairs lists the rebuilt-window gap only", data.get("repaired") == [gaps[0]], str(data.get("repaired")))
        _ex = data.get("excluded") or []
        check("1006t F6: json excluded has the failed scoring and the rejected capture, not the repair",
              "excluded: " + gaps[1] in _ex and "excluded: incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json" in _ex
              and not any("rebuilt" in e for e in _ex), str(_ex))


if __name__ == "__main__":
    test_1006s_f6_stale_centres_provenance()
    test_1006c_c3_repairs_apart()
    test_1006t_f6_json_repairs_apart()
    sys.exit(main())
