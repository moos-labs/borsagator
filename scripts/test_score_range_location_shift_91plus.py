#!/usr/bin/env python3
"""Tests for scripts/score_range_location_shift_91plus.py (INS-IMPROVE-187). Stdlib only,
fixed synthetic bars and rows."""
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_range_location_shift_91plus as M  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def bars(n, o=10.0, h=12.0, l=8.0, c=12.0):
    return [(o, h, l, c)] * n


def row(h="day", real=0.0, t="AAA"):
    return {"cell": 1, "ticker": t, "as_of": "2025-08-15", "horizon": h, "real": real, "mult": 1.0,
            "v2_sigma": 0.02, "naive_half": 3.0}


def test_1006s_f7_read_bounded_at_capture_asof():
    """1006s F7: a base_date later than the capture's as-of date must not widen the read."""
    caps = ["/r/cell91/2025-08-15/AAA", "/r/cell91/2025-08-15/BBB", "/r/cell91/2025-08-15/CCC"]
    bases = {"AAA": "2025-09-30", "BBB": "2025-08-01", "CCC": "2025-08-15"}
    seen = {}
    saved = (M.bs.load_json, M.R.read_ohlc, M.location_mean)
    M.bs.load_json = lambda path: {"base_date": bases[path.split("/")[4]]}
    M.R.read_ohlc = lambda cap, base: seen.__setitem__(cap.split("/")[-1], base) or []
    M.location_mean = lambda ohlc: 0.0
    try:
        M.build_mom(caps)
    finally:
        M.bs.load_json, M.R.read_ohlc, M.location_mean = saved
    check("1006s F7: a later base_date is bounded at the as-of date", seen.get("AAA") == "2025-08-15", str(seen))
    check("1006s F7: an earlier base_date is kept", seen.get("BBB") == "2025-08-01", str(seen))
    check("1006s F7: an equal base_date is unchanged", seen.get("CCC") == "2025-08-15", str(seen))


def main():
    check("1006b-7: a point difference is None when either RangeSkill is None, a number otherwise",
          M.point_diff(None, 0.1) is None and M.point_diff(0.2, None) is None
          and abs(M.point_diff(0.3, 0.1) - 0.2) < 1e-12)
    # location_mean: close at the high = +1, at the low = -1, mid = 0
    check("close at high gives +1", abs(M.location_mean(bars(20)) - 1.0) < 1e-12)
    check("close at low gives -1", abs(M.location_mean(bars(20, c=8.0)) + 1.0) < 1e-12)
    check("close at mid gives 0", abs(M.location_mean(bars(20, c=10.0))) < 1e-12)
    check("close a quarter up gives +0.5 exactly", abs(M.location_mean(bars(20, c=11.0)) - 0.5) < 1e-12)
    check("19 valid bars gives None", M.location_mean(bars(19)) is None)
    check("20 valid bars is enough", M.location_mean(bars(20)) is not None)
    # only the last 20 count
    mixed = bars(5, c=8.0) + bars(20, c=12.0)
    check("only the last 20 bars count", abs(M.location_mean(mixed) - 1.0) < 1e-12)
    # invalid bars skipped: zero range, non-positive price
    inv = bars(20) + [(10.0, 10.0, 10.0, 10.0), (0.0, 5.0, 4.0, 4.5)]
    check("zero-range and non-positive bars are skipped", abs(M.location_mean(inv) - 1.0) < 1e-12)
    check("19 valid plus 3 invalid is still None", M.location_mean(bars(19) + [(10.0, 10.0, 10.0, 10.0)] * 3) is None)
    check("a bar with a zero low is skipped", M.location_mean(bars(19) + [(10.0, 12.0, 0.0, 5.0)]) is None)
    # shift
    u = 0.02 * math.sqrt(5) * 100
    check("shift = lam x M x sigma x sqrt(s) x 100", abs(M.shift_pp(0.5, 0.02, 5) - 0.25 * 0.5 * u) < 1e-12)
    check("shift is negative for a negative M", M.shift_pp(-0.5, 0.02, 5) < 0)
    check("shift is 0 without M", M.shift_pp(None, 0.02, 5) == 0.0)
    check("lam 0 gives 0 shift", M.shift_pp(0.9, 0.02, 5, lam=0.0) == 0.0)
    check("cap binds: lam 1 M 1 is cut to 0.25 unit", abs(M.shift_pp(1.0, 0.02, 5, lam=1.0) - 0.25 * u) < 1e-12)
    check("cap binds below too", abs(M.shift_pp(-1.0, 0.02, 5, lam=1.0) + 0.25 * u) < 1e-12)
    check("cap, a value just under the cap passes", abs(M.shift_pp(0.99, 0.02, 5, lam=1.0, cap=1.0) - 0.99 * u) < 1e-12)
    check("registered constants", (M.LAMBDA, M.CAP, M.LOOKBACK) == (0.25, 0.25, 20))
    # shifted_centres and the band
    want = {("AAA", "2025-08-15", h) for h in ("day", "week", "month")}
    cen = {("AAA", "2025-08-15", h): 0.5 for h in ("day", "week", "month")}
    sg = {(1, "2025-08-15", "AAA"): (0.02, 0.03, 0.01, 30, 30, [])}
    rows = [row(h) for h in ("day", "week", "month")]
    for h, sq in (("day", 1), ("week", 5), ("month", 21)):
        c1, info = M.shifted_centres(rows, cen, sg, {(1, "2025-08-15", "AAA"): 0.4}, 0.25)
        want_sh = 0.25 * 0.4 * 0.02 * math.sqrt(sq) * 100
        check("centre = q50 + shift %s" % h, abs(c1[("AAA", "2025-08-15", h)] - (0.5 + want_sh)) < 1e-9)
    c0, _ = M.shifted_centres(rows, cen, sg, {(1, "2025-08-15", "AAA"): 0.4}, 0.0)
    check("lam 0 leaves every centre as stored", c0 == cen)
    c2, _ = M.shifted_centres(rows, cen, sg, {(1, "2025-08-15", "AAA"): None}, 0.25)
    check("no M leaves centres as stored", c2 == cen)
    c3, _ = M.shifted_centres(rows, {}, sg, {(1, "2025-08-15", "AAA"): 0.4}, 0.25)
    check("a missing stored centre gets no shifted centre", c3 == {})
    c4, _ = M.shifted_centres(rows, cen, {(1, "2025-08-15", "AAA"): None}, {(1, "2025-08-15", "AAA"): 0.4}, 0.25)
    check("a missing sigma gets no shift", c4 == cen)
    # widths unchanged, edges move with the centre
    c1, _ = M.shifted_centres(rows, cen, sg, {(1, "2025-08-15", "AAA"): 0.4}, 0.25)
    a0 = M.HA.hybrid_pairs(rows, want, cen, sg)[0][0]
    a1 = M.HA.hybrid_pairs(rows, want, c1, sg)[0][0]
    check("widths are unchanged by the shift", a0["half_up"] == a1["half_up"] and a0["half_down"] == a1["half_down"])
    check("the centre moved up for positive M", a1["centre"] > a0["centre"])
    # same_rows is strict
    check("same_rows true on identical", M.same_rows([a0], [dict(a0)]))
    check("same_rows false on a changed centre", not M.same_rows([a0], [a1]))
    b = dict(a0); b["is_ch"] = a0["is_ch"] + 1e-9
    check("same_rows false on a changed Winkler", not M.same_rows([a0], [b]))
    b2 = dict(a0); b2["below"] = not a0["below"]
    check("same_rows false on a changed below flag", not M.same_rows([a0], [b2]))
    check("same_rows false on a length mismatch", not M.same_rows([a0], [a0, a0]))
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    check("refuses cell below 91", M.main(["--captures", "x", "--min-cell", "90"]) == 2)
    print("test_score_range_location_shift_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1006c_c5_per_capture_keys():
    """Two captures share cell 91 (different cutoffs): each row gets its own location mean and sigma."""
    caps = ["/r/cell91/2025-08-15/AAA", "/r/cell91/2025-08-22/BBB"]
    saved = (M.bs.load_json, M.R.read_ohlc, M.location_mean)
    M.bs.load_json = lambda path: {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: cap
    M.location_mean = lambda ohlc: 0.4 if ohlc.endswith("AAA") else -0.4
    try:
        mom = M.build_mom(caps)
    finally:
        M.bs.load_json, M.R.read_ohlc, M.location_mean = saved
    kA, kB = (91, "2025-08-15", "AAA"), (91, "2025-08-22", "BBB")
    ok1 = mom == {kA: 0.4, kB: -0.4}
    rows = [{"cell": 91, "ticker": "AAA", "as_of": "2025-08-15", "horizon": "day"},
            {"cell": 91, "ticker": "BBB", "as_of": "2025-08-22", "horizon": "day"}]
    cen = {("AAA", "2025-08-15", "day"): 0.0, ("BBB", "2025-08-22", "day"): 0.0}
    sg = {kA: (0.02, 0.03, 0.01, 30, 30, []), kB: (0.04, 0.03, 0.01, 30, 30, [])}
    c1, info = M.shifted_centres(rows, cen, sg, mom, 0.25)
    a = c1[("AAA", "2025-08-15", "day")]; b = c1[("BBB", "2025-08-22", "day")]
    ok2 = abs(a - 0.25 * 0.4 * 0.02 * 100) < 1e-9 and abs(b - 0.25 * -0.4 * 0.04 * 100) < 1e-9
    print(("ok" if ok1 and ok2 else "FAIL") + ": 1006c c-5: each capture of a shared cell keeps its own location mean and sigma", mom, a, b)
    assert ok1 and ok2


def test_1006f_f2_f3_bounds_and_repairs():
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    caps = {}
    for root, cell in (("a", 91), ("z", 103)):
        pth = os.path.join(d, root + "-cell%d" % cell, "2025-08-15", "AAA")
        os.makedirs(os.path.join(pth, "digest"))
        for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(pth, f), "w").write("{}")
        caps[cell] = pth
    seen = {}
    note = "%s: realised window rebuilt to 21 sessions from price.csv" % caps[91]
    removed = "%s: no usable pre-cutoff OHLC history" % caps[91]

    class Stop(Exception):
        pass

    def fake_build(cs):
        seen["caps"] = list(cs)
        return [], [note, removed], {}

    def fake_hybrid(*a, **k):
        return [], []

    saved = (M.AS.build, M.HA.load_centres, M.build_mom, M.HA.hybrid_pairs, M.same_rows)
    M.AS.build, M.HA.load_centres, M.build_mom = fake_build, (lambda: {}), (lambda cs, nb=None, rows=None: {})
    M.HA.hybrid_pairs = fake_hybrid
    M.same_rows = lambda p, q: True
    buf = io.StringIO()
    old_eval = M.S.evaluate
    M.S.evaluate = lambda *a, **k: (_ for _ in ()).throw(Stop())
    try:
        try:
            with contextlib.redirect_stdout(buf):
                M.main(["--captures", d])
        except Stop:
            pass
    finally:
        M.AS.build, M.HA.load_centres, M.build_mom, M.HA.hybrid_pairs, M.same_rows = saved
        M.S.evaluate = old_eval
    text = buf.getvalue()
    check("f-2: the cell91 capture survives although a cell103 rerun sorts later", seen.get("caps") == [caps[91]], str(seen))
    check("f-3: a rebuilt window is a repair, not an exclusion",
          "repaired: " + str(note) in text and "excluded: " + str(note) not in text, text[-600:])
    check("f-3: a removed capture is still an exclusion and the count excludes the repair",
          "excluded: " + removed in text and "exclusions=1" in text, text[-600:])
    check("f-3: repairs are counted apart", "REPAIRS (rows still scored, listed separately from exclusions): 1" in text)


def test_1006f_f4_non_object_ensemble():
    import tempfile
    d = tempfile.mkdtemp()
    caps = []
    for name, body in (("A", "[1, 2]"), ("B", "null"), ("C", '"x"'), ("D", "{}"), ("E", '{"base_date": "2025-08-15"}')):
        p = os.path.join(d, "cell91", "2025-08-15", name)
        os.makedirs(os.path.join(p, "digest"))
        open(os.path.join(p, "digest", "ensemble.json"), "w").write(body)
        caps.append(p)
    saved = (M.R.read_ohlc, M.location_mean)
    reads = []
    M.R.read_ohlc = lambda cap, base: reads.append((cap, base)) or [1]
    M.location_mean = lambda ohlc: 0.5
    nb = []
    try:
        mom = M.build_mom(caps, nb)
        mom2 = M.build_mom(caps)
    finally:
        M.R.read_ohlc, M.location_mean = saved
    check("f-4: list, null, string and empty-object ensembles give no location mean and are never read uncut",
          [mom[M.AS.cap_key(c)] for c in caps] == [None, None, None, None, 0.5]
          and reads == [(caps[4], "2025-08-15")] * 2, str((mom, reads)))
    check("f-4: the captures without a base date are listed", nb == caps[:4], str(nb))
    check("f-4: no_base is optional", mom2 == mom)


def test_1006p_b17_b18():
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    good = os.path.join(d, "a-cell91", "2025-08-15", "AAA")
    bad = os.path.join(d, "a-cell91", "2025-08-15", "BBB")      # no realised.json
    for p, fl in ((good, ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json"))),
                  (bad, ("manifest.json", os.path.join("digest", "ensemble.json")))):
        os.makedirs(os.path.join(p, "digest"))
        for f in fl:
            open(os.path.join(p, f), "w").write("{}")

    class Stop(Exception):
        pass

    saved = (M.AS.build, M.HA.load_centres, M.build_mom, M.HA.hybrid_pairs, M.same_rows, M.S.evaluate)
    M.AS.build = lambda cs: ([], [], {})
    M.HA.load_centres = lambda: {}
    M.build_mom = lambda cs, nb=None, rows=None: (nb.append(good) if nb is not None else None) or {}
    M.HA.hybrid_pairs = lambda *a, **k: ([], [])
    M.same_rows = lambda p, q: True
    M.S.evaluate = lambda *a, **k: (_ for _ in ()).throw(Stop())
    buf = io.StringIO()
    try:
        try:
            with contextlib.redirect_stdout(buf):
                M.main(["--captures", d])
        except Stop:
            pass
    finally:
        M.AS.build, M.HA.load_centres, M.build_mom, M.HA.hybrid_pairs, M.same_rows, M.S.evaluate = saved
    text = buf.getvalue()
    check("1006p B18: a capture lacking realised.json is listed in EXCLUSIONS with the missing file",
          "excluded: incomplete capture %s: missing realised.json" % bad in text and "exclusions=1" in text, text[-700:])
    check("1006p B17: the no-location-mean message does not claim the rows are still scored",
          "rows still scored" not in text.split("NO LOCATION MEAN")[1].split("\n")[0]
          and "excluded" in text.split("NO LOCATION MEAN")[1].split("\n")[0], text[-700:])


def test_1004l_build_mom_rejected_capture_not_read():
    """R244-1: with the build_rows rows given, a capture that produced no row is not read (usable cutoff or not);
    without rows the old behaviour holds."""
    saved = (M.bs.load_json, M.R.read_ohlc)
    caps = ["/r/a-cell91/2025-08-15/AAA", "/r/b-cell92/2025-08-15/BBB"]
    reads = []
    M.bs.load_json = lambda path: {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: (reads.append(os.path.basename(cap)), bars(20, c=8.0))[1]
    try:
        mom = M.build_mom(caps, rows=[{"cell": 92, "as_of": "2025-08-15", "ticker": "BBB"}])
        reads_rows = list(reads)
        del reads[:]
        mom_all = M.build_mom(caps)
    finally:
        M.bs.load_json, M.R.read_ohlc = saved
    check("1004l R244-1: only the capture with a row is read", reads_rows == ["BBB"], str(reads_rows))
    check("1004l R244-1: only that capture gets a location mean", mom == {M.AS.cap_key(caps[1]): -1.0}, str(mom))
    check("1004l R244-1: without rows every dated capture is read (interface unchanged)",
          reads == ["AAA", "BBB"] and len(mom_all) == 2, str((reads, mom_all)))


def test_1004l_no_row_capture_one_exclusion():
    """CodeRabbit F1: a capture that produced no row and has no base_date is already excluded once by build_rows;
    build_mom must not also put it in no_base ."""
    saved = (M.bs.load_json, M.R.read_ohlc)
    cap = "/r/a-cell91/2025-08-15/AAA"
    other = "/r/a-cell91/2025-08-15/BBB"
    M.bs.load_json = lambda path: {"base_date": None} if "AAA" in path else {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda c, base: bars(20, c=8.0)
    nb = []
    rows = [{"cell": 91, "as_of": "2025-08-15", "ticker": "BBB"}]
    try:
        mom = M.build_mom([cap, other], nb, rows=rows)
    finally:
        M.bs.load_json, M.R.read_ohlc = saved
    check("1004l F1: a no-row capture is not in no_base", nb == [], str(nb))
    check("1004l F1: the capture with a row keeps its mean", mom == {M.AS.cap_key(other): -1.0}, str(mom))


if __name__ == "__main__":
    test_1004l_build_mom_rejected_capture_not_read()
    test_1004l_no_row_capture_one_exclusion()
    test_1006p_b17_b18()

    test_1006f_f2_f3_bounds_and_repairs()
    test_1006f_f4_non_object_ensemble()
    test_1006c_c5_per_capture_keys()
    test_1006s_f7_read_bounded_at_capture_asof()
    sys.exit(main())
