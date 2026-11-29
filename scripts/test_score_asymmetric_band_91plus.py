#!/usr/bin/env python3
"""Tests for scripts/score_asymmetric_band_91plus.py (INS-IMPROVE-184). Stdlib only,
fixed synthetic bars and rows."""
import math
import os
import sys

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


def test_1005g_3_repairs_reported_apart():
    import io, contextlib
    saved = (M.A.find_captures, M.build, M.asym_pairs, M.S.evaluate)
    M.A.find_captures = lambda *a, **k: []
    M.build = lambda caps: ([], ["x: realised window rebuilt (n)", "y: no price file"], {})
    M.asym_pairs = lambda rows, want, sig: ([], ["excluded row z: missing or zero v2_sigma"])
    def stop(*a, **k):
        raise StopIteration
    M.S.evaluate = stop
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                M.main(["--captures", "x"])
            except StopIteration:
                pass
    finally:
        M.A.find_captures, M.build, M.asym_pairs, M.S.evaluate = saved
    out = buf.getvalue()
    ok = ("exclusions=2" in out and "REPAIRS" in out and "repaired: x: realised window rebuilt (n)" in out
          and "excluded: x: realised window rebuilt" not in out and "excluded: y: no price file" in out)
    check("1005g g-3: a rebuilt-window gap is a repair, not an exclusion", ok, "" if ok else out[-600:])   # 1005i i-5: a failure fails the command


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
        saved = (M.build, M.asym_pairs, M.S.evaluate)
        M.build = lambda caps: ([], [], {})
        M.asym_pairs = lambda rows, want, sig: ([], [])
        M.S.evaluate = stop
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                try:
                    M.main(["--captures", root])
                except _Stop:
                    pass
        finally:
            M.build, M.asym_pairs, M.S.evaluate = saved
        out = buf.getvalue()
    check("1005v v-1: an incomplete in-range capture appears in the exclusion report with its reason",
          "excluded: incomplete capture %s: missing realised.json" % bad in out, out[-700:])
    check("1005v v-1: it is counted in exclusions and the complete capture is the one scored",
          "captures=1 " in out and "exclusions=1" in out, out[-700:])
    check("1005v v-1: an out-of-range incomplete capture is not listed", far not in out, out[-700:])


def main():
    test_1005v_v1_incomplete_capture_listed()
    test_1005g_3_repairs_reported_apart()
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
    p, d = M.asym_pairs([row(0.0)], want, {(1, "2025-08-15", "AAA"): None})
    check("under 60 bars row listed", p == [] and "valid bars" in d[0])
    p, d = M.asym_pairs([dict(row(0.0), v2_sigma=0)], want, sg)
    check("zero v2_sigma listed", p == [] and "v2_sigma" in d[0])
    p, d = M.asym_pairs([dict(row(0.0), ticker="ZZZ")], want, sg)
    check("outside row set listed", p == [] and "outside" in d[0])
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    print("test_score_asymmetric_band_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1005e_5_sig_keyed_by_capture():
    caps = ["/r/cell91/2025-08-15/AAA", "/r/cell91/2025-08-22/BBB"]    # one cell number, two captures
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas)
    M.R.build_rows = lambda c, r: ([{"cell": 91, "as_of": "2025-08-15", "ticker": "AAA"},
                                    {"cell": 91, "as_of": "2025-08-22", "ticker": "BBB"}], [])   # 1005m: the accepted captures
    M.bs.load_json = lambda path: {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: cap
    M.side_sigmas = lambda ohlc: ("sig-" + ohlc.rsplit("/", 1)[-1],)
    try:
        _, _, sig = M.build(caps)
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas = saved
    ok = sig == {(91, "2025-08-15", "AAA"): ("sig-AAA",), (91, "2025-08-22", "BBB"): ("sig-BBB",)}
    print(("ok" if ok else "FAIL") + ": 1005e e-5: both captures of a shared cell keep their own side sigmas", "" if ok else sig)
    assert ok


def test_1005m_m1_rejected_capture_not_enriched():
    caps = ["/r/cell91/2025-08-15/AAA", "/r/cell91/2025-08-22/BAD"]
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas)
    M.R.build_rows = lambda c, r: ([{"cell": 91, "as_of": "2025-08-15", "ticker": "AAA"}], ["BAD: scoring failed: x"])
    M.bs.load_json = lambda path: [1] if "BAD" in path else {"base_date": "2025-08-15"}
    M.R.read_ohlc = lambda cap, base: cap
    M.side_sigmas = lambda ohlc: ("sig-" + ohlc.rsplit("/", 1)[-1],)
    try:
        rows, gaps, sig = M.build(caps)
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas = saved
    ok = sig == {(91, "2025-08-15", "AAA"): ("sig-AAA",)} and gaps == ["BAD: scoring failed: x"]
    print(("ok" if ok else "FAIL") + ": 1005m m-1: a rejected capture is not reloaded, its sibling keeps its sigmas", "" if ok else (sig, gaps))
    assert ok


def test_1005n_n2_n4_base_date_rejected():
    caps = ["/r/cell91/2025-08-15/AAA"]
    saved = (M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas)
    seen = []
    M.R.build_rows = lambda c, r: ([{"cell": 91, "as_of": "2025-08-15", "ticker": "AAA"}], [])
    M.R.read_ohlc = lambda cap, base: seen.append(base) or cap
    M.side_sigmas = lambda ohlc: ("sig",)
    ok = True
    try:
        for ens in ({}, {"base_date": ""}, [1]):
            M.bs.load_json = lambda path, e=ens: e
            del seen[:]
            _, gaps, sig = M.build(caps)
            ok = ok and sig == {} and seen == [] and len(gaps) == 1 and "base_date" in gaps[0]
        M.bs.load_json = lambda path: {"base_date": "2025-08-15"}
        _, gaps, sig = M.build(caps)
        ok = ok and len(sig) == 1 and seen[-1] == "2025-08-15"
    finally:
        M.R.build_rows, M.bs.load_json, M.R.read_ohlc, M.side_sigmas = saved
    print(("ok" if ok else "FAIL") + ": 1005n n-2/n-4: no base_date or non-object ensemble -> no sigma, no uncut read, listed")
    assert ok


if __name__ == "__main__":
    test_1005n_n2_n4_base_date_rejected()
    test_1005e_5_sig_keyed_by_capture()
    test_1005m_m1_rejected_capture_not_enriched()
    sys.exit(main())
