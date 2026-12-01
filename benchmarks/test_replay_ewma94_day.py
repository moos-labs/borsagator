#!/usr/bin/env python3
"""Tests for benchmarks/replay_ewma94_day.py (INS-IMPROVE-168). Standalone,
stdlib only, fixed synthetic inputs. __main__ guard deliberate."""
import contextlib
import importlib.util
import io
import math
import os
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


spec = importlib.util.spec_from_file_location(
    "e94", os.path.join(HERE, "replay_ewma94_day.py"))
E = importlib.util.module_from_spec(spec)
sys.modules["e94"] = E
spec.loader.exec_module(E)
R, A, ens_mod = E.R, E.A, E.ens_mod

K = ens_mod.V2_BAND_K["day"]


def row(ticker, as_of, real, ewma, v2s, naive=2.0, mult=1.0, h="day", cell=91):
    return {"cell": cell, "ticker": ticker, "as_of": as_of, "horizon": h,
            "real": real, "naive_half": naive, "mult": mult,
            "v2_sigma": v2s, "sig": {"ewma94": ewma}}


def test_band_arithmetic():
    # ewma 0.01, mult 1.5: half = 1.15 * 0.01 * 1 * 1.5 * 100 = 1.725
    ch_half = K * 0.01 * 1.5 * 100
    v2_half = K * 0.02 * 1.5 * 100
    pairs, ex, other = E.score_rows([row("A", "d1", 1.7, 0.01, 0.02, mult=1.5)])
    p = pairs[0]
    check("challenger half uses ewma sigma x k x RISK_MULT", p["in_ch"] is (1.7 <= ch_half) and p["in_ch"] is True)
    check("challenger band excludes a move just above its half", E.score_rows([row("A", "d1", ch_half + 0.01, 0.01, 0.02, mult=1.5)])[0][0]["in_ch"] is False)
    check("v2 band uses v2 sigma with the same RISK_MULT", E.score_rows([row("A", "d1", v2_half - 0.01, 0.01, 0.02, mult=1.5)])[0][0]["in_v2"] is True
          and E.score_rows([row("A", "d1", v2_half + 0.01, 0.01, 0.02, mult=1.5)])[0][0]["in_v2"] is False)
    check("same row, different mult: only the scale differs", E.score_rows([row("A", "d1", 1.7, 0.01, 0.02, mult=1.0)])[0][0]["in_ch"] is False)
    check("naive coverage uses the row naive half", E.score_rows([row("A", "d1", 2.0, 0.01, 0.02, naive=2.0)])[0][0]["in_naive"] is True
          and E.score_rows([row("A", "d1", 2.01, 0.01, 0.02, naive=2.0)])[0][0]["in_naive"] is False)
    check("IS columns present for naive, v2 and challenger", all(k in p for k in ("is_naive", "is_v2", "is_ch")))


def test_exclusions():
    rows = [row("A", "d1", 1.0, 0.01, 0.02), row("B", "d1", 1.0, None, 0.02),
            row("C", "d2", 1.0, 0.01, None), row("D", "d2", 1.0, 0.01, 0.02, h="week"),
            row("E", "d3", 1.0, 0.0, 0.02)]
    pairs, ex, other = E.score_rows(rows)
    check("only usable day rows are scored", [p["ticker"] for p in pairs] == ["A"], str(pairs))
    check("every excluded day row is listed with its reason",
          [(e["ticker"], e["reason"].split(" (")[0]) for e in ex] ==
          [("B", "no usable ewma94 sigma"), ("C", "no usable v2 sigma"), ("E", "no usable ewma94 sigma")], str(ex))
    check("other-horizon rows are counted, not listed", other == 1)
    pairs2, ex2, _ = E.score_rows([row("X", "d", 1.0, 0.01, 0.02, h="month")])
    check("a month row never reaches the pairs", pairs2 == [] and ex2 == [])


def test_conditions():
    base = {"ch_ci_cutoff": [0.01, 0.05], "ch_cov_ci_cutoff": [0.70, 0.80], "cutoffs": 10}
    c = E.conditions(base)
    check("all three conditions true", c == {"skill_ci_lower_gt_0": True, "coverage_ci_overlaps_0.75_0.85": True, "clusters_ge_10": True}, str(c))
    check("lower bound exactly 0 is not > 0", E.conditions(dict(base, ch_ci_cutoff=[0.0, 0.05]))["skill_ci_lower_gt_0"] is False)
    check("undefined lower bound is None", E.conditions(dict(base, ch_ci_cutoff=[None, None]))["skill_ci_lower_gt_0"] is None)
    check("coverage CI entirely below 0.75 does not overlap", E.conditions(dict(base, ch_cov_ci_cutoff=[0.60, 0.74]))["coverage_ci_overlaps_0.75_0.85"] is False)
    check("coverage CI entirely above 0.85 does not overlap", E.conditions(dict(base, ch_cov_ci_cutoff=[0.86, 0.95]))["coverage_ci_overlaps_0.75_0.85"] is False)
    check("coverage CI touching 0.85 overlaps", E.conditions(dict(base, ch_cov_ci_cutoff=[0.85, 0.95]))["coverage_ci_overlaps_0.75_0.85"] is True)
    check("994c: a wide CI [0.65, 0.95] that contains the band overlaps (no inherited width cap)",
          E.conditions(dict(base, ch_cov_ci_cutoff=[0.65, 0.95]))["coverage_ci_overlaps_0.75_0.85"] is True)
    check("994c: a CI with a None bound is not an overlap",
          E.conditions(dict(base, ch_cov_ci_cutoff=[None, 0.8]))["coverage_ci_overlaps_0.75_0.85"] is False)
    check("9 clusters is below the minimum", E.conditions(dict(base, cutoffs=9))["clusters_ge_10"] is False)


def _fake_rows(n_clusters, per=2):
    rows = []
    for i in range(n_clusters):
        for j in range(per):
            rows.append(row("T%d" % j, "2026-01-%02d" % (i + 1), 0.5 + 0.1 * ((i + j) % 5), 0.012, 0.011))
    return rows


def _run_with(rows, descriptive, reps=200):
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None, excluded=None, dropped=None, sigma_cut=None: (rows, ["capX: no usable pre-cutoff OHLC history"])
    with tempfile.TemporaryDirectory() as d:
        for n in (91, 92):
            p = os.path.join(d, "x-cell%d" % n, "2026-01-05", "T%d" % n)
            os.makedirs(os.path.join(p, "digest"))
            for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
                open(os.path.join(p, f), "w").write("{}")
        try:
            c, ex, other, res, cond, info = E.run([d], "cells", 91 if not descriptive else 91, 92 if descriptive else None, descriptive, reps, A.DEFAULT_SEED)
        finally:
            R.build_rows = orig
        return c, ex, other, res, cond, info


def test_cluster_gate():
    c, ex, other, res, cond, info = _run_with(_fake_rows(9), False)
    out = E.render("cells", False, info, c, ex, other, res, cond)
    check("9 clusters: no statistics computed", res is None and cond is None)
    check("9 clusters: output has counts and the reason only", "STATISTICS: not printed, 9 cutoff clusters < 10" in out
          and "coverage" not in out.split("STATISTICS")[1] and "RangeSkill" not in out)
    c, ex, other, res, cond, info = _run_with(_fake_rows(10), False)
    out = E.render("cells", False, info, c, ex, other, res, cond)
    check("10 clusters: statistics and conditions are computed", res is not None and cond is not None and cond["clusters_ge_10"] is True)
    check("10 clusters: 5000-rep default is the module default", A.DEFAULT_REPS == 5000 and A.DEFAULT_SEED == 20261125)
    c, ex, other, res, cond, info = _run_with(_fake_rows(3), True)
    out = E.render("cells", True, info, c, ex, other, res, cond)
    check("descriptive: statistics printed with 3 clusters, no conditions line", res is not None and cond is None and "CONDITIONS" not in out)


def test_output_order_and_words():
    rows = _fake_rows(10) + [row("Z", "2026-02-01", 1.0, None, 0.01)]
    c, ex, other, res, cond, info = _run_with(rows, False)
    out = E.render("cells", False, info, c, ex, other, res, cond)
    check("COUNTS section precedes STATISTICS", out.index("COUNTS") < out.index("STATISTICS"))
    check("excluded row and capture gap are listed", "excluded row: Z 2026-02-01" in out and "capture gap: capX: no usable pre-cutoff OHLC history" in out)
    check("captures counted from the selection", "captures found 2, kept 2" in out, out[:300])
    check("no verdict word in output", not re.search(r"\b(keep|reject|pass|insufficient|adopt|verdict)\w*\b", out, re.I), out)


def test_capture_selection_and_guards():
    with tempfile.TemporaryDirectory() as d:
        for name in ("x-cell47", "x-cell48", "x-cell90", "x-cell91", "x-nocell"):
            p = os.path.join(d, name, "2026-01-05", "T" + name[-2:])   # distinct (cutoff, ticker) keys: find_captures dedups on them
            os.makedirs(os.path.join(p, "digest"))
            for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
                open(os.path.join(p, f), "w").write("{}")
        kept, excl = E.select_captures([d], 48, 90)
        cells = sorted(A.cell_number(k) for k in kept)
        check("cell filter keeps 48..90 only", cells == [48, 90], str(cells))
        check("excluded captures carry reasons", sorted(w.split(" ")[0] + w.split(" ")[1] for _, w in excl) == sorted(["cell47", "cell91", "unnumbered" + "capture"]), str(excl))
        kept2, _ = E.select_captures([d], 91)
        check("clean selection keeps 91+", [A.cell_number(k) for k in kept2] == [91])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc1 = E.main(["score", "--captures", d, "--min-cell", "48"])
            rc2 = E.main(["score", "--captures", d, "--descriptive", "--max-cell", "91"])
            rc3 = E.main(["score", "--captures", d, "--descriptive", "--source", "ledger"])
        check("scoring below cell 91 refused", rc1 == 2)
        check("descriptive above cell 90 refused", rc2 == 2)
        check("descriptive on the ledger source refused", rc3 == 2)
        # the refusals read nothing: build_rows must not have been called
        orig, called = R.build_rows, []
        R.build_rows = lambda *a, **k: called.append(a) or ([], [])
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                E.main(["score", "--captures", d, "--min-cell", "48"])
        finally:
            R.build_rows = orig
        check("a refused run loads no capture", called == [])
        R.build_rows = lambda *a, **k: ([], [])
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                r90 = E.main(["score", "--captures", d, "--min-cell", "90"])
                r91 = E.main(["score", "--captures", d, "--min-cell", "91"])
        finally:
            R.build_rows = orig
        check("boundary: --min-cell 90 refused, 91 accepted", r90 == 2 and r91 == 0, str((r90, r91)))


def _mk_capture(d, root, cell, cutoff, ticker):
    p = os.path.join(d, root + "-cell%d" % cell, cutoff, ticker)
    os.makedirs(os.path.join(p, "digest"))
    for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(p, f), "w").write("{}")
    return p


def test_995a_bounds_before_dedup():
    """995a: an out-of-range rerun of the same (cutoff, ticker) must not displace the in-range
    capture. Paths sort so the OUT-of-range one is lexically later (it would win the dedup)."""
    with tempfile.TemporaryDirectory() as d:
        p91 = _mk_capture(d, "a", 91, "2026-01-05", "AAA")
        p90 = _mk_capture(d, "z", 90, "2026-01-05", "AAA")
        kept, excl = E.select_captures([d], 91)
        check("min-cell: the cell91 capture is kept though the cell90 path sorts later", kept == [p91], str(kept))
        check("min-cell: the cell90 capture is listed with its reason", len(excl) == 1 and excl[0][0] == p90 and "below min-cell 91" in excl[0][1], str(excl))
        with tempfile.TemporaryDirectory() as d2:
            p90b = _mk_capture(d2, "a", 90, "2026-01-05", "BBB")
            p91b = _mk_capture(d2, "z", 91, "2026-01-05", "BBB")
            kept2, excl2 = E.select_captures([d2], 48, 90)
            check("max-cell: the cell90 capture is kept though the cell91 rerun sorts later", kept2 == [p90b], str(kept2))
            check("max-cell: the cell91 rerun is listed with its reason", len(excl2) == 1 and excl2[0][0] == p91b and "above max-cell 90" in excl2[0][1], str(excl2))
            # dedup among eligible reruns is preserved: the later in-range path wins, the loser is listed
            with tempfile.TemporaryDirectory() as d3:
                q1 = _mk_capture(d3, "a", 60, "2026-01-05", "CCC")
                q2 = _mk_capture(d3, "z", 70, "2026-01-05", "CCC")
                kept3, excl3 = E.select_captures([d3], 48, 90)
                check("eligible reruns: the later path wins", kept3 == [q2], str(kept3))
                check("eligible reruns: the loser is listed as superseded", len(excl3) == 1 and excl3[0][0] == q1 and "superseded" in excl3[0][1], str(excl3))
                # one capture per (cutoff, ticker) across different keys is untouched; non-dated and .tmp- paths ignored
                with tempfile.TemporaryDirectory() as d4:
                    k1 = _mk_capture(d4, "a", 60, "2026-01-05", "DDD")
                    k2 = _mk_capture(d4, "a", 61, "2026-01-12", "DDD")
                    _mk_capture(d4, "a", 62, "not-a-date", "DDD")
                    os.makedirs(os.path.join(d4, "x-cell63.tmp-1", "2026-01-05", "EEE", "digest"))
                    kept4, excl4 = E.select_captures([d4], 48, 90)
                    check("distinct keys all kept, bad cutoff names ignored", kept4 == [k1, k2] and excl4 == [], str((kept4, excl4)))


def test_994d_scoring_cutoff_scope():
    with tempfile.TemporaryDirectory() as d:
        ks = {c: _mk_capture(d, "a", 91, c, "NVDA") for c in ("2023-12-27", "2023-12-28", "2023-12-29", "2024-01-05")}
        kept, excl = E.select_captures([d], 91, None, E.SCREEN_END)
        check("994d d-1: cutoffs on or before 2023-12-28 are excluded, after it kept",
              kept == [ks["2023-12-29"], ks["2024-01-05"]], str(kept))
        check("994d d-1: each excluded capture is listed with the cutoff reason",
              sorted(p for p, _ in excl) == sorted([ks["2023-12-27"], ks["2023-12-28"]])
              and all("on or before 2023-12-28" in w for _, w in excl), str(excl))
        kd, ed = E.select_captures([d], 91)
        check("994d d-1: without the restriction (descriptive) all four are kept", len(kd) == 4 and ed == [], str((kd, ed)))
        # the cutoff filter runs before the dedup: an excluded old-cutoff capture never supersedes
        with tempfile.TemporaryDirectory() as d2:
            a = _mk_capture(d2, "a", 91, "2023-12-28", "ZZZ")
            b = _mk_capture(d2, "b", 92, "2023-12-28", "ZZZ")
            k2, e2 = E.select_captures([d2], 91, None, E.SCREEN_END)
            check("994d d-1: boundary day excluded for both reruns, no 'superseded' entry",
                  k2 == [] and len(e2) == 2 and all("superseded" not in w for _, w in e2), str(e2))
            # run(): scoring passes SCREEN_END, descriptive passes None
            seen = []
            orig = E.select_captures
            E.select_captures = lambda roots, mn, mx, after=None: (seen.append(after), ([], []))[1]
            try:
                E.run([d], "cells", 91, None, False, 10, 1)
                E.run([d], "cells", 48, 90, True, 10, 1)
            finally:
                E.select_captures = orig
            check("994d d-1: run() passes the cutoff only for non-descriptive runs", seen == ["2023-12-28", None], str(seen))
            # d-2: the text report names ticker and date of a dividend-gap row
            ex = [{"ticker": "C", "as_of": "2026-11-10", "cell": None, "reason": "dividend_gap"}]
            txt = E.render("ledger", False, {"found": 0, "kept": 0, "excluded": [], "gaps": []},
                           {"rows": 0, "clusters": 0, "tickers": 0}, ex, 0, None, None, True)
            check("994d d-2: report names the dividend-gap row", "excluded row: C 2026-11-10 (cell None): dividend_gap" in txt, txt[-300:])


def test_995a_overlap_only_coverage():
    check("wide overlapping CI [0.60, 0.90] overlaps", E.cov_overlaps([0.60, 0.90]) is True)
    base = {"ch_ci_cutoff": [0.01, 0.05], "ch_cov_ci_cutoff": [0.60, 0.90], "cutoffs": 10}
    check("conditions: wide overlap is true (R.coverage_ci_ok would say false)",
          E.conditions(base)["coverage_ci_overlaps_0.75_0.85"] is True and R.coverage_ci_ok([0.60, 0.90], E.COV_BAND) is False)
    check("touching edges overlap", E.cov_overlaps([0.50, 0.75]) is True and E.cov_overlaps([0.85, 0.99]) is True)
    check("just below and just above do not", E.cov_overlaps([0.50, 0.7499]) is False and E.cov_overlaps([0.8501, 0.99]) is False)
    check("undefined CI is not an overlap", E.cov_overlaps([None, 0.8]) is False and E.cov_overlaps(None) is False and E.cov_overlaps([0.8, None]) is False)


def test_out_of_range_cells_not_read():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x-cell95", "2026-01-05", "T0")
        os.makedirs(os.path.join(p, "digest"))
        for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(p, f), "w").write("{}")
        seen = []
        orig = R.build_rows
        R.build_rows = lambda caps, refs=None, excluded=None, dropped=None, sigma_cut=None: seen.append(list(caps)) or ([], [])
        try:
            E.run([d], "cells", 48, 90, True, 10, 1)
        finally:
            R.build_rows = orig
        check("a cell above max-cell is never passed to the row builder", seen == [[]], str(seen))


NOHIST_994P = "default (no history found)"   # fixture: the sigma history source is not under test
SRC_994P = "pandas-ta/indicators.csv (\u03c360=0.0200, \u03c310=0.0200)"


def _mk_archive(d, sweep, level="shock", sigma60=0.02, nbars=40, base_date="2026-11-10", sigma_source=SRC_994P, ticker=None):
    import csv
    import json
    sd = os.path.join(d, sweep)
    os.makedirs(os.path.join(sd, "collected", "pandas-ta"))
    ens = {"base_date": base_date, "sigma60_daily": sigma60, "sigma_source": sigma_source,
           "risk": {"level": level}}
    if ticker is not None:
        ens["ticker"] = ticker   # the loader requires a ticker in the sweep ensemble
    json.dump(ens, open(os.path.join(sd, "ensemble.json"), "w"), ensure_ascii=False)
    with open(os.path.join(sd, "collected", "pandas-ta", "indicators.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Open", "High", "Low", "Close", "Volume"])
        for i in range(nbars):
            c = 10.0 + 0.1 * i + (0.2 if i % 2 else 0.0)
            w.writerow(["2026-10-%02d" % (i + 1) if i < 31 else "2026-11-%02d" % (i - 30), c, c + 0.1, c - 0.1, c, 1])
    return sd


def _lrow(ticker, sweep, **kw):
    r = {"ticker": ticker, "as_of": "2026-11-10", "sweep": sweep, "horizon": "day",
         "status": "matured", "dividend_gap": None, "range_low_pct": -3.0,
         "range_high_pct": 5.0, "realized_move_pct": 1.0}
    r.update(kw)
    return r


def cap_half(sigma60):
    """The capture arm's naive half: backtest_score builds the (rounded) naive-range band and
    benchmarks/replay_band_candidates takes half its width (994g: the ledger path must equal this)."""
    h = ens_mod.V2_NAIVE_K * sigma60 * ens_mod.V2_SESSIONS["day"] ** 0.5 * 100
    b = E.R.bs._horizon_block("flat", 0.0, -h, h, None, None, {}, {}, None)
    return (b["range_high_pct"] - b["range_low_pct"]) / 2.0


def test_ledger_loader():
    import json
    with tempfile.TemporaryDirectory() as d:
        for _t in ('A', 'B', 'C', 'D', 'E', 'G'):   # one sweep per ticker (the loader needs the ensemble ticker)
            _mk_archive(d, "sw1~" + _t, ticker=_t)
        det = [_lrow("A", "sw1~A"), _lrow("B", "sw1~B", status="pending"),
               _lrow("C", "sw1~C", dividend_gap=True), _lrow("D", "sw1~D", horizon="week"),
               _lrow("E", "sw1~E", range_low_pct=None), _lrow("F", "missing-sweep"),
               _lrow("G", "sw1~G", realized_move_pct=None)]
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": det}, open(lp, "w"))
        rows, ex, gaps, other = E.load_ledger_rows(lp, d)
        check("only the matured clean day row is scored", [r["ticker"] for r in rows] == ["A"], str(rows))
        r = rows[0]
        nk = cap_half(0.02)
        check("994b/994g: naive_half is the registered naive band rounded like the capture scorer (2.56), not half the published band",
              abs(r["naive_half"] - nk) < 1e-12 and nk == 2.56 and r["naive_half"] != 4.0, str(r["naive_half"]))
        check("real comes from realized_move_pct", r["real"] == 1.0)
        check("mult from the sweep risk level", r["mult"] == ens_mod.RISK_MULT["shock"])
        check("v2 sigma from sigma60_daily", r["v2_sigma"] == 0.02)
        check("ewma94 sigma computed from the sweep OHLC", r["sig"]["ewma94"] and r["sig"]["ewma94"] > 0)
        check("other-horizon rows counted", other == 1, str(other))
        check("excluded rows listed with reasons", sorted(e["ticker"] for e in ex) == ["C", "E", "F", "G"]
              and all(e["reason"] for e in ex)
              and [(e["ticker"], e["as_of"]) for e in ex if e["reason"] == "dividend_gap"] == [("C", "2026-11-10")], str(ex))
        check("994d d-2: only the pending row is a skipped count; the dividend_gap row is an identified exclusion", gaps == ["ledger: 1 day rows skipped (not matured)"], str(gaps))
        pairs, ex2, _ = E.score_rows(rows)
        ch = K * r["sig"]["ewma94"] * r["mult"] * 100
        check("pair challenger coverage follows the loader row", pairs[0]["in_ch"] is (1.0 <= ch))
        # 168d (c): published band exactly, second column
        check("pair carries the published-band IS and hit", "is_pub" in pairs[0] and "in_pub" in pairs[0])
        lo, hi = r["pub_lo"], r["pub_hi"]
        check("in_pub is the exact lo/hi test", pairs[0]["in_pub"] is (lo <= r["real"] <= hi))
        check("is_pub is the Winkler score of the published lo/hi", abs(pairs[0]["is_pub"] - E.R.bs.winkler_is(r["real"], lo, hi)) < 1e-12)
        pcol = E.published_column([dict(pairs[0]), dict(pairs[0], in_pub=not pairs[0]["in_pub"]), {"is_naive": 1.0}])
        check("published column counts only pairs carrying it", pcol["rows"] == 2 and pcol["coverage"] == 0.5, str(pcol))
        check("published column is None without published pairs", E.published_column([{"is_naive": 1.0}]) is None)
        # asymmetric published band is not folded into a symmetric half-width
        rr = dict(r, pub_lo=-1.0, pub_hi=5.0, real=-2.0)
        pa, _, _ = E.score_rows([rr])
        check("asymmetric band: -2.0 is outside [-1, 5] although inside +-half", pa[0]["in_pub"] is False)
        # v2 primary column stays the recomputed centre-0 sigma
        check("v2 column unchanged: half from the recomputed sigma", abs(pairs[0]["is_v2"] - E.R.row_is(r, E.R.half_pct(r["v2_sigma"], E.HORIZON, K, r["mult"]))) < 1e-12)
        # run() end to end, counts-only: no statistics, counts first
        c, excluded, oth, res, cond, info = E.run([], "ledger", 91, None, False, 10, 1, lp, d, True)
        check("run reads the ledger, counts-only gives no stats", c["rows"] == 1 and res is None and len(excluded) == 4, str((c, res)))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d, "--counts-only"])
        out = buf.getvalue()
        check("main ledger path runs and prints counts first", rc == 0 and out.index("COUNTS") < out.index("STATISTICS"), out)
        with contextlib.redirect_stdout(io.StringIO()):
            rc2 = E.main(["score", "--source", "ledger", "--ledger", lp])
        check("--ledger without --archive refused", rc2 == 2)
        check("loader output has no verdict word", not re.search(r"\b(keep|pass|fail|adopt|reject)\b", out, re.I), out)


def test_994c_non_finite_realised_move():
    import json
    rows = [row("A", "2026-01-01", 0.5, 0.01, 0.01), row("B", "2026-01-01", float("nan"), 0.01, 0.01),
            row("C", "2026-01-01", float("inf"), 0.01, 0.01), row("D", "2026-01-01", None, 0.01, 0.01),
            row("E", "2026-01-01", float("-inf"), 0.01, 0.01)]
    pairs, excluded, _o = E.score_rows(rows)
    check("994c: only the finite realised move is paired", [p["ticker"] for p in pairs] == ["A"], str(pairs))
    check("994c: each bad row is listed with the realised-move reason before pairing",
          sorted(e["ticker"] for e in excluded) == ["B", "C", "D", "E"]
          and all(e["reason"] == "missing or non-finite realised move" for e in excluded), str(excluded))
    try:
        json.dumps(pairs, allow_nan=False); ok = True
    except ValueError:
        ok = False
    check("994c: the paired rows serialise as standard JSON (no NaN/Infinity)", ok)
    # a row bad in two ways (non-finite move AND no v2 sigma) is listed once, with the move reason
    pairs2, ex2, _ = E.score_rows([row("F", "2026-01-01", float("nan"), 0.01, 0)])
    check("994c: a double-bad row is listed once", pairs2 == [] and len(ex2) == 1)


def test_994e_capture_dividend_gap_records():
    import unittest.mock as um
    def sc(t, ent="naive-range", status="matured", gap=False, hz="day", real=1.0):
        return {"entrant": ent, "status": status, "dividend_gap": gap, "ticker": t, "as_of": "2026-02-02",
                "horizon": hz, "realized_move_pct": real, "range_low_pct": -2.0, "range_high_pct": 2.0}
    scored = [sc("OK"), sc("DIV", gap=True), sc("DIVW", gap=True, hz="week"), sc("PEND", status="pending", gap=True),
              sc("V2DIV", ent="v2", gap=True)]
    with tempfile.TemporaryDirectory() as d:
        cap = os.path.join(d, "x-cell91", "2026-02-02", "T91")
        os.makedirs(os.path.join(cap, "digest"))
        with um.patch.object(R, "price_reference", lambda refs: {}), \
                um.patch.object(R.A, "_stage", lambda c, n, t: c), \
                um.patch.object(R, "_extend_realised", lambda staged, p: False), \
                um.patch.object(R.bs, "score_capture", lambda staged: (scored, [])), \
                um.patch.object(R.bs, "load_json", lambda p: {"base_date": "2026-02-02"}), \
                um.patch.object(R, "sigmas", lambda o: {"s60": 0.02}), \
                um.patch.object(R, "read_ohlc", lambda c, b: []), \
                um.patch.object(R.A, "_sigma60", lambda e: 0.02):
            ex = []
            rows, _g = R.build_rows([cap], [cap], excluded=ex)
            rows2, _g2 = R.build_rows([cap], [cap])
        check("994e: the scored rows are unchanged: the dividend-gap and pending rows stay out", [r["ticker"] for r in rows] == ["OK"] == [r["ticker"] for r in rows2], str(rows))
        check("994e: a matured naive-range dividend_gap row is recorded with ticker, as_of, cell, horizon and reason (both horizons)",
              sorted((e["ticker"], e["horizon"]) for e in ex) == [("DIV", "day"), ("DIVW", "week")]
              and all(e["reason"] == "dividend_gap" and e["as_of"] == "2026-02-02" and e["cell"] == 91 for e in ex), str(ex))
        check("994e: pending rows and other entrants are not recorded", not any(e["ticker"] in ("PEND", "V2DIV") for e in ex))
        # E.run: the capture path surfaces the day records identically to the ledger path
        def fake_build(caps, refs=None, excluded=None, dropped=None, sigma_cut=None):
            if excluded is not None:
                excluded.extend(ex)
            return rows, []
        for r_ in rows:
            r_.setdefault("cell", 91)
        with um.patch.object(R, "build_rows", fake_build):
            c, excluded, other, res, cond, info = E.run([], "cells", 91, None, False, 10, 1, counts_only=True)
        dg = [e for e in excluded if e["reason"] == "dividend_gap"]
        check("994e: run() lists the capture-path dividend-gap day row with ticker and date; the week row is out of scope",
              [(e["ticker"], e["as_of"]) for e in dg] == [("DIV", "2026-02-02")] and set(dg[0]) == {"ticker", "as_of", "cell", "reason"}, str(excluded))
        txt = E.render("cells", False, info, c, excluded, other, res, cond, True)
        check("994e: the text report names it and counts it in the excluded rows",
              "excluded row: DIV 2026-02-02 (cell 91): dividend_gap" in txt and ("day rows excluded %d" % len(excluded)) in txt and len(excluded) >= 1, txt[-400:])
        # same record shape as the ledger path
        lp = [e for e in E.load_ledger_rows.__code__.co_consts if isinstance(e, str) and e == "dividend_gap"]
        check("994e: the ledger path uses the same reason string", bool(lp))


def test_994h_capture_gaps_recorded():
    import unittest.mock as um
    with tempfile.TemporaryDirectory() as d:
        cap = os.path.join(d, "x-cell91", "2026-02-02", "T91")
        os.makedirs(os.path.join(cap, "digest"))
        gap = "x/T91: realised ticker 'COMI' != ensemble ticker 'ETEL' - skipped"
        row_ = {"entrant": "naive-range", "status": "matured", "dividend_gap": False, "ticker": "T91", "as_of": "2026-02-02",
                "horizon": "day", "realized_move_pct": 1.0, "range_low_pct": -2.0, "range_high_pct": 2.0}
        def build(score):
            with um.patch.object(R, "price_reference", lambda refs: {}), \
                    um.patch.object(R.A, "_stage", lambda c, n, t: c), \
                    um.patch.object(R, "_extend_realised", lambda staged, p: False), \
                    um.patch.object(R.bs, "score_capture", score), \
                    um.patch.object(R.bs, "load_json", lambda p: {"base_date": "2026-02-02"}), \
                    um.patch.object(R, "sigmas", lambda o: {"s60": 0.02}), \
                    um.patch.object(R, "read_ohlc", lambda c, b: []), \
                    um.patch.object(R.A, "_sigma60", lambda e: 0.02):
                ex = []
                rows, g = R.build_rows([cap], [cap], excluded=ex)
                rows2, g2 = R.build_rows([cap], [cap])
                return rows, ex, g, rows2, g2
        rows, ex, g, rows2, g2 = build(lambda staged: ([], [gap]))
        check("994h: a refused capture (no rows, one gap) is recorded as an exclusion with the gap reason, identity and cell",
              rows == [] and len(ex) == 1 and ex[0]["reason"] == "capture not scored: " + gap and ex[0]["ticker"] == "T91"
              and ex[0]["as_of"] == "2026-02-02" and ex[0]["cell"] == 91 and ex[0]["horizon"] == "all", str(ex))
        check("994h: without the out-list nothing changes (rows and gaps as before)", rows2 == [] and g2 == g, str((rows2, g2)))
        rows3, ex3, _g3, _r, _g = build(lambda staged: ([], ["a", "b"]))
        check("994h: every gap is listed", [e["reason"] for e in ex3] == ["capture not scored: a", "capture not scored: b"], str(ex3))
        rows4, ex4, _g4, _r, _g = build(lambda staged: ([row_], ["partial gap"]))
        check("994h: a capture that scored rows records no exclusion for its other gaps (unchanged)", len(rows4) == 1 and ex4 == [], str(ex4))
        rows5, ex5, _g5, _r, _g = build(lambda staged: ([], []))
        check("994h: no rows and no gap is still recorded, with a stated reason", len(ex5) == 1 and "no rows and no reason" in ex5[0]["reason"], str(ex5))
        # E.run carries it into the excluded list
        def fake_build(caps, refs=None, excluded=None, dropped=None, sigma_cut=None):
            excluded.extend(ex)
            return [], []
        with um.patch.object(R, "build_rows", fake_build):
            c, excluded, other, res, cond, info = E.run([], "cells", 91, None, False, 10, 1, counts_only=True)
        check("994h: run() lists the whole-capture exclusion", [(e["ticker"], e["as_of"]) for e in excluded] == [("T91", "2026-02-02")]
              and excluded[0]["reason"].startswith("capture not scored"), str(excluded))


def test_994f_ledger_cutoff_scope():
    import json
    with tempfile.TemporaryDirectory() as d:
        for _t in ("OLD", "EDGE", "NEXT", "NEW", "NODATE", "BAD", "OLDDIV", "OLDWEEK"):   # one sweep per ticker (the loader needs the ensemble ticker)
            _mk_archive(d, "sw1~" + _t, base_date="2023-12-20", sigma_source=NOHIST_994P, ticker=_t)   # 994o o-1: base_date not later than any row as_of
        det = [_lrow("OLD", "sw1~OLD", as_of="2023-12-27"), _lrow("EDGE", "sw1~EDGE", as_of="2023-12-28"),
               _lrow("NEXT", "sw1~NEXT", as_of="2023-12-29"), _lrow("NEW", "sw1~NEW"),
               _lrow("NODATE", "sw1~NODATE", as_of=None), _lrow("BAD", "sw1~BAD", as_of="garbage"),
               _lrow("OLDDIV", "sw1~OLDDIV", as_of="2023-12-20", dividend_gap=True),
               _lrow("OLDWEEK", "sw1~OLDWEEK", as_of="2023-12-20", horizon="week")]
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": det}, open(lp, "w"))
        rows, ex, gaps, other = E.load_ledger_rows(lp, d, E.SCREEN_END)
        check("994f: the boundary day and earlier are excluded, 2023-12-29 and later kept",
              sorted(r["ticker"] for r in rows) == ["NEW", "NEXT"], str([r["ticker"] for r in rows]))
        why = {e["ticker"]: e["reason"] for e in ex}
        check("994f: each excluded row is listed with its identity and the cutoff reason",
              all("on or before 2023-12-28" in why[t] for t in ("OLD", "EDGE", "OLDDIV")) and set(why) == {"OLD", "EDGE", "NODATE", "BAD", "OLDDIV"}, str(why))
        check("994f: a missing or malformed as_of is excluded with its own reason", "no valid as_of" in why["NODATE"] and "no valid as_of" in why["BAD"])
        check("994f: other-horizon rows stay out of scope (counted, not listed)", other == 1 and "OLDWEEK" not in why)
        rows0, ex0, _g, _o = E.load_ledger_rows(lp, d)
        check("994f: without the bound (descriptive) old cutoffs are scored and no date reason is listed",
              {"OLD", "EDGE", "NEXT", "NEW"} <= {r["ticker"] for r in rows0} and not any("cutoff" in e["reason"] or "as_of" in e["reason"] for e in ex0), str(ex0))
        seen = []
        orig = E.load_ledger_rows
        E.load_ledger_rows = lambda lp_, ar, after=None: seen.append(after) or ([], [], [], 0)
        try:
            E.run([], "ledger", 91, None, False, 10, 1, ledger=lp, archive=d)
            E.run([], "ledger", 91, None, True, 10, 1, ledger=lp, archive=d)
        finally:
            E.load_ledger_rows = orig
        check("994f: run() passes the bound only for the non-descriptive run", seen == ["2023-12-28", None], str(seen))

def test_994j_scoring_failure_recorded():
    import unittest.mock as um
    with tempfile.TemporaryDirectory() as d:
        cap = os.path.join(d, "x-cell91", "2026-02-02", "T91")
        os.makedirs(os.path.join(cap, "digest"))
        def boom(staged):
            raise ValueError("bad realised file")
        def build(stage):
            with um.patch.object(R, "price_reference", lambda refs: {}), \
                    um.patch.object(R.A, "_stage", stage), \
                    um.patch.object(R, "_extend_realised", lambda staged, p: False), \
                    um.patch.object(R.bs, "score_capture", boom):
                ex = []
                rows, g = R.build_rows([cap], [cap], excluded=ex)
                rows2, g2 = R.build_rows([cap], [cap])
                return rows, ex, g, rows2, g2
        rows, ex, g, rows2, g2 = build(lambda c, n, t: c)
        check("994j j-2: a scoring exception is an excluded capture with identity, cell and reason",
              rows == [] and len(ex) == 1 and ex[0]["ticker"] == "T91" and ex[0]["as_of"] == "2026-02-02"
              and ex[0]["cell"] == 91 and ex[0]["horizon"] == "all"
              and ex[0]["reason"] == "capture not scored: scoring failed: bad realised file", str(ex))
        check("994j j-2: the gap message is kept and, without the out-list, nothing else changes",
              len(g) == 1 and "scoring failed" in g[0] and rows2 == [] and g2 == g, str((g, g2)))
        def bad_stage(c, n, t):
            raise OSError("cannot stage")
        rows3, ex3, g3, _r, _g = build(bad_stage)
        check("994j j-2: a staging exception is recorded the same way",
              len(ex3) == 1 and ex3[0]["reason"] == "capture not scored: scoring failed: cannot stage", str(ex3))


def test_994j_sigma_bound_at_row_as_of():
    """_mk_archive: base_date 2026-11-10; bars 2026-10-01..2026-11-09 (40 bars). A row whose as_of is
    2026-10-20 must see only bars dated <= 2026-10-20."""
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw", base_date="2026-10-20", sigma_source=NOHIST_994P, ticker="T1")   # 994o o-1: no row is earlier than the base_date
        seen = []
        real = E._read_ohlc_resolved
        def spy(sdir, base, resolved):
            seen.append(base)
            return real(sdir, base, resolved)
        ledger = os.path.join(d, "led.json")
        import json as _j
        _j.dump({"forecasts_detail": [_lrow("T1", "sw", as_of="2026-10-20"), _lrow("T1", "sw", as_of="2026-11-05"),
                                      _lrow("T1", "sw", as_of="2026-10-20")]}, open(ledger, "w"))
        import unittest.mock as um
        with um.patch.object(E, "_read_ohlc_resolved", spy):
            rows, excluded, gaps, other = E.load_ledger_rows(ledger, d)
        check("994j j-1: the sigma history cutoff is the row's as_of, not the ensemble base_date",
              sorted(set(seen)) == ["2026-10-20", "2026-11-05"], str(seen))
        check("994j j-1: the cache is per (sweep, cutoff): one read per distinct as_of", len(seen) == 2, str(seen))
        s1, s2, s3 = rows[0]["sig"], rows[1]["sig"], rows[2]["sig"]
        check("994j j-1: sigmas computed from fewer bars differ, and equal as_of rows share one value",
              s1 != s2 and s1 == s3, str((s1, s2)))
        pre = real(os.path.join(d, "sw"), "2026-10-20", {"collected/pandas-ta/indicators.csv": os.path.join(d, "sw", "collected", "pandas-ta", "indicators.csv")})
        post = real(os.path.join(d, "sw"), "2026-11-10", {"collected/pandas-ta/indicators.csv": os.path.join(d, "sw", "collected", "pandas-ta", "indicators.csv")})
        check("994j j-1: fixture has bars after as_of that the old boundary would have used", len(post) > len(pre) > 0, str((len(pre), len(post))))
        check("994j j-1: sigma equals sigmas() of the as_of-bounded history", s1 == E.R.sigmas(pre), "")
        # an as_of that is not a date falls back to the ensemble base_date (here 2026-10-15), never the raw text
        with tempfile.TemporaryDirectory() as d2:
            _mk_archive(d2, "sw", ticker="T9")
            ej = os.path.join(d2, "sw", "ensemble.json")
            ens_ = _j.load(open(ej))
            ens_["base_date"] = "2026-10-15"
            _j.dump(ens_, open(ej, "w"))
            led2 = os.path.join(d2, "led.json")
            _j.dump({"forecasts_detail": [_lrow("T9", "sw", as_of="zzz")]}, open(led2, "w"))
            seen2 = []
            def spy2(sdir, base, resolved):
                seen2.append(base)
                return real(sdir, base, resolved)
            with um.patch.object(E, "_read_ohlc_resolved", spy2):
                E.load_ledger_rows(led2, d2)
            check("994j j-1: a non-date as_of falls back to base_date for the history cutoff", seen2 == ["2026-10-15"], str(seen2))

def test_994i_findings():
    import unittest.mock as um
    import json as _j
    # i-1: a numeric-string band is stored as floats and measure() does not raise
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw~T1", ticker="T1")
        _mk_archive(d, "sw~T2", ticker="T2")
        led = os.path.join(d, "led.json")
        _j.dump({"forecasts_detail": [_lrow("T1", "sw~T1", range_low_pct="-1.15", range_high_pct="2.25", realized_move_pct="0.5"),
                                      _lrow("T2", "sw~T2", range_low_pct="abc")]}, open(led, "w"))
        rows, excl, gaps, other = E.load_ledger_rows(led, d)
        check("994i i-1: a finite numeric string is stored as a float (band and realised move)",
              len(rows) == 1 and rows[0]["pub_lo"] == -1.15 and rows[0]["pub_hi"] == 2.25 and rows[0]["real"] == 0.5
              and all(type(rows[0][k]) is float for k in ("pub_lo", "pub_hi", "real")), str(rows))
        check("994i i-1: a non-numeric band value is still excluded with a reason", len(excl) == 1 and excl[0]["ticker"] == "T2", str(excl))
        import measure_ledger_sigma as M
        rows[0]["sig"] = {"ewma94": 0.01}
        try:
            out = M.measure(rows)
            ok = len(out) == 1 and out[0]["centre"] == (2.25 + -1.15) / 2.0
        except TypeError as e:
            ok = False
        check("994i i-1: measure() runs on the loader's output", ok)
        # i-2 / i-3: build_rows records invalid and dividend rows, also when history is missing
        with tempfile.TemporaryDirectory() as _td:
            cap = os.path.join(_td, "x-cell91", "2026-02-02", "T91")
            os.makedirs(os.path.join(cap, "digest"))
            def nr(status, **kw):
                r = {"entrant": "naive-range", "status": status, "dividend_gap": False, "ticker": "T91", "as_of": "2026-02-02",
                     "horizon": "day", "realized_move_pct": 1.0, "range_low_pct": -2.0, "range_high_pct": 2.0}
                r.update(kw)
                return r
            def build(scored, s60=0.02):
                with um.patch.object(R, "price_reference", lambda refs: {}), \
                        um.patch.object(R.A, "_stage", lambda c, n, t: c), \
                        um.patch.object(R, "_extend_realised", lambda staged, p: False), \
                        um.patch.object(R.bs, "score_capture", lambda staged: (scored, [])), \
                        um.patch.object(R.bs, "load_json", lambda p: {"base_date": "2026-02-02"}), \
                        um.patch.object(R, "sigmas", lambda o: {"s60": s60}), \
                        um.patch.object(R, "read_ohlc", lambda c, b: []), \
                        um.patch.object(R.A, "_sigma60", lambda e: 0.02):
                    ex = []
                    rows, g = R.build_rows([cap], [cap], excluded=ex)
                    return rows, ex
            inv = nr("invalid", invalid_reason="split in first realised session")
            rows, ex = build([inv, nr("matured", horizon="week")])
            check("994i i-2: an invalid naive-range row is recorded with its reason and kept out of the rows",
                  [e for e in ex if e["horizon"] == "day"] == [{"cell": 91, "ticker": "T91", "as_of": "2026-02-02", "horizon": "day",
                                                               "reason": "invalid: split in first realised session"}]
                  and all(r["horizon"] != "day" for r in rows), str((rows, ex)))
            rows, ex = build([nr("invalid")])
            check("994i i-2: a missing invalid_reason gets a stated reason", len(ex) == 1 and ex[0]["reason"] == "invalid: no reason given", str(ex))
            rows, ex = build([dict(inv, entrant="other")])
            check("994i i-2: only the naive-range entrant is recorded", ex == [], str(ex))
            rows, ex = build([nr("matured", dividend_gap=True)], s60=None)
            check("994i i-3: a dividend exclusion is recorded even when the history guard skips the capture",
                  rows == [] and len(ex) == 1 and ex[0]["reason"] == "dividend_gap", str((rows, ex)))
            rows, ex = build([inv], s60=None)
            check("994i i-2/i-3: an invalid row is also recorded when history is missing", len(ex) == 1, str(ex))
            rows, ex = build([nr("pending")])
            check("994i i-2: a pending row is not an exclusion", ex == [] and rows == [], str((rows, ex)))
            # i-4: several gap messages for one capture are one excluded day row with every reason
            def fake_build(gaps_):
                def fb(caps, refs=None, excluded=None, dropped=None, sigma_cut=None):
                    for g_ in gaps_:
                        excluded.append({"cell": 91, "ticker": "T91", "as_of": "2026-02-02", "horizon": "all", "reason": "capture not scored: " + g_})
                    return [], []
                return fb
            with um.patch.object(R, "build_rows", fake_build(["a", "b", "c"])), \
                    um.patch.object(E, "select_captures", lambda c, mn, mx, af: ([cap], [])):
                c, excluded, other_, res, cond, info = E.run([cap], "cells", 91, None, False, 10, 1, counts_only=True)
            check("994i i-4: three gap messages for one capture are one excluded row with all reasons in order",
                  len(excluded) == 1 and excluded[0]["reason"] == "capture not scored: a; capture not scored: b; capture not scored: c", str(excluded))
            def fb2(caps, refs=None, excluded=None, dropped=None, sigma_cut=None):
                for t_, g_ in (("T91", "a"), ("T92", "b"), ("T91", "c")):
                    excluded.append({"cell": 91, "ticker": t_, "as_of": "2026-02-02", "horizon": "all", "reason": g_})
                excluded.append({"cell": 91, "ticker": "T91", "as_of": "2026-02-02", "horizon": "day", "reason": "dividend_gap"})
                excluded.append({"cell": 91, "ticker": "T91", "as_of": "2026-02-02", "horizon": "week", "reason": "dividend_gap"})
                return [], []
            with um.patch.object(R, "build_rows", fb2), um.patch.object(E, "select_captures", lambda c, mn, mx, af: ([cap], [])):
                c, excluded, other_, res, cond, info = E.run([cap], "cells", 91, None, False, 10, 1, counts_only=True)
            check("994i i-4: different captures stay separate; day-horizon records stay; other horizons are not this scope",
                  [(e["ticker"], e["reason"]) for e in excluded] == [("T91", "a; c"), ("T92", "b"), ("T91", "dividend_gap")], str(excluded))

def test_994k_missing_history_recorded():
    import unittest.mock as um
    with tempfile.TemporaryDirectory() as _td:
        cap = os.path.join(_td, "x-cell91", "2026-02-02", "T91")
        os.makedirs(os.path.join(cap, "digest"))
        def nr(status, **kw):
            r = {"entrant": "naive-range", "status": status, "dividend_gap": False, "ticker": "T91", "as_of": "2026-02-02",
                 "horizon": "day", "realized_move_pct": 1.0, "range_low_pct": -2.0, "range_high_pct": 2.0}
            r.update(kw)
            return r
        def build(scored, with_list=True):
            with um.patch.object(R, "price_reference", lambda refs: {}), \
                    um.patch.object(R.A, "_stage", lambda c, n, t: c), \
                    um.patch.object(R, "_extend_realised", lambda staged, p: False), \
                    um.patch.object(R.bs, "score_capture", lambda staged: (scored, [])), \
                    um.patch.object(R.bs, "load_json", lambda p: {"base_date": "2026-02-02"}), \
                    um.patch.object(R, "sigmas", lambda o: {"s60": None}), \
                    um.patch.object(R, "read_ohlc", lambda c, b: []), \
                    um.patch.object(R.A, "_sigma60", lambda e: 0.02):
                ex = []
                out = R.build_rows([cap], [cap], excluded=ex) if with_list else R.build_rows([cap], [cap])
                return out, ex
        scored = [nr("matured"), nr("matured", horizon="week"), nr("matured", dividend_gap=True),
                  nr("invalid", invalid_reason="split"), nr("pending"), dict(nr("matured"), entrant="other")]
        (rows, gaps), ex = build(scored)
        got = sorted((e["horizon"], e["reason"]) for e in ex)
        check("994k k-3: matured clean rows are recorded with the history reason (day and week), once each",
              got == [("day", "dividend_gap"), ("day", "invalid: split"), ("day", "no usable pre-cutoff OHLC history"),
                      ("week", "no usable pre-cutoff OHLC history")], str(got))
        check("994k k-3: identity is carried", all(e["ticker"] == "T91" and e["as_of"] == "2026-02-02" and e["cell"] == 91 for e in ex), str(ex))
        (rows2, gaps2), ex2 = build(scored, with_list=False)
        check("994k k-3: without the out-list the return value is unchanged (no rows, status notes and history gap)", rows2 == [] and gaps2 == gaps and any("no usable pre-cutoff OHLC history" in g for g in gaps2) and ex2 == [], str((rows2, gaps2)))


def test_994k_cutoff_fallback_chain():
    """The j-1 survivor: `base = X if False else Y` was an equivalent mutant (a constant False
    condition returns Y whatever X is). The real fallback chain is pinned here instead: as_of valid,
    else ensemble base_date, else ensemble date, else empty."""
    import json as _j
    import unittest.mock as um
    def seen_for(as_of, ens_extra):
        with tempfile.TemporaryDirectory() as d:
            _mk_archive(d, "sw", sigma_source=NOHIST_994P, ticker="T")
            ej = os.path.join(d, "sw", "ensemble.json")
            e_ = _j.load(open(ej))
            e_.pop("base_date", None)
            e_.update(ens_extra)
            _j.dump(e_, open(ej, "w"))
            led = os.path.join(d, "led.json")
            _j.dump({"forecasts_detail": [_lrow("T", "sw", as_of=as_of)]}, open(led, "w"))
            seen = []
            real = E._read_ohlc_resolved
            def spy(sdir, base, resolved):
                seen.append(base)
                return real(sdir, base, resolved)
            with um.patch.object(E, "_read_ohlc_resolved", spy):
                E.load_ledger_rows(led, d)
            return seen
    check("994k j-1: a valid as_of wins over both ensemble dates",
          seen_for("2026-10-20", {"base_date": "2026-10-15", "date": "2026-10-12"}) == ["2026-10-20"])
    check("994k j-1: a bad as_of uses base_date, not date, when both exist",
          seen_for("zzz", {"base_date": "2026-10-15", "date": "2026-10-12"}) == ["2026-10-15"])
    check("994k j-1: a bad as_of with no base_date uses the ensemble date",
          seen_for("zzz", {"date": "2026-10-12"}) == ["2026-10-12"])
    check("994k j-1: a bad as_of with neither gives an empty cutoff", seen_for("zzz", {}) == [""])



def test_994n_invalid_error_rows_in_exclusion_report():
    """994n n-1: status invalid/error day rows are identified row-level exclusions with their reason;
    pending stays the only maturity skip; nothing invalid or errored is scored."""
    import json
    with tempfile.TemporaryDirectory() as d:
        for _t in ('A', 'B', 'C', 'D', 'E', 'F', 'G'):   # one sweep per ticker (the loader needs the ensemble ticker)
            _mk_archive(d, "sw1~" + _t, ticker=_t)
        det = [_lrow("A", "sw1~A"),
               _lrow("B", "sw1~B", status="invalid", invalid_reason="base_price 9 deviates 50.0% from close"),
               _lrow("C", "sw1~C", status="error", error="boom in scorer", as_of="2026-11-11"),
               _lrow("D", "sw1~D", status="invalid"),
               _lrow("E", "sw1~E", status="pending"),
               _lrow("F", "sw1~F", horizon="week", status="invalid", invalid_reason="other horizon"),
               _lrow("G", "sw1~G", status="invalid", invalid_reason="old and invalid", as_of="2026-10-01")]
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": det}, open(lp, "w"))
        for after in (None, "2026-11-01"):
            rows, ex, gaps, other = E.load_ledger_rows(lp, d, after)
            by = {e["ticker"]: e for e in ex}
            tag = "after=%s" % after
            check("994n n-1 (%s): only the clean row is scored" % tag, [r["ticker"] for r in rows] == ["A"], str(rows))
            check("994n n-1 (%s): invalid row listed by identity and invalid_reason" % tag,
                  by.get("B") == {"ticker": "B", "as_of": "2026-11-10", "sweep": "sw1~B", "cell": None,
                                  "reason": "ledger status=invalid: base_price 9 deviates 50.0% from close"}, str(by.get("B")))
            check("994n n-1 (%s): error row listed by identity and its error text" % tag,
                  by.get("C") == {"ticker": "C", "as_of": "2026-11-11", "sweep": "sw1~C", "cell": None,
                                  "reason": "ledger status=error: boom in scorer"}, str(by.get("C")))
            check("994n n-1 (%s): an invalid row with no reason says so" % tag,
                  by.get("D", {}).get("reason") == "ledger status=invalid: no reason recorded", str(by.get("D")))
            check("994n n-1 (%s): an invalid row dated inside the screening window keeps the ledger reason" % tag,
                  by.get("G", {}).get("reason") == "ledger status=invalid: old and invalid", str(by.get("G")))
            check("994n n-1 (%s): pending is the only skipped count, other-horizon rows are not listed" % tag,
                  gaps == ["ledger: 1 day rows skipped (not matured)"] and "F" not in by and other == 1, str((gaps, other)))
        # the report path: the text and the JSON both carry the identities and reasons
        import io, contextlib
        jp = os.path.join(d, "out.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d, "--counts-only", "--json", jp])
        txt = buf.getvalue()
        check("994n n-1: the text report lists the invalid row by identity and reason",
              "excluded row: B 2026-11-10 (cell None, sweep sw1~B): ledger status=invalid: base_price 9 deviates 50.0% from close" in txt, txt)
        check("994n n-1: the text report lists the error row", "excluded row: C 2026-11-11 (cell None, sweep sw1~C): ledger status=error: boom in scorer" in txt, txt)
        exj = {e["ticker"]: e["reason"] for e in json.load(open(jp))["excluded_rows"]}
        check("994n n-1: the JSON excluded_rows carries both", exj.get("B", "").startswith("ledger status=invalid")
              and exj.get("C", "").startswith("ledger status=error"), str(exj))


def test_994o_helper_directories_removed(run_tests):
    """994o o-2: every temp directory the tests create is removed when its test ends. The creators are
    recorded while run_tests() runs, then each recorded path must be gone and no bare mkdtemp (which
    nothing removes) may have been used."""
    made, bare, inside = [], [], []
    real_td, real_mk = tempfile.TemporaryDirectory, tempfile.mkdtemp
    class Rec(real_td):
        def __init__(self, *a, **k):
            inside.append(1)          # TemporaryDirectory itself calls mkdtemp; that is not a bare use
            try:
                super().__init__(*a, **k)
            finally:
                inside.pop()
            made.append(self.name)
    def mk(*a, **k):
        # only a call made BY THIS TEST FILE counts: library and production code (e.g. replay's own
        # mkdtemp) are out of scope for o-2
        if not inside and sys._getframe(1).f_code.co_filename == os.path.abspath(__file__):
            bare.append(1)
        return real_mk(*a, **k)
    tempfile.TemporaryDirectory, tempfile.mkdtemp = Rec, mk
    try:
        run_tests()
    finally:
        tempfile.TemporaryDirectory, tempfile.mkdtemp = real_td, real_mk
    left = [d for d in made if os.path.exists(d)]
    check("994o o-2: the tests made temp directories (premise)", len(made) >= 24, str(len(made)))
    check("994o o-2: every helper directory is removed after the run", left == [], str(left))
    check("994o o-2: no bare mkdtemp is used", bare == [], str(len(bare)))


def test_994p_findings():
    """994p p-1: a null base_date is excluded even when the ensemble `date` equals as_of. p-2: the stored sigma
    is admitted only when its source CSV's last positive close is dated on or before as_of."""
    import json as _j
    import csv as _c
    with tempfile.TemporaryDirectory() as d:
        def put(name, **ens_kw):
            sd = _mk_archive(d, name, nbars=36, base_date="2026-11-05", ticker=name.upper())   # sigma CSV ends 2026-11-05
            ep = os.path.join(sd, "ensemble.json")
            e = _j.load(open(ep, encoding="utf-8"))
            for k, v in ens_kw.items():
                if v is None:
                    e.pop(k, None)
                else:
                    e[k] = v
            _j.dump(e, open(ep, "w", encoding="utf-8"), ensure_ascii=False)
            return sd
        put("ok")
        put("nulbd", base_date=None, date="2026-11-05")
        put("nobd_date_only", base_date="", date="2026-11-05")
        sd = _mk_archive(d, "reset", nbars=40, base_date="2026-11-05", ticker="RESET")   # base_date reset, CSV runs to 2026-11-09
        put("nosrc", sigma_source=None)
        put("badsrc", sigma_source="garbage")
        put("missingfile", sigma_source="pandas-ta/nothere.csv (x)")
        put("default", sigma_source="default (no history found)")
        sd = put("case", sigma_source="INDICATORS.CSV".join(["pandas-ta/", " (x)"]))
        sd = put("zero")
        with open(os.path.join(sd, "collected", "pandas-ta", "indicators.csv"), "a", newline="") as f:
            _c.writer(f).writerow(["2026-11-09", 0, 0, 0, 0.0, 1])      # non-positive close: not an input
        sd = put("undated")
        with open(os.path.join(sd, "collected", "pandas-ta", "indicators.csv"), "a", newline="") as f:
            _c.writer(f).writerow(["not-a-date", 1, 1, 1, 9.0, 1])      # 994q q-1: a positive close with an unreadable date
        sd = put("undatednp")
        with open(os.path.join(sd, "collected", "pandas-ta", "indicators.csv"), "a", newline="") as f:
            _c.writer(f).writerow(["not-a-date", 0, 0, 0, 0.0, 1])      # unreadable date but a non-positive close: ignored
            _c.writer(f).writerow(["also-bad", -1, -1, -1, -2.0, 1])    # negative close, unreadable date: ignored
        sd = put("plusone")
        with open(os.path.join(sd, "collected", "pandas-ta", "indicators.csv"), "a", newline="") as f:
            _c.writer(f).writerow(["2026-11-06", 10, 10, 10, 10.0, 1])  # a valid close one day after as_of
        names = ["ok", "nulbd", "nobd_date_only", "reset", "nosrc", "badsrc", "missingfile", "default", "case", "zero", "undated", "undatednp", "plusone"]
        lp = os.path.join(d, "led.json")
        _j.dump({"forecasts_detail": [_lrow(n.upper(), n, as_of="2026-11-05") for n in names]}, open(lp, "w"))
        rows, ex, gaps, other = E.load_ledger_rows(lp, d)
        kept = sorted(r["ticker"] for r in rows)
        why = {e["ticker"]: e["reason"] for e in ex}
        check("994p: kept rows are exactly those with a verified sigma history ending on or before as_of",
              kept == ["CASE", "DEFAULT", "OK", "UNDATEDNP", "ZERO"], str((kept, why)))
        check("994q q-1: a positive close with an unreadable date rejects the source, naming it; a non-positive one is still ignored",
              "positive close with an unreadable date" in why.get("UNDATED", "") and "unverified" in why.get("UNDATED", "")
              and "UNDATEDNP" not in why and "ZERO" not in why, str(why.get("UNDATED")))
        check("994p p-1: a null base_date with date == as_of is excluded as unreadable, same for an empty one",
              all("base_date missing is unreadable against as_of 2026-11-05" in why.get(t, "") for t in ("NULBD", "NOBD_DATE_ONLY")), str(why))
        check("994p p-2: a reset base_date with a longer sigma series is excluded, naming the source end date",
              "its source ends 2026-11-09, later than boundary 2026-11-05" in why.get("RESET", ""), str(why.get("RESET")))
        check("994p p-2: a valid close one day after as_of is excluded (boundary)",
              "its source ends 2026-11-06, later than boundary 2026-11-05" in why.get("PLUSONE", ""), str(why.get("PLUSONE")))
        check("994p p-2: a missing, garbled or unreadable sigma_source is excluded as unverified, with identity",
              all("unverified" in why.get(t, "") for t in ("NOSRC", "BADSRC", "MISSINGFILE"))
              and "no readable sigma_source" in why["NOSRC"] and "not readable" in why["MISSINGFILE"], str(why))
        by = {r["ticker"]: r for r in rows}
        calls = []
        real_fn = E.sigma_last_input_date
        E.sigma_last_input_date = lambda sdir_, ens_: (calls.append(sdir_), real_fn(sdir_, ens_))[1]
        try:
            lp2 = os.path.join(d, "led2.json")
            _j.dump({"forecasts_detail": [_lrow("OK", "ok", as_of="2026-11-05"), _lrow("OK", "ok", as_of="2026-11-05")]}, open(lp2, "w"))
            rows2, ex2, _g2, _o2 = E.load_ledger_rows(lp2, d)
        finally:
            E.sigma_last_input_date = real_fn
        check("994p p-2: the sigma source file is read once per (sweep, cutoff), both rows are kept",
              len(calls) == 1 and len(rows2) == 2 and not ex2, str((calls, ex2)))
        check("994p p-2: eligible rows keep the stored sigma and the naive half",
              by["OK"]["v2_sigma"] == 0.02 and abs(by["OK"]["naive_half"] - cap_half(0.02)) < 1e-12, str(by["OK"]))


def test_994r_ledger_loader_guards():
    import json
    import shutil
    with tempfile.TemporaryDirectory() as root:
        d = os.path.join(root, "arch")
        os.makedirs(d)
        # F1: two case-insensitive matches are ambiguous, never "the first sorted"
        sd = _mk_archive(d, "amb", sigma_source=SRC_994P, ticker="AMB")
        shutil.copy(os.path.join(sd, "collected", "pandas-ta", "indicators.csv"), os.path.join(sd, "collected", "pandas-ta", "INDICATORS.CSV"))
        _mk_archive(d, "one", ticker="ONE")
        # F2: ensemble.json parses but is not an object
        sd2 = _mk_archive(d, "lst")
        json.dump([1, 2], open(os.path.join(sd2, "ensemble.json"), "w"))
        sd3 = _mk_archive(d, "num")
        json.dump(7, open(os.path.join(sd3, "ensemble.json"), "w"))
        # F4: unsafe sweep values and unsafe sigma_source names
        _mk_archive(d, "dotdot", sigma_source="pandas-ta/../indicators.csv (\u03c360=0.02)", ticker="DOTS")
        _mk_archive(d, "badtool", sigma_source="../indicators.csv (\u03c360=0.02)", ticker="BADT")
        outside = os.path.join(root, "outside")
        shutil.copytree(os.path.join(d, "one"), outside)
        os.symlink(outside, os.path.join(d, "link"))
        sd4 = _mk_archive(d, "symf")
        _f = os.path.join(sd4, "collected", "pandas-ta", "indicators.csv")
        shutil.copy(_f, os.path.join(root, "ext.csv"))
        os.remove(_f)
        os.symlink(os.path.join(root, "ext.csv"), _f)
        sd5 = _mk_archive(d, "nolist")
        json.dump([1], open(os.path.join(sd5, "ensemble.json"), "w"))
        det = [_lrow("SYMF", "symf", as_of="2026-11-12"), _lrow("NOCUT", "nolist", as_of=None),
               _lrow("AMB", "amb", as_of="2026-11-12"), _lrow("ONE", "one", as_of="2026-11-12"),
               _lrow("LST", "lst", as_of="2026-11-12"), _lrow("NUM", "num", as_of="2026-11-12"),
               _lrow("DOTS", "dotdot", as_of="2026-11-12"), _lrow("BADT", "badtool", as_of="2026-11-12"),
               _lrow("ESC", "../outside", as_of="2026-11-12"), _lrow("ABS", outside, as_of="2026-11-12"),
               _lrow("LNK", "link", as_of="2026-11-12"), _lrow("SELF", ".", as_of="2026-11-12")]
        lp = os.path.join(root, "l.json")
        json.dump({"forecasts_detail": det}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        why = {e["ticker"]: e["reason"] for e in ex}
        check("994r F1: only the unambiguous sweep is kept", [r["ticker"] for r in rows] == ["ONE"], str((rows, why)))
        check("994r F1: the ambiguous source is excluded, naming both files",
              "ambiguous" in why.get("AMB", "") and "INDICATORS.CSV" in why["AMB"] and "indicators.csv" in why["AMB"], str(why.get("AMB")))
        check("994r F2: a list or number ensemble.json does not crash and is excluded as an unreadable base date",
              all("not an object: base date unreadable" in why.get(t, "") for t in ("LST", "NUM")), str(why))
        check("994r F4: '..' tool or name is refused as unverifiable",
              "not a plain tool and file name" in why.get("DOTS", "") and "not a plain tool and file name" in why.get("BADT", ""), str(why))
        check("994r F4: an escaping, absolute, symlinked or self sweep is excluded with its identity",
              all("not inside the archive" in why.get(t, "") for t in ("ESC", "ABS", "LNK", "SELF")), str(why))
        check("994r F4: a source file that is a symlink leaving the sweep is excluded",
              "resolves outside the sweep" in why.get("SYMF", ""), str(why.get("SYMF")))
        check("994r F2: a list ensemble.json with an unreadable as_of (no cut, base_date lookup runs) does not crash",
              "not an object" in why.get("NOCUT", "") or "no valid" in why.get("NOCUT", ""), str(why.get("NOCUT")))
        check("994r F4: direct call with a separator name is refused",
              E.sigma_last_input_date(os.path.join(d, "one"), {"sigma_source": "pandas-ta/a\\b.csv (x"})[0] is None)


def test_994o_o1_v2_sigma_not_after_as_of():
    """994o o-1: a ledger row whose as_of is earlier than the ensemble base_date (the v2 / naive sigma60 would
    include closes after as_of) is excluded with its identity and reason; base_date equal to or before as_of
    is kept; an unreadable base_date cannot be verified and is excluded."""
    import json as _j
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "late", base_date="2026-11-10", ticker="LATE")
        for _t in ("SAME", "AFTER"):
            _mk_archive(d, "same~" + _t, base_date="2026-11-05", nbars=36, ticker=_t)   # 994p p-2: its sigma CSV ends 2026-11-05
        _mk_archive(d, "nobd", base_date="", ticker="NOBD")
        ledger = os.path.join(d, "led.json")
        _j.dump({"forecasts_detail": [_lrow("LATE", "late", as_of="2026-11-05"), _lrow("SAME", "same~SAME", as_of="2026-11-05"),
                                      _lrow("AFTER", "same~AFTER", as_of="2026-11-09"), _lrow("NOBD", "nobd", as_of="2026-11-05")]},
                open(ledger, "w"))
        rows, excluded, gaps, other = E.load_ledger_rows(ledger, d)
        kept = sorted(r["ticker"] for r in rows)
        check("994o o-1: base_date later than as_of is excluded; equal and earlier are kept; unreadable base_date excluded",
              kept == ["AFTER", "SAME"], str(kept))
        ex = {e["ticker"]: e for e in excluded}
        check("994o o-1: each excluded row carries its identity and a reason naming base_date and as_of",
              set(ex) == {"LATE", "NOBD"} and ex["LATE"]["as_of"] == "2026-11-05"
              and "2026-11-10" in ex["LATE"]["reason"] and "later than as_of 2026-11-05" in ex["LATE"]["reason"]
              and "missing" in ex["NOBD"]["reason"], str(excluded))
        check("994o o-1: the registration states the choice",
              "excluded" in open(os.path.join(ROOT, "docs", "ewma94_day_challenger_prereg.md")).read().split("994o o-1")[-1][:600],
              "registration text missing")


def test_994s_findings():
    import json as _j
    # F1: capture-shaped dir with manifest + ensemble but no realised.json is listed, never scored
    with tempfile.TemporaryDirectory() as d:
        def mk(cut, tk, cell, real=True, man=True, ens=True):
            dp = os.path.join(d, "sweep-cell%d" % cell, cut, tk)
            os.makedirs(os.path.join(dp, "digest"))
            if man:
                open(os.path.join(dp, "manifest.json"), "w").write("{}")
            if real:
                open(os.path.join(dp, "realised.json"), "w").write("{}")
            if ens:
                open(os.path.join(dp, "digest", "ensemble.json"), "w").write("{}")
            return dp
        good = mk("2024-01-05", "AAA", 95)
        inc = mk("2024-01-06", "BBB", 96, real=False)
        low = mk("2024-01-07", "CCC", 5, real=False)
        aft = mk("2023-12-20", "DDD", 97, real=False)
        edge = mk("2023-12-28", "DDE", 97, real=False)
        noman = mk("2024-01-08", "EEE", 98, real=False, man=False)
        noens = mk("2024-01-09", "FFF", 99, real=False, ens=False)
        undated = mk("notadate", "GGG", 100, real=False)
        kept, excl = E.select_captures([d], 91, None, after="2023-12-28")
        ed = dict(excl)
        check("994s F1 complete capture kept, incomplete never kept", kept == [good])
        check("994s F1 in-range incomplete listed with the missing-file reason",
              inc in ed and ed[inc] == "incomplete capture %s: missing realised.json" % inc, str(ed.get(inc)))
        check("994s F1 below-min-cell incomplete listed with cell reason",
              low in ed and "missing realised.json" in ed[low] and "below min-cell 91" in ed[low])
        check("994s F1 screening-window incomplete listed with cutoff reason",
              aft in ed and "missing realised.json" in ed[aft] and "on or before 2023-12-28" in ed[aft])
        check("994s F1 cutoff equal to the screening end is excluded (on or before)",
              edge in ed and "on or before 2023-12-28" in ed[edge])
        check("994s F1 dirs lacking manifest, ensemble or a dated cutoff are not listed",
              noman not in ed and noens not in ed and undated not in ed)
        kept2, excl2 = E.select_captures([d], 91)
        un = os.path.join(d, "nocell-x", "2024-01-10", "HHH")
        os.makedirs(os.path.join(un, "digest"))
        open(os.path.join(un, "manifest.json"), "w").write("{}")
        open(os.path.join(un, "digest", "ensemble.json"), "w").write("{}")
        _k, ex_u = E.select_captures([d], 91)
        check("994s F1 unnumbered incomplete listed with both reasons",
              any(p == un and "missing realised.json" in w and "unnumbered capture" in w for p, w in ex_u))
        # incomplete rerun does not displace the complete capture of the same cutoff/ticker
        d2 = os.path.join(d, "sweep-cell96", "2024-01-05", "AAA", "digest")
        os.makedirs(d2)
        open(os.path.join(os.path.dirname(d2), "manifest.json"), "w").write("{}")
        open(os.path.join(d2, "ensemble.json"), "w").write("{}")
        kept3, excl3 = E.select_captures([d], 91)
        check("994s F1 incomplete rerun does not displace a complete capture", good in kept3)
        check("994s F1 incomplete rerun listed, not superseding", any(p == os.path.dirname(d2) for p, _ in excl3))
    # F2: coverage draw kept when skill undefined
    pairs = [{"ticker": "A", "as_of": "d1", "horizon": "day", "is_naive": 0.0, "is_ch": 1.0,
              "is_v2": 1.0, "in_ch": True, "in_v2": True}]
    sk, cv = R._boot(pairs, "as_of", 10, 1)
    check("994s F2 undefined-skill draws omitted from skill only", sk == [] and len(cv) == 10)
    check("994s F2 coverage value is the draw coverage", all(abs(c - 1.0) < 1e-12 for c in cv))
    mixed = [dict(pairs[0], as_of="d1", is_naive=0.0, in_ch=True),
             dict(pairs[0], as_of="d2", is_naive=2.0, is_ch=1.0, in_ch=False)]
    sk2, cv2 = R._boot(mixed, "as_of", 200, 3)
    check("994s F2 skill list shorter than coverage list when some draws undefined",
          0 < len(sk2) < len(cv2) == 200, "%d %d" % (len(sk2), len(cv2)))
    # 994ab F8: every ticker has a defined skill (naive IS > 0 in each), so EVERY ticker draw must keep both
    # a skill and a coverage value, whichever tickers it resamples.
    tk = [dict(pairs[0], ticker="A", as_of="d1", is_naive=2.0, is_ch=1.0, in_ch=True),
          dict(pairs[0], ticker="B", as_of="d2", is_naive=2.0, is_ch=1.5, in_ch=False)]
    sk3, cv3 = R._boot(tk, "ticker", 50, 3)
    check("994ab F8 every ticker draw keeps a valid skill", len(sk3) == 50 and all(v == v for v in sk3), str(len(sk3)))
    check("994ab F8 every ticker draw keeps a valid coverage", len(cv3) == 50 and all(0.0 <= v <= 1.0 for v in cv3), str(len(cv3)))
    check("994s F2 empty input gives empty lists", R._boot([], "as_of", 5, 1) == ([], []))


def test_995e_non_finite_realised_move():
    import json
    rows = [row("A", "2026-01-01", 0.5, 0.01, 0.01), row("B", "2026-01-01", float("nan"), 0.01, 0.01),
            row("C", "2026-01-01", float("inf"), 0.01, 0.01), row("D", "2026-01-01", None, 0.01, 0.01),
            row("E", "2026-01-01", float("-inf"), 0.01, 0.01)]
    pairs, excluded, _o = E.score_rows(rows)
    check("995e e-2: only the finite realised move is paired", [p["ticker"] for p in pairs] == ["A"], str(pairs))
    check("995e e-2: each bad row is listed with the realised-move reason before pairing",
          sorted(e["ticker"] for e in excluded) == ["B", "C", "D", "E"]
          and all(e["reason"] == "missing or non-finite realised move" for e in excluded), str(excluded))
    try:
        json.dumps(pairs, allow_nan=False); ok = True
    except ValueError:
        ok = False
    check("995e e-2: the paired rows serialise as standard JSON (no NaN/Infinity)", ok)
    pairs2, ex2, _ = E.score_rows([row("F", "2026-01-01", float("nan"), 0.01, 0)])
    check("995e e-2: a double-bad row is listed once", pairs2 == [] and len(ex2) == 1)

def test_995f_nonfinite_interval_score():
    import json
    rows = [row("OK", "2026-01-01", 0.5, 0.01, 0.01), row("BIG", "2026-01-02", 1e308, 0.01, 0.01),
            row("NEG", "2026-01-03", -1e308, 0.01, 0.01), row("OK2", "2026-01-04", 3.0, 0.01, 0.01)]
    rows += [row("NAIVEOK", "2026-01-05", 2e307, 0.01, 0.01, naive=2e307),       # naive finite, challenger and v2 overflow
             row("CHOK", "2026-01-06", 2e307, 2e305, 2e305)]                    # challenger and v2 finite, naive overflows
    pairs, ex, _o = E.score_rows(rows)
    check("995f: a row is excluded when ANY one of the three scores is non-finite (naive-only or challenger-only finite)",
          {"NAIVEOK", "CHOK"} <= {e["ticker"] for e in ex} and not ({"NAIVEOK", "CHOK"} & {p["ticker"] for p in pairs}), str((ex, pairs)))
    ex = [e for e in ex if e["ticker"] not in ("NAIVEOK", "CHOK")]
    check("995f: finite realised moves whose scores overflow are excluded; ordinary rows are kept", [p["ticker"] for p in pairs] == ["OK", "OK2"], str(pairs))
    check("995f: each is listed with identity and the reason", sorted((e["ticker"], e["as_of"], e["reason"]) for e in ex) ==
          [("BIG", "2026-01-02", "non-finite interval score"), ("NEG", "2026-01-03", "non-finite interval score")], str(ex))
    check("995f: ordinary finite scores are unchanged (is_naive equals row_is)", abs(pairs[0]["is_naive"] - E.R.row_is(rows[0], 2.0)) < 1e-12)
    sk = E.A.range_skill(pairs, "ch")
    check("995f: the remaining pairs give a finite RangeSkill that serialises as standard JSON", sk == sk and json.dumps(sk, allow_nan=False) is not None)

_TDS = []


def _td():
    """995 tests on the 994 merge-forward: a temp directory made with TemporaryDirectory (994o o-2 forbids a bare
    mkdtemp in this file); _cleanup_tds() removes every one when the test run ends."""
    td = tempfile.TemporaryDirectory()
    _TDS.append(td)
    return td.name


def _cleanup_tds():
    while _TDS:
        _TDS.pop().cleanup()


def _mk_sweep(d, date, run, ticker=None, files=("manifest.json", "realised.json"), ohlc=True, ens=None, cutoff="same"):
    p = os.path.join(d, "sweeps", date, run)
    os.makedirs(p)
    import json
    with open(os.path.join(p, "ensemble.json"), "w") as fh:
        fh.write(ens if ens is not None else json.dumps({"ticker": ticker, "base_date": date, "sigma_source": "default (no history found)"}))
    for f in files:
        # 995k k-1: a sweep manifest carries its forecast cutoff (default: the directory date)
        body = "{}"
        if f == "manifest.json" and cutoff is not None:
            body = json.dumps({"ticker": ticker, "cutoff": date if cutoff == "same" else cutoff})
        open(os.path.join(p, f), "w").write(body)
    if ohlc:
        os.makedirs(os.path.join(p, "collected", "pandas-ta"))
        open(os.path.join(p, "collected", "pandas-ta", "indicators.csv"), "w").write("Date,Open,High,Low,Close\n")
    return p

def test_995k_manifest_cutoff_identity():
    """995k k-1: a sweep is keyed, staged and scored under its MANIFEST forecast cutoff, not the archive
    directory date (a sweep finished after midnight UTC sits in the next day's directory)."""
    import json
    d = _td()
    late = _mk_sweep(d, "2026-11-22", "0005__sweep-a", "AAA.CA", cutoff="2026-11-21T20:00:00",
                     ens=json.dumps({"ticker": "AAA.CA", "base_date": "2026-11-21", "sigma_source": "default (no history found)"}))
    sweeps, excl = E.select_ledger_sweeps([d])
    check("k-1: kept identity is the manifest cutoff (2026-11-21), not the directory date",
          [(s[0], s[1]) for s in sweeps] == [("2026-11-21", "AAA.CA")] and excl == [], str((sweeps, excl)))
    tmp = _td()
    staged = E.stage_ledger(sweeps, tmp)
    check("k-1: staged under <manifest cutoff>/<TICKER>",
          len(staged) == 1 and os.path.relpath(staged[0], tmp) == os.path.join("2026-11-21", "AAA.CA"), str(staged))
    _rows, gaps = E.R.bs.score_capture(staged[0])
    check("k-1: the shared scorer's identity gate accepts the staged capture",
          not any("manifest ticker/cutoff" in str(g) for g in gaps), str(gaps))
    # same manifest cutoff and ticker in two directories: one kept, the other superseded
    dup = _mk_sweep(d, "2026-11-21", "2300__sweep-b", "AAA.CA", cutoff="2026-11-21")
    sweeps2, excl2 = E.select_ledger_sweeps([d])
    check("k-1: dedup is by manifest cutoff and ticker (two sweeps, one kept, one superseded)",
          len(sweeps2) == 1 and len(excl2) == 1 and "superseded" in excl2[0][1], str((sweeps2, excl2)))
    # a manifest with no valid cutoff, an unreadable one and a compact date are excluded with a reason
    d3 = _td()
    nocut = _mk_sweep(d3, "2026-11-23", "r1", "BBB.CA", cutoff=None)
    open(os.path.join(nocut, "manifest.json"), "w").write("{}")
    bad = _mk_sweep(d3, "2026-11-24", "r2", "CCC.CA", cutoff="not-a-date")
    compact = _mk_sweep(d3, "2026-11-25", "r3", "DDD.CA", cutoff="20261125")
    slash = _mk_sweep(d3, "2026-11-27", "r5", "FFF.CA", cutoff="2026/11/27")
    month13 = _mk_sweep(d3, "2026-11-28", "r6", "GGG.CA", cutoff="2026-13-01")
    junk = _mk_sweep(d3, "2026-11-26", "r4", "EEE.CA")
    open(os.path.join(junk, "manifest.json"), "w").write("[not json")
    sweeps3, excl3 = E.select_ledger_sweeps([d3])
    why = dict(excl3)
    check("k-1: no/invalid/compact/slash/month-13/unreadable manifest cutoff: all six excluded, none kept",
          sweeps3 == [] and len(excl3) == 6 and "valid forecast cutoff" in why[slash] and "valid forecast cutoff" in why[month13] and "valid forecast cutoff" in why[nocut] and "valid forecast cutoff" in why[bad]
          and "valid forecast cutoff" in why[compact] and "unreadable manifest.json" in why[junk], str(excl3))

def test_995i_findings():
    """995i i-1: the registered cutoff bound; i-2: --source ledger discovers the sweep layout."""
    # i-1: a cell-91 capture at or before 2023-12-28 is excluded with a reason, before the dedup
    d = _td()
    old = _mk_capture(d, "z", 91, "2023-12-28", "AAA")
    new = _mk_capture(d, "a", 91, "2023-12-29", "AAA")
    oth = _mk_capture(d, "a", 92, "2024-03-01", "BBB")
    kept, excl = E.select_captures([d], 91, None, E.HOLDOUT_AFTER)
    check("i-1: the 2023-12-28 cutoff is excluded, 2023-12-29 and later are kept", sorted(kept) == sorted([new, oth]), str(kept))
    check("i-1: the excluded capture is listed with the bound", len(excl) == 1 and excl[0][0] == old and "2023-12-28" in excl[0][1], str(excl))
    check("i-1: without the bound the old capture is kept (select_captures default unchanged)", old in E.select_captures([d], 91)[0])
    seen = {}
    saved = R.build_rows
    R.build_rows = lambda caps, refs=None, dropped=None, excluded=None, sigma_cut=None: (seen.setdefault("k", list(caps)) and [], [])
    try:
        E.run([d], "cells", 91, None, False, 10, 1)
    finally:
        R.build_rows = saved
    check("i-1: the scoring path (run) applies the bound", old not in seen["k"] and new in seen["k"], str(seen))
    # i-2: ledger layout
    d2 = _td()
    ok = _mk_sweep(d2, "2026-11-20", "0601__sweep-a", "AAA.CA")
    ok_late = _mk_sweep(d2, "2026-11-20", "0701__sweep-b", "AAA.CA")
    norealised = _mk_sweep(d2, "2026-11-21", "0601__sweep-c", "BBB.CA", files=("manifest.json",))
    noohlc = _mk_sweep(d2, "2026-11-22", "0601__sweep-d", "CCC.CA", ohlc=False)
    badjson = _mk_sweep(d2, "2026-11-23", "0601__sweep-e", ens="[")
    notick = _mk_sweep(d2, "2026-11-24", "0601__sweep-f", ens="[]")
    sweeps, excl = E.select_ledger_sweeps([d2])
    check("i-2: only the complete sweep is kept, latest path wins per (date, ticker)", [x[2] for x in sweeps] == [ok_late], str(sweeps))
    why = dict(excl)
    check("i-2: the superseded sweep is listed", "superseded" in why.get(ok, ""), str(excl))
    check("i-2: a sweep without realised.json is excluded naming it", "realised.json" in why.get(norealised, "") and "manifest.json" not in why.get(norealised, ""), str(excl))
    check("i-2: a sweep without OHLC is excluded naming it", "indicators.csv" in why.get(noohlc, ""), str(excl))
    check("i-2: unreadable and ticker-less ensembles are excluded with their own reasons", "unreadable" in why.get(badjson, "") and "no ticker" in why.get(notick, ""), str(excl))
    d4 = _td()
    lo = _mk_sweep(d4, "2026-11-20", "0601__a", "aaa.ca")
    up = _mk_sweep(d4, "2026-11-20", "0701__b", "AAA.CA")
    sw4, ex4 = E.select_ledger_sweeps([d4])
    check("i-2: tickers differing only in case are one observation (later wins, loser listed)", [x[2] for x in sw4] == [up] and [e[0] for e in ex4] == [lo], str((sw4, ex4)))
    check("i-2: every sweep is accounted for (kept + excluded = 6)", len(sweeps) + len(excl) == 6, str((len(sweeps), len(excl))))
    # a numbered capture tree is not a ledger sweep and is not picked up
    d3 = _td()
    _mk_capture(d3, "a", 91, "2026-01-05", "AAA")
    check("i-2: the cells layout is not discovered as a ledger sweep", E.select_ledger_sweeps([d3]) == ([], []))
    # run(): the ledger source stages the layout the scorer reads and reports counts, never an empty silent list
    seen2 = {}
    R.build_rows = lambda caps, refs=None, dropped=None, excluded=None, sigma_cut=None: (seen2.update(k=list(caps), ok=[os.path.exists(os.path.join(c, "digest", "ensemble.json")) and os.path.exists(os.path.join(c, "realised.json")) and os.path.exists(os.path.join(c, "collected", "pandas-ta", "indicators.csv")) for c in caps], names=[os.path.join(os.path.basename(os.path.dirname(c)), os.path.basename(c)) for c in caps]) or [], [])
    try:
        c, ex, other, res, cond, info = E.run([d2], "ledger", 91, None, False, 10, 1)
    finally:
        R.build_rows = saved
    check("i-2: the scorer receives the staged <date>/<TICKER> layout with all scoring inputs", seen2.get("ok") == [True] and seen2.get("names") == [os.path.join("2026-11-20", "AAA.CA")], str(seen2))
    check("i-2: counts cover kept and excluded sweeps", info["found"] == 6 and info["kept"] == 1 and len(info["excluded"]) == 5, str(info["found"]))
    check("i-2: staged copies are removed after scoring", not os.path.exists(seen2["k"][0]))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--captures", d2, "--source", "ledger", "--min-cell", "1"])
    out = buf.getvalue()
    check("i-2: --source ledger with an unused --min-cell runs and prints each excluded sweep with its reason",
          rc == 0 and out.count("excluded capture:") == 5 and "captures found 6, kept 1, excluded 5" in out, out[:300])

def test_995j_unsafe_ledger_ticker():
    d = _td()
    sep = _mk_sweep(d, "2026-11-20", "0601__a", "AAA/BBB")
    bsl = _mk_sweep(d, "2026-11-21", "0601__b", "AAA\\BBB")
    ab = _mk_sweep(d, "2026-11-22", "0601__c", "/etc/passwd")
    dd = _mk_sweep(d, "2026-11-23", "0601__d", "..")
    ok = _mk_sweep(d, "2026-11-24", "0601__e", "AAA.CA")
    kept, excl = E.select_ledger_sweeps([d])
    why = dict(excl)
    check("j-1: only the ordinary .CA symbol is kept", [(k[1], k[2]) for k in kept] == [("AAA.CA", ok)], str(kept))
    for name, path in (("separator", sep), ("backslash", bsl), ("absolute", ab), ("dotdot", dd)):
        check("j-1: %s ticker is excluded with the path-safety reason" % name, "not a safe path component" in why.get(path, ""), str(excl))
    check("j-1: every sweep is accounted for", len(kept) + len(excl) == 5, str((len(kept), len(excl))))
    check("j-1: no staged path can leave the staging root", all(".." not in k[1] and "/" not in k[1] for k in kept))
    check("j-1: helper accepts AAA.CA and a dotted name that only contains dots", not E._unsafe_ticker("AAA.CA") and not E._unsafe_ticker("A..B"))
    check("j-1: helper refuses a drive path and a drive-relative name", E._unsafe_ticker("C:\\x") and E._unsafe_ticker("C:x"))

def test_995l_l1_fit_and_score_report_dropped_rows():
    """995l l-1: replay_band_candidates main() fit and score pass a dropped list to build_rows and report each
    dropped row with its reason (print and JSON). The scoring inputs are unchanged."""
    import json as _j
    import unittest.mock as um
    seen = {}
    drop = [{"cell": 91, "ticker": "AAA", "as_of": "2026-01-05", "horizon": "day", "reason": "not matured (status pending)"},
            {"cell": 91, "ticker": "BBB", "as_of": "2026-01-05", "horizon": "day", "reason": "dividend gap inside the horizon"}]
    def fake_build(caps, ref=None, dropped=None, excluded=None, sigma_cut=None):
        seen["dropped"] = dropped
        if dropped is not None:
            dropped.extend(dict(x) for x in drop)
        return [{"r": 1}], ["g1"]
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "fit.json")
        frz = os.path.join(d, "frozen.json")
        _j.dump({"frozen": {"k": 1}}, open(frz, "w"))
        sj = os.path.join(d, "score.json")
        with um.patch.object(R, "build_rows", fake_build), um.patch.object(R.A, "find_captures", lambda c, m: ["capA"]), \
                um.patch.object(R, "select", lambda rows: ({"k": 1}, [])), um.patch.object(R, "render_fit", lambda f, t: "FIT"), \
                um.patch.object(R, "score_rows", lambda rows, frozen: rows), um.patch.object(R, "evaluate", lambda p, reps, seed: {"p": p}), \
                um.patch.object(R, "render_score", lambda *a: "SCORE"), um.patch.object(R, "keep_verdict", lambda res: ("v", [])):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = R.main(["fit", "--captures", d, "--out", out])
            fit_out = buf.getvalue()
            check("995l l-1: fit passes a dropped list to build_rows (not None)", isinstance(seen["dropped"], list))
            check("995l l-1: fit prints every dropped row with its reason",
                  "dropped: cell 91 AAA 2026-01-05 day: not matured (status pending)" in fit_out
                  and "dropped: cell 91 BBB 2026-01-05 day: dividend gap inside the horizon" in fit_out and rc == 0, fit_out)
            check("995l l-1: fit JSON carries the dropped rows", _j.load(open(out))["dropped"] == drop)
            seen.clear()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                R.main(["score", "--frozen", frz, "--captures", d, "--json", sj])
            sc_out = buf.getvalue()
            check("995l l-1: score passes a dropped list to build_rows (not None)", isinstance(seen["dropped"], list))
            check("995l l-1: score prints every dropped row with its reason",
                  "dropped: cell 91 AAA 2026-01-05 day: not matured (status pending)" in sc_out
                  and "dropped: cell 91 BBB 2026-01-05 day: dividend gap inside the horizon" in sc_out, sc_out)
            check("995l l-1: score JSON carries the dropped rows and the unchanged results",
                  _j.load(open(sj))["dropped"] == drop and _j.load(open(sj))["results"] == {"p": [{"r": 1}]})

def test_995m_f1_inverted_bound_is_for_cell_scoring_only():
    """995m F1: the ledger source ignores both cell bounds, so --max-cell 90 with the default
    minimum 91 must reach ledger discovery (run), not return 2; cell scoring keeps the refusal."""
    class _Reached(Exception):
        pass
    calls = []
    orig = E.run
    def stub(captures, source, min_cell, max_cell, *a, **k):
        calls.append((source, min_cell, max_cell))
        raise _Reached()
    E.run = stub
    d = _td()
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            try:
                rc = E.main(["score", "--captures", d, "--source", "ledger", "--max-cell", "90"])
            except _Reached:
                rc = "reached"
            calls_ledger = list(calls)
            del calls[:]
            rc_cells = E.main(["score", "--captures", d, "--max-cell", "90"])
    finally:
        E.run = orig
    check("995m F1: a ledger score with --max-cell 90 proceeds to discovery (run is reached)",
          rc == "reached" and calls_ledger == [("ledger", 91, 90)], str((rc, calls_ledger)))
    check("995m F1: cell scoring with an inverted pair is still refused (2) and reads nothing",
          rc_cells == 2 and calls == [], str((rc_cells, calls)))
    # the boundary: min == max is one cell and is valid
    calls[:] = []
    E.run = stub
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                rc_eq = E.main(["score", "--captures", d, "--min-cell", "91", "--max-cell", "91"])
            except _Reached:
                rc_eq = "reached"
    finally:
        E.run = orig
    check("995m F1: min-cell equal to max-cell is accepted for cell scoring", rc_eq == "reached" and calls == [("cells", 91, 91)], str((rc_eq, calls)))
    check("995m F1: the refusal text is kept", "above --max-cell" in buf.getvalue(), buf.getvalue())

def test_995o_incomplete_captures_and_staging_failures():
    import json
    import stat
    # 1: manifest + digest/ensemble.json, no realised.json: listed with the reason, filters and dedup kept
    d = _td()
    def cap(name, cutoff, tk, files=("manifest.json", "realised.json")):
        p = os.path.join(d, name, cutoff, tk)
        os.makedirs(os.path.join(p, "digest"))
        for f in files:
            open(os.path.join(p, f), "w").write("{}")
        open(os.path.join(p, "digest", "ensemble.json"), "w").write("{}")
        return p
    inc = cap("x-cell91", "2026-01-05", "AAA", files=("manifest.json",))
    good = cap("x-cell91", "2026-01-05", "BBB")
    inc_hi = cap("x-cell95", "2026-01-06", "CCC", files=("manifest.json",))       # above max-cell 92
    inc_lo = cap("x-cell70", "2026-01-07", "DDD", files=("manifest.json",))       # below min-cell 91
    inc_un = cap("x-nocell", "2026-01-08", "EEE", files=("manifest.json",))       # unnumbered
    inc_old = cap("x-cell91", "2023-06-01", "FFF", files=("manifest.json",))      # not after the holdout bound
    inc_tmp = os.path.join(d, ".tmp-x-cell91", "2026-01-09", "GGG")
    os.makedirs(os.path.join(inc_tmp, "digest")); open(os.path.join(inc_tmp, "manifest.json"), "w").write("{}"); open(os.path.join(inc_tmp, "digest", "ensemble.json"), "w").write("{}")
    nodate = os.path.join(d, "x-cell91", "notadate", "HHH")
    os.makedirs(os.path.join(nodate, "digest")); open(os.path.join(nodate, "manifest.json"), "w").write("{}"); open(os.path.join(nodate, "digest", "ensemble.json"), "w").write("{}")
    kept, excl = E.select_captures([d], 91, 92, E.HOLDOUT_AFTER)
    why = dict(excl)
    check("995o 1: the incomplete in-scope capture is listed as missing realised.json and not kept",
          "missing realised.json" in why.get(inc, "") and inc not in kept and good in kept, str((kept, excl)))
    check("995o 1: cell and date filters still apply first (reasons unchanged for out-of-range, unnumbered, pre-bound)",
          "above max-cell" in why[inc_hi] and "below min-cell" in why[inc_lo] and "unnumbered capture" in why[inc_un]
          and ("holdout bound" in why[inc_old] or "screening window" in why[inc_old]), str(why))
    check("995o 1: a .tmp- path and a non-dated parent are not capture-shaped and stay unlisted", inc_tmp not in why and nodate not in why, str(why))
    # dedup: an incomplete later rerun neither displaces nor supersedes the complete capture
    rr = cap("z-cell91", "2026-01-05", "BBB", files=("manifest.json",))
    kept2, excl2 = E.select_captures([d], 91, 92, E.HOLDOUT_AFTER)
    check("995o 1: an incomplete later rerun does not displace the complete capture, and is listed",
          good in kept2 and "missing realised.json" in dict(excl2).get(rr, "") and not any("superseded" in w for _, w in excl2), str((kept2, excl2)))
    # 2: per-sweep staging failure
    d2 = _td()
    s1 = _mk_sweep(d2, "2026-11-21", "r1", "AAA.CA", cutoff="2026-11-21")
    s2 = _mk_sweep(d2, "2026-11-22", "r2", "BBB.CA", cutoff="2026-11-22")
    s3 = _mk_sweep(d2, "2026-11-23", "r3", "CCC.CA", cutoff="2026-11-23")
    os.remove(os.path.join(s2, "realised.json")); os.mkdir(os.path.join(s2, "realised.json"))   # a directory where a file belongs
    sweeps, ex0 = E.select_ledger_sweeps([d2])
    check("995o 2: discovery still accepts the sweep whose realised.json is a directory", len(sweeps) == 3 and ex0 == [], str((sweeps, ex0)))
    tmp = _td()
    fails = []
    staged = E.stage_ledger(sweeps, tmp, fails)
    check("995o 2: the bad sweep is recorded with its path and a reason, the others are staged",
          len(staged) == 2 and len(fails) == 1 and fails[0][0] == s2 and fails[0][1].startswith("staging failed:"), str((staged, fails)))
    check("995o 2: the partial staged directory of the failed sweep is removed", not os.path.exists(os.path.join(tmp, "2026-11-22", "BBB.CA")), str(os.listdir(tmp)))
    raised = False
    try:
        E.stage_ledger(sweeps, _td())
    except OSError:
        raised = True
    check("995o 2: without a failures list the error still propagates (existing contract)", raised)
    # an unreadable file (copy raises PermissionError) is handled the same way
    os.rmdir(os.path.join(s2, "realised.json")); open(os.path.join(s2, "realised.json"), "w").write("{}")
    real_copy = E.shutil.copy
    def flaky(src, dst, *a, **k):
        if os.sep + "r1" + os.sep in src and src.endswith("realised.json"):
            raise PermissionError("denied")
        return real_copy(src, dst, *a, **k)
    E.shutil.copy = flaky
    try:
        fails2 = []
        staged2 = E.stage_ledger(sweeps, _td(), fails2)
    finally:
        E.shutil.copy = real_copy
    check("995o 2: an unreadable realised.json (PermissionError) is recorded and the rest staged",
          len(staged2) == 2 and len(fails2) == 1 and fails2[0][0] == s1 and "PermissionError" in fails2[0][1], str(fails2))
    # run(): the failed sweep is listed among the excluded captures, counted, and run does not raise
    os.remove(os.path.join(s2, "realised.json")); os.mkdir(os.path.join(s2, "realised.json"))
    saved = E.R.build_rows
    E.R.build_rows = lambda caps, caps2, dropped=None, excluded=None, sigma_cut=None: ([], [])
    # 995p F3: run() stages into THIS test's own temp root (tempfile.tempdir is pointed at it for the call), and the
    # cleanup assertion below looks only there, never at other ledger-sweeps-* directories of the system tempdir
    own_root = _td()
    old_tempdir, staged_made = tempfile.tempdir, []
    real_rmtree = shutil.rmtree
    def spy_rmtree(path, *a, **k):
        # the staging directory is recorded when run removes it (a spy on mkdtemp would itself be a bare
        # mkdtemp use, which 994o o-2 forbids in this file)
        if os.path.basename(str(path)).startswith("ledger-sweeps-"):
            staged_made.append(str(path))
        return real_rmtree(path, *a, **k)
    tempfile.tempdir = own_root
    shutil.rmtree = spy_rmtree
    try:
        c, excluded, other, res, cond, info = E.run([d2], "ledger", 91, None, False, 10, 1)
    finally:
        shutil.rmtree = real_rmtree
        tempfile.tempdir = old_tempdir
        E.R.build_rows = saved
    check("995o 2: run reports the staging failure as an excluded capture with the reason and counts it",
          any(e[0] == s2 and e[1].startswith("staging failed: IsADirectoryError") for e in info["excluded"]) and info["found"] == 3 and info["kept"] == 2, str(info))
    check("995o 2 (995p F3): this run's staging directory was created under its own root and is gone after run",
          len(staged_made) == 1 and os.path.dirname(staged_made[0]) == own_root and not os.path.exists(staged_made[0])
          and not [n for n in os.listdir(own_root) if n.startswith("ledger-sweeps-")], str((staged_made, os.listdir(own_root))))
    shutil.rmtree(own_root, ignore_errors=True)
    # 3: the corrected provenance wording is in the prereg
    pr = open(os.path.join(ROOT, "docs", "ewma94_day_challenger_prereg.md"), encoding="utf-8").read()
    check("995o 3: the prereg states both sigma sources and that the histories may differ",
          "A._sigma60" in pr and "sigma60_daily" in pr and "R.read_ohlc" in pr and ("may therefore differ" in pr or "do NOT share a source" in pr), "")
    check("995o 3: the false common-source claims are gone",
          "same OHLC history source as the scorers use for the v2 sigma" not in pr and "same OHLC source as v2's sigma" not in pr)

def test_995b_scorer_gaps_propagate():
    """995b: a capture the scorer rejects (identity mismatch) shows the scorer's reason in the
    report text and in the JSON gaps; a capture that scores is unchanged."""
    import json
    d = _td()
    bad = _mk_capture(d, "a", 91, "2026-01-05", "ETEL")
    good = _mk_capture(d, "b", 92, "2026-01-06", "COMI")
    why = "ETEL: realised ticker 'COMI' != ensemble ticker 'ETEL' - skipped"
    naive = {"entrant": "naive-range", "status": "matured", "dividend_gap": None, "ticker": "COMI",
             "as_of": "2026-01-06", "horizon": "day", "realized_move_pct": 1.0,
             "range_low_pct": -2.0, "range_high_pct": 2.0}
    def fake_score(staged):
        if os.sep + "ETEL" in staged or staged.rstrip(os.sep).endswith("ETEL") or "ETEL" in staged:
            return [], [why]
        return [dict(naive)], ["noise on a valid capture"]
    saved = (R.bs.score_capture, R.A._stage, R._extend_realised, R.sigmas, R.bs.load_json)
    R.bs.score_capture = fake_score
    R.A._stage = lambda cap, mode, tmp: cap
    R._extend_realised = lambda staged, px: False
    R.sigmas = lambda ohlc: {"s60": 0.01, "ewma94": 0.011}
    R.bs.load_json = lambda path: {"base_date": "2026-01-01", "sigma60_daily": 0.01}
    try:
        rows, gaps = R.build_rows([bad, good], [])
        c, ex, other, res, cond, info = E.run([d], "cells", 91, None, False, 10, 1)
    finally:
        R.bs.score_capture, R.A._stage, R._extend_realised, R.sigmas, R.bs.load_json = saved
    check("995b: the rejected capture's reason is in the build_rows gaps", why in gaps, str(gaps))
    check("995b: a capture that scores adds no scorer gap and keeps its row",
          "noise on a valid capture" not in gaps and [r["ticker"] for r in rows] == ["COMI"], str((gaps, rows)))
    out = E.render("cells", False, info, c, ex, other, res, cond)
    check("995b: the text report shows the reason for the rejected capture", "capture gap: " + why in out, out)
    check("995b: the JSON gaps carry it", why in info["gaps"] and why in json.dumps({"gaps": info["gaps"]}), str(info["gaps"]))

def test_995k_dropped_rows_accounted():
    """995k k-2: a day row build_rows drops after scoring (pending, invalid, dividend gap) is listed as an
    excluded row with its reason, even when the capture kept other rows; other horizons and other
    entrants are not day rows; build_rows without a dropped list is unchanged."""
    d = _td()
    cap = _mk_capture(d, "a", 91, "2026-01-06", "COMI")
    def nr(**k):
        r = {"entrant": "naive-range", "status": "matured", "dividend_gap": None, "ticker": "COMI",
             "as_of": "2026-01-06", "horizon": "day", "realized_move_pct": 1.0,
             "range_low_pct": -2.0, "range_high_pct": 2.0}
        r.update(k)
        return r
    scored = [nr(),
              nr(status="pending", as_of="2026-01-07"),
              nr(dividend_gap="2026-01-08", as_of="2026-01-08"),
              nr(status="invalid", invalid_reason="split inside the horizon", as_of="2026-01-09"),
              nr(status="pending", horizon="week", as_of="2026-01-10"),
              nr(entrant="other", status="pending", as_of="2026-01-11")]
    saved = (R.bs.score_capture, R.A._stage, R._extend_realised, R.sigmas, R.bs.load_json)
    R.bs.score_capture = lambda staged: ([dict(x) for x in scored], [])
    R.A._stage = lambda c, mode, tmp: c
    R._extend_realised = lambda staged, px: False
    R.sigmas = lambda ohlc: {"s60": 0.01, "ewma94": 0.011}
    R.bs.load_json = lambda path: {"base_date": "2026-01-01", "sigma60_daily": 0.01}
    try:
        rows0, gaps0 = R.build_rows([cap], [])
        lst = []
        rows1, gaps1 = R.build_rows([cap], [], dropped=lst)
        c, ex, other, res, cond, info = E.run([d], "cells", 91, None, False, 10, 1)
    finally:
        R.bs.score_capture, R.A._stage, R._extend_realised, R.sigmas, R.bs.load_json = saved
    check("k-2: build_rows without a list: same rows and gaps as with one", rows0 == rows1 and gaps0 == gaps1, str((rows0, rows1)))
    check("k-2: build_rows lists the pending, dividend-gap, invalid and week rows (4), not the other entrant",
          sorted((x["as_of"], x["horizon"]) for x in lst) == [("2026-01-07", "day"), ("2026-01-08", "day"),
                                                              ("2026-01-09", "day"), ("2026-01-10", "week")], str(lst))
    day = {e["as_of"]: e["reason"] for e in ex}
    check("k-2: run reports exactly the three dropped DAY rows as excluded rows, with reasons",
          sorted(day) == ["2026-01-07", "2026-01-08", "2026-01-09"]
          and "not matured (status pending)" == day["2026-01-07"]
          and day["2026-01-08"] in ("dividend_gap", "dividend gap inside the horizon")
          and day["2026-01-09"] in ("invalid: split inside the horizon", "not matured (status invalid: split inside the horizon)"), str(ex))   # 994e/994i wording kept on merge
    check("k-2: the kept matured row is still scored", c["rows"] == 1, str(c))
    # the ledger path passes the same list
    dl = _td()
    _mk_sweep(dl, "2026-11-21", "r1", "AAA.CA")
    orig = E.R.build_rows
    def stub(caps, refs=None, dropped=None, excluded=None, sigma_cut=None):
        if dropped is not None:
            dropped.append({"cell": None, "ticker": "AAA.CA", "as_of": "2026-11-21", "horizon": "day", "reason": "not matured (status pending)"})
        return [], []
    E.R.build_rows = stub
    try:
        _c, exl, _o, _r, _cd, _i = E.run([dl], "ledger", 1, None, False, 10, 1)
    finally:
        E.R.build_rows = orig
    check("k-2: the ledger path reports the dropped day row too", [e["reason"] for e in exl] == ["not matured (status pending)"], str(exl))
    out = E.render("cells", False, info, c, ex, other, res, cond)
    check("k-2: the text report counts and lists them", "day rows excluded 3" in out and out.count("excluded row: COMI") == 3, out)


def test_994t_review_findings():
    import json
    # F2: canonical shape is not enough; impossible dates fail all date consumers.
    check("F2: valid calendar dates accepted and impossible dates rejected",
          E._is_real_date("2024-02-29") and not E._is_real_date("2026-11-00")
          and not E._is_real_date("2026-11-31") and not E._is_real_date("2026-02-29"))
    # F3a: a non-string sweep is an identified row-level rejection, not a TypeError.
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw", sigma_source=NOHIST_994P, ticker="A")
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": [dict(_lrow("A", "sw"), sweep=1)]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        check("F3a: non-string sweep is safely excluded", not rows and len(ex) == 1 and "not a string" in ex[0]["reason"], str(ex))
    # F4: with no parsed as_of, the base date is still the effective source-history boundary.
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw", base_date="2026-11-05", nbars=40, sigma_source=SRC_994P, ticker="A")
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": [_lrow("A", "sw", as_of="garbage")]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        check("F4: invalid as_of fallback enforces base-date history boundary", not rows and any("later than boundary" in e["reason"] for e in ex), str(ex))
    # F5: an inverted published band is omitted from its reference column, primary rows survive.
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw", sigma_source=NOHIST_994P, ticker="A")
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": [_lrow("A", "sw", range_low_pct=1.0, range_high_pct=-1.0)]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        pairs, _ex, _o = E.score_rows(rows)
        check("F5/994u F04: inverted published interval is excluded and NOT scored (never both)",
              not rows and not pairs and sum("inverted" in e["reason"] for e in ex) == 1, str((pairs, ex)))
    # A3: timestamps for one cutoff date form one cluster, not distinct timestamp spellings.
    cluster_rows = [dict(as_of="2026-11-05", cluster_key="2026-11-05", ticker="A", horizon="day", in_ch=1, is_naive=2.0, is_ch=1.0),
                    dict(as_of="2026-11-05T00:00:00", cluster_key="2026-11-05", ticker="B", horizon="day", in_ch=0, is_naive=2.0, is_ch=1.0)]
    _bs, _bc = R._boot(cluster_rows, "as_of", 20, 7)
    check("A3: raw timestamp spellings share a canonical cutoff cluster", E.counts(cluster_rows)["clusters"] == 1
          and len(_bc) == 20 and all(c == 0.5 for c in _bc), str(_bc))   # 994u F09: all 20 draws equal 0.5
    # A2: a known sweep ticker must match the ledger row's ticker.
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw", sigma_source=NOHIST_994P, ticker="A")
        ep = os.path.join(d, "sw", "ensemble.json")
        ens = json.load(open(ep)); ens["ticker"] = "OTHER"; json.dump(ens, open(ep, "w"))
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": [_lrow("A", "sw")]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        check("A2: mismatched ledger/sweep ticker is excluded", not rows and any("does not match" in e["reason"] for e in ex), str(ex))
    # F3b: check both ensemble and indicator paths before any read follows a symlink out.
    shutil = __import__("shutil")
    with tempfile.TemporaryDirectory() as root:
        arch = os.path.join(root, "arch"); os.makedirs(arch)
        outside = os.path.join(root, "outside"); os.makedirs(os.path.join(outside, "collected", "pandas-ta"))
        json.dump({"ticker": "A", "base_date": "2026-11-10", "sigma_source": NOHIST_994P}, open(os.path.join(outside, "ensemble.json"), "w"))
        with open(os.path.join(outside, "collected", "pandas-ta", "indicators.csv"), "w") as f: f.write("Date,Open,High,Low,Close\n")
        os.makedirs(os.path.join(arch, "sw"))
        shutil.copy(os.path.join(outside, "ensemble.json"), os.path.join(arch, "sw", "ensemble.json"))
        os.symlink(os.path.join(outside, "collected"), os.path.join(arch, "sw", "collected"))
        lp = os.path.join(root, "ledger.json")
        json.dump({"forecasts_detail": [_lrow("A", "sw")]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, arch)
        check("F3b: escaping indicator symlink is rejected before read", not rows and any("indicator CSV resolves outside" in e["reason"] for e in ex), str(ex))
        arch2 = os.path.join(root, "arch2"); os.makedirs(arch2)
        os.symlink(os.path.join(outside, "ensemble.json"), os.path.join(arch2, "ensemble.json"))
        lp2 = os.path.join(root, "ledger2.json")
        json.dump({"forecasts_detail": [_lrow("A", "")]}, open(lp2, "w"))
        rows2, ex2, _g2, _o2 = E.load_ledger_rows(lp2, arch2)
        check("F3b: escaping ensemble symlink is rejected before opening", not rows2 and any("ensemble.json resolves outside" in e["reason"] for e in ex2), str(ex2))
    # F7: mode-sensitive default restored; no explicit bounds in descriptive mode means 1..90.
    with tempfile.TemporaryDirectory() as d:
        _mk_capture(d, "a", 60, "2026-01-05", "AAA")
        seen=[]; orig=R.build_rows
        R.build_rows=lambda caps, refs=None, excluded=None, dropped=None, sigma_cut=None: (seen.append(list(caps)) or ([], []))
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc=E.main(["score", "--descriptive", "--captures", d, "--counts-only"])
        finally:
            R.build_rows=orig
        check("F7: descriptive defaults to seen cells without explicit bounds", rc == 0 and len(seen) == 1)
        check("994u F08: the kept-capture list includes the cell 60 path", len(seen) == 1 and any("a-cell60" in c for c in seen[0]), str(seen))
    # F6: staged --source ledger path rejects source rows beyond manifest cutoff.
    with tempfile.TemporaryDirectory() as d:
        sp=_mk_sweep(d, "2026-11-05", "r1", "AAA.CA")
        src=os.path.join(sp, "collected", "pandas-ta", "indicators.csv")
        with open(src, "w") as f: f.write("Date,Open,High,Low,Close\n2026-11-06,1,1,1,1\n")
        ens=json.load(open(os.path.join(sp,"ensemble.json"))); ens["sigma_source"]="pandas-ta/indicators.csv (sigma60=0.1)"; json.dump(ens,open(os.path.join(sp,"ensemble.json"),"w"))
        sweeps, sx=E.select_ledger_sweeps([d]); failures=[]
        check("F6/994u F05: discovery excludes a sweep whose sigma source ends after cutoff", sweeps == [] and any("after row as_of" in w for _p, w in sx), str(sx))
        with tempfile.TemporaryDirectory() as stage_dir:
            staged=E.stage_ledger([("2026-11-05", "AAA.CA", sp)], stage_dir, failures)
        check("F6: staged ledger sweep is excluded when sigma source ends after cutoff", staged == [] and failures and "staging failed: ValueError" in failures[0][1], str(failures))


def test_994u_findings():
    import json
    # F03: an undated indicator row ("0") never enters the EWMA bars
    with tempfile.TemporaryDirectory() as d:
        pth = os.path.join(d, "i.csv")
        open(pth, "w").write("Date,Open,High,Low,Close\n0,9,9,9,9\nabc,8,8,8,8\n2026-01-02,1,2,0.5,1.5\n")
        bars = E._read_ohlc_resolved(d, "2026-12-31", {"collected/pandas-ta/indicators.csv": pth})
        check("994u F03: Date=0 and malformed dates are dropped", bars == [(1.0, 2.0, 0.5, 1.5)], str(bars))
    # F06: a null / non-object forecasts_detail entry is skipped, valid rows still read
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw", sigma_source=NOHIST_994P, ticker="A")
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": [None, 5, "x", _lrow("A", "sw")]}, open(lp, "w"))
        rows, ex, gaps, _o = E.load_ledger_rows(lp, d)
        check("994u F06: non-dict entries skipped, valid row kept and gap noted",
              len(rows) == 1 and any("not an object" in g for g in gaps), str((rows, gaps)))
    # F11: a manifest.json symlinked out of the sweep is refused
    with tempfile.TemporaryDirectory() as root:
        sw = os.path.join(root, "sweeps", "2026-11-05", "r1"); os.makedirs(sw)
        out = os.path.join(root, "outside.json"); json.dump({"cutoff": "2026-11-05"}, open(out, "w"))
        os.symlink(out, os.path.join(sw, "manifest.json"))
        c, why = E._manifest_cutoff(sw)
        check("994u F11: manifest.json escaping the sweep is rejected", c is None and "outside the sweep" in why, str((c, why)))
    # F05/F07: an ineligible later rerun does not supersede an earlier eligible sweep; base_date after cutoff refused
    with tempfile.TemporaryDirectory() as d:
        ok = _mk_sweep(d, "2026-11-05", "r1", "AAA.CA")
        bad = _mk_sweep(d, "2026-11-05", "r2", "AAA.CA",
                        ens=json.dumps({"ticker": "AAA.CA", "base_date": "2026-11-09", "sigma_source": "default (no history found)"}))
        sweeps, sx = E.select_ledger_sweeps([d])
        check("994u F05/F07: earlier eligible sweep kept, later post-cutoff-base_date rerun excluded not superseding",
              [x[2] for x in sweeps] == [ok] and any(p == bad and "base_date" in w for p, w in sx)
              and not any("superseded" in w for _p, w in sx), str((sweeps, sx)))
        failures = []
        with tempfile.TemporaryDirectory() as sd:
            staged = E.stage_ledger([("2026-11-05", "AAA.CA", bad)], sd, failures)
        check("994u F07: stage_ledger itself refuses base_date after cutoff", staged == [] and failures and "base_date" in failures[0][1], str(failures))
    # F02: --ledger/--archive with --source cells is refused
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        rc = E.main(["score", "--captures", "x", "--ledger", "l.json", "--archive", "a"])
    check("994u F02: --ledger/--archive refused unless --source ledger", rc == 2 and "need --source ledger" in buf.getvalue(), buf.getvalue())


def test_994v_findings():
    """994v F1-F7 regression tests."""
    import csv
    import json
    raw_load = E.load_ledger_rows
    # F1: Arabic-Indic digits are not a date; ASCII stays valid; calendar validation is kept
    check("994v F1: an Arabic-Indic date is not a real date", E._is_real_date("\u0662\u0660\u0662\u0663-12-28") is False)
    check("994v F1: an ASCII date is still real, an impossible one is not",
          E._is_real_date("2023-12-28") is True and E._is_real_date("2023-02-30") is False)
    # F2: staged OHLC CSVs drop rows whose Date is not a valid calendar date, valid rows kept in order
    d = _td()
    sw = _mk_sweep(d, "2026-11-10", "0001__a", "AAA")
    with open(os.path.join(sw, "collected", "pandas-ta", "indicators.csv"), "w", newline="") as f:
        f.write("Date,Open,High,Low,Close\n0,1,1,1,1\n2026-11-08,2,2,2,2\nabc,3,3,3,3\n2026-11-09,4,4,4,4\n")
    sweeps, _x = E.select_ledger_sweeps([d])
    tmp = _td()
    kept = E.stage_ledger(sweeps, tmp)
    staged = open(os.path.join(kept[0], "collected", "pandas-ta", "indicators.csv")).read().splitlines()
    check("994v F2: the staged CSV keeps only valid-date rows, in order",
          staged == ["Date,Open,High,Low,Close", "2026-11-08,2,2,2,2", "2026-11-09,4,4,4,4"], str(staged))
    check("994v F2: the staged bars no longer contain the Date '0' row",
          [b[3] for b in R.read_ohlc(kept[0], "2026-11-10")] == [2.0, 4.0], str(R.read_ohlc(kept[0], "2026-11-10")))
    # F3: an unusable close history excludes its rows; an independent sweep is still loaded
    d = _td()
    _mk_archive(d, "bad", sigma_source=NOHIST_994P, base_date="2026-10-20")
    _mk_archive(d, "good", sigma_source=NOHIST_994P, base_date="2026-10-20")
    with open(os.path.join(d, "bad", "collected", "pandas-ta", "indicators.csv"), "w", newline="") as f:
        f.write("Date,Open,High,Low,Close\n2026-10-01,1,1,1,1e300\n2026-10-02,1,1,1,1e-300\n")
    for sname, tk in (("bad", "BAD"), ("good", "GOOD")):
        ep = os.path.join(d, sname, "ensemble.json")
        e_ = json.load(open(ep)); e_["ticker"] = tk; json.dump(e_, open(ep, "w"))
    lp = os.path.join(d, "led.json")
    json.dump({"forecasts_detail": [_lrow("BAD", "bad", as_of="2026-10-20"), _lrow("GOOD", "good", as_of="2026-10-20")]}, open(lp, "w"))
    try:
        rows, ex, _g, _o = raw_load(lp, d)
        err = None
    except ValueError as e:
        rows, ex, err = [], [], e
    check("994v F3: the unusable history does not abort the load", err is None, str(err))
    check("994v F3: the good sweep is loaded, the bad one is excluded with a reason",
          [r["ticker"] for r in rows] == ["GOOD"] and [e["ticker"] for e in ex] == ["BAD"] and "unusable" in ex[0]["reason"], str((rows, ex)))
    # F4: a matured row with no as_of key follows the null path, no KeyError
    d = _td()
    _mk_archive(d, "sw", sigma_source=NOHIST_994P)
    ep = os.path.join(d, "sw", "ensemble.json")
    e_ = json.load(open(ep)); e_["ticker"] = "T1"; json.dump(e_, open(ep, "w"))
    r_ = _lrow("T1", "sw"); del r_["as_of"]
    lp = os.path.join(d, "led.json")
    json.dump({"forecasts_detail": [r_]}, open(lp, "w"))
    try:
        rows, ex, _g, _o = raw_load(lp, d)
        err = None
    except KeyError as e:
        rows, ex, err = [], [], e
    check("994v F4: a row omitting as_of does not raise KeyError", err is None, str(err))
    json.dump({"forecasts_detail": [dict(r_, as_of=None)]}, open(lp, "w"))
    rows_b, ex_b, _g2, _o2 = raw_load(lp, d)
    # 995w R245-06: the explicit-null rows (rows_b) are compared too, not only the omitted case and the exclusions
    check("994v F4: it is handled like an explicit null as_of (same outcome)",
          [(x["ticker"], x["as_of"]) for x in rows] == [("T1", None)]
          and [(x["ticker"], x["as_of"]) for x in rows_b] == [("T1", None)] and ex == ex_b == [], str((rows, ex, rows_b, ex_b)))
    # F5: an overflowing published reference score never removes the primary pair
    big = row("BIG", "2026-11-10", 1.0, 0.01, 0.02)
    big.update(pub_lo=-1e308, pub_hi=1e308)
    ok = row("OKP", "2026-11-11", 1.0, 0.01, 0.02)
    ok.update(pub_lo=-1.5, pub_hi=4.0)
    pairs, ex, _o = E.score_rows([big, ok])
    check("994v F5: both primary pairs are still scored", [p["ticker"] for p in pairs] == ["BIG", "OKP"], str(pairs))
    check("994v F5: the overflowing reference is reported and left out of the published column",
          "is_pub" not in pairs[0] and any(e["ticker"] == "BIG" and "published reference" in e["reason"] for e in ex), str(ex))
    pc = E.published_column(pairs)
    # 994z F4: no range_skill escape hatch — the exact Winkler score and a finite skill are asserted
    # whatever the skill happens to be (the conditional form skipped both checks when it was None)
    check("994v F5: the published column survives with the valid asymmetric band, exact endpoints and a finite skill",
          pc is not None and pc["rows"] == 1 and pairs[1]["is_pub"] == R.bs.winkler_is(1.0, -1.5, 4.0)
          and pc["range_skill"] is not None and math.isfinite(pc["range_skill"]), str(pc))
    # F6: the staged-ledger path applies the screening cutoff on the manifest cutoff
    d = _td()
    _mk_sweep(d, "2023-12-28", "0001__a", "AAA")
    _mk_sweep(d, "2023-12-29", "0001__b", "AAA")
    _mk_sweep(d, "2023-12-30", "0001__c", "BBB", cutoff="2023-12-28T23:00:00")
    sw, ex = E.select_ledger_sweeps([d], E.SCREEN_END)
    # 994ab F3: the history guard also uses the row as_of, so the 12-30 sweep (base_date 12-30, as_of 12-30,
    # manifest cutoff 12-28) is eligible and staged under its manifest cutoff; only the 12-28 sweep is screened out.
    check("994v F6: 2023-12-28 sweep is excluded; 2023-12-29 and the 12-30 sweep (as_of 12-30, cutoff 12-28) stay eligible",
          [(x[0], x[1]) for x in sw] == [("2023-12-28", "BBB"), ("2023-12-29", "AAA")], str(sw))
    # 994z F1 moved the screening boundary to the row's as_of, so the third sweep (12-30 sweep date,
    # 12-28 manifest cutoff) is now screened on 2023-12-30 and falls out on its own base_date/cutoff
    # mismatch instead; the 12-28 sweep still names the screening-window reason.
    check("994v F6: the screening exclusion names the reason",
          len(ex) == 1 and "on or before 2023-12-28" in ex[0][1], str(ex))
    sw2, ex2 = E.select_ledger_sweeps([d], None)
    check("994v F6: descriptive mode (no bound) applies no screening check: all three stay",
          [x[0] for x in sw2] == ["2023-12-28", "2023-12-28", "2023-12-29"] and ex2 == [], str((sw2, ex2)))
    # F7: the direct loader requires a valid ensemble ticker
    d = _td()
    for name, tk in (("miss", "<absent>"), ("nul", None), ("num", 5), ("blank", "  "), ("ok", "T1")):
        _mk_archive(d, name, sigma_source=NOHIST_994P)
        ep = os.path.join(d, name, "ensemble.json")
        e_ = json.load(open(ep))
        if tk != "<absent>":
            e_["ticker"] = tk
        json.dump(e_, open(ep, "w"))
    lp = os.path.join(d, "led.json")
    json.dump({"forecasts_detail": [_lrow("T1", n) for n in ("miss", "nul", "num", "blank", "ok")]}, open(lp, "w"))
    rows, ex, _g, _o = raw_load(lp, d)
    check("994v F7: only the row whose ensemble names a ticker is scored",
          [r["sweep"] for r in rows] == ["ok"], str(rows))
    check("994v F7: the four others are excluded with the no-valid-ticker reason",
          len(ex) == 4 and all("no valid ticker" in e["reason"] for e in ex), str(ex))


def test_995w_findings():
    """995w R245-01..R245-08 regression tests (R245-04 is in scripts/test_replay_band_candidates.py;
    R245-06 and R245-08 are test-only fixes above)."""
    import json
    import unittest.mock as um
    import shutil
    # R245-01: a non-ASCII manifest cutoff is excluded, not accepted as an ASCII date
    d = _td()
    sw = _mk_sweep(d, "2026-11-06", "r1", "T1", cutoff="\u0662\u0660\u0662\u0666-\u0661\u0661-\u0660\u0666")
    dt, why = E._manifest_cutoff(sw)
    check("995w R245-01: Arabic-Indic manifest cutoff is refused", dt is None and "valid forecast cutoff" in (why or ""), str((dt, why)))
    sweeps, excl = E.select_ledger_sweeps([d])
    check("995w R245-01: the sweep is excluded with the cutoff reason", sweeps == [] and len(excl) == 1 and "valid forecast cutoff" in excl[0][1], str((sweeps, excl)))
    sw2 = _mk_sweep(_td(), "2026-11-06", "r1", "T1")
    check("995w R245-01: an ASCII cutoff still parses", E._manifest_cutoff(sw2) == ("2026-11-06", None))
    # R245-02: a symlinked collected/<tool> or collected is refused before listing; no outside names leak
    root = _td()
    outside = os.path.join(root, "outside")
    os.makedirs(outside)
    for n in ("a.csv", "A.CSV"):
        open(os.path.join(outside, n), "w").write("Date,Close\n2026-11-01,1\n")
    s1 = os.path.join(root, "s1")
    os.makedirs(os.path.join(s1, "collected"))
    os.symlink(outside, os.path.join(s1, "collected", "pandas-ta"))
    ld, why = E.sigma_last_input_date(s1, {"sigma_source": "pandas-ta/a.csv (x"})
    check("995w R245-02: symlinked tool dir is unverifiable, outside file names not listed",
          ld is None and "outside the sweep" in why and "A.CSV" not in why and "ambiguous" not in why, str((ld, why)))
    s2 = os.path.join(root, "s2")
    os.makedirs(s2)
    os.makedirs(os.path.join(outside, "pandas-ta"))
    for n in ("a.csv", "A.CSV"):
        open(os.path.join(outside, "pandas-ta", n), "w").write("x")
    os.symlink(outside, os.path.join(s2, "collected"))
    ld, why = E.sigma_last_input_date(s2, {"sigma_source": "pandas-ta/a.csv (x"})
    check("995w R245-02: symlinked collected dir is unverifiable, no ambiguity listing",
          ld is None and "outside the sweep" in why and "A.CSV" not in why, str((ld, why)))
    # R245-03: a non-dict risk does not abort the load; multiplier 1.0
    for bad in ("shock", ["shock"], 5, True):
        dd = _td()
        sd = _mk_archive(dd, "sw", sigma_source=NOHIST_994P, ticker="T1")
        e_ = json.load(open(os.path.join(sd, "ensemble.json")))
        e_["ticker"] = "T1"
        e_["risk"] = bad
        json.dump(e_, open(os.path.join(sd, "ensemble.json"), "w"))
        lp = os.path.join(dd, "l.json")
        json.dump({"forecasts_detail": [_lrow("T1", "sw")]}, open(lp, "w"))
        try:
            rows, ex, _g, _o = E.load_ledger_rows(lp, dd)
            err = None
        except Exception as e:
            rows, ex, err = [], [], e
        check("995w R245-03: risk=%r does not abort the load, mult 1.0" % (bad,),
              err is None and len(rows) == 1 and rows[0]["mult"] == 1.0, str((err, rows, ex)))
    # R245-08: the ticker-filling test wrapper never writes into a file outside the archive
    root = _td()
    arch = os.path.join(root, "arch")
    os.makedirs(arch)
    out_sd = _mk_archive(root, "outside", sigma_source=NOHIST_994P)
    os.symlink(out_sd, os.path.join(arch, "link"))
    before = open(os.path.join(out_sd, "ensemble.json"), "rb").read()
    lp = os.path.join(root, "l.json")
    json.dump({"forecasts_detail": [_lrow("ESC", "../outside"), _lrow("ABS", out_sd), _lrow("LNK", "link")]}, open(lp, "w"))
    E.load_ledger_rows(lp, arch)
    check("995w R245-08: out-of-archive fixture sweeps are not modified by the wrapper",
          open(os.path.join(out_sd, "ensemble.json"), "rb").read() == before)
    # R245-05: --archive without --ledger is refused (exit 2, names --ledger)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--source", "ledger", "--archive", "/nonexistent", "--captures", "/nonexistent"])
    check("995w R245-05: --archive without --ledger exits 2 naming --ledger", rc == 2 and "--ledger" in buf.getvalue(), buf.getvalue())
    # R245-07: staged and direct routes cut the sigma history at the row's as_of, not the base_date
    dd = _td()
    sd = _mk_archive(dd, "sw", sigma_source=NOHIST_994P, base_date="2026-11-05", ticker="T1")
    e_ = json.load(open(os.path.join(sd, "ensemble.json")))
    e_["ticker"] = "T1"
    json.dump(e_, open(os.path.join(sd, "ensemble.json"), "w"))
    lp = os.path.join(dd, "l.json")
    json.dump({"forecasts_detail": [_lrow("T1", "sw", as_of="2026-11-06")]}, open(lp, "w"))
    drows, dex, _g, _o = E.load_ledger_rows(lp, dd)
    sroot = _td()
    # 994ac F3: manifest cutoff Nov 5, row as_of Nov 6, so using the manifest cutoff for sigma is detectable
    sw = _mk_sweep(sroot, "2026-11-06", "r1", "T1", cutoff="2026-11-05",
                   ens=json.dumps(dict(e_, ticker="T1")))
    shutil.copy(os.path.join(sd, "collected", "pandas-ta", "indicators.csv"), os.path.join(sw, "collected", "pandas-ta", "indicators.csv"))
    seen = []
    orig = R.build_rows

    def spy(*a, **k):
        out = orig(*a, **k)
        seen.extend(out[0])
        return out
    scored = [{"entrant": "naive-range", "status": "matured", "dividend_gap": None, "ticker": "T1", "as_of": "2026-11-06",
               "horizon": "day", "realized_move_pct": 1.0, "range_low_pct": -2.0, "range_high_pct": 2.0}]
    with um.patch.object(R, "build_rows", spy), um.patch.object(R.bs, "score_capture", lambda st: (scored, [])), \
            um.patch.object(R, "_extend_realised", lambda st, p: False), um.patch.object(R.A, "_stage", lambda c, n, t: c):
        E.run([sroot], "ledger", 91, None, False, 10, 1)
    base_cut = R.sigmas(R.read_ohlc(sw, "2026-11-05"))["ewma94"]
    check("995w R245-07: direct route scores one row cut at as_of", len(drows) == 1, str((drows, dex)))
    check("995w R245-07: staged route scores one row", len(seen) == 1, str(seen))
    if drows and seen:
        check("995w R245-07: staged and direct ewma94 sigmas agree (as_of 2026-11-06, base_date 2026-11-05)",
              seen[0]["sig"]["ewma94"] == drows[0]["sig"]["ewma94"] and seen[0]["sig"]["ewma94"] != base_cut,
              str((seen[0]["sig"]["ewma94"], drows[0]["sig"]["ewma94"], base_cut)))


def test_994z_findings():
    """994z F1-F3 regression tests."""
    import json

    def strict(text):
        return json.loads(text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))

    # F1: ONE screening boundary per row, its as_of (producer premise scripts/ledger.py:1031: the
    # ensemble date, else the sweep date), in BOTH routes. A sweep finished after midnight UTC has a
    # sweep date of the next day and a manifest cutoff of the forecast day; the direct loader keeps
    # its row (as_of 2023-12-29) and the staged route must keep the sweep too.
    d = _td()
    _mk_sweep(d, "2023-12-29", "0001__a", "AAA", cutoff="2023-12-28T23:30:00",
              ens=json.dumps({"ticker": "AAA", "base_date": "2023-12-20", "date": "2023-12-29",
                              "sigma60_daily": 0.02, "base_price": 10.0,
                              "sigma_source": "default (no history found)"}))
    _mk_sweep(d, "2023-12-28", "0001__b", "BBB", cutoff="2023-12-29T00:30:00",
              ens=json.dumps({"ticker": "BBB", "base_date": "2023-12-20", "date": "2023-12-28",
                              "sigma60_daily": 0.02, "base_price": 10.0,
                              "sigma_source": "default (no history found)"}))
    sw, ex = E.select_ledger_sweeps([d], E.SCREEN_END)
    check("994z F1: the staged route screens on the row's as_of, not on the manifest cutoff "
          "(a 12-29 row with a 12-28 manifest cutoff is kept, a 12-28 row with a 12-29 manifest cutoff is excluded)",
          [x[1] for x in sw] == ["AAA"] and len(ex) == 1
          and "on or before 2023-12-28" in ex[0][1], str((sw, ex)))
    # the direct loader, on the same two sweeps, keeps and excludes the same rows
    det = [_lrow("AAA", "sweeps/2023-12-29/0001__a", as_of="2023-12-29"),
           _lrow("BBB", "sweeps/2023-12-28/0001__b", as_of="2023-12-28")]
    lp = os.path.join(d, "led.json")
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    rows, dex, _g, _o = E.load_ledger_rows(lp, d, E.SCREEN_END)
    check("994z F1: both routes agree on which row passes the holdout screen",
          [r["ticker"] for r in rows] == [x[1] for x in sw] == ["AAA"]
          and [e["ticker"] for e in dex] == ["BBB"], str((rows, dex, sw)))

    # 994ac F2: every ledger exclusion identity is normalized; a non-finite sweep/ticker/as_of
    # (or a non-string) is None, strings are kept, and the report serializes under strict JSON
    d = _td()
    lp = os.path.join(d, "led.json")
    inf = float("inf")
    json.dump({"forecasts_detail": [
        _lrow(inf, inf, as_of=inf), _lrow(["x"], 5, as_of=7), _lrow("OKT", inf, as_of="2026-11-06")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d, E.SCREEN_END)
    try:
        txt = json.dumps(ex, allow_nan=False)
        ok_ = True
    except ValueError:
        txt, ok_ = "", False
    check("994ac F2: exclusions with a non-finite sweep serialize under strict JSON", ok_ and rows == [] and len(ex) == 3, str(ex))
    check("994ac F2: invalid identity fields are null, valid strings kept",
          ok_ and all(e["sweep"] is None for e in ex) and ex[2]["ticker"] == "OKT" and ex[2]["as_of"] == "2026-11-06"
          and ex[0]["ticker"] is None and ex[1]["as_of"] is None, str(ex))

    # F2: a non-finite as_of never reaches the JSON report as a NaN literal
    d = _td()
    _mk_archive(d, "sw1", sigma_source=NOHIST_994P, ticker="A")
    ep = os.path.join(d, "sw1", "ensemble.json")
    e_ = json.load(open(ep)); e_["ticker"] = "A"; json.dump(e_, open(ep, "w"))
    lp = os.path.join(d, "led.json")
    json.dump({"forecasts_detail": [_lrow("A", "sw1", as_of=float("nan"))]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d, E.SCREEN_END)
    check("994z F2: a non-finite as_of is recorded JSON-safe, with its reason",
          rows == [] and len(ex) == 1 and ex[0]["as_of"] is None
          and "no valid as_of" in ex[0]["reason"], str(ex))
    out = os.path.join(d, "out.json")
    with contextlib.redirect_stdout(io.StringIO()):
        rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d,
                     "--counts-only", "--json", out])
    txt = open(out, encoding="utf-8").read()
    try:
        doc = strict(txt)
        err = None
    except ValueError as e:
        doc, err = None, e
    check("994z F2: the written report is strict JSON (no NaN literal)",
          rc == 0 and err is None and doc["excluded_rows"][0]["as_of"] is None, txt[:300])

    # F3: a scoring-stage exclusion keeps the row's sweep and the report prints it
    r3 = row("A", "2026-11-10", 1.0, 0.01, None)
    r3["sweep"] = "sw9"
    pairs3, ex3, _o3 = E.score_rows([r3])
    check("994z F3: a scoring-stage exclusion record carries the row's sweep",
          pairs3 == [] and len(ex3) == 1 and ex3[0].get("sweep") == "sw9", str(ex3))
    info = {"found": 0, "kept": 0, "excluded": [], "gaps": []}
    txt3 = E.render("ledger", False, info, {"rows": 0, "clusters": 0, "tickers": 0}, ex3, 0, None, None)
    check("994z F3: the text report prints the sweep", "sweep sw9" in txt3, txt3)


def main():
    return _main_checked()


def _main_checked():
    test_994o_helper_directories_removed(_run_all)
    print("test_replay_ewma94_day: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


def _run_all():
    try:
        _run_all_tests()
    finally:
        _cleanup_tds()


def test_994x_findings():
    import json
    # F4: an absolute sweep reference is rejected even when it points inside the archive;
    # a relative one still passes
    root = _td()
    d = os.path.join(root, "arch")
    os.makedirs(d)
    sd = _mk_archive(d, "rel", sigma_source=NOHIST_994P)
    e_ = json.load(open(os.path.join(sd, "ensemble.json")))
    e_["ticker"] = "REL"
    json.dump(e_, open(os.path.join(sd, "ensemble.json"), "w"))
    lp = os.path.join(root, "l.json")
    json.dump({"forecasts_detail": [_lrow("REL", "rel"), _lrow("ABSIN", os.path.realpath(sd))]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    why = {e["ticker"]: e["reason"] for e in ex}
    check("994x F4: relative sweep kept, absolute sweep inside the archive rejected",
          [r["ticker"] for r in rows] == ["REL"] and "not inside the archive" in why.get("ABSIN", ""), str((rows, why)))
    # 994y: a Windows drive-letter sweep (C:/..., C:\\...) is refused on any OS
    lp = os.path.join(root, "l2.json")
    json.dump({"forecasts_detail": [_lrow("REL", "rel"), _lrow("WIN1", "C:/x/sweep"), _lrow("WIN2", "d:\\x\\sweep"), _lrow("WIN3", "C:rel")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    why = {e["ticker"]: e["reason"] for e in ex}
    check("994y F4: drive-letter sweep references are excluded as not inside the archive",
          [r["ticker"] for r in rows] == ["REL"] and all("not inside the archive" in why.get(t, "") for t in ("WIN1", "WIN2", "WIN3")), str((rows, why)))
    # F5: a non-string risk.level (unhashable list) excludes that row, the rest still load
    dd = _td()
    for name, lvl in (("BADL", ["x"]), ("BADD", {"a": 1}), ("OK", "shock")):
        sd = _mk_archive(dd, name, sigma_source=NOHIST_994P, level=lvl)
        e_ = json.load(open(os.path.join(sd, "ensemble.json")))
        e_["ticker"] = name
        json.dump(e_, open(os.path.join(sd, "ensemble.json"), "w"))
    lp = os.path.join(dd, "l.json")
    json.dump({"forecasts_detail": [_lrow("BADL", "BADL"), _lrow("OK", "OK"), _lrow("BADD", "BADD")]}, open(lp, "w"))
    try:
        rows, ex, _g, _o = E.load_ledger_rows(lp, dd)
        err = None
    except Exception as e:
        rows, ex, err = [], [], e
    why = {e["ticker"]: e["reason"] for e in ex}
    check("994x F5: risk.level of a non-string type does not abort the load; the row is reported",
          err is None and [r["ticker"] for r in rows] == ["OK"] and "risk.level is not a string" in why.get("BADL", "")
          and "risk.level is not a string" in why.get("BADD", ""), str((err, rows, why)))
    # F3 (loader side): every loader exclusion carries the row's sweep
    lp2 = os.path.join(dd, "l2.json")
    json.dump({"forecasts_detail": [_lrow("X", "nowhere", as_of="2026-11-13"), _lrow("Y", "s2", dividend_gap=True),
                                    _lrow("Z", "s3", status="invalid", invalid_reason="r"),
                                    _lrow("W", "s4", range_low_pct=None)]}, open(lp2, "w"))
    _r, ex, _g, _o = E.load_ledger_rows(lp2, dd)
    check("994x F3: loader exclusions carry the sweep",
          {e["ticker"]: e.get("sweep") for e in ex} == {"X": "nowhere", "Y": "s2", "Z": "s3", "W": "s4"}, str(ex))


def _run_all_tests():
    test_994z_findings()
    test_994ab_findings()
    test_994x_findings()
    test_995w_findings()
    test_994v_findings()
    test_994s_findings()
    test_994r_ledger_loader_guards()
    test_994c_non_finite_realised_move()
    test_994e_capture_dividend_gap_records()
    test_994h_capture_gaps_recorded()
    test_994f_ledger_cutoff_scope()
    test_994j_scoring_failure_recorded()
    test_994i_findings()
    test_994k_missing_history_recorded()
    test_994k_cutoff_fallback_chain()
    test_994j_sigma_bound_at_row_as_of()
    test_994p_findings()
    test_994o_o1_v2_sigma_not_after_as_of()
    test_994n_invalid_error_rows_in_exclusion_report()
    test_994t_review_findings()
    test_994u_findings()
    for t in (test_band_arithmetic, test_exclusions, test_conditions, test_cluster_gate,
              test_output_order_and_words, test_capture_selection_and_guards,
              test_out_of_range_cells_not_read, test_ledger_loader, test_994b_findings,
              test_995a_bounds_before_dedup, test_995a_overlap_only_coverage, test_994d_scoring_cutoff_scope,
              test_995e_non_finite_realised_move, test_995f_nonfinite_interval_score, test_995k_manifest_cutoff_identity, test_995i_findings, test_995j_unsafe_ledger_ticker, test_995l_l1_fit_and_score_report_dropped_rows, test_995m_f1_inverted_bound_is_for_cell_scoring_only, test_995o_incomplete_captures_and_staging_failures, test_995b_scorer_gaps_propagate, test_995k_dropped_rows_accounted):
        t()


def test_994b_findings():
    import json
    # item 2: naive baseline independent of the published width; sigma60 fallback; no sigma excluded
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "sw1~A", ticker="A")
        _mk_archive(d, "sw1~B", ticker="B")
        _mk_archive(d, "sw2", sigma60=None, ticker="C")
        ej = os.path.join(d, "sw2", "ensemble.json")
        json.dump({"ticker": "C", "base_date": "2026-11-10", "sigma_daily": 0.03, "sigma_source": SRC_994P, "risk": {"level": "shock"}}, open(ej, "w"))
        _mk_archive(d, "sw3", ticker="D")
        json.dump({"ticker": "D", "base_date": "2026-11-10", "sigma_source": SRC_994P, "risk": {"level": "shock"}}, open(os.path.join(d, "sw3", "ensemble.json"), "w"))
        det = [_lrow("A", "sw1~A"), _lrow("B", "sw1~B", range_low_pct=-30.0, range_high_pct=50.0),
               _lrow("C", "sw2"), _lrow("D", "sw3")]
        lp = os.path.join(d, "ledger.json")
        json.dump({"forecasts_detail": det}, open(lp, "w"))
        rows, ex, gaps, other = E.load_ledger_rows(lp, d)
        by = {r["ticker"]: r for r in rows}
        check("994b: a wide published band does not change the naive half", abs(by["A"]["naive_half"] - cap_half(0.02)) < 1e-12
              and abs(by["B"]["naive_half"] - cap_half(0.02)) < 1e-12, str(by))
        check("994b: sigma60 missing falls back to sigma_daily as the capture scorer does", abs(by["C"]["naive_half"] - cap_half(0.03)) < 1e-12 and cap_half(0.03) == 3.84, str(by.get("C")))
        check("994b: a sweep with no usable sigma is excluded with a reason", "D" not in by
              and [e["ticker"] for e in ex] == ["D"] and "naive sigma60" in ex[0]["reason"], str(ex))
        # same band as the capture arm's naive-range entrant
        ens = {"sigma60_daily": 0.02}
        check("994b/994g: equals the capture scorer's rounded naive-range half", abs(by["A"]["naive_half"] - cap_half(0.02)) < 1e-12)
        # 994g: the review's example, sigma60 = 0.02004: capture half 2.57, not the unrounded 2.5683264
        with tempfile.TemporaryDirectory() as d3:
            _mk_archive(d3, "sw9", sigma60=0.02004, ticker="R")
            lp3 = os.path.join(d3, "ledger.json")
            json.dump({"forecasts_detail": [_lrow("R", "sw9", realized_move_pct=2.57)]}, open(lp3, "w"))
            r3 = E.load_ledger_rows(lp3, d3)[0][0]
            p3 = E.score_rows([r3])[0][0]
            check("994g: sigma60 0.02004 gives naive half 2.57 (not 2.5683264)", r3["naive_half"] == 2.57 and cap_half(0.02004) == 2.57, str(r3["naive_half"]))
            check("994g: a realised move of 2.57 is inside the naive band on the ledger path, as on the capture path",
                  p3["in_naive"] is True and p3["is_naive"] == E.R.row_is(r3, 2.57), str(p3))
            # item 4: non-finite band and realised move refused at load
            with tempfile.TemporaryDirectory() as d2:
                for _t in ("OK", "N1", "N2", "N3", "N4"):
                    _mk_archive(d2, "sw1~" + _t, ticker=_t)
                det = [_lrow("OK", "sw1~OK"), _lrow("N1", "sw1~N1", range_low_pct=float("nan")),
                       _lrow("N2", "sw1~N2", range_high_pct=float("inf")), _lrow("N3", "sw1~N3", realized_move_pct=float("-inf")),
                       _lrow("N4", "sw1~N4", realized_move_pct=float("nan"))]
                lp2 = os.path.join(d2, "ledger.json")
                json.dump({"forecasts_detail": det}, open(lp2, "w"))
                rows, ex, _g, _o = E.load_ledger_rows(lp2, d2)
                check("994b: non-finite band or realised move rows are excluded, the finite row stays",
                      [r["ticker"] for r in rows] == ["OK"] and sorted(e["ticker"] for e in ex) == ["N1", "N2", "N3", "N4"]
                      and all("non-finite" in e["reason"] for e in ex), str(ex))
                pairs, _e, _o = E.score_rows(rows)
                check("994b: scored statistics stay finite", all(math.isfinite(v) for p in pairs for v in (p["is_naive"], p["is_v2"], p["is_ch"])))
                # item 3: counts-only suppression reported apart from the cluster threshold
                info = {"found": 0, "kept": 0, "excluded": [], "gaps": []}
                t10 = E.render("cells", False, info, {"rows": 10, "clusters": 10, "tickers": 1}, [], 0, None, None, counts_only=True)
                check("994b: ten clusters with --counts-only names the flag, not a threshold shortfall",
                      "--counts-only" in t10 and "10 cutoff clusters < 10" not in t10, t10)
                t9 = E.render("cells", False, info, {"rows": 9, "clusters": 9, "tickers": 1}, [], 0, None, None)
                check("994b: fewer than ten clusters without the flag keeps the threshold message", "9 cutoff clusters < 10" in t9 and "--counts-only" not in t9, t9)
                t9c = E.render("cells", False, info, {"rows": 9, "clusters": 9, "tickers": 1}, [], 0, None, None, counts_only=True)
                check("994b: both reasons are shown when both apply", "--counts-only" in t9c and "9 cutoff clusters < 10" in t9c, t9c)


def test_994ab_findings():
    import json
    # F2: a horizon with fewer than two cutoff clusters is rejected; the overlap check stays
    check("994ab F2: one cutoff cluster is not an ok coverage CI", not R.coverage_ci_ok([0.78, 0.82], cutoffs=1))
    check("994ab F2: two clusters with an overlapping CI stay ok", R.coverage_ci_ok([0.78, 0.82], cutoffs=2))
    check("994ab F2: overlap check kept with enough clusters", not R.coverage_ci_ok([0.5, 0.6], cutoffs=5))
    # F4: producer as_of chain: ensemble date, else digest.json date, else sweep dir date
    d = _td()
    p = _mk_sweep(d, "2026-11-05", "r1", "AAA")
    check("994ab F4: no dates falls back to the sweep directory date", E._sweep_as_of(p, {}) == "2026-11-05")
    open(os.path.join(p, "digest.json"), "w").write(json.dumps({"date": "2026-11-06T01:00:00"}))
    check("994ab F4: digest.json date precedes the directory date", E._sweep_as_of(p, {}) == "2026-11-06")
    check("994ab F4: ensemble date precedes digest.json date", E._sweep_as_of(p, {"date": "2026-11-07"}) == "2026-11-07")
    # F7: a non-finite value never truncates the previous report
    d = _td()
    out = os.path.join(d, "rep.json")
    open(out, "w").write("PREVIOUS")
    orig = E.run
    E.run = lambda *a, **k: ({"clusters": 0}, [], 0, {"x": float("nan")}, None, {"found": 0, "kept": 0, "excluded": [], "gaps": []})
    origr = E.render
    E.render = lambda *a, **k: ""
    try:
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                E.main(["score", "--descriptive", "--captures", d, "--json", out])
        except ValueError:
            pass
    finally:
        E.run, E.render = orig, origr
    check("994ab F7: previous report intact after a non-finite value", open(out).read() == "PREVIOUS")
    check("994ab F7: no temp file left", [f for f in os.listdir(d) if ".tmp-" in f] == [])


if __name__ == "__main__":
    sys.exit(main())
