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


def scored_row():
    """A built row whose key is in the real 179 row set, with its side sigmas: a repaired capture's row must still be scored."""
    import json
    with open(M.HA.ROWS_JSON, encoding="utf-8") as f:
        r0 = json.load(f)["rows"][0]
    r = {"cell": 91, "ticker": r0["ticker"], "as_of": r0["as_of"], "horizon": r0["horizon"], "real": 0.5, "mult": 1.0,
         "v2_sigma": 0.02, "naive_half": 3.0}
    return r, (r["ticker"], str(r["as_of"])[:10], r["horizon"]), {M.AS.row_key(r): (0.02, 0.03, 0.01, 30, 30, [])}


def test_1004a_bounds_and_repairs():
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
    note = M.S.R.RebuildNote("%s: realised window rebuilt to 21 sessions from price.csv" % caps[91])
    removed = "%s: no usable pre-cutoff OHLC history" % caps[91]
    class Stop(Exception):
        pass
    def fake_eval(*a, **k):
        raise Stop()
    buf = io.StringIO()
    srow, skey, ssig = scored_row()
    def fake_build(cs):
        seen["caps"] = list(cs)
        return [srow], [note, removed], ssig
    saved = (M.AS.build, M.HA.load_centres, M.build_mom, M.S.evaluate)
    M.AS.build, M.HA.load_centres, M.build_mom = fake_build, (lambda: {skey: 0.5}), (lambda cs, nb=None, rows=None: {})
    try:
        M.S.evaluate = fake_eval
        try:
            with contextlib.redirect_stdout(buf):
                M.main(["--captures", d])
        except Stop:
            pass
    finally:
        M.AS.build, M.HA.load_centres, M.build_mom, M.S.evaluate = saved
    text = buf.getvalue()
    check("1004a: the cell91 capture survives although a cell103 rerun sorts later", seen.get("caps") == [caps[91]], str(seen))
    check("1004a: a rebuilt window is a repair, not an exclusion", "repaired: " + str(note) in text
          and "excluded: " + str(note) not in text, text[-600:])
    check("1004a: a removed capture is still an exclusion and the count excludes the repair",
          "excluded: " + removed in text and "exclusions=1" in text, text[-600:])
    check("1004a: repairs are counted apart", "REPAIRS (rows still scored, listed separately from exclusions): 1" in text)
    check("1004a: the repaired capture's row is still scored", "rows_built=1 rows_scored=1" in text, text[:600])


def test_1004b_build_mom_non_object_and_identity():
    saved = (M.bs.load_json, M.R.read_ohlc, M.location_mean)
    caps = ["/r/a-cell91/2025-08-15/AAA", "/r/b-cell91/2025-08-16/BBB", "/r/c-cell91/2025-08-17/CCC"]
    def lj(path):
        return [1] if "AAA" in path else {"base_date": "2025-08-16" if "BBB" in path else "2025-08-17"}
    M.bs.load_json = lj
    M.R.read_ohlc = lambda cap, base: [(cap, base)]
    M.location_mean = lambda ohlc: 0.25 if "BBB" in ohlc[0][0] else -0.5
    try:
        mom, err = M.build_mom(caps), None
    except Exception as e:  # noqa: BLE001
        mom, err = None, e
    finally:
        M.bs.load_json, M.R.read_ohlc, M.location_mean = saved
    check("1004b b-2: a list ensemble.json does not abort build_mom", err is None, repr(err))
    check("1004b b-1/b-2: the non-object capture has no entry; the two valid captures sharing cell 91 keep their own means",
          mom == {M.AS.cap_key(caps[1]): 0.25, M.AS.cap_key(caps[2]): -0.5}, str(mom))


def test_1004e_incomplete_captures_listed():
    """1004e: an in-range capture with realised.json and digest/ensemble.json but no manifest.json is
    listed in the exclusions (and counted), kept out of build, and a complete capture is unchanged."""
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    def mkcap(root, cell, ticker, files):
        pth = os.path.join(d, root + "-cell%d" % cell, "2025-08-15", ticker)
        os.makedirs(os.path.join(pth, "digest"))
        for f in files:
            open(os.path.join(pth, f), "w").write("{}")
        return pth
    full = ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json"))
    good = mkcap("a", 91, "AAA", full)
    bad = mkcap("a", 92, "BBB", ("realised.json", os.path.join("digest", "ensemble.json")))
    far = mkcap("z", 103, "CCC", ("realised.json", os.path.join("digest", "ensemble.json")))   # out of range: not listed
    seen = {}
    class Stop(Exception):
        pass
    def fake_eval(*a, **k):
        raise Stop()
    srow, skey, ssig = scored_row()
    def fake_build(cs):
        seen["caps"] = list(cs)
        return [srow], [], ssig
    saved = (M.AS.build, M.HA.load_centres, M.build_mom, M.S.evaluate)
    M.AS.build, M.HA.load_centres, M.build_mom, M.S.evaluate = fake_build, (lambda: {skey: 0.5}), (lambda cs, nb=None, rows=None: {}), fake_eval
    buf = io.StringIO()
    try:
        try:
            with contextlib.redirect_stdout(buf):
                M.main(["--captures", d])
        except Stop:
            pass
    finally:
        M.AS.build, M.HA.load_centres, M.build_mom, M.S.evaluate = saved
    text = buf.getvalue()
    check("1004e: the incomplete capture stays out of build and the complete one is built", seen.get("caps") == [good], str(seen))
    check("1004e: the incomplete capture is an exclusion naming its path and the missing file",
          "excluded: incomplete capture %s: missing manifest.json" % bad in text, text[-700:])
    check("1004e: it is counted (exclusions=1) and the out-of-range incomplete capture is not listed",
          "exclusions=1" in text and far not in text, text[-700:])


def test_1004f_build_mom_unusable_cutoff():
    """f-4: the review's case. 60 pre-cutoff bars close at the low (M = -1), 20 later bars close at the high
    (M would be +1). A capture without a usable base_date gets no momentum; a dated one reads only pre-cutoff bars."""
    import tempfile
    d = tempfile.mkdtemp()
    caps = {}
    for t in ("AAA", "BBB", "CCC"):
        cap = os.path.join(d, "a-cell91", "2025-03-01", t)
        os.makedirs(os.path.join(cap, "collected", "pandas-ta"))
        os.makedirs(os.path.join(cap, "digest"))
        with open(os.path.join(cap, "collected", "pandas-ta", "indicators.csv"), "w") as f:
            f.write("Date,Open,High,Low,Close\n")
            for i in range(60):
                f.write("2024-%02d-%02d,10,12,8,8\n" % (1 + i // 28, 1 + i % 28))
            for i in range(20):
                f.write("2025-06-%02d,10,12,8,12\n" % (1 + i))
        caps[t] = cap
    ens = {"AAA": {"date": "2025-03-01"}, "BBB": {"date": "2025-03-01", "base_date": "garbage"}, "CCC": {"base_date": "2025-03-01"}}
    saved = M.bs.load_json
    M.bs.load_json = lambda path: ens[os.path.basename(path.split(os.sep + "digest")[0])]
    try:
        mom = M.build_mom(list(caps.values()))
    finally:
        M.bs.load_json = saved
    check("1004f f-4: captures without a usable base_date get no momentum (no post-cutoff +1)",
          M.AS.cap_key(caps["AAA"]) not in mom and M.AS.cap_key(caps["BBB"]) not in mom, str(mom))
    check("1004f f-4: the dated capture keeps the pre-cutoff mean M = -1 (post-cutoff bars not read)",
          mom == {M.AS.cap_key(caps["CCC"]): -1.0}, str(mom))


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
    build_mom must not also put it in no_base (drop_no_base would add a second exclusion)."""
    saved = (M.bs.load_json, M.R.read_ohlc)
    cap = "/r/a-cell91/2025-08-15/AAA"
    other = "/r/a-cell91/2025-08-15/BBB"
    M.bs.load_json = lambda path: {"base_date": None} if "AAA" in path else {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda c, base: bars(20, c=8.0)
    nb = []
    rows = [{"cell": 91, "as_of": "2025-08-15", "ticker": "BBB"}]
    gap = "%s: base_date missing, capture rejected" % cap
    try:
        mom = M.build_mom([cap, other], nb, rows=rows)
    finally:
        M.bs.load_json, M.R.read_ohlc = saved
    _kept, gaps = M.drop_no_base(rows, [gap], nb)
    check("1004l F1: a no-row capture is not in no_base", nb == [], str(nb))
    check("1004l F1: a no-row capture yields exactly one exclusion", gaps == [gap], str(gaps))
    check("1004l F1: the capture with a row keeps its mean", mom == {M.AS.cap_key(other): -1.0}, str(mom))


def main():
    test_1004l_no_row_capture_one_exclusion()
    test_1004l_build_mom_rejected_capture_not_read()
    test_1004f_build_mom_unusable_cutoff()
    test_1004b_build_mom_non_object_and_identity()
    test_1004e_incomplete_captures_listed()
    test_1004_main_drops_no_base_rows_with_named_exclusion()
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
    c4, _ = M.shifted_centres(rows, cen, {1: None}, {M.AS.row_key(rows[0]): 0.4}, 0.25)   # momentum under the real key; the key is absent from sg
    check("a missing sigma gets no shift", c4 == cen)
    # two tickers with opposite location means: the centres shift in opposite directions by the same amount
    rows2 = [row(h, t=t) for t in ("AAA", "BBB") for h in ("day", "week", "month")]
    cen2 = {(t, "2025-08-15", h): 0.5 for t in ("AAA", "BBB") for h in ("day", "week", "month")}
    sg2 = {M.AS.row_key(row(t=t)): (0.02, 0.03, 0.01, 30, 30, []) for t in ("AAA", "BBB")}
    mom2 = {M.AS.row_key(row(t="AAA")): 0.4, M.AS.row_key(row(t="BBB")): -0.4}
    c5, _ = M.shifted_centres(rows2, cen2, sg2, mom2, 0.25)
    for h, sq in (("day", 1), ("week", 5), ("month", 21)):
        sh = 0.25 * 0.4 * 0.02 * math.sqrt(sq) * 100
        check("opposite means shift the centres oppositely %s" % h,
              abs(c5[("AAA", "2025-08-15", h)] - (0.5 + sh)) < 1e-9 and abs(c5[("BBB", "2025-08-15", h)] - (0.5 - sh)) < 1e-9
              and c5[("AAA", "2025-08-15", h)] > 0.5 > c5[("BBB", "2025-08-15", h)])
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
    # 1005x F1 and 1005i i-6 (ported in the 1004 merge-forward): stale centres and the unscored target keys are printed and serialised.
    import contextlib, io, json as _json, tempfile
    _items = [(M.HA,"load_centres"),(M.A,"find_captures"),(M.AS,"build"),(M,"build_mom"),(M,"shifted_centres"),(M.HA,"hybrid_pairs")]
    def _run(note):
        _saved = [(o, getattr(o, a)) for o, a in _items]
        _o_note = M.HA.HQ.centres_stale_note
        if note is not None:
            M.HA.HQ.centres_stale_note = note
        M.HA.load_centres = lambda: {}
        M.A.find_captures = lambda *a, **k: []
        M.AS.build = lambda caps: ([], [], {})
        M.build_mom = lambda caps, no_base=None, rows=None: {}
        M.shifted_centres = lambda *a, **k: ({}, {})
        M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], [])
        try:
            with tempfile.TemporaryDirectory() as _d:
                _jp = os.path.join(_d, "o.json")
                _buf = io.StringIO()
                with contextlib.redirect_stdout(_buf):
                    M.main(["--captures", "x", "--json", _jp])
                return _buf.getvalue(), _json.load(open(_jp))
        finally:
            M.HA.HQ.centres_stale_note = _o_note
            for (_o, _a), _v in zip(_items, _saved):
                setattr(_o, _a, _v[1])
    _out, _js = _run(None)
    check("1005x F1 (range_location_shift): the output carries a STALE INPUT line naming the centres", "STALE INPUT: the q50 centres" in _out, _out[:400])
    check("1005x F1 (range_location_shift): the JSON carries stale_centres", isinstance(_js.get("stale_centres"), str) and "STALE" in _js["stale_centres"])
    _nt = len({(r["ticker"], r["as_of"], r["horizon"]) for r in _json.load(open(M.HA.ROWS_JSON))["rows"]})
    check("1005i i-6 (range_location_shift): every unscored target key is printed and serialised (%d)" % _nt,
          _nt > 0 and _out.count("not scored from the 179 set:") == _nt and len(_js["not_scored"]) == _nt, str(len(_js.get("not_scored", []))))
    _out2, _js2 = _run(lambda *a, **k: None)
    check("1005x F1 (range_location_shift): with current centres the key is present as null and no STALE line prints",
          "stale_centres" in _js2 and _js2["stale_centres"] is None and "STALE INPUT" not in _out2)
    # main-branch interface kept for score_shift_plus_asymmetric_91plus: build_mom(caps, no_base) and drop_no_base
    import tempfile as _tf, json as _j3, shutil
    with _tf.TemporaryDirectory() as _d3:
        def _cap(name, ens):
            c = os.path.join(_d3, "cell91-x", "2025-08-15", name)
            os.makedirs(os.path.join(c, "digest"))
            open(os.path.join(c, "digest", "ensemble.json"), "w").write(_j3.dumps(ens))
            return c
        ca, cb = _cap("AAA", {}), _cap("BBB", [1])
        nb = []
        mom = M.build_mom([ca, cb], nb)
        ka, kb = M.AS.cap_key(ca), M.AS.cap_key(cb)
        check("main-interface: captures with no usable cutoff or a non-object ensemble are reported in no_base with a None entry",
              mom == {ka: None, kb: None} and [k for k, _c in nb] == [ka, kb], str((mom, nb)))
        check("main-interface: without no_base the entries stay absent (branch behaviour unchanged)", M.build_mom([ca, cb]) == {})
        rows = [{"ticker": "AAA", "as_of": "2025-08-15", "horizon": "day", "cell": 91, "capture": ca},
                {"ticker": "ZZZ", "as_of": "2025-08-15", "horizon": "day", "cell": 91, "capture": "other"}]
        _rk = M.AS.row_key
        _orig = M.AS.row_key
        M.AS.row_key = lambda r: ka if r["ticker"] == "AAA" else (91, "k", "ZZZ")
        try:
            kept, gaps = M.drop_no_base(rows, ["old gap"], [(ka, ca)])
        finally:
            M.AS.row_key = _orig
        check("main-interface: drop_no_base removes only that capture's rows and lists the capture once",
              [r["ticker"] for r in kept] == ["ZZZ"] and gaps[0] == "old gap" and len(gaps) == 2 and ca in gaps[1], str((kept, gaps)))
        M.AS.row_key = lambda r: ka if r["ticker"] == "AAA" else (91, "k", "ZZZ")
        try:
            _k2, gaps2 = M.drop_no_base(rows, ["%s: no valid base_date" % ca], [(ka, ca)])
        finally:
            M.AS.row_key = _orig
        check("main-interface (1005p p-3): a capture an earlier stage already rejected for its base_date keeps that single record",
              gaps2 == ["%s: no valid base_date" % ca], str(gaps2))
    print("test_score_range_location_shift_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1005b_10_none_rangeskill_difference():
    import contextlib
    import io
    import tempfile
    saved = (M.HA.load_centres, M.A.find_captures, M.AS.build, M.build_mom, M.shifted_centres,
             M.HA.hybrid_pairs)
    M.HA.load_centres = lambda: {}
    M.A.find_captures = lambda *a, **k: []   # merged main() passes `rejects` (1004e); stub accepts it

    M.AS.build = lambda caps: ([], [], {})
    M.build_mom = lambda caps, no_base=None, rows=None: {}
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
    # main's third k-4 check (bare call still enters a None mean) is NOT ported: the merged tree
    # deliberately keeps bare-call entries absent (the branch main-interface check asserts
    # build_mom([ca, cb]) == {}). The bare call above still feeds check 1's no-uncut-read coverage.
    rows = [dict(row(t="AAA"), cell=91), dict(row(t="BBB"), cell=91)]
    kept, gaps2 = M.drop_no_base(rows, ["old gap"], nb)
    check("1005k k-4: drop_no_base removes only that capture's rows and lists the capture once",
          [r["ticker"] for r in kept] == ["BBB"] and len(gaps2) == 2 and gaps2[0] == "old gap"
          and "/r/cell91/2025-08-15/AAA" in gaps2[1] and "no base_date" in gaps2[1], str((kept, gaps2)))
    # main's two main-wiring k-4 checks are NOT ported: the merged main() deliberately does not
    # wire build_mom(caps, no_base) + drop_no_base (no_base captures are rejected upstream by
    # AS.build / R.build_rows; see the build_mom docstring). drop_no_base itself is checked above
    # and the 1005p p-3 checks below.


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


def test_1004_main_drops_no_base_rows_with_named_exclusion():
    """A capture whose cutoff/metadata re-read fails (build_mom reports it in no_base) leaves every arm and is
    listed as an exclusion, instead of being kept at shift 0.0 and printed as 'M none'."""
    import contextlib, io
    cap = "/r/cell91/2025-08-15/AAA"
    k = (91, "2025-08-15", "AAA")
    rows = [dict(row(t="AAA"), cell=91), dict(row(t="BBB"), cell=91)]
    seen = {}
    saved = (M.HA.load_centres, M.A.find_captures, M.AS.build, M.build_mom, M.shifted_centres,
             M.HA.hybrid_pairs, M.S.evaluate)
    class Stop(Exception):
        pass
    def fake_mom(caps, no_base=None, rows=None):
        if no_base is not None:
            no_base.append((k, cap))
        return {}
    def fake_pairs(rs, want, c, sig):
        seen["rows"] = [r["ticker"] for r in rs]
        return [], []
    def stop(*a, **kw):
        raise Stop()
    M.HA.load_centres = lambda: {}
    M.A.find_captures = lambda *a, **kw: []
    M.AS.build = lambda caps: (list(rows), [], {})
    M.build_mom = fake_mom
    M.shifted_centres = lambda *a, **kw: ({}, {})
    M.HA.hybrid_pairs = fake_pairs
    M.S.evaluate = stop
    buf = io.StringIO()
    try:
        try:
            with contextlib.redirect_stdout(buf):
                M.main(["--captures", "x"])
        except Stop:
            pass
    finally:
        (M.HA.load_centres, M.A.find_captures, M.AS.build, M.build_mom, M.shifted_centres,
         M.HA.hybrid_pairs, M.S.evaluate) = saved
    text = buf.getvalue()
    check("no_base capture's row leaves the scored arms", seen.get("rows") == ["BBB"], str(seen))
    check("no_base capture is a named exclusion", "excluded: " + cap in text and "no base_date" in text, text[-500:])


if __name__ == "__main__":
    test_1004a_bounds_and_repairs()
    test_1005p_3_no_base_capture_listed_once()
    test_1005k_4_no_base_date_never_reads_uncut_bars()
    test_1005b_10_none_rangeskill_difference()
    sys.exit(main())
