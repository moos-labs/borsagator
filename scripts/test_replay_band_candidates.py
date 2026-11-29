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


def test_1006e_e1_non_object_ensemble_is_missing():
    """e-1: a list-valued ensemble.json must not raise AttributeError in build_rows."""
    import json
    import tempfile
    d = tempfile.mkdtemp()
    cap = os.path.join(d, "2025-08-15", "AAA")
    os.makedirs(os.path.join(cap, "digest"))
    json.dump({"ticker": "AAA", "cutoff": "2025-08-15"}, open(os.path.join(cap, "manifest.json"), "w"))
    saved = (R.A._stage, R.bs.score_capture, R.price_reference, R.read_ohlc, R._extend_realised)
    seen = []
    R.A._stage = lambda cap_, v, tmp: cap_
    R.price_reference = lambda refs: {}
    R._extend_realised = lambda s_, p_: False
    R.bs.score_capture = lambda s_: ([{"entrant": "naive-range", "status": "matured", "ticker": "AAA", "as_of": "2025-08-15",
                                       "horizon": "day", "realized_move_pct": 1.0, "range_high_pct": 2.0, "range_low_pct": -2.0}], [])
    R.read_ohlc = lambda cap_, base: seen.append(base) or [(10.0, 11.0, 9.0, 10.0)] * 70
    try:
        for name, payload in (("list", [1, 2]), ("string", "x"), ("number", 5), ("null", None)):
            json.dump(payload, open(os.path.join(cap, "digest", "ensemble.json"), "w"))
            err = None
            try:
                rows, gaps = R.build_rows([cap], [cap])
            except AttributeError as e:
                rows, gaps, err = None, None, e
            check("e-1: a %s ensemble.json raises nothing in build_rows (treated as missing)" % name, err is None, str(err))
        # the same fixture with an object ensemble still reads the OHLC cut at its base_date
        json.dump({"sigma60_daily": 0.02, "base_date": "2025-08-15"}, open(os.path.join(cap, "digest", "ensemble.json"), "w"))
        del seen[:]
        R.build_rows([cap], [cap])
        check("e-1: an object ensemble is unchanged (cut at its base_date)", seen == ["2025-08-15"], str(seen))
    finally:
        R.A._stage, R.bs.score_capture, R.price_reference, R.read_ohlc, R._extend_realised = saved


def test_1006m_m6_empty_cutoff_reads_no_bars():
    import tempfile
    cap = tempfile.mkdtemp()
    os.makedirs(os.path.join(cap, "collected", "pandas-ta"))
    lines = ["Date,Open,High,Low,Close"]
    for i in range(70):
        lines.append("2025-%02d-%02d,10,11,9,10" % (1 + i // 28, 1 + i % 28))
    lines.append("2025-09-01,10,12,9,11")           # after the cutoff used below
    with open(os.path.join(cap, "collected", "pandas-ta", "indicators.csv"), "w") as f:
        f.write("\n".join(lines) + "\n")
    check("m-6: an empty cutoff returns no bars", R.read_ohlc(cap, "") == [] and R.read_ohlc(cap, None) == [])
    check("m-6: no bars give no s60 (the capture becomes a gap, not a row)", R.sigmas(R.read_ohlc(cap, "")).get("s60") is None)
    bars = R.read_ohlc(cap, "2025-08-31")
    check("m-6: a real cutoff still reads the bars on or before it (70, not the 71st)", len(bars) == 70, str(len(bars)))
    check("m-6: the cutoff is inclusive of the cutoff day", len(R.read_ohlc(cap, "2025-09-01")) == 71)


if __name__ == "__main__":
    test_1006e_e1_non_object_ensemble_is_missing()
    test_estimators()
    test_fit_k()
    test_keep_rule()
    test_risk_mult_carried()
    test_refuses_seen_cells()
    test_1006m_m6_empty_cutoff_reads_no_bars()
    print("test_replay_band_candidates: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)
