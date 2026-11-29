#!/usr/bin/env python3
"""Tests for benchmarks/replay_band_candidates.py (INS-IMPROVE-001 P2/P3).
Standalone, stdlib only: python3 scripts/test_replay_band_candidates.py
"""
import importlib.util
import math
import os
import random
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location(
    "replay", os.path.join(ROOT, "benchmarks",
                           "replay_band_candidates.py"))
R = importlib.util.module_from_spec(spec)
sys.modules["replay"] = R
spec.loader.exec_module(R)


def _bars(n, daily=0.01, seed=3):
    rng = random.Random(seed)
    out, c = [], 100.0
    for _ in range(n):
        o = c
        c = o * math.exp(rng.gauss(0, daily))
        hi = max(o, c) * 1.002
        lo = min(o, c) * 0.998
        out.append((o, hi, lo, c))
    return out


def test_estimators():
    s = R.sigmas(_bars(200))
    check("all candidates present",
          all(s[c] is not None for c in R.CANDIDATES), repr(s))
    check("s60 near truth", 0.006 < s["s60"] < 0.016, str(s["s60"]))
    flat = R.sigmas([(100.0, 100.0, 100.0, 100.0)] * 100)
    check("flat series has zero close vol", flat["s60"] == 0.0)
    check("short history gives None", R.sigmas(_bars(3))["s60"] is None)
    # Parkinson on a constant 1% high-low range: sqrt(ln(1.01)^2/(4 ln2))
    pk = R.sigmas([(100.0, 101.0, 100.0, 100.5)] * 80)["park60"]
    check("parkinson closed form",
          abs(pk - math.log(1.01) / math.sqrt(4 * math.log(2))) < 1e-9)


def _row(real, sigma, h="day", cut="c1"):
    return {"cell": 1, "mult": 1.0, "ticker": "T", "as_of": cut, "horizon": h,
            "real": real, "naive_half": 1.2816 * sigma * 100,
            "v2_sigma": sigma, "sig": {"s60": sigma}}


def test_fit_k():
    rng = random.Random(1)
    rows = [_row(rng.gauss(0, 2.0), 0.02, cut="c%d" % (i % 4))
            for i in range(400)]
    k = R.fit_k(rows, "s60", "day")
    # true sd 2pp = 1.0 x sigma*100, Winkler optimum near 1.28
    check("fit k near the 80% quantile", 1.0 < k < 1.6, str(k))
    check("no rows gives None", R.fit_k([], "s60", "day") is None)
    cv = R.loco_cv(rows, "s60")
    check("loco ratio near 1 or below",
          cv["day"] is not None and 0.8 < cv["day"] < 1.1, str(cv))
    check("single cutoff gives None",
          R.loco_cv([_row(1.0, 0.02)] * 5, "s60")["day"] is None)


def _res(n, sk, cov, v2, cci=None):
    return {h: {"n": n, "ch": {"range_skill": sk, "coverage": cov},
                "ch_cov_ci_cutoff": cci or [cov - 0.03, cov + 0.03],
                "v2": {"range_skill": v2}} for h in R.HORIZONS}


def test_keep_rule():
    check("insufficient", R.keep_verdict(_res(29, .2, .8, 0))[0]
          == "INSUFFICIENT")
    check("keep", R.keep_verdict(_res(30, .06, .8, .0))[0] == "KEEP")
    check("reject on skill", R.keep_verdict(_res(30, .04, .8, .0))[0]
          == "REJECT")
    check("reject on coverage", R.keep_verdict(_res(30, .1, .9, .0))[0]
          == "REJECT")
    check("point outside band but coverage CI overlaps: keep",
          R.keep_verdict(_res(30, .06, .72, .0, [.66, .80]))[0] == "KEEP")
    check("coverage CI touching 0.85 overlaps",
          R.keep_verdict(_res(30, .06, .90, .0, [.85, .95]))[0] == "KEEP")
    check("coverage CI entirely below rejects",
          R.keep_verdict(_res(30, .06, .6, .0, [.5, .7]))[0] == "REJECT")
    check("undefined coverage CI rejects",
          R.keep_verdict(_res(30, .06, .8, .0, [None, None]))[0]
          == "REJECT")
    check("coverage_ci_ok helper",
          R.coverage_ci_ok([.7, .76]) and not R.coverage_ci_ok([.86, .9])
          and not R.coverage_ci_ok(None))
    check("width cap is 0.15", R.MAX_CI_WIDTH == 0.15)
    check("CI exactly 0.15 wide that overlaps is ok",
          R.coverage_ci_ok([.66, .81]) and R.coverage_ci_ok([.70, .85]))
    check("CI wider than 0.15 cannot establish overlap, even straddling",
          not R.coverage_ci_ok([.60, .80]) and not R.coverage_ci_ok(
              [.74, .90]) and not R.coverage_ci_ok([.30, .95]))
    check("cap is absolute, no relaxation: a 0.16 CI fails at any n",
          not R.coverage_ci_ok([.65, .81]))
    check("wide CI rejects through keep_verdict at n = 30 and n = 300",
          R.keep_verdict(_res(30, .06, .8, .0, [.55, .95]))[0] == "REJECT"
          and R.keep_verdict(_res(300, .06, .8, .0, [.55, .95]))[0]
          == "REJECT")
    check("reason names the width and the cap",
          "wide" in R.coverage_ci_reason("day", [.55, .95], .8)
          and "0.15" in R.coverage_ci_reason("day", [.55, .95], .8))
    check("narrow miss keeps the overlap wording",
          "does not overlap" in R.coverage_ci_reason(
              "day", [.5, .6], .55))
    import inspect
    check("#594 verdict takes no coverage input (unchanged by the "
          "coverage rule)",
          list(inspect.signature(R.A.verdict).parameters)
          == ["n", "n_tickers", "ci_lo"])
    check("#594 DO NOT ADOPT stands: day CI lower -0.055, month -0.033",
          R.A.verdict(31, 6, -0.055) == "DO NOT ADOPT"
          and R.A.verdict(31, 6, -0.033) == "DO NOT ADOPT")
    check("reject when worse than v2",
          R.keep_verdict(_res(30, .06, .8, .08))[0] == "REJECT")


def test_risk_mult_carried():
    check("half_pct applies mult",
          abs(R.half_pct(0.02, "day", 1.0, 1.3) - 2.6) < 1e-9)
    check("default mult is 1",
          abs(R.half_pct(0.02, "day", 1.0) - 2.0) < 1e-9)
    frozen = {"candidate": "s60", "k": {"day": 1.0, "week": 1.0,
                                        "month": 1.0}}
    row = _row(2.5, 0.02)
    row["mult"] = 1.0
    plain = R.score_rows([row], frozen)[0]
    row2 = dict(row)
    row2["mult"] = 1.3
    wide = R.score_rows([row2], frozen)[0]
    check("candidate band widens with mult",
          not plain["in_ch"] and wide["in_ch"])
    check("v2 band widens with mult",
          not plain["in_v2"] or wide["in_v2"])
    check("v2 uses frozen k and mult",
          abs(R.half_pct(0.02, "day", R.ens_mod.V2_BAND_K["day"], 1.3)
              - 1.15 * 2.0 * 1.3) < 1e-9)


def test_refuses_seen_cells():
    rc = R.main(["score", "--frozen", __file__, "--captures", "/nonexistent",
                 "--min-cell", "72"])
    check("refuses cells below 73", rc == 2)


def _stubbed(score, fn):
    saved = (R.bs.score_capture, R.A._stage, R.price_reference, R._extend_realised,
             R.read_ohlc, R.sigmas, R.bs.load_json)
    R.bs.score_capture = score
    R.A._stage = lambda cap, v, tmp: tmp
    R.price_reference = lambda d: {}
    R._extend_realised = lambda staged, p: False
    try:
        return fn()
    finally:
        (R.bs.score_capture, R.A._stage, R.price_reference, R._extend_realised,
         R.read_ohlc, R.sigmas, R.bs.load_json) = saved


def test_986_1_identity_skip_gaps_kept():
    ident = ("c/2024-01-01/AAA: manifest ticker/cutoff 'BBB'/'2024-01-01' != cell path "
             "2024-01-01/AAA — skipped")
    other = "c/2024-01-01/CCC: no ensemble.json / no base — skipped"
    rows, gaps = _stubbed(lambda staged: ([], [ident, other, "index baseline note"]),
                          lambda: R.build_rows(["/cap/2024-01-01/AAA"], []))
    check("986-1: an identity-skip gap reaches the returned gaps", ident in gaps, str(gaps))
    # 986h H1 (changed): this used to assert the other rejections were dropped,
    # which encoded the bug; with no rows scored every capture-level gap stays.
    check("986h H1: with no rows scored every score_capture gap is propagated",
          other in gaps and "index baseline note" in gaps, str(gaps))
    check("986-1: an identity-skipped capture yields no rows", rows == [])


def test_986h_h1_capture_level_gaps():
    import json
    import shutil
    import tempfile
    d = tempfile.mkdtemp(prefix="h1-")
    try:
        cap = os.path.join(d, "2024-01-01", "AAA")
        os.makedirs(os.path.join(cap, "digest"))
        os.makedirs(os.path.join(cap, "collected", "pandas-ta"))
        with open(os.path.join(cap, "manifest.json"), "w") as f:
            f.write("[]")
        with open(os.path.join(cap, "realised.json"), "w") as f:
            json.dump({"ticker": "AAA", "cutoff": "2024-01-01", "sessions": []}, f)
        with open(os.path.join(cap, "digest", "ensemble.json"), "w") as f:
            json.dump({"ticker": "AAA", "date": "2024-01-01", "base_price": 100.0,
                       "base_date": "2024-01-01", "horizons": {}}, f)
        with open(os.path.join(cap, "collected", "pandas-ta", "indicators.csv"), "w") as f:
            f.write("date,open,high,low,close\n")
            for i in range(70):
                f.write("2023-%02d-%02d,100,101,99,100\n" % (1 + i // 28, 1 + i % 28))
        # real score_capture, real staging: an unreadable manifest is a gap
        saved = (R.price_reference, R._extend_realised)
        R.price_reference = lambda x: {}
        R._extend_realised = lambda staged, p: False
        try:
            rows, gaps = R.build_rows([cap], [])
        finally:
            R.price_reference, R._extend_realised = saved
        check("986h H1: a manifest.json of [] with usable OHLC gives no rows", rows == [], str(rows))
        check("986h H1: the unreadable-manifest reason is in gaps",
              any("manifest.json unreadable" in g for g in gaps), str(gaps))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # a capture that scores keeps non-removal notes out of the exclusions
    row = {"entrant": "naive-range", "status": "matured", "dividend_gap": False,
           "ticker": "AAA", "as_of": "2024-01-01", "horizon": "day",
           "realized_move_pct": 1.0, "range_high_pct": 2.0, "range_low_pct": -2.0}
    def go():
        R.read_ohlc = lambda cap, base: [(100.0, 101.0, 99.0, 100.0)] * 70
        R.sigmas = lambda bars: {"s60": 0.01}
        R.bs.load_json = lambda path: {"base_date": "2024-01-01", "risk": {}}
        return R.build_rows(["/cap/2024-01-01/AAA"], [])
    rows, gaps = _stubbed(lambda staged: ([row], ["index baseline note",
                                                   "x: no realised.json — not scored"]), go)
    check("986h H1: a scoring capture yields its row", len(rows) == 1, str(rows))
    check("986h H1: a scoring capture keeps non-removal notes out of gaps", gaps == [], str(gaps))

    # 986k k-2: a split-invalidated naive-range row is listed with its reason,
    # also when other rows of the capture scored
    bad = dict(row, status="invalid", horizon="month",
               invalid_reason="split inside the horizon (2024-01-15) - the price scale changes and the ledger has no split adjustment")
    other = dict(bad, entrant="kronos")        # another entrant's invalid row is not an exclusion here
    rows, gaps = _stubbed(lambda staged: ([row, bad, other], []), go)
    check("986k k-2: the scored row is kept", len(rows) == 1, str(rows))
    check("986k k-2: the split-invalidated naive-range row is in gaps with its reason (others scored)",
          len(gaps) == 1 and "AAA 2024-01-01 month: no matured row" in gaps[0] and "split inside the horizon" in gaps[0], str(gaps))
    rows, gaps = _stubbed(lambda staged: ([bad], []), go)
    check("986k k-2: the same when nothing else scored",
          rows == [] and len(gaps) == 1 and "split inside the horizon" in gaps[0], str((rows, gaps)))
    two = dict(bad, horizon="week")
    rows, gaps = _stubbed(lambda staged: ([row, bad, two], []), go)
    check("986k k-2: one entry per invalidated row", len(gaps) == 2, str(gaps))


def test_1004f_cutoff_date_and_build_rows():
    cd = R.cutoff_date
    check("1004f: cutoff_date keeps a real date and the first 10 characters of a timestamp",
          cd({"base_date": "2024-02-29"}) == "2024-02-29" and cd({"base_date": "2024-01-01T00:00:00"}) == "2024-01-01")
    check("1004f: cutoff_date is None for missing, empty, null, malformed, impossible dates and non-objects",
          all(cd(e) is None for e in ({}, {"base_date": ""}, {"base_date": None}, {"base_date": "garbage"},
                                      {"base_date": "2024-13-45"}, {"base_date": "2023-02-29"}, ["x"], None,
                                      {"base_date": "20240101"}, {"base_date": "2024-W01-1"})))
    row = {"entrant": "naive-range", "status": "matured", "dividend_gap": False, "ticker": "AAA",
           "as_of": "2024-01-01", "horizon": "day", "realized_move_pct": 1.0, "range_high_pct": 2.0, "range_low_pct": -2.0}
    for label, ens in (("missing", {"risk": {}}), ("unreadable", {"base_date": "2024-13-45", "risk": {}}),
                       ("non-object", ["bad"])):
        calls = []
        def go():
            R.read_ohlc = lambda cap, base: (calls.append(base), [(100.0, 101.0, 99.0, 100.0)] * 70)[1]
            R.sigmas = lambda bars: {"s60": 0.01}
            R.bs.load_json = lambda path: ens
            return R.build_rows(["/cap/2024-01-01/AAA"], [])
        rows, gaps = _stubbed(lambda staged: ([row], []), go)
        check("1004f f-3: a %s base_date never reaches read_ohlc and gives no row" % label, calls == [] and rows == [], str((calls, rows)))
        check("1004f f-3: the capture is listed with its reason (%s)" % label,
              len(gaps) == 1 and gaps[0].startswith("/cap/2024-01-01/AAA: ") and "no usable base_date" in gaps[0], str(gaps))
    calls = []
    def go_ok():
        R.read_ohlc = lambda cap, base: (calls.append(base), [(100.0, 101.0, 99.0, 100.0)] * 70)[1]
        R.sigmas = lambda bars: {"s60": 0.01}
        R.bs.load_json = lambda path: {"base_date": "2024-01-01", "risk": {}}
        return R.build_rows(["/cap/2024-01-01/AAA"], [])
    rows, gaps = _stubbed(lambda staged: ([row], []), go_ok)
    check("1004f f-3: a valid cutoff keeps scoring and reads the bounded history", len(rows) == 1 and calls == ["2024-01-01"] and gaps == [], str((rows, calls, gaps)))


if __name__ == "__main__":
    test_1004f_cutoff_date_and_build_rows()
    test_986_1_identity_skip_gaps_kept()
    test_986h_h1_capture_level_gaps()
    test_estimators()
    test_fit_k()
    test_keep_rule()
    test_risk_mult_carried()
    test_refuses_seen_cells()
    print("test_replay_band_candidates: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)
