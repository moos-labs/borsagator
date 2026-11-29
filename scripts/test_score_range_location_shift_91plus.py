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


def main():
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
    # 1005i i-3/i-4: a rebuilt-window note is a repair (kept, scored), not an exclusion.
    import contextlib, io, json as _json, tempfile
    _saved = [(obj, getattr(obj, attr)) for obj, attr in [(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")]]
    M.HA.load_centres = lambda: {}
    M.A.find_captures = lambda roots, lo, hi=None: []
    M.AS.build = lambda caps: ([], ["x: realised window rebuilt (n)", "y: no price file"], {})
    M.build_mom = lambda caps, no_base=None: {}
    M.shifted_centres = lambda *a, **k: ({}, {})
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], ["excluded row z: missing or zero v2_sigma"])
    try:
        with tempfile.TemporaryDirectory() as _d:
            _jp = os.path.join(_d, "o.json")
            _buf = io.StringIO()
            with contextlib.redirect_stdout(_buf):
                _rc = M.main(["--captures", "x", "--json", _jp])
            _out, _js = _buf.getvalue(), _json.load(open(_jp))
    finally:
        for (_o, _a), _v in zip([(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")], _saved):
            setattr(_o, _a, _v[1])
    check("1005k k-7 range_location_shift: teardown restores the original callables, not the saved pairs",
          all(getattr(_o, _a) is _v[1] and callable(_v[1]) for (_o, _a), _v in zip([(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")], _saved)))
    check("1005i i-3/4 (range_location_shift): the repair is printed apart and not counted as an exclusion",
          _rc == 0 and "exclusions=2" in _out and "repaired: x: realised window rebuilt (n)" in _out
          and "excluded: x: realised window rebuilt" not in _out and "excluded: y: no price file" in _out, _out[:500])
    _nt = len({(r["ticker"], r["as_of"], r["horizon"]) for r in _json.load(open(M.HA.ROWS_JSON))["rows"]})
    check("1005i i-6 (range_location_shift): every unscored target key is printed and serialised (%d)" % _nt,
          _nt > 0 and _out.count("not scored from the 179 set:") == _nt and len(_js["not_scored"]) == _nt, str(len(_js.get("not_scored", []))))
    check("1005i i-3/4 (range_location_shift): the JSON carries repairs apart from excluded",
          _js["repairs"] == ["x: realised window rebuilt (n)"] and not any("rebuilt" in e for e in _js["excluded"])
          and "excluded: y: no price file" in _js["excluded"])
    # 1005x F1: the stale status of the stored centres is carried into the output and the JSON
    check("1005x F1 (range_location_shift): the output carries a STALE INPUT line naming the centres",
          "STALE INPUT: the q50 centres" in _out, _out[:400])
    check("1005x F1 (range_location_shift): the JSON carries stale_centres",
          isinstance(_js.get("stale_centres"), str) and "STALE" in _js["stale_centres"], str(_js.get("stale_centres")))
    _o_note = M.HA.HQ.centres_stale_note
    M.HA.HQ.centres_stale_note = lambda *a, **k: None
    saved2 = [(obj, getattr(obj, attr)) for obj, attr in [(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")]]
    M.HA.load_centres = lambda: {}
    M.A.find_captures = lambda roots, lo, hi=None: []
    M.AS.build = lambda caps: ([], [], {})
    M.build_mom = lambda caps, no_base=None: {}
    M.shifted_centres = lambda *a, **k: ({}, {})
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], [])
    try:
        with tempfile.TemporaryDirectory() as _d:
            _jp = os.path.join(_d, "o.json")
            _buf = io.StringIO()
            with contextlib.redirect_stdout(_buf):
                M.main(["--captures", "x", "--json", _jp])
            _js2, _out2 = _json.load(open(_jp)), _buf.getvalue()
    finally:
        M.HA.HQ.centres_stale_note = _o_note
        for (_o, _a), _v in zip([(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")], saved2):
            setattr(_o, _a, _v[1])
    check("1005x F1 (range_location_shift): with current centres the key is present as null and no STALE line prints",
          "stale_centres" in _js2 and _js2["stale_centres"] is None and "STALE INPUT" not in _out2, str(_js2.get("stale_centres")))
    print("test_score_range_location_shift_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1005b_10_none_rangeskill_difference():
    import contextlib
    import io
    import tempfile
    saved = (M.HA.load_centres, M.A.find_captures, M.AS.build, M.build_mom, M.shifted_centres,
             M.HA.hybrid_pairs)
    M.HA.load_centres = lambda: {}
    M.A.find_captures = lambda roots, lo, hi=None: []
    M.AS.build = lambda caps: ([], [], {})
    M.build_mom = lambda caps, no_base=None: {}
    M.shifted_centres = lambda *a, **k: ({}, {})
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], [])
    err, rc, buf = None, None, io.StringIO()
    try:
        with tempfile.TemporaryDirectory() as d:
            try:
                with contextlib.redirect_stdout(buf):
                    rc = M.main(["--captures", "x", "--json", os.path.join(d, "o.json")])
            except Exception as e:
                err = e
    finally:
        (M.HA.load_centres, M.A.find_captures, M.AS.build, M.build_mom, M.shifted_centres,
         M.HA.hybrid_pairs) = saved
    check("1005b-10: an empty selection (RangeSkill None) does not raise on the difference", err is None, repr(err))
    check("1005b-10: the point-difference line prints n/a", "A minus 186 RangeSkill: n/a" in buf.getvalue(), buf.getvalue()[-300:])


def test_1005k_4_no_base_date_never_reads_uncut_bars():
    import contextlib, io, tempfile
    caps = ["/r/cell91/2025-08-15/AAA", "/r/cell91/2025-08-15/BBB"]
    saved = (M.bs.load_json, M.R.read_ohlc)
    calls = []
    M.bs.load_json = lambda path: {"base_date": None} if "AAA" in path else {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: calls.append((cap, base)) or bars(100, c=12.0)
    nb = []
    try:
        mom = M.build_mom(caps, nb)
        mom_bare = M.build_mom(caps)
    finally:
        M.bs.load_json, M.R.read_ohlc = saved
    k_a, k_b = (91, "2025-08-15", "AAA"), (91, "2025-08-15", "BBB")
    check("1005k k-4: the capture without base_date is never read (no read_ohlc call with an empty cutoff)",
          all(b == "2025-08-15" for _c, b in calls) and not any(c.endswith("AAA") for c, _b in calls), str(calls))
    check("1005k k-4: its mean is None and it is reported in no_base; the other capture keeps its mean",
          mom[k_a] is None and mom[k_b] == 1.0 and [k for k, _c in nb] == [k_a], str((mom, nb)))
    check("1005k k-4: calling without a no_base list is still safe (mean None, no uncut read)",
          mom_bare[k_a] is None)
    rows = [dict(row(t="AAA"), cell=91), dict(row(t="BBB"), cell=91)]
    kept, gaps2 = M.drop_no_base(rows, ["old gap"], nb)
    check("1005k k-4: drop_no_base removes only that capture's rows and lists the capture once",
          [r["ticker"] for r in kept] == ["BBB"] and len(gaps2) == 2 and gaps2[0] == "old gap"
          and "/r/cell91/2025-08-15/AAA" in gaps2[1] and "no base_date" in gaps2[1], str((kept, gaps2)))
    # main wiring: the scored rows exclude the capture and the exclusion is counted
    _saved = [(obj, getattr(obj, attr)) for obj, attr in [(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")]]
    seen = []
    M.HA.load_centres = lambda: {}
    M.A.find_captures = lambda roots, lo, hi=None: []
    M.AS.build = lambda c: (rows, [], {})
    M.build_mom = lambda c, no_base=None: (no_base.append((k_a, "/r/cell91/2025-08-15/AAA")), {})[1]
    M.shifted_centres = lambda *a, **k: ({}, {})
    M.HA.hybrid_pairs = lambda r, want, c1, sig: (seen.append([x["ticker"] for x in r]) or [], [])
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            M.main(["--captures", "x"])
    finally:
        for (_o, _a), _v in zip([(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")], _saved):
            setattr(_o, _a, _v[1])
    out = buf.getvalue()
    check("1005k k-4: main scores no row of the capture without base_date, in every arm", seen and all(t == ["BBB"] for t in seen), str(seen))
    check("1005k k-4: main lists that capture as one exclusion", "exclusions=1" in out and "excluded: /r/cell91/2025-08-15/AAA: ensemble has no base_date" in out, out[:600])


def test_1005e_5_capture_keyed_mom_and_sig():
    caps = ["/r/cell91/2025-08-15/AAA", "/r/cell91/2025-08-22/BBB"]    # two captures, one cell number
    saved = (M.bs.load_json, M.R.read_ohlc)
    M.bs.load_json = lambda path: {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: bars(100, c=12.0) if cap.endswith("AAA") else bars(100, c=8.0)
    try:
        mom = M.build_mom(caps)
        sigs = M.AS.build.__globals__["side_sigmas"]
    finally:
        M.bs.load_json, M.R.read_ohlc = saved
    k_a, k_b = (91, "2025-08-15", "AAA"), (91, "2025-08-22", "BBB")
    check("1005e e-5: both captures of a shared cell number keep their own mean", mom == {k_a: 1.0, k_b: -1.0}, str(mom))
    rows = [dict(row(t="AAA"), cell=91), dict(row(t="BBB"), cell=91, as_of="2025-08-22")]
    sg = {k_a: (0.02, 0.03, 0.01, 30, 30, []), k_b: (0.02, 0.03, 0.01, 30, 30, [])}
    cen = {("AAA", "2025-08-15", "day"): 0.0, ("BBB", "2025-08-22", "day"): 0.0}
    c1, info = M.shifted_centres(rows, cen, sg, mom, 0.25)
    check("1005e e-5: each row is shifted by its OWN capture's mean (opposite signs)",
          info[("AAA", "2025-08-15", "day")][0] == 1.0 and info[("BBB", "2025-08-22", "day")][0] == -1.0
          and c1[("AAA", "2025-08-15", "day")] > 0 > c1[("BBB", "2025-08-22", "day")], str(info))
    sg2 = {k_a: (0.02, 0.03, 0.01, 30, 30, [])}
    c2, info2 = M.shifted_centres(rows, cen, sg2, mom, 0.25)
    check("1005e e-5: a row whose capture has no sigma entry is not scored with another capture's", ("BBB", "2025-08-22", "day") not in info2)


def test_1005p_3_no_base_capture_listed_once():
    cap = "/r/cell91/2025-08-15/AAA"
    k = (91, "2025-08-15", "AAA")
    rej = "%s: ensemble.json is not an object or has no valid base_date, capture rejected" % cap
    rows = [dict(row(t="AAA"), cell=91), dict(row(t="BBB"), cell=91)]
    kept, gaps = M.drop_no_base(rows, ["old gap", rej], [(k, cap)])
    check("1005p p-3: a capture already rejected for its base_date keeps its single original record",
          [r["ticker"] for r in kept] == ["BBB"] and gaps == ["old gap", rej], str(gaps))
    other = "%s: no usable pre-cutoff OHLC history" % cap
    kept, gaps = M.drop_no_base(rows, [other], [(k, cap)])
    check("1005p p-3: a capture with no base_date line yet gets exactly one", len(gaps) == 2 and gaps[0] == other
          and "no base_date" in gaps[1], str(gaps))
    kept, gaps = M.drop_no_base(rows, ["/r/cell91/2025-08-15/AAAB: no valid base_date"], [(k, cap)])
    check("1005p p-3: a different capture's base_date line does not suppress this one's record", len(gaps) == 2, str(gaps))
    ex = M.S.gap_report(gaps, [])[1]
    check("1005p p-3: the exclusion count through the shared reporter is not overstated", len(ex) == 2, str(ex))


if __name__ == "__main__":
    test_1005p_3_no_base_capture_listed_once()
    test_1005e_5_capture_keyed_mom_and_sig()
    test_1005k_4_no_base_date_never_reads_uncut_bars()
    test_1005b_10_none_rangeskill_difference()
    sys.exit(main())
