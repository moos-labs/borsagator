#!/usr/bin/env python3
"""Tests for scripts/score_asymmetric_band_91plus.py (INS-IMPROVE-184). Stdlib only,
fixed synthetic bars and rows."""
import math
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_asymmetric_band_91plus as M  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


LN4 = 4 * math.log(2)


def bars(pattern, rng_up=0.02, rng_dn=0.04, c0=100.0):
    """pattern: list of 'u','d','f'. High/low ratio e^rng around close; up days use
    rng_up, down days rng_dn, flat days 0.01."""
    out, c = [], c0
    for ch in pattern:
        c = c * (1.01 if ch == "u" else 0.99 if ch == "d" else 1.0)
        r = {"u": rng_up, "d": rng_dn, "f": 0.01}[ch]
        out.append((c, c * math.exp(r / 2), c * math.exp(-r / 2), c))
    return out


def sig(r):
    return math.sqrt(r * r / LN4)


def _mk_nested(root, cell=91):
    """worker-runs/<date>/run-cell<N>/backtest/<cutoff>/<TICKER>: a third directory level."""
    cap = os.path.join(root, "worker-runs", "2026-02-13", "run-cell%d" % cell, "backtest", "2025-08-15", "AAA")
    os.makedirs(os.path.join(cap, "digest"))
    for n in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(cap, n), "w").write("{}")
    return cap


def test_1006p_caps_in_recursive():
    with tempfile.TemporaryDirectory() as root:
        cap = _mk_nested(root)
        got = M.caps_in([root], 91, 102, [])
        check("1006p B15: AS.caps_in finds a nested worker-runs capture", got == [cap], str(got))
        os.remove(os.path.join(cap, "realised.json"))
        rej = []
        got = M.caps_in([root], 91, 102, rej)
        check("1006p B15: an incomplete nested capture is listed in rejects", got == [] and len(rej) == 1 and "realised.json" in rej[0], str(rej))

def test_1006p_b14_base_date_is_canonical():
    caps = ["/r/cell91/2025-08-15/AAA"]
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas)
    M.R.build_rows = lambda c, r: ([{"cell": 91, "as_of": "2025-08-15", "ticker": "AAA"}], [])
    M.bs.load_json = lambda path: {"base_date": " 2025-08-15 "}
    reads = []
    M.R.read_ohlc = lambda cap, base: reads.append(base) or cap
    M.side_sigmas = lambda ohlc: ("sig",)
    try:
        _, gaps, sig = M.build(caps)
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas = saved
    check("1006p B14: a padded base_date is canonicalised (bs.ensemble_base_date), the capture is enriched, no gap",
          sig == {(91, "2025-08-15", "AAA"): ("sig",)} and reads == ["2025-08-15"] and gaps == [], str((sig, reads, gaps)))


def test_1003a_non_object_ensemble_isolated():
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc)
    caps = ["/r/a-cell91/2025-08-15/AAA", "/r/b-cell92/2025-08-15/BBB"]
    reason = "/r/a-cell91/2025-08-15/AAA: scoring failed: ensemble.json is not an object"
    # 1004l: the valid capture (BBB) produced a row; only a capture with a row has its sigma read
    M.R.build_rows = lambda cs, refs: ([{"cell": 92, "as_of": "2025-08-15", "ticker": "BBB"}], [reason])
    M.bs.load_json = lambda path: ["bad"] if "AAA" in path else {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: bars("ud" * 40)
    try:
        rows, gaps, sg = M.build(caps)
        err = None
    except Exception as e:  # noqa: BLE001
        rows, gaps, sg, err = None, None, None, e
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc = saved
    check("1003a: a non-object ensemble.json does not abort scoring", err is None, repr(err))
    check("1003a: the rejection reason is kept and the valid capture still gets side sigmas",
          gaps == [reason] and list(sg) == [(92, "2025-08-15", "BBB")], str((gaps, sg)))


def test_1004b_sigmas_keyed_by_capture_identity():
    """b-1: two selected captures share cell number 91 but differ in ticker and cutoff; each row must use
    its OWN capture's side sigmas, not the later capture's."""
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc)
    ca, cb = "/r/a-cell91/2025-08-15/AAA", "/r/b-cell91/2025-08-16/BBB"
    mk = lambda t, a: {"cell": 91, "ticker": t, "as_of": a, "horizon": "day", "real": 0.0, "mult": 1.0,
                       "v2_sigma": 0.02, "naive_half": 3.0}
    rows_in = [mk("AAA", "2025-08-15"), mk("BBB", "2025-08-16")]
    M.R.build_rows = lambda cs, refs: (rows_in, [])
    M.bs.load_json = lambda path: {"base_date": "2025-08-15" if "AAA" in path else "2025-08-16"}
    M.R.read_ohlc = lambda cap, base: bars("ud" * 40, 0.02, 0.04) if "AAA" in cap else bars("ud" * 40, 0.04, 0.08)
    try:
        rows, gaps, sg = M.build([ca, cb])
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc = saved
    check("1004b b-1: one sigma tuple per capture, both kept", len(sg) == 2 and sg[M.cap_key(ca)] != sg[M.cap_key(cb)], str(sg))
    check("1004b b-1: cap_key and row_key agree for the same capture",
          M.cap_key(ca) == M.row_key(rows_in[0]) and M.cap_key(cb) == M.row_key(rows_in[1]), str((M.cap_key(ca), M.row_key(rows_in[0]))))
    want = {("AAA", "2025-08-15", "day"), ("BBB", "2025-08-16", "day")}
    pairs, dropped = M.asym_pairs(rows, want, sg)
    by = {p["ticker"]: p for p in pairs}
    ka = M.ens_mod.V2_BAND_K["day"]
    check("1004b b-1: each row's bands use its own capture's sigmas (the later capture does not overwrite)",
          len(pairs) == 2 and dropped == []
          and abs(by["AAA"]["half_up"] - M.R.half_pct(sg[M.cap_key(ca)][1], "day", ka, 1.0)) < 1e-12
          and abs(by["BBB"]["half_up"] - M.R.half_pct(sg[M.cap_key(cb)][1], "day", ka, 1.0)) < 1e-12
          and by["AAA"]["half_up"] != by["BBB"]["half_up"], str(pairs))


def test_1004f_unusable_base_date_no_side_sigma():
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc)
    caps = ["/r/a-cell91/2025-08-15/AAA", "/r/b-cell92/2025-08-15/BBB", "/r/c-cell93/2025-08-15/CCC"]
    ens = {"AAA": {"date": "2025-08-15"}, "BBB": {"base_date": "not-a-date"}, "CCC": {"base_date": "2025-08-15"}}
    reads = []
    listed = "/r/c-cell93/2025-08-15/CCC: ensemble.json has no usable base_date (None), no pre-cutoff OHLC history"
    crow = {"cell": 93, "as_of": "2025-08-15", "ticker": "CCC"}   # 1004l: CCC produced a row
    M.R.build_rows = lambda cs, refs: ([crow], [])
    M.bs.load_json = lambda path: ens[os.path.basename(path.split("/digest")[0])]
    M.R.read_ohlc = lambda cap, base: (reads.append((os.path.basename(cap), base)), bars("ud" * 40))[1]
    try:
        rows, gaps, sg = M.build(caps)
        M.R.build_rows = lambda cs, refs: ([], [caps[0] + ": already listed upstream"])
        rows2, gaps2, sg2 = M.build(caps[:1])
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc = saved
    check("1004f f-1: only the capture with a usable base_date is read, with that bound", reads == [("CCC", "2025-08-15")], str(reads))
    check("1004f f-1: unusable base_dates leave no side sigma; the valid capture keeps its sigma",
          list(sg) == [M.cap_key(caps[2])], str(list(sg)))
    check("1004n: build adds no gap for captures build_rows rejected (the reason stays upstream)", gaps == [], str(gaps))
    check("1004f f-1: a capture already listed by build_rows is not listed twice", gaps2 == [caps[0] + ": already listed upstream"] and sg2 == {}, str((gaps2, sg2)))


def test_1006_round2_late_base_bounded_at_asof():
    """cubic P1: a capture whose ensemble base_date is LATER than its as-of directory reads the side sigmas
    bounded at the as-of date, like the location mean (1006s F7); an earlier base_date still wins."""
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc)
    caps = ["/r/a-cell91/2025-08-15/LATE", "/r/b-cell92/2025-08-15/EARLY", "/r/c-cell93/baddir/ODD"]
    base = {"LATE": "2025-09-30", "EARLY": "2025-08-01", "ODD": "2025-08-10"}
    reads = {}
    M.R.build_rows = lambda cs, refs: ([{"cell": 91, "as_of": "2025-08-15", "ticker": "LATE"},
                                        {"cell": 92, "as_of": "2025-08-15", "ticker": "EARLY"},
                                        {"cell": 93, "as_of": "baddir", "ticker": "ODD"}], [])
    M.bs.load_json = lambda path: {"base_date": base[os.path.basename(path.split("/digest")[0])]}
    M.R.read_ohlc = lambda cap, b: (reads.__setitem__(os.path.basename(cap), b), bars("ud" * 40))[1]
    try:
        M.build(caps)
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc = saved
    check("1006 r2: a base_date after the as-of date is bounded at the as-of date", reads.get("LATE") == "2025-08-15", str(reads))
    check("1006 r2: an earlier base_date is kept", reads.get("EARLY") == "2025-08-01", str(reads))
    check("1006 r2: an unparseable as-of directory falls back to base_date", reads.get("ODD") == "2025-08-10", str(reads))


def test_1004l_rejected_capture_not_read():
    """R244-1: a capture R.build_rows rejected (no row) never reaches read_ohlc, even with a usable cutoff;
    a capture with a row is read and keeps its sigma."""
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc)
    caps = ["/r/a-cell91/2025-08-15/AAA", "/r/b-cell92/2025-08-15/BBB"]
    reads = []
    M.R.build_rows = lambda cs, refs: ([{"cell": 92, "as_of": "2025-08-15", "ticker": "BBB"}],
                                       [caps[0] + ": no realised"])
    M.bs.load_json = lambda path: {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: (reads.append(os.path.basename(cap)), bars("ud" * 40))[1]
    try:
        rows, gaps, sg = M.build(caps)
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc = saved
    check("1004l R244-1: only the capture with a row is read", reads == ["BBB"], str(reads))
    check("1004l R244-1: the rejected capture has no sigma entry, the other keeps its own",
          list(sg) == [M.cap_key(caps[1])], str(list(sg)))
    check("1004l R244-1: build adds no gap line for the rejected capture (reason stays upstream)",
          gaps == [caps[0] + ": no realised"], str(gaps))


def test_1004n_no_base_date_listed_once():
    """A capture with no usable base_date is rejected by build_rows, whose reason is keyed by the staged
    temp path (not the capture path); EXCLUSIONS must list it exactly once."""
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc)
    caps = ["/r/a-cell91/2025-08-15/AAA"]
    staged = "/tmp/stage-xyz/AAA"
    up = staged + ": ensemble.json has no usable base_date (None), no pre-cutoff OHLC history"
    M.R.build_rows = lambda cs, refs: ([], [up])
    M.bs.load_json = lambda path: {"date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: bars("ud" * 40)
    try:
        rows, gaps, sg = M.build(caps)
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc = saved
    _rep, excl = M.split_gaps(gaps)   # #1006 text-based split_gaps
    check("1004n: the capture with no usable base_date appears once in EXCLUSIONS", len(excl) == 1 and excl == [up], str(excl))
    check("1004n: no side sigma for it", sg == {}, str(sg))


def test_1004_overlapping_roots_reject_once():
    """An incomplete capture reached through overlapping --captures roots is rejected once, not once per walk visit."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        bad = os.path.join(d, "a-cell92", "2025-08-15", "BBB")
        os.makedirs(os.path.join(bad, "digest"))
        for f in ("realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(bad, f), "w").write("{}")
        rej = []
        M.A.find_captures([d, d, os.path.join(d, "a-cell92")], 91, 102, rej)
        check("1004: overlapping roots list the incomplete capture once", len(rej) == 1 and "missing manifest.json" in rej[0], str(rej))


def main():
    test_1006p_b14_base_date_is_canonical()

    test_1006p_caps_in_recursive()
    rep, exc = M.split_gaps(["a: realised window rebuilt (x)", "b: no price file"])
    check("1006b-4: rebuilt-window notices are repairs and kept out of exclusions",
          rep == ["a: realised window rebuilt (x)"] and exc == ["b: no price file"], str((rep, exc)))
    # 1 warm-up bar then 60 window bars: 30 up (range .02), 30 down (range .04)
    pat = ["u"] + ["u", "d"] * 30
    s = M.side_sigmas(bars(pat))
    check("window uses last 60", s is not None and s[3] + s[4] == 60, str(s))
    check("up/down day counts", (s[3], s[4]) == (30, 30), str(s))
    check("sigma_up from up-day ranges", abs(s[1] - sig(0.02)) < 1e-9, str(s))
    check("sigma_down from down-day ranges", abs(s[2] - sig(0.04)) < 1e-9, str(s))
    check("sigma_all is the symmetric 60-bar Parkinson",
          abs(s[0] - math.sqrt((sig(0.02) ** 2 + sig(0.04) ** 2) / 2)) < 1e-9)
    check("no fallback with 30/30", s[5] == [])
    # fewer than 10 up days -> up leg uses symmetric sigma, down leg own
    pat2 = ["u"] * 9 + ["d"] * 51
    s2 = M.side_sigmas(bars(["d"] + pat2))
    check("9 up days falls back for up leg", s2[5] == ["up"] and abs(s2[1] - s2[0]) < 1e-12, str(s2))
    check("down leg keeps its own sigma", abs(s2[2] - sig(0.04)) < 1e-9 and s2[2] != s2[0])
    s2b = M.side_sigmas(bars(["u"] + ["u"] * 51 + ["d"] * 9))
    check("9 down days falls back for down leg only", s2b[5] == ["down"] and abs(s2b[2] - s2b[0]) < 1e-12
          and abs(s2b[1] - sig(0.02)) < 1e-9 and s2b[1] != s2b[0], str(s2b))
    pat3 = ["u"] * 10 + ["d"] * 50
    s3 = M.side_sigmas(bars(["d"] + pat3))
    check("exactly 10 up days does not fall back", s3[5] == [] and s3[3] == 10, str(s3))
    pat4 = ["f"] * 55 + ["u", "d", "u", "d", "u"]
    s4 = M.side_sigmas(bars(["f"] + pat4))
    check("flat days belong to neither side and both legs fall back",
          s4[5] == ["up", "down"] and s4[3] == 3 and s4[4] == 2, str(s4))
    check("fewer than 60 valid bars gives None", M.side_sigmas(bars(["u"] * 59)) is None)
    check("invalid bars are dropped before windowing",
          M.side_sigmas(bars(pat) + [(0.0, 1.0, 1.0, 1.0)])[3] == 30)
    # first window bar direction comes from the bar before the window
    s5 = M.side_sigmas(bars(["u"] + ["d"] * 60))
    check("prior bar supplies first direction (60 down days)", s5[4] == 60, str(s5))
    s6 = M.side_sigmas(bars(["d"] * 60))
    check("no prior bar: first window bar has no direction", s6[3] + s6[4] == 59, str(s6))
    # pairs
    sg = {(1, "2025-08-15", "AAA"): (0.02, 0.03, 0.01, 30, 30, [])}
    row = lambda real, h="day": {"cell": 1, "ticker": "AAA", "as_of": "2025-08-15", "horizon": h,
                                 "real": real, "mult": 1.0, "v2_sigma": 0.02, "naive_half": 3.0}
    want = {("AAA", "2025-08-15", h) for h in ("day", "week", "month")}
    p, d = M.asym_pairs([row(0.0)], want, sg)
    up, dn = 1.15 * 0.03 * 100, 1.15 * 0.01 * 100
    check("upper half = k sigma_up", abs(p[0]["half_up"] - up) < 1e-9, str(p))
    check("lower half = k sigma_down", abs(p[0]["half_down"] - dn) < 1e-9)
    check("weekly sqrt(5) and k 1.28", abs(M.asym_pairs([row(0, "week")], want, sg)[0][0]["half_up"]
                                           - 1.28 * 0.03 * math.sqrt(5) * 100) < 1e-9)
    check("monthly sqrt(21) and k 1.20", abs(M.asym_pairs([row(0, "month")], want, sg)[0][0]["half_down"]
                                             - 1.20 * 0.01 * math.sqrt(21) * 100) < 1e-9)
    ps = [M.asym_pairs([row(x)], want, sg)[0][0] for x in (3.0, 3.5, -1.1, -1.2, -0.5)]
    pe = M.asym_pairs([row(1.15 * 0.03 * 100)], want, sg)[0][0]
    pl = M.asym_pairs([row(-1.15 * 0.01 * 100)], want, sg)[0][0]
    check("a move exactly on the upper edge is inside", pe["above"] is False and pe["in_ch"] is True, str(pe))
    check("a move exactly on the lower edge is inside", pl["below"] is False and pl["in_ch"] is True, str(pl))
    check("above only beyond upper", [q["above"] for q in ps] == [False, True, False, False, False],
          str([q["above"] for q in ps]))
    check("below only beyond lower", [q["below"] for q in ps] == [False, False, False, True, False])
    check("in_ch is the asymmetric interval", [q["in_ch"] for q in ps] == [True, False, True, False, True])
    check("winkler uses asymmetric edges", abs(ps[2]["is_ch"] - (up + dn)) < 1e-9
          and ps[3]["is_ch"] > up + dn)
    check("v2 column uses v2_sigma", abs(ps[0]["half_v2"] - 1.15 * 0.02 * 100) < 1e-9)
    check("above_v2/below_v2 are symmetric v2 tests", ps[1]["above_v2"] and ps[3]["below_v2"] is False)
    for bad in (float("nan"), float("inf"), float("-inf"), None, True, "1.0"):
        pb, db = M.asym_pairs([row(bad)], want, sg)
        check("1006n G2: realised move %r is dropped with a reason, not scored" % (bad,),
              pb == [] and len(db) == 1 and "non-finite realised move" in db[0] and "AAA 2025-08-15 day" in db[0], str(db))
    check("1006n G2: a finite zero move is still scored", len(M.asym_pairs([row(0.0)], want, sg)[0]) == 1)
    p, d = M.asym_pairs([row(0.0)], want, {1: None})
    check("under 60 bars row listed", p == [] and "valid bars" in d[0])
    p, d = M.asym_pairs([dict(row(0.0), v2_sigma=0)], want, sg)
    check("zero v2_sigma listed", p == [] and "v2_sigma" in d[0])
    p, d = M.asym_pairs([dict(row(0.0), ticker="ZZZ")], want, sg)
    check("outside row set listed", p == [] and "outside" in d[0])
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    # 1006a F4: a cell-103 rerun of the same (cutoff, ticker) must not hide the cell-95 capture
    with tempfile.TemporaryDirectory() as root:
        def cap(run, cutoff, tk):
            dd = os.path.join(root, "2026-01-01", run, cutoff, tk)
            os.makedirs(os.path.join(dd, "digest"))
            for f in ("manifest.json", "realised.json"):
                open(os.path.join(dd, f), "w").write("{}")
            open(os.path.join(dd, "digest", "ensemble.json"), "w").write("{}")
            return dd
        c95 = cap("x-cell95", "2025-01-01", "A")
        c103 = cap("x-cell103", "2025-01-01", "A")
        got = M.caps_in([root], 91, 102)
        check("1006a F4: the cell-95 capture survives a lexically later cell-103 rerun", got == [c95], str(got))
        check("1006a F4: cell 103 is outside 91-102 and never returned", c103 not in got)
    test_1003a_non_object_ensemble_isolated()
    test_1004b_sigmas_keyed_by_capture_identity()
    test_1004f_unusable_base_date_no_side_sigma()
    test_1006_round2_late_base_bounded_at_asof()
    test_1004l_rejected_capture_not_read()
    test_1004n_no_base_date_listed_once()
    test_1004_overlapping_roots_reject_once()
    print("test_score_asymmetric_band_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1006c_c5_build_keyed_by_capture_and_accepted_only():
    caps = ["/r/cell91/2025-08-15/AAA", "/r/cell91/2025-08-22/BBB", "/r/cell91/2025-08-29/BAD"]
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas)
    M.R.build_rows = lambda c, r: ([{"cell": 91, "as_of": "2025-08-15", "ticker": "AAA"},
                                    {"cell": 91, "as_of": "2025-08-22", "ticker": "BBB"}], ["BAD: scoring failed: x"])
    M.bs.load_json = lambda path: [1] if "BAD" in path else {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: cap
    M.side_sigmas = lambda ohlc: ("sig-" + ohlc.rsplit("/", 1)[-1],)
    try:
        _, _, sig = M.build(caps)
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas = saved
    ok = sig == {(91, "2025-08-15", "AAA"): ("sig-AAA",), (91, "2025-08-22", "BBB"): ("sig-BBB",)}
    print(("ok" if ok else "FAIL") + ": 1006c c-5: sigmas keyed by capture; a rejected capture is not enriched", "" if ok else sig)
    assert ok


if __name__ == "__main__":
    test_1006c_c5_build_keyed_by_capture_and_accepted_only()
    sys.exit(main())
