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
    # 991i i-5: v2_sigma must be finite and strictly positive; valid positive sigmas stay eligible
    bad = [row("NEG", "d1", 1.0, 0.01, -0.02), row("NANV", "d2", 1.0, 0.01, float("nan")),
           row("INFV", "d3", 1.0, 0.01, float("inf")), row("STR", "d4", 1.0, 0.01, "0.02"), row("ZERO", "d6", 1.0, 0.01, 0.0),
           row("OKV", "d5", 1.0, 0.01, 0.02)]
    pb, eb, _ = E.score_rows(bad)
    check("991i i-5: negative, NaN, infinite and string v2 sigmas are excluded with the reason; the positive one scores",
          [p_["ticker"] for p_ in pb] == ["OKV"] and sorted(e["ticker"] for e in eb) == ["INFV", "NANV", "NEG", "STR", "ZERO"]
          and all(e["reason"] == "no usable v2 sigma" for e in eb), str((pb, eb)))
    # 991c c-2: a non-finite or missing realised move is excluded with a reason, valid rows are kept
    rr = [row("OK", "d1", 1.0, 0.01, 0.02), row("NAN", "d1", float("nan"), 0.01, 0.02), row("INF", "d2", float("inf"), 0.01, 0.02),
          row("NONE", "d3", None, 0.01, 0.02), row("OK2", "d4", -0.5, 0.01, 0.02)]
    p3, e3, _ = E.score_rows(rr)
    check("991c c-2: non-finite and missing realised moves are excluded with the reason; finite rows are kept",
          [p["ticker"] for p in p3] == ["OK", "OK2"] and [(e["ticker"], e["reason"]) for e in e3] ==
          [("NAN", "missing or non-finite realised move"), ("INF", "missing or non-finite realised move"), ("NONE", "missing or non-finite realised move")], str((p3, e3)))
    import json as _j
    check("991c c-2: the remaining pairs give finite scores that serialise as standard JSON", _j.dumps(p3, allow_nan=False) is not None)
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
    check("991c c-1: a wide coverage CI that overlaps the band still passes (no width cap)", E.conditions(dict(base, ch_cov_ci_cutoff=[0.65, 0.90]))["coverage_ci_overlaps_0.75_0.85"] is True)
    check("991c c-1: undefined coverage CI is not an overlap", E.conditions(dict(base, ch_cov_ci_cutoff=[None, None]))["coverage_ci_overlaps_0.75_0.85"] is False)
    check("9 clusters is below the minimum", E.conditions(dict(base, cutoffs=9))["clusters_ge_10"] is False)


_ROOTS = []


def _tmp():
    """991m F2: a temporary root owned by a TemporaryDirectory; _cleans_roots removes it when the test ends."""
    td = tempfile.TemporaryDirectory()
    _ROOTS.append(td)
    return td.name


def _cleans_roots(fn):
    def wrapper(*a, **k):
        mark = len(_ROOTS)
        try:
            return fn(*a, **k)
        finally:
            while len(_ROOTS) > mark:
                _ROOTS.pop().cleanup()
    wrapper.__name__ = fn.__name__
    return wrapper


def _fake_rows(n_clusters, per=2):
    rows = []
    for i in range(n_clusters):
        for j in range(per):
            rows.append(row("T%d" % j, "2026-01-%02d" % (i + 1), 0.5 + 0.1 * ((i + j) % 5), 0.012, 0.011))
    return rows


def _run_with(rows, descriptive, reps=200):
    with tempfile.TemporaryDirectory() as d:
        return _run_with_in_directory(rows, descriptive, reps, d)


def _run_with_in_directory(rows, descriptive, reps, d):
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None, dropped=None: (rows, ["capX: no usable pre-cutoff OHLC history"])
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
    d = tempfile.mkdtemp()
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


def test_991l_temporary_directories_are_cleaned():
    old_tempdir = tempfile.tempdir
    try:
        with tempfile.TemporaryDirectory() as root:
            tempfile.tempdir = root
            _run_with(_fake_rows(3), True)
            check("991l F2: _run_with removes its temporary capture tree", os.listdir(root) == [], str(os.listdir(root)))
    finally:
        tempfile.tempdir = old_tempdir


def test_991m_f2_pr_roots_are_cleaned():
    """991m F2: every ledger/capture test this PR added removes its temporary roots (none left under tempdir)."""
    names = ("test_991d_sessions_not_one_excluded", "test_ledger_loader", "test_991a_bounds_before_dedup",
             "test_991a_render_counts_only", "test_991b_naive_and_finite", "test_991b_cutoff_after",
             "test_991h_gaps_and_nonfinite", "test_991k_ledger_loader_findings",
             "test_out_of_range_cells_not_read", "test_991n_ledger_findings",
             "test_995o_incomplete_captures_and_staging_failures",
             "test_991o_ledger_identity_dedup_and_source_guard", "test_991p_ledger_findings")
    old_tempdir = tempfile.tempdir
    try:
        for nm in names:
            with tempfile.TemporaryDirectory() as root:
                tempfile.tempdir = root
                globals()[nm]()
                tempfile.tempdir = old_tempdir
                check("991m F2: %s leaves no temporary root behind" % nm, os.listdir(root) == [], str(os.listdir(root)))
    finally:
        tempfile.tempdir = old_tempdir


def test_991j_f2_descriptive_default_min_cell():
    with tempfile.TemporaryDirectory() as d:
        for cell, ct in ((60, "2026-01-05"), (91, "2026-01-06")):
            p = os.path.join(d, "x-cell%d" % cell, ct, "T0")
            os.makedirs(os.path.join(p, "digest"))
            for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
                open(os.path.join(p, f), "w").write("{}")
        seen = []
        orig = R.build_rows
        R.build_rows = lambda caps, refs=None, excluded=None, dropped=None: seen.append([os.path.basename(os.path.dirname(os.path.dirname(c))) for c in caps]) or ([], [])
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                r1 = E.main(["score", "--captures", d, "--descriptive"])
                r2 = E.main(["score", "--captures", d, "--descriptive", "--min-cell", "61"])
                r3 = E.main(["score", "--captures", d])
                r4 = E.main(["score", "--captures", d, "--min-cell", "60"])
        finally:
            R.build_rows = orig
        check("991j F2: descriptive with no --min-cell reads the seen cell 60 (and not 91); scoring reads 91 (and not 60)",
              (r1, r3) == (0, 0) and seen[0] == ["x-cell60"] and seen[-1] == ["x-cell91"], str((r1, r3, seen)))
        check("991j F2: an explicit descriptive --min-cell is kept (61 drops cell 60); scoring below 91 is still refused",
              r2 == 0 and seen[1] == [] and r4 == 2 and len(seen) == 3, str((r2, r4, seen)))


@_cleans_roots
def test_out_of_range_cells_not_read():
    d = _tmp()   # 991n F7: owned by _tmp and removed by _cleans_roots
    p = os.path.join(d, "x-cell95", "2026-01-05", "T0")
    os.makedirs(os.path.join(p, "digest"))
    for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(p, f), "w").write("{}")
    seen = []
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None, dropped=None: seen.append(list(caps)) or ([], [])
    try:
        E.run([d], "cells", 48, 90, True, 10, 1)
    finally:
        R.build_rows = orig
    check("a cell above max-cell is never passed to the row builder", seen == [[]], str(seen))


def _mk_archive(d, sweep, level="shock", sigma60=0.02, nbars=40):
    import csv
    import json
    sd = os.path.join(d, sweep)
    os.makedirs(os.path.join(sd, "collected", "pandas-ta"))
    json.dump({"base_date": "2026-11-10", "sigma60_daily": sigma60,
               "risk": {"level": level}}, open(os.path.join(sd, "ensemble.json"), "w"))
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
         "range_high_pct": 5.0, "realized_move_pct": 1.0, "sessions": 1}
    r.update(kw)
    return r


@_cleans_roots
def test_991d_sessions_not_one_excluded():
    import json
    d = _tmp()
    _mk_archive(d, "sw1")
    det = [_lrow("A", "sw1"), _lrow("B", "sw1", sessions=2), _lrow("C", "sw1", sessions=0),
           _lrow("D", "sw1", sessions="1"), _lrow("E", "sw1", sessions=True), _lrow("F", "sw1", sessions=1.0)]
    nos = _lrow("G", "sw1")
    del nos["sessions"]
    det.append(nos)
    lp = os.path.join(d, "ledger.json")
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    rows, ex, gaps, other = E.load_ledger_rows(lp, d)
    why = {e["ticker"]: e["reason"] for e in ex}
    check("991d d-3: only sessions == 1 rows are kept (A, F)", sorted(r["ticker"] for r in rows) == ["A", "F"], str(rows and [r["ticker"] for r in rows]))
    check("991d d-3: sessions 2, 0, '1', True and missing are excluded one by one with the value in the reason",
          sorted(why) == ["B", "C", "D", "E", "G"] and all("not 1" in w for w in why.values()) and "2" in why["B"] and "None" in why["G"], str(why))


@_cleans_roots
def test_ledger_loader():
    import json
    d = _tmp()
    _mk_archive(d, "sw1")
    det = [_lrow("A", "sw1"), _lrow("B", "sw1", status="pending"),
           _lrow("C", "sw1", dividend_gap=True), _lrow("D", "sw1", horizon="week"),
           _lrow("E", "sw1", range_low_pct=None), _lrow("F", "missing-sweep"),
           _lrow("G", "sw1", realized_move_pct=None)]
    lp = os.path.join(d, "ledger.json")
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    rows, ex, gaps, other = E.load_ledger_rows(lp, d)
    check("only the matured clean day row is scored", [r["ticker"] for r in rows] == ["A"], str(rows))
    r = rows[0]
    check("991b: naive_half is the registered naive baseline 1.2816 x sigma60 x 1 x 100, not half the published band (4.0)",
          r["naive_half"] == round(1.2816 * 0.02 * 100.0, 2) and r["naive_half"] != 4.0, str(r["naive_half"]))
    check("real comes from realized_move_pct", r["real"] == 1.0)
    check("991i i-2: naive_half carries the scorer's two-decimal endpoint rounding (2.5632 -> 2.56) and the row stays eligible",
          r["naive_half"] == 2.56 and abs(r["naive_half"] - 1.2816 * 2.0) > 1e-4, str(r["naive_half"]))
    check("mult from the sweep risk level", r["mult"] == ens_mod.RISK_MULT["shock"])
    check("v2 sigma from sigma60_daily", r["v2_sigma"] == 0.02)
    check("ewma94 sigma computed from the sweep OHLC", r["sig"]["ewma94"] and r["sig"]["ewma94"] > 0)
    check("other-horizon rows counted", other == 1, str(other))
    check("excluded rows listed with reasons", sorted(e["ticker"] for e in ex) == ["E", "F", "G"]
          and all(e["reason"] for e in ex), str(ex))
    check("skipped pending and dividend_gap counted in gaps", any("2 day rows skipped" in g for g in gaps), str(gaps))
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
    check("run reads the ledger, counts-only gives no stats", c["rows"] == 1 and res is None and len(excluded) == 3, str((c, res)))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d, "--counts-only"])
    out = buf.getvalue()
    check("main ledger path runs and prints counts first", rc == 0 and out.index("COUNTS") < out.index("STATISTICS"), out)
    with contextlib.redirect_stdout(io.StringIO()):
        rc2 = E.main(["score", "--source", "ledger", "--ledger", lp])
    check("--ledger without --archive refused", rc2 == 2)
    check("loader output has no verdict word", not re.search(r"\b(keep|pass|fail|adopt|reject)\b", out, re.I), out)


def _mk_capture(d, root, cell, cutoff, ticker):
    p = os.path.join(d, root + "-cell%d" % cell, cutoff, ticker)
    os.makedirs(os.path.join(p, "digest"))
    for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(p, f), "w").write("{}")
    return p


@_cleans_roots
def test_991a_bounds_before_dedup():
    """991a: an out-of-range rerun of the same (cutoff, ticker) must not displace the in-range
    capture. Paths sort so the OUT-of-range one is lexically later (it would win the dedup)."""
    d = _tmp()
    p91 = _mk_capture(d, "a", 91, "2026-01-05", "AAA")
    p90 = _mk_capture(d, "z", 90, "2026-01-05", "AAA")
    kept, excl = E.select_captures([d], 91)
    check("min-cell: the cell91 capture is kept though the cell90 path sorts later", kept == [p91], str(kept))
    check("min-cell: the cell90 capture is listed with its reason", len(excl) == 1 and excl[0][0] == p90 and "below min-cell 91" in excl[0][1], str(excl))
    d2 = _tmp()
    p90b = _mk_capture(d2, "a", 90, "2026-01-05", "BBB")
    p91b = _mk_capture(d2, "z", 91, "2026-01-05", "BBB")
    kept2, excl2 = E.select_captures([d2], 48, 90)
    check("max-cell: the cell90 capture is kept though the cell91 rerun sorts later", kept2 == [p90b], str(kept2))
    check("max-cell: the cell91 rerun is listed with its reason", len(excl2) == 1 and excl2[0][0] == p91b and "above max-cell 90" in excl2[0][1], str(excl2))
    # dedup among eligible reruns is preserved: the later in-range path wins, the loser is listed
    d3 = _tmp()
    q1 = _mk_capture(d3, "a", 60, "2026-01-05", "CCC")
    q2 = _mk_capture(d3, "z", 70, "2026-01-05", "CCC")
    kept3, excl3 = E.select_captures([d3], 48, 90)
    check("991a eligible reruns: the later path wins", kept3 == [q2], str(kept3))
    check("991a eligible reruns: the loser is listed as superseded", len(excl3) == 1 and excl3[0][0] == q1 and "superseded" in excl3[0][1], str(excl3))
    # one capture per (cutoff, ticker) across different keys is untouched; non-dated and .tmp- paths ignored
    d4 = _tmp()
    k1 = _mk_capture(d4, "a", 60, "2026-01-05", "DDD")
    k2 = _mk_capture(d4, "a", 61, "2026-01-12", "DDD")
    _mk_capture(d4, "a", 62, "not-a-date", "DDD")
    os.makedirs(os.path.join(d4, "x-cell63.tmp-1", "2026-01-05", "EEE", "digest"))
    kept4, excl4 = E.select_captures([d4], 48, 90)
    check("distinct keys all kept, bad cutoff names ignored", kept4 == [k1, k2] and excl4 == [], str((kept4, excl4)))


@_cleans_roots
def test_991a_render_counts_only():
    info = {"found": 0, "kept": 0, "excluded": [], "gaps": []}
    t10 = E.render("cells", False, info, {"rows": 10, "clusters": 10, "tickers": 1}, [], 0, None, None, counts_only=True)
    check("991a: ten clusters with --counts-only names the flag, not a threshold shortfall",
          "--counts-only" in t10 and "10 cutoff clusters < 10" not in t10, t10)
    t9 = E.render("cells", False, info, {"rows": 9, "clusters": 9, "tickers": 1}, [], 0, None, None)
    check("991a: fewer than ten clusters without the flag keeps the threshold message", "9 cutoff clusters < 10" in t9 and "--counts-only" not in t9, t9)
    t9c = E.render("cells", False, info, {"rows": 9, "clusters": 9, "tickers": 1}, [], 0, None, None, counts_only=True)
    check("991a: both reasons are shown when both apply", "--counts-only" in t9c and "9 cutoff clusters < 10" in t9c, t9c)
    import contextlib, io
    orig = E.run
    run_calls = []

    def run_stub(*a_, **k_):
        run_calls.append((a_, k_))
        return ({"rows": 10, "clusters": 10, "tickers": 1}, [], 0, None, None, info)
    E.run = run_stub
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            E.main(["score", "--captures", _tmp(), "--counts-only"])
        with contextlib.redirect_stdout(io.StringIO()):
            E.main(["score", "--captures", _tmp()])
    finally:
        E.run = orig
    # 991o F5: the stub used to ignore every argument; the flag must reach run() itself, not only render()
    def _flag(call):
        a_, k_ = call
        return a_[9] if len(a_) > 9 else k_.get("counts_only")
    check("991o F5: main() forwards --counts-only to run() (True with the flag, False without)",
          len(run_calls) == 2 and _flag(run_calls[0]) is True and _flag(run_calls[1]) is False, str(run_calls))
    check("991a: main() passes the flag: the printed report names --counts-only, not a threshold shortfall",
          "--counts-only" in buf.getvalue() and "10 cutoff clusters < 10" not in buf.getvalue(), buf.getvalue())


@_cleans_roots
def test_991b_naive_and_finite():
    import json
    d = _tmp()
    _mk_archive(d, "sw1")
    _mk_archive(d, "sw2", sigma60=None)
    ej = os.path.join(d, "sw2", "ensemble.json")
    e2 = json.load(open(ej))
    e2["sigma_daily"] = 0.03
    json.dump(e2, open(ej, "w"))
    _mk_archive(d, "sw3", sigma60=None)
    _mk_archive(d, "sw4", sigma60=0.0)
    _mk_archive(d, "sw5", sigma60=-0.01)
    inf, nan = float("inf"), float("nan")
    det = [_lrow("A", "sw1", range_low_pct=-1.0, range_high_pct=1.0),
           _lrow("B", "sw1", range_low_pct=-9.0, range_high_pct=9.0),
           _lrow("C", "sw2"), _lrow("D", "sw3"),
           _lrow("K", "sw4"), _lrow("L", "sw5"),
           _lrow("E", "sw1", range_high_pct=inf), _lrow("F", "sw1", range_low_pct=-inf),
           _lrow("G", "sw1", range_low_pct=nan), _lrow("H", "sw1", realized_move_pct=nan),
           _lrow("I", "sw1", range_high_pct="x"), _lrow("J", "sw1", range_high_pct=True)]
    lp = os.path.join(d, "ledger.json")
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    rows, ex, gaps, other = E.load_ledger_rows(lp, d)
    got = {r["ticker"]: r["naive_half"] for r in rows}
    check("991b: naive_half is independent of the published width (A and B equal)",
          abs(got["A"] - got["B"]) < 1e-12 and got["A"] == round(1.2816 * 2.0, 2), str(got))
    check("991b: sigma_daily fallback when sigma60_daily is absent", got["C"] == round(1.2816 * 3.0, 2), str(got))
    check("991b: no sigma at all is excluded with a reason", "D" not in got and any(e["ticker"] == "D" and "sigma60" in e["reason"] for e in ex), str(ex))
    why = {e["ticker"]: e["reason"] for e in ex}
    check("991b: zero and negative sigma60 are excluded (the naive band would be zero width or negative)",
          "K" not in got and "L" not in got and "sigma60" in why.get("K", "") and "sigma60" in why.get("L", ""), str(why))
    check("991b: non-finite or non-numeric endpoints and realised moves are excluded one by one, with a reason",
          all(t in why and "non-finite" in why[t] for t in "EFGHIJ") and not (set("EFGHIJ") & set(got)), str(why))
    check("991b: the scored rows are exactly A, B, C", sorted(got) == ["A", "B", "C"], str(sorted(got)))
    pairs, _x, _o = E.score_rows(rows)
    check("991b: score_rows still scores them and the naive interval is the zero-centred band",
          len(pairs) == 3 and pairs[0]["in_naive"] == (abs(1.0) <= got["A"]), str(pairs[0]))


@_cleans_roots
def test_991b_cutoff_after():
    d = _tmp()
    a = _mk_capture(d, "a", 95, "2023-12-28", "AAA")
    b = _mk_capture(d, "a", 95, "2023-12-29", "AAA")
    c = _mk_capture(d, "a", 95, "2023-12-27", "BBB")
    kept, excl = E.select_captures([d], 91, None, E.CLEAN_AFTER)
    check("991b: boundary day 2023-12-28 and earlier are excluded, 2023-12-29 kept", kept == [b], str(kept))
    check("991b: each excluded capture is listed with its cutoff reason",
          sorted(x[0] for x in excl) == sorted([a, c]) and all("on or before 2023-12-28" in x[1] for x in excl), str(excl))
    kept0, excl0 = E.select_captures([d], 91)
    check("991b: with no `after` nothing is excluded by date", len(kept0) == 3 and excl0 == [], str((kept0, excl0)))
    # the cutoff filter runs before the dedup: a later 12-28 rerun cannot displace a kept capture (different cutoff keys)
    seen = []
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None, dropped=None: seen.append([os.path.basename(os.path.dirname(x)) for x in caps]) or ([], [])
    try:
        E.run([d], "cells", 91, None, False, 10, 1)
        E.run([d], "cells", 91, None, True, 10, 1)
    finally:
        R.build_rows = orig
    check("991b: the pre-registered run passes only the 2023-12-29 capture; the descriptive run keeps all three",
          seen == [["2023-12-29"], ["2023-12-27", "2023-12-28", "2023-12-29"]], str(seen))


@_cleans_roots
def test_991h_gaps_and_nonfinite():
    import json
    import tempfile as _t
    # h-1: a capture whose manifest names another ticker is rejected by the real score_capture;
    # the real build_rows -> run chain must report the reason, not count it as kept silently
    d = _tmp()
    cap = os.path.join(d, "x-cell91", "2026-01-05", "AAA")
    os.makedirs(os.path.join(cap, "digest"))
    json.dump({"ticker": "ZZZ", "cutoff": "2026-01-05"}, open(os.path.join(cap, "manifest.json"), "w"))
    json.dump({"base_price": 10.0, "base_date": "2026-01-05"}, open(os.path.join(cap, "digest", "ensemble.json"), "w"))
    json.dump({"sessions": []}, open(os.path.join(cap, "realised.json"), "w"))
    c, ex, other, res, cond, info = E.run([d], "cells", 91, None, True, 50, A.DEFAULT_SEED)
    check("991h h-1: the rejected capture is counted as kept but has a reported reason",
          info["kept"] == 1 and any("manifest ticker/cutoff" in g and "skipped" in g for g in info["gaps"]), str(info))
    check("991h h-1: exactly one gap for the rejected capture (no second, misleading reason)",
          len(info["gaps"]) == 1, str(info["gaps"]))
    out = E.render("cells", True, info, c, ex, other, res, cond)
    check("991h h-1: the report prints it as a capture gap", "capture gap:" in out and "manifest ticker/cutoff" in out, out)
    # merge-forward 991: a rejection with no reason at all is still reported (one gap), never silent
    saved_sc = E.R.bs.score_capture
    E.R.bs.score_capture = lambda staged: ([], [])
    try:
        rows0, gaps0 = E.R.build_rows([cap], [cap])
    finally:
        E.R.bs.score_capture = saved_sc
    check("991h h-1: a capture rejected with no reason is reported with an explicit no-reason gap",
          rows0 == [] and len(gaps0) == 1 and "score_capture returned no rows and no reason" in gaps0[0], str((rows0, gaps0)))
    # h-2: realised move 1e308 passes the finite-input check but overflows the Winkler score
    rows = []
    for i in range(10):
        rows.append(row("T0", "2026-01-%02d" % (i + 1), 1e308, 0.012, 0.011))
    pairs, excluded, _o = E.score_rows(rows)
    check("991h h-2: overflowing rows are excluded one by one with a reason",
          pairs == [] and len(excluded) == 10 and all(e["reason"] == "non-finite interval score" for e in excluded), str(excluded[:1]))
    # only the challenger score overflows (naive and v2 stay finite): still excluded
    r1 = row("T0", "2026-01-01", 2e307, 1e-9, 3e304, naive=3e307)
    pairs, excluded, _o = E.score_rows([r1])
    check("991h h-2: a row whose challenger score alone overflows is excluded",
          pairs == [] and len(excluded) == 1 and excluded[0]["reason"] == "non-finite interval score", str(excluded))
    # finite scores whose SUM overflows: every row is kept, the statistics are sanitised
    rows = [row("T%d" % (j), "2026-01-%02d" % (i + 1), 1e307, 0.012, 0.011, naive=1e-3)
            for i in range(10) for j in range(2)]
    pairs, excluded, _o = E.score_rows(rows)
    check("991h h-2: finite per-row scores are kept", len(pairs) == 20 and not excluded, str(len(pairs)))
    c = E.counts(pairs)
    res = A and R.evaluate(pairs, 50, A.DEFAULT_SEED)["day"]
    # 991 merge: main's score_adoption_594.range_skill (995g) already returns None for an overflowed aggregate, so
    # the raw statistic is None (undefined) rather than a non-finite float; either way it is not a finite number.
    raw_nonfinite = all(v is None or (isinstance(v, float) and not math.isfinite(v)) for v in (res["ch"]["range_skill"], res["v2"]["range_skill"]))
    check("fixture really overflows the aggregate (RangeSkill is not a finite number before the writer)", raw_nonfinite, str(res["ch"]))
    clean = E.finite_or_none(dict(res, ch=dict(res["ch"], range_skill=float("nan"))))
    check("991h h-2: finite_or_none turns non-finite statistics to None and keeps finite ones",
          clean["ch"]["range_skill"] is None and clean["v2"]["range_skill"] is None and clean["n"] == res["n"]
          and E.finite_or_none([1.0, float("inf"), (float("nan"), 2)]) == [1.0, None, [None, 2]])
    # end to end: the JSON file is standard JSON
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None, dropped=None: (rows, [])
    outp = os.path.join(d, "out.json")
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = E.main(["score", "--captures", d, "--descriptive", "--reps", "50", "--json", outp])
    finally:
        R.build_rows = orig
    txt = open(outp).read()
    # the writer itself refuses non-standard JSON when a statistic slips past the sanitiser
    keep = E.finite_or_none
    E.finite_or_none = lambda v: v
    keep_ev = R.evaluate   # 991 merge: main's range_skill no longer yields NaN here, so inject one past the sanitiser
    def _nan_ev(*a, **k):
        out = keep_ev(*a, **k)
        out["day"]["ch"]["range_skill"] = float("nan")
        return out
    R.evaluate = _nan_ev
    R.build_rows = lambda caps, refs=None, dropped=None: (rows, [])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                E.main(["score", "--captures", d, "--descriptive", "--reps", "50", "--json", os.path.join(d, "o2.json")])
                refused = False
            except ValueError:
                refused = True
    finally:
        E.finite_or_none = keep
        R.evaluate = keep_ev
        R.build_rows = orig
    check("991h h-2: allow_nan=False refuses a non-finite statistic instead of writing NaN", refused)
    check("991h h-2: the written JSON has no NaN or Infinity and parses strictly",
          rc == 0 and "NaN" not in txt and "Infinity" not in txt
          and json.loads(txt, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))["stats"]["ch"]["range_skill"] is None, txt[:300])


@_cleans_roots
def test_991k_ledger_loader_findings():
    import json
    d = _tmp()
    _mk_archive(d, "sw1")
    # F3: a non-object ensemble is excluded with a reason and the loop continues
    os.makedirs(os.path.join(d, "swlist"))
    json.dump([1, 2], open(os.path.join(d, "swlist", "ensemble.json"), "w"))
    os.makedirs(os.path.join(d, "swstr"))
    json.dump("text", open(os.path.join(d, "swstr", "ensemble.json"), "w"))
    det = [_lrow("L", "swlist"), _lrow("S", "swstr"), _lrow("A", "sw1")]
    lp = os.path.join(d, "ledger.json")
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    exd = {e["ticker"]: e["reason"] for e in ex}
    check("991k F3: list and string ensembles excluded as not an object, the next row still scored",
          [r["ticker"] for r in rows] == ["A"] and "not an object" in exd.get("L", "") and "not an object" in exd.get("S", ""), str((rows, ex)))
    # F4: a compact cutoff never keeps post-cutoff bars
    _mk_archive(d, "swc")
    full = E.R.sigmas(E.R.read_ohlc(os.path.join(d, "swc"), "2026-11-30"))["ewma94"]
    cut = E.R.sigmas(E.R.read_ohlc(os.path.join(d, "swc"), "2026-11-05"))["ewma94"]
    check("991k F4 setup: the cutoff changes the sigma", cut != full)
    json.dump({"base_date": "20261105", "sigma60_daily": 0.02, "risk": {"level": "shock"}},
              open(os.path.join(d, "swc", "ensemble.json"), "w"))
    det = [_lrow("C", "swc")]
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    ok_row = (len(rows) == 1 and rows[0]["sig"]["ewma94"] == cut)
    ok_excl = (not rows and len(ex) == 1 and "ISO" in ex[0]["reason"])
    check("991k F4: a compact cutoff is canonicalised (bars <= 2026-11-05) or the row is excluded, never the full history",
          ok_row or ok_excl, str((rows, ex)))
    json.dump({"base_date": "2026-11-05", "sigma60_daily": 0.02, "risk": {"level": "shock"}},
              open(os.path.join(d, "swc", "ensemble.json"), "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    check("991k F4: an ISO cutoff is read at that date", len(rows) == 1 and rows[0]["sig"]["ewma94"] == cut, str((rows, ex)))
    json.dump({"sigma60_daily": 0.02, "risk": {"level": "shock"}}, open(os.path.join(d, "swc", "ensemble.json"), "w"))
    json.dump({"forecasts_detail": [_lrow("C", "swc", as_of="2026-11-05")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    check("991k F4: with no base_date or date the row's as_of is the cutoff",
          len(rows) == 1 and rows[0]["sig"]["ewma94"] == cut, str((rows, ex)))
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    json.dump({"base_date": "garbage", "sigma60_daily": 0.02, "risk": {"level": "shock"}},
              open(os.path.join(d, "swc", "ensemble.json"), "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    check("991k F4: an unparseable cutoff excludes the row with a reason",
          not rows and len(ex) == 1 and "ISO" in ex[0]["reason"], str((rows, ex)))
    # F5: the sweep stays inside the archive
    outside = _tmp()
    _mk_archive(outside, "esc")
    arch = os.path.join(d, "arch")
    os.makedirs(arch)
    _mk_archive(arch, "ok")
    os.symlink(os.path.join(outside, "esc"), os.path.join(arch, "lnk"))
    bads = ["../../" + os.path.relpath(os.path.join(outside, "esc"), os.path.dirname(d)),
            os.path.join(outside, "esc"), ".", "lnk", 5, "a\x00b"]
    det = [_lrow("OK", "ok")] + [_lrow("B%d" % i, b) for i, b in enumerate(bads)]
    json.dump({"forecasts_detail": det}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, arch)
    check("991k F5: only the in-archive sweep is scored", [r["ticker"] for r in rows] == ["OK"], str((rows, ex)))
    check("991k F5: every escaping sweep (.., absolute, '.', symlink out, non-text, NUL) excluded with the reason",
          len(ex) == len(bads) and all("not inside the archive" in e["reason"] for e in ex), str(ex))


def test_995a_overlap_only_coverage():
    check("wide overlapping CI [0.60, 0.90] overlaps", E.cov_overlaps([0.60, 0.90]) is True)
    base = {"ch_ci_cutoff": [0.01, 0.05], "ch_cov_ci_cutoff": [0.60, 0.90], "cutoffs": 10}
    check("conditions: wide overlap is true (R.coverage_ci_ok would say false)",
          E.conditions(base)["coverage_ci_overlaps_0.75_0.85"] is True and R.coverage_ci_ok([0.60, 0.90], E.COV_BAND) is False)
    check("touching edges overlap", E.cov_overlaps([0.50, 0.75]) is True and E.cov_overlaps([0.85, 0.99]) is True)
    check("just below and just above do not", E.cov_overlaps([0.50, 0.7499]) is False and E.cov_overlaps([0.8501, 0.99]) is False)
    check("undefined CI is not an overlap", E.cov_overlaps([None, 0.8]) is False and E.cov_overlaps(None) is False and E.cov_overlaps([0.8, None]) is False)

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

def _mk_sweep(d, date, run, ticker=None, files=("manifest.json", "realised.json"), ohlc=True, ens=None, cutoff="same"):
    p = os.path.join(d, "sweeps", date, run)
    os.makedirs(p)
    import json
    with open(os.path.join(p, "ensemble.json"), "w") as fh:
        fh.write(ens if ens is not None else json.dumps({"ticker": ticker, "base_date": date}))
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
    d = tempfile.mkdtemp()
    late = _mk_sweep(d, "2026-11-22", "0005__sweep-a", "AAA.CA", cutoff="2026-11-21T20:00:00")
    sweeps, excl = E.select_ledger_sweeps([d])
    check("k-1: kept identity is the manifest cutoff (2026-11-21), not the directory date",
          [(s[0], s[1]) for s in sweeps] == [("2026-11-21", "AAA.CA")] and excl == [], str((sweeps, excl)))
    tmp = tempfile.mkdtemp()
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
    d3 = tempfile.mkdtemp()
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
    d = tempfile.mkdtemp()
    old = _mk_capture(d, "z", 91, "2023-12-28", "AAA")
    new = _mk_capture(d, "a", 91, "2023-12-29", "AAA")
    oth = _mk_capture(d, "a", 92, "2024-03-01", "BBB")
    kept, excl = E.select_captures([d], 91, None, E.HOLDOUT_AFTER)
    check("i-1: the 2023-12-28 cutoff is excluded, 2023-12-29 and later are kept", sorted(kept) == sorted([new, oth]), str(kept))
    check("i-1: the excluded capture is listed with the bound", len(excl) == 1 and excl[0][0] == old and "2023-12-28" in excl[0][1], str(excl))
    check("i-1: without the bound the old capture is kept (select_captures default unchanged)", old in E.select_captures([d], 91)[0])
    seen = {}
    saved = R.build_rows
    R.build_rows = lambda caps, refs=None, dropped=None: (seen.setdefault("k", list(caps)) and [], [])
    try:
        E.run([d], "cells", 91, None, False, 10, 1)
    finally:
        R.build_rows = saved
    check("i-1: the scoring path (run) applies the bound", old not in seen["k"] and new in seen["k"], str(seen))
    # i-2: ledger layout
    d2 = tempfile.mkdtemp()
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
    d4 = tempfile.mkdtemp()
    lo = _mk_sweep(d4, "2026-11-20", "0601__a", "aaa.ca")
    up = _mk_sweep(d4, "2026-11-20", "0701__b", "AAA.CA")
    sw4, ex4 = E.select_ledger_sweeps([d4])
    check("i-2: tickers differing only in case are one observation (later wins, loser listed)", [x[2] for x in sw4] == [up] and [e[0] for e in ex4] == [lo], str((sw4, ex4)))
    check("i-2: every sweep is accounted for (kept + excluded = 6)", len(sweeps) + len(excl) == 6, str((len(sweeps), len(excl))))
    # a numbered capture tree is not a ledger sweep and is not picked up
    d3 = tempfile.mkdtemp()
    _mk_capture(d3, "a", 91, "2026-01-05", "AAA")
    check("i-2: the cells layout is not discovered as a ledger sweep", E.select_ledger_sweeps([d3]) == ([], []))
    # run(): the ledger source stages the layout the scorer reads and reports counts, never an empty silent list
    seen2 = {}
    R.build_rows = lambda caps, refs=None, dropped=None: (seen2.update(k=list(caps), ok=[os.path.exists(os.path.join(c, "digest", "ensemble.json")) and os.path.exists(os.path.join(c, "realised.json")) and os.path.exists(os.path.join(c, "collected", "pandas-ta", "indicators.csv")) for c in caps], names=[os.path.join(os.path.basename(os.path.dirname(c)), os.path.basename(c)) for c in caps]) or [], [])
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
    d = tempfile.mkdtemp()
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
    def fake_build(caps, ref=None, dropped=None):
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
    d = tempfile.mkdtemp()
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

@_cleans_roots
def test_995o_incomplete_captures_and_staging_failures():
    import json
    import stat
    # 1: manifest + digest/ensemble.json, no realised.json: listed with the reason, filters and dedup kept
    d = _tmp()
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
          why.get(inc) == "missing realised.json" and inc not in kept and good in kept, str((kept, excl)))
    check("995o 1: cell and date filters still apply first (reasons unchanged for out-of-range, unnumbered, pre-bound)",
          "above max-cell" in why[inc_hi] and "below min-cell" in why[inc_lo] and why[inc_un] == "unnumbered capture"
          and "on or before 2023-12-28" in why[inc_old], str(why))
    check("995o 1: a .tmp- path and a non-dated parent are not capture-shaped and stay unlisted", inc_tmp not in why and nodate not in why, str(why))
    # dedup: an incomplete later rerun neither displaces nor supersedes the complete capture
    rr = cap("z-cell91", "2026-01-05", "BBB", files=("manifest.json",))
    kept2, excl2 = E.select_captures([d], 91, 92, E.HOLDOUT_AFTER)
    check("995o 1: an incomplete later rerun does not displace the complete capture, and is listed",
          good in kept2 and dict(excl2).get(rr) == "missing realised.json" and not any("superseded" in w for _, w in excl2), str((kept2, excl2)))
    # 2: per-sweep staging failure
    d2 = _tmp()
    s1 = _mk_sweep(d2, "2026-11-21", "r1", "AAA.CA", cutoff="2026-11-21")
    s2 = _mk_sweep(d2, "2026-11-22", "r2", "BBB.CA", cutoff="2026-11-22")
    s3 = _mk_sweep(d2, "2026-11-23", "r3", "CCC.CA", cutoff="2026-11-23")
    os.remove(os.path.join(s2, "realised.json")); os.mkdir(os.path.join(s2, "realised.json"))   # a directory where a file belongs
    sweeps, ex0 = E.select_ledger_sweeps([d2])
    check("995o 2: discovery still accepts the sweep whose realised.json is a directory", len(sweeps) == 3 and ex0 == [], str((sweeps, ex0)))
    tmp = _tmp()
    fails = []
    staged = E.stage_ledger(sweeps, tmp, fails)
    check("995o 2: the bad sweep is recorded with its path and a reason, the others are staged",
          len(staged) == 2 and len(fails) == 1 and fails[0][0] == s2 and fails[0][1].startswith("staging failed:"), str((staged, fails)))
    check("995o 2: the partial staged directory of the failed sweep is removed", not os.path.exists(os.path.join(tmp, "2026-11-22", "BBB.CA")), str(os.listdir(tmp)))
    raised = False
    try:
        E.stage_ledger(sweeps, _tmp())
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
        staged2 = E.stage_ledger(sweeps, _tmp(), fails2)
    finally:
        E.shutil.copy = real_copy
    check("995o 2: an unreadable realised.json (PermissionError) is recorded and the rest staged",
          len(staged2) == 2 and len(fails2) == 1 and fails2[0][0] == s1 and "PermissionError" in fails2[0][1], str(fails2))
    # run(): the failed sweep is listed among the excluded captures, counted, and run does not raise
    os.remove(os.path.join(s2, "realised.json")); os.mkdir(os.path.join(s2, "realised.json"))
    saved = E.R.build_rows
    E.R.build_rows = lambda caps, caps2, dropped=None: ([], [])
    # 995p F3: run() stages into THIS test's own temp root (tempfile.tempdir is pointed at it for the call), and the
    # cleanup assertion below looks only there, never at other ledger-sweeps-* directories of the system tempdir
    own_root = _tmp()
    old_tempdir, staged_made = tempfile.tempdir, []
    real_mkdtemp = tempfile.mkdtemp
    def spy_mkdtemp(*a, **k):
        d_ = real_mkdtemp(*a, **k)
        if str(k.get("prefix", "")).startswith("ledger-sweeps-"):
            staged_made.append(d_)
        return d_
    tempfile.tempdir = own_root
    tempfile.mkdtemp = spy_mkdtemp
    try:
        c, excluded, other, res, cond, info = E.run([d2], "ledger", 91, None, False, 10, 1)
    finally:
        tempfile.mkdtemp = real_mkdtemp
        tempfile.tempdir = old_tempdir
        E.R.build_rows = saved
    check("995o 2: run reports the staging failure as an excluded capture with the reason and counts it",
          (s2, "staging failed: IsADirectoryError") in info["excluded"] and info["found"] == 3 and info["kept"] == 2, str(info))
    check("995o 2 (995p F3): this run's staging directory was created under its own root and is gone after run",
          len(staged_made) == 1 and os.path.dirname(staged_made[0]) == own_root and not os.path.exists(staged_made[0])
          and not [n for n in os.listdir(own_root) if n.startswith("ledger-sweeps-")], str((staged_made, os.listdir(own_root))))
    # 3: the corrected provenance wording is in the prereg
    pr = open(os.path.join(ROOT, "docs", "ewma94_day_challenger_prereg.md"), encoding="utf-8").read()
    check("995o 3: the prereg states both sigma sources and that the histories may differ",
          "A._sigma60" in pr and "sigma60_daily" in pr and "R.read_ohlc" in pr and "may therefore differ" in pr, "")
    check("995o 3: the false common-source claims are gone",
          "same OHLC history source as the scorers use for the v2 sigma" not in pr and "same OHLC source as v2's sigma" not in pr)

def test_991c_inverted_band_and_symlinked_files():
    """991c F3: a ledger row with lo > hi is excluded with its own reason; ordered asymmetric and zero-width bands stay.
    991c F4: a symlinked ensemble.json or indicators.csv beneath an accepted sweep must not be read outside the root."""
    import json
    with tempfile.TemporaryDirectory() as d:
        _mk_archive(d, "ok")
        lp = os.path.join(d, "l.json")
        det = [_lrow("ORD", "ok"), _lrow("INV", "ok", range_low_pct=5.0, range_high_pct=-3.0),
               _lrow("ZERO", "ok", range_low_pct=1.0, range_high_pct=1.0), _lrow("NEG", "ok", range_low_pct=-5.0, range_high_pct=-1.0)]
        json.dump({"forecasts_detail": det}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        check("991c F3: ordered, zero-width and one-sided ordered bands are kept", sorted(r["ticker"] for r in rows) == ["NEG", "ORD", "ZERO"], str((rows, ex)))
        check("991c F3: lo=5, hi=-3 is excluded with an inverted-band reason",
              [e["ticker"] for e in ex] == ["INV"] and "inverted" in ex[0]["reason"], str(ex))
    with tempfile.TemporaryDirectory() as t:
        out = os.path.join(t, "outside"); os.makedirs(out)
        _mk_archive(out, "src")
        arch = os.path.join(t, "arch"); os.makedirs(arch)
        _mk_archive(arch, "ok")
        # sweep whose ensemble.json is a symlink out of the root
        os.makedirs(os.path.join(arch, "lj", "collected", "pandas-ta"))
        os.symlink(os.path.join(out, "src", "ensemble.json"), os.path.join(arch, "lj", "ensemble.json"))
        # sweep whose indicators.csv is a symlink out of the root
        os.makedirs(os.path.join(arch, "lc", "collected", "pandas-ta"))
        shutil_copy = open(os.path.join(arch, "ok", "ensemble.json")).read()
        open(os.path.join(arch, "lc", "ensemble.json"), "w").write(shutil_copy)
        os.symlink(os.path.join(out, "src", "collected", "pandas-ta", "indicators.csv"), os.path.join(arch, "lc", "collected", "pandas-ta", "indicators.csv"))
        lp = os.path.join(t, "l.json")
        json.dump({"forecasts_detail": [_lrow("OK", "ok"), _lrow("LJ", "lj"), _lrow("LC", "lc")]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, arch)
        check("991c F4: only the sweep with regular in-root files is scored", [r["ticker"] for r in rows] == ["OK"], str((rows, ex)))
        check("991c F4: both symlinked-out files are excluded with the not-inside reason",
              sorted(e["ticker"] for e in ex) == ["LC", "LJ"] and all("not inside the archive" in e["reason"] for e in ex), str(ex))


def test_995b_scorer_gaps_propagate():
    """995b: a capture the scorer rejects (identity mismatch) shows the scorer's reason in the
    report text and in the JSON gaps; a capture that scores is unchanged."""
    import json
    d = tempfile.mkdtemp()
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
    d = tempfile.mkdtemp()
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
          and "dividend gap" in day["2026-01-08"]
          and day["2026-01-09"] == "not matured (status invalid: split inside the horizon)", str(ex))
    check("k-2: the kept matured row is still scored", c["rows"] == 1, str(c))
    # the ledger path passes the same list
    dl = tempfile.mkdtemp()
    _mk_sweep(dl, "2026-11-21", "r1", "AAA.CA")
    orig = E.R.build_rows
    def stub(caps, refs=None, dropped=None):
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


@_cleans_roots
def test_991n_ledger_findings():
    import json
    # F1: a huge int endpoint is not finite and no longer raises
    check("991n F1: _finite(10**400) is False, not OverflowError", E._finite(10 ** 400) is False and E._finite(-10 ** 400) is False)
    check("991n F1: ordinary numbers unchanged", E._finite(1) is True and E._finite(1.5) is True and E._finite(True) is False and E._finite(float("inf")) is False)
    d = _tmp()
    _mk_archive(d, "sw1")
    lp = os.path.join(d, "ledger.json")
    json.dump({"forecasts_detail": [_lrow("H", "sw1", range_high_pct=10 ** 400), _lrow("A", "sw1")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    check("991n F1: the loader excludes the huge-int row and keeps the next", [r["ticker"] for r in rows] == ["A"]
          and [e["ticker"] for e in ex] == ["H"] and "non-finite" in ex[0]["reason"], str((rows, ex)))
    # F2: no base_date/date in the ensemble; the cutoff is each row's own as_of, never the first row's
    sd = _mk_archive(d, "swn")
    json.dump({"sigma60_daily": 0.02, "risk": {"level": "shock"}}, open(os.path.join(sd, "ensemble.json"), "w"))
    late = E.R.sigmas(E.R.read_ohlc(sd, "2026-11-10"))["ewma94"]
    early = E.R.sigmas(E.R.read_ohlc(sd, "2026-11-05"))["ewma94"]
    json.dump({"forecasts_detail": [_lrow("L", "swn", as_of="2026-11-10"), _lrow("E", "swn", as_of="2026-11-05")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    got = {r["ticker"]: r["sig"]["ewma94"] for r in rows}
    check("991n F2 setup: the two cutoffs give different sigmas", late != early)
    check("991n F2: the later row with an earlier as_of uses sigma from bars up to ITS cutoff (no lookahead)",
          got.get("L") == late and got.get("E") == early, str((got, late, early, ex)))
    # F3: a non-dict risk gives the default multiplier instead of AttributeError
    for nm, risk in (("str", "shock"), ("list", ["shock"]), ("num", 3)):
        sw = "sw_risk_" + nm
        sd = _mk_archive(d, sw)
        json.dump({"base_date": "2026-11-10", "sigma60_daily": 0.02, "risk": risk}, open(os.path.join(sd, "ensemble.json"), "w"))
        json.dump({"forecasts_detail": [_lrow("R", sw)]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        check("991n F3: risk as %s gives mult 1.0 and the row is kept" % nm, len(rows) == 1 and rows[0]["mult"] == 1.0, str((rows, ex)))
    json.dump({"forecasts_detail": [_lrow("R", "sw1")]}, open(lp, "w"))
    rows, _e, _g, _o = E.load_ledger_rows(lp, d)
    check("991n F3: an object risk still maps its level", rows[0]["mult"] == E.ens_mod.RISK_MULT.get("shock", 1.0))
    # F4: a finite-but-huge published band is skipped as a reference entry, the column survives
    good = row("G", "2026-11-10", 1.0, 0.01, 0.02)
    good.update(pub_lo=-3.0, pub_hi=5.0)
    huge = row("Z", "2026-11-10", 1.0, 0.01, 0.02)
    huge.update(pub_lo=-1e308, pub_hi=1e308)
    pairs, ex, _o = E.score_rows([good, huge])
    check("991n F4: both rows are still paired", len(pairs) == 2 and not ex, str((pairs, ex)))
    check("991n F4: the huge band carries no is_pub/in_pub", "is_pub" not in pairs[1] and "in_pub" not in pairs[1], str(pairs[1]))
    col = E.published_column(pairs)
    check("991n F4: the published column is built from the finite entry only", col is not None and col["rows"] == 1
          and all(math.isfinite(v) for v in pairs[0].values() if isinstance(v, float)), str(col))
    # F5: one row per (ticker, as_of), deterministic rule, listed as excluded
    _mk_archive(d, "sw-a")
    _mk_archive(d, "sw-b")
    for order in (("sw-a", "sw-b"), ("sw-b", "sw-a")):
        json.dump({"forecasts_detail": [_lrow("D", order[0]), _lrow("D", order[1]), _lrow("O", "sw-a")]}, open(lp, "w"))
        rows, ex, _g, _o = E.load_ledger_rows(lp, d)
        dd = [r for r in rows if r["ticker"] == "D"]
        check("991n F5: duplicates collapse to one row from the greatest sweep whatever the file order (%s)" % "/".join(order),
              len(dd) == 1 and dd[0]["sweep"] == "sw-b" and len(rows) == 2, str(rows))
        check("991n F5: the dropped duplicate is listed with a reason",
              len(ex) == 1 and ex[0]["ticker"] == "D" and "duplicate" in ex[0]["reason"], str(ex))
    # F6: an inf identity field in an exclusion record does not break the --json report
    with open(lp, "w") as fh:
        fh.write('{"forecasts_detail": [{"ticker": "X", "as_of": 1e400, "sweep": "sw1", "horizon": "day", '
                 '"status": "matured", "sessions": 2, "range_low_pct": -3.0, "range_high_pct": 5.0, "realized_move_pct": 1.0}]}')
    out = os.path.join(d, "report.json")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d, "--counts-only", "--json", out])
    rep_ = json.load(open(out)) if os.path.exists(out) else None
    check("991n F6: main exits 0 and writes a complete report whose excluded row has a null as_of",
          rc == 0 and rep_ and rep_["excluded_rows"][0]["as_of"] is None and rep_["excluded_rows"][0]["ticker"] == "X", str((rc, rep_)))


@_cleans_roots
def test_991o_ledger_identity_dedup_and_source_guard():
    import json
    d = _tmp()
    _mk_archive(d, "sw1")
    lp = os.path.join(d, "ledger.json")
    # F2: a non-text ticker or as_of is excluded before any score row; counts() and --counts-only never see it
    bad = [_lrow([], "sw1"), _lrow({"a": 1}, "sw1"), _lrow("", "sw1"), _lrow("N", "sw1", as_of=["2026-11-10"]),
           _lrow("N2", "sw1", as_of=None), _lrow(5, "sw1")]
    json.dump({"forecasts_detail": bad + [_lrow("A", "sw1")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    check("991o F2: only the valid-identity row is kept; each bad identity is excluded with a reason",
          [r["ticker"] for r in rows] == ["A"] and len(ex) == len(bad) and all("identity invalid" in e["reason"] for e in ex), str((rows, ex)))
    try:
        c = E.counts(E.score_rows(rows)[0])
    except TypeError as x:
        c = repr(x)
    check("991o F2: counts() works on the loader output", c == {"rows": 1, "clusters": 1, "tickers": 1}, str(c))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d, "--counts-only"])
    check("991o F2: main --counts-only exits 0 with a ticker=[] row in the ledger", rc == 0, buf.getvalue())
    # F3: an unscorable (fewer than 25 returns) later sweep must not displace the scorable earlier one
    _mk_archive(d, "sw_a_scorable")
    _mk_archive(d, "sw_z_unscorable", nbars=10)
    json.dump({"forecasts_detail": [_lrow("D", "sw_a_scorable"), _lrow("D", "sw_z_unscorable")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    check("991o F3: the scorable sweep is kept though the unscorable rerun sorts later",
          len(rows) == 1 and rows[0]["sweep"] == "sw_a_scorable", str((rows, ex)))
    check("991o F3: the unscorable rerun is listed with the ewma94 reason, not as a dedup loser",
          len(ex) == 1 and "ewma94" in ex[0]["reason"] and "duplicate" not in ex[0]["reason"], str(ex))
    pairs, sx, _o2 = E.score_rows(rows)
    check("991o F3: the pair is scored (score_rows drops nothing)", len(pairs) == 1 and sx == [], str((pairs, sx)))
    _mk_archive(d, "sw_b_scorable")
    json.dump({"forecasts_detail": [_lrow("D", "sw_a_scorable"), _lrow("D", "sw_b_scorable")]}, open(lp, "w"))
    rows, ex, _g, _o = E.load_ledger_rows(lp, d)
    check("991o F3: two scorable sweeps still keep the greatest", len(rows) == 1 and rows[0]["sweep"] == "sw_b_scorable" and "duplicate" in ex[0]["reason"], str((rows, ex)))
    # F4: --ledger/--archive without --source ledger is refused, not ignored
    for argv in (["--ledger", lp, "--archive", d], ["--archive", d], ["--ledger", lp]):
        buf = io.StringIO()
        reached = []
        orig = E.run
        E.run = lambda *a_, **k_: reached.append(1)
        try:
            with contextlib.redirect_stdout(buf):
                rc = E.main(["score", "--captures", d] + argv)
        finally:
            E.run = orig
        check("991o F4: cell mode with %s is refused (exit 2, run() never reached)" % " ".join(argv[::2]),
              rc == 2 and not reached and "--source ledger" in buf.getvalue(), str((rc, reached, buf.getvalue())))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d, "--counts-only"])
    check("991o F4: the ledger source with --ledger and --archive still runs", rc == 0, buf.getvalue())


@_cleans_roots
def test_991p_ledger_findings():
    import json
    d = _tmp()
    lp = os.path.join(d, "ledger.json")
    # Major: a sweep whose base_date (2026-11-10) is later than the row's as_of must not feed bars after as_of
    _mk_archive(d, "sw1")
    asof = "2026-11-03"
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("A", "sw1", as_of=asof)]), d)
    want = R.sigmas(R.read_ohlc(os.path.join(d, "sw1"), asof))["ewma94"]
    late = R.sigmas(R.read_ohlc(os.path.join(d, "sw1"), "2026-11-10"))["ewma94"]
    assert want != late, "premise: later bars change the sigma"
    assert len(rows) == 1 and rows[0]["sig"]["ewma94"] == want, (rows, ex, want, late)
    # as_of after base_date is unchanged (still capped by base_date)
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("A", "sw1", as_of="2026-11-20")]), d)
    assert rows[0]["sig"]["ewma94"] == late, rows
    # Minor 2: non-object document refused; null / non-object entry excluded by index, run continues
    for bad in ([], "x", None, 3):
        json.dump(bad, open(lp, "w"))
        try:
            E.load_ledger_rows(lp, d)
            raise AssertionError("non-object document accepted: %r" % (bad,))
        except ValueError as e:
            assert "not a JSON object" in str(e), str(e)
    json.dump({"forecasts_detail": {"a": 1}}, open(lp, "w"))
    try:
        E.load_ledger_rows(lp, d)
        raise AssertionError("non-list forecasts_detail accepted")
    except ValueError:
        pass
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [None, _lrow("A", "sw1"), 5, ["x"]]), d)
    assert [r["ticker"] for r in rows] == ["A"], rows
    assert [e["reason"] for e in ex] == ["ledger entry 0 is not an object", "ledger entry 2 is not an object",
                                         "ledger entry 3 is not an object"], ex
    buf = io.StringIO()
    json.dump([1], open(lp, "w"))
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", d, "--counts-only"])
    assert rc == 2 and "not a JSON object" in buf.getvalue(), (rc, buf.getvalue())
    # Minor 3: a later sweep with an infinite Winkler score must not win dedup over a scorable earlier one
    _mk_archive(d, "sw_a")
    _mk_archive(d, "sw_z")
    big = 1e308
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("D", "sw_a"), _lrow("D", "sw_z", realized_move_pct=big)]), d)
    assert len(rows) == 1 and rows[0]["sweep"] == "sw_a", (rows, ex)
    assert len(ex) == 1 and ex[0]["reason"] == "non-finite interval score", ex
    # Minor 4: --descriptive with no scorable rows does not cite the cluster threshold
    info = {"found": 0, "kept": 0, "excluded": [], "gaps": []}
    t = E.render("cells", True, info, {"rows": 0, "clusters": 0, "tickers": 0}, [], 0, None, None)
    assert "no scorable day rows" in t and "cutoff clusters <" not in t, t
    t = E.render("cells", False, info, {"rows": 0, "clusters": 0, "tickers": 0}, [], 0, None, None)
    assert "0 cutoff clusters < 10" in t, t
    # Minor 5: mixed ledger input forms are refused (exit 2) and name the ignored input
    json.dump({"forecasts_detail": []}, open(lp, "w"))
    for argv, word in ((["--captures", d, "--ledger", lp, "--archive", d], "--captures"),
                       (["--captures", d, "--archive", d], "--archive")):
        reached = []
        orig = E.run
        E.run = lambda *a_, **k_: reached.append(1)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = E.main(["score", "--source", "ledger"] + argv)
        finally:
            E.run = orig
        assert rc == 2 and not reached and word in buf.getvalue(), (argv, rc, reached, buf.getvalue())
    check("991p: ledger findings", True)


def test_991q_refusal_only_for_ledger_validation():
    """991q item 2: main() turns only a ledger-validation ValueError into exit 2; any other ValueError
    inside run() is an internal error and propagates."""
    td = tempfile.mkdtemp(prefix="t991q-")
    try:
        lp = os.path.join(td, "ledger.json")
        # (a) bad ledger documents are still refused with exit 2
        for body in ("[]", "{not json", '{"forecasts_detail": {"a": 1}}'):
            open(lp, "w").write(body)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", td])
            check("991q: bad ledger %r refused with exit 2" % body[:12], rc == 2 and "refusing" in buf.getvalue(), buf.getvalue())
        # (b) an unrelated ValueError raised after validation is not masked as a refusal
        _wl(lp, [])
        orig = E.score_rows
        def boom(rows):
            raise ValueError("internal boom")
        E.score_rows = boom
        try:
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", td])
                raised = False
            except ValueError as e:
                raised = "internal boom" in str(e)
        finally:
            E.score_rows = orig
        check("991q: an internal ValueError in run() propagates, not exit 2", raised and "refusing" not in buf.getvalue(), buf.getvalue())
    finally:
        shutil.rmtree(td, ignore_errors=True)


@_cleans_roots
def test_991r_findings():
    import json
    d = _tmp()
    lp = os.path.join(d, "ledger.json")
    sd = _mk_archive(d, "sw1")
    ej = os.path.join(sd, "ensemble.json")
    ens = json.load(open(ej))
    ens["ticker"] = "AAA"
    json.dump(ens, open(ej, "w"))
    # F1: ensemble declared ticker != row ticker -> excluded; same ticker (any case) scored
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("BBB", "sw1"), _lrow("aaa", "sw1")]), d)
    check("991r F1: ticker mismatch excluded, match kept (991s F8: the kept row carries the normalised ticker)",
          [r["ticker"] for r in rows] == ["AAA"] and any("ticker" in e["reason"] and e["ticker"] == "BBB" for e in ex), str((rows, ex)))
    # F2/F9: garbage as_of excluded before OHLC read, never clusters; ISO-with-time normalised and deduped
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw1", as_of="garbage-%d" % i) for i in range(12)]), d)
    check("991r F2: unparseable as_of rows excluded", rows == [] and len(ex) == 12 and "as_of" in ex[0]["reason"], str((rows, ex)))
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw1", as_of="2026-11-10T09:00:00"), _lrow("AAA", "sw1", as_of="2026-11-10")]), d)
    check("991r F9: as_of normalised to parsed date, one cluster, duplicate caught",
          len(rows) == 1 and rows[0]["as_of"] == "2026-11-10" and any("duplicate" in e["reason"] for e in ex), str((rows, ex)))
    # F3: malformed forecasts_detail refused ({} and false), missing key is empty
    for bad in ({}, False, None, 0, ""):
        json.dump({"forecasts_detail": bad}, open(lp, "w"))
        try:
            E.load_ledger_rows(lp, d)
            check("991r F3: %r refused" % (bad,), False)
        except ValueError:
            check("991r F3: %r refused" % (bad,), True)
    json.dump({}, open(lp, "w"))
    check("991r F3: missing key is an empty ledger", E.load_ledger_rows(lp, d)[0] == [])
    # F5: an underflowing close pair gives no sigma instead of raising
    bars = [(1.0, 1.0, 1.0, 1.0 + 0.01 * (i % 3)) for i in range(40)]
    bars[10] = (1.0, 1.0, 1.0, 1e200)
    bars[11] = (1.0, 1.0, 1.0, 1e-200)
    try:
        out = R.sigmas(bars)
        check("991r F5: bad pair gives no ewma94 sigma", out["ewma94"] is None, str(out))
    except Exception as exc:
        check("991r F5: sigmas raised", False, repr(exc))
    # F6: counts-only + descriptive does not append the cluster-minimum reason
    info = {"found": 0, "kept": 0, "excluded": [], "gaps": []}
    c = {"rows": 0, "clusters": 1, "tickers": 1}
    desc = E.render("cells", True, info, c, [], 0, None, None, counts_only=True)
    scor = E.render("cells", False, info, c, [], 0, None, None, counts_only=True)
    check("991r F6: descriptive counts-only has no cluster-minimum reason", "cutoff clusters <" not in desc, desc)
    check("991r F6: scoring counts-only keeps it", "cutoff clusters <" in scor, scor)
    # F8: the shared score helper agrees with score_rows
    r0 = row("A", "2026-11-10", 1.0, 0.02, 0.02)
    pairs, _x, _o = E.score_rows([r0])
    sc = E._interval_scores(r0, 0.02)
    check("991r F8: shared interval scores", pairs[0]["is_ch"] == sc["is_ch"] and pairs[0]["is_v2"] == sc["is_v2"] and pairs[0]["is_naive"] == sc["is_naive"])


@_cleans_roots
def test_991s_findings():
    """991s F6 point-in-time sigma60, F7 ewma94 rejection reason, F8 ticker normalisation, F9 empty input values."""
    import csv
    import json
    d = _tmp()
    lp = os.path.join(d, "ledger.json")
    # F6: a row dated BEFORE the sweep cutoff must not use the sweep's whole-history sigma60
    sd = _mk_archive(d, "sw_late", sigma60=0.5)
    stored = json.load(open(os.path.join(sd, "ensemble.json")))["sigma60_daily"]
    capped = R.sigmas(R.read_ohlc(sd, "2026-11-03"))["s60"]
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_late", as_of="2026-11-03")]), d)
    check("991s F6: a row before the sweep cutoff uses the 60-day sigma recomputed up to as_of",
          len(rows) == 1 and rows[0]["v2_sigma"] == capped and rows[0]["v2_sigma"] != stored,
          str((rows, ex, capped, stored)))
    check("991s F6: the naive baseline is built on that same bounded sigma60",
          len(rows) == 1 and rows[0]["naive_half"] == round(
              E.ens_mod.V2_NAIVE_K * capped * math.sqrt(E.ens_mod.V2_SESSIONS[E.HORIZON]) * 100.0, 2),
          str(rows and rows[0]["naive_half"]))
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_late")]), d)
    check("991s F6: a row on the sweep cutoff still uses the stored sigma60 (nothing to bound)",
          len(rows) == 1 and rows[0]["v2_sigma"] == stored, str((rows, ex)))
    # F7: a long history whose ewma94 estimate came out unusable is not reported as a short history
    flat = os.path.join(d, "sw_flat")
    os.makedirs(os.path.join(flat, "collected", "pandas-ta"))
    json.dump({"base_date": "2026-11-10", "sigma60_daily": 0.02, "risk": {"level": "shock"}},
              open(os.path.join(flat, "ensemble.json"), "w"))
    with open(os.path.join(flat, "collected", "pandas-ta", "indicators.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Open", "High", "Low", "Close", "Volume"])
        for i in range(40):
            w.writerow(["2026-10-%02d" % (i + 1) if i < 31 else "2026-11-%02d" % (i - 30), 10, 10, 10, 10, 1])
    _mk_archive(d, "sw_short", nbars=10)
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("FLAT", "sw_flat")]), d)
    why = [e["reason"] for e in ex if e["ticker"] == "FLAT"]
    check("991s F7: a long flat history (ewma94 = 0) is not reported as fewer than 25 returns",
          rows == [] and why and "ewma94" in why[0] and "fewer than" not in why[0], str((rows, why)))
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("SHORT", "sw_short")]), d)
    why = [e["reason"] for e in ex if e["ticker"] == "SHORT"]
    check("991s F7: a genuinely short history still says fewer than 25 returns",
          rows == [] and why and "fewer than 25 returns" in why[0], str((rows, why)))
    base = {"ticker": "X", "as_of": "2026-11-10", "cell": None, "horizon": "day", "real": 1.0,
            "naive_half": 2.0, "mult": 1.0, "v2_sigma": 0.02, "sig": {"ewma94": None},
            "pub_lo": -1.0, "pub_hi": 1.0}
    _p, sx, _o3 = E.score_rows([dict(base, sig_n=5), dict(base, ticker="Y", sig_n=200)])
    why = {e["ticker"]: e["reason"] for e in sx}
    check("991s F7: score_rows names a short history as short and a failed estimate as failed",
          "fewer than 25 returns" in why.get("X", "") and why.get("Y") == "no usable ewma94 sigma", str(why))
    # F8: AAA and aaa on one cutoff are one identity
    _mk_archive(d, "sw_t1")
    _mk_archive(d, "sw_t2")
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_t2"), _lrow("aaa", "sw_t1")]), d)
    check("991s F8: AAA and aaa on one cutoff give one normalised row, the loser a duplicate",
          len(rows) == 1 and rows[0]["ticker"] == "AAA" and any("duplicate" in e["reason"] for e in ex),
          str((rows, ex)))
    check("991s F8: one cutoff/ticker contributes one ticker to the counts",
          E.counts(E.score_rows(rows)[0])["tickers"] == 1, str(rows))
    check("991s F8: the dedup loser keeps the ledger's original spelling in its exclusion",
          any(e["ticker"] == "aaa" and "duplicate" in e["reason"] for e in ex), str(ex))
    # F9: an explicitly empty --ledger or --archive is refused before the source is chosen
    for argv in (["--ledger", "", "--archive", d], ["--ledger", lp, "--archive", "  "]):
        buf = io.StringIO()
        reached = []
        orig = E.run
        E.run = lambda *a_, **k_: reached.append(1)
        try:
            with contextlib.redirect_stdout(buf):
                rc = E.main(["score", "--source", "ledger", "--captures", d] + argv)
        finally:
            E.run = orig
        check("991s F9: an empty %s value is refused with exit 2, run() never reached" % argv[0],
              rc == 2 and "empty value" in buf.getvalue() and not reached, buf.getvalue())
    buf = io.StringIO()
    orig = E.run
    E.run = lambda *a_, **k_: None
    try:
        with contextlib.redirect_stdout(buf):
            rc = E.main(["score", "--captures", d, "--ledger", ""])
    finally:
        E.run = orig
    check("991s F9: an empty --ledger with --captures is refused instead of silently reporting on captures",
          rc == 2 and "empty value" in buf.getvalue(), buf.getvalue())


@_cleans_roots
def test_991s_band_candidates_findings():
    """991s F4: a failing range estimator costs only its own candidate. 991s F5: a capture the scorer rejects
    keeps its rejection reason, and endpoint extraction runs only for a capture that scored."""
    bars = [(1.0, 1.2, 0.9, 1.0 + 0.01 * (i % 5)) for i in range(70)]
    saved_gk = R._gk
    def boom(ohlc):
        raise ValueError("gk boom")
    R._gk = boom
    try:
        out = R.sigmas(bars)
    finally:
        R._gk = saved_gk
    check("991s F4: a raising range estimator costs only gk60, the close-based estimates survive",
          out["gk60"] is None and out["s60"] is not None and out["s20"] is not None
          and out["ewma94"] is not None and out["park60"] is not None, str(out))
    # F5: no rows from score_capture -> its reason is recorded and _realised_endpoints is never called
    saved = (R.bs.score_capture, R.A._stage, R._extend_realised, R._realised_endpoints)
    R.A._stage = lambda cap, mode, tmp: cap
    R._extend_realised = lambda staged, px: False
    def boom_endpoints(staged):
        raise ValueError("realised unreadable")
    R._realised_endpoints = boom_endpoints
    try:
        R.bs.score_capture = lambda staged: ([], ["rejected: no matured row"])
        rows, gaps = R.build_rows([os.path.join(_tmp(), "2025-01-02", "AAA")], [])
        R.bs.score_capture = lambda staged: ([], [])
        rows2, gaps2 = R.build_rows([os.path.join(_tmp(), "2025-01-03", "BBB")], [])
    finally:
        (R.bs.score_capture, R.A._stage, R._extend_realised, R._realised_endpoints) = saved
    check("991s F5: a rejected capture keeps score_capture's reason (no 'scoring failed' masking)",
          rows == [] and gaps == ["rejected: no matured row"], str(gaps))
    check("991s F5: a rejection with no reason still gets the fallback line",
          rows2 == [] and len(gaps2) == 1 and gaps2[0].endswith(": score_capture returned no rows and no reason"),
          str(gaps2))


def _wl(path, det):
    import json
    json.dump({"forecasts_detail": det}, open(path, "w"))
    return path


@_cleans_roots
def test_991t_findings():
    """991t F2 blank ticker, F3 absolute sweep, F4 point-in-time risk level, F5 displaced-row metadata, F6 huge int band."""
    d = _tmp()
    lp = os.path.join(d, "ledger.json")
    sd = _mk_archive(d, "sw_a", level="shock")
    mult_shock = E.ens_mod.RISK_MULT.get("shock", 1.0)
    check("991t setup: the shock level scales the band", mult_shock != 1.0, str(mult_shock))
    # F2: whitespace-only ticker is excluded; a padded valid ticker is kept
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("   ", "sw_a"), _lrow(" AAA ", "sw_a")]), d)
    check("991t F2: a whitespace-only ticker is excluded as an invalid identity and never emitted blank",
          [r["ticker"] for r in rows] == ["AAA"] and any(e["ticker"] == "   " and "identity invalid" in e["reason"] for e in ex),
          str((rows, ex)))
    # F3: an absolute path to an existing child of the archive is refused
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", sd)]), d)
    check("991t F3: an absolute sweep path inside the archive is refused",
          rows == [] and any("not inside the archive" in e["reason"] for e in ex), str((rows, ex)))
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_a")]), d)
    check("991t F3: the relative form of the same sweep is still accepted", len(rows) == 1, str((rows, ex)))
    # F4: a sweep cutoff after as_of must not scale the bands by that sweep's later risk level
    rows, ex, gaps, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_a", as_of="2026-11-03")]), d)
    check("991t F4: a row dated before the sweep cutoff does not take the sweep's risk level",
          len(rows) == 1 and rows[0]["mult"] == 1.0 and any("risk level" in g for g in gaps), str((rows, ex, gaps)))
    rows, ex, gaps, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_a")]), d)
    check("991t F4: a row on the sweep cutoff keeps the sweep's risk level",
          len(rows) == 1 and rows[0]["mult"] == mult_shock and not any("risk level" in g for g in gaps), str((rows, gaps)))
    # F5: the displaced row is named, not the incoming one
    _mk_archive(d, "sw_b")
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_a"), _lrow("aaa", "sw_b")]), d)
    dup = [e for e in ex if "duplicate" in e["reason"]]
    check("991t F5: a later sweep replacing an earlier one reports the displaced row's ticker",
          len(rows) == 1 and rows[0]["sweep"] == "sw_b" and len(dup) == 1 and dup[0]["ticker"] == "AAA", str((rows, ex)))
    rows, ex, _g, _o = E.load_ledger_rows(_wl(lp, [_lrow("AAA", "sw_b"), _lrow("aaa", "sw_a")]), d)
    dup = [e for e in ex if "duplicate" in e["reason"]]
    check("991t F5: an incoming row that loses is reported under its own ticker",
          len(rows) == 1 and len(dup) == 1 and dup[0]["ticker"] == "aaa", str((rows, ex)))
    # F6: integer endpoints near the float limit overflow the published width; the row is skipped, not raised
    big = 10 ** 308
    row = {"ticker": "X", "as_of": "2026-11-10", "cell": None, "horizon": "day", "real": 1,
           "naive_half": 2.0, "mult": 1.0, "v2_sigma": 0.02, "sig": {"ewma94": 0.02}, "sig_n": 50,
           "pub_lo": -big, "pub_hi": big}
    try:
        pairs, sx, _o3 = E.score_rows([row])
        err = None
    except Exception as exc:
        pairs, err = None, repr(exc)
    check("991t F6: an integer published band whose width overflows does not stop score_rows",
          err is None and len(pairs) == 1 and "is_pub" not in pairs[0], str((pairs, err)))


@_cleans_roots
def test_991u_findings():
    import json as _j
    d = _tmp()
    _mk_archive(d, "sw1")
    lp = _wl(os.path.join(d, "ledger.json"), [_lrow("A", "sw1")])
    rows, ex, gaps, other = E.load_ledger_rows(lp, d)
    r = rows[0]
    # 991u B1: boundary equality is a miss; the ledger's realised move is rounded, so a miss that rounds onto
    # an endpoint must not count as in
    pairs, _, _ = E.score_rows([dict(r, pub_lo=1.0, pub_hi=5.0, real=1.0)])
    check("991u B1: a realised move equal to the low endpoint is a miss", pairs[0]["in_pub"] is False)
    pairs, _, _ = E.score_rows([dict(r, pub_lo=-3.0, pub_hi=1.0, real=1.0)])
    check("991u B1: a realised move equal to the high endpoint is a miss", pairs[0]["in_pub"] is False)
    pairs, _, _ = E.score_rows([dict(r, pub_lo=-3.0, pub_hi=5.0, real=1.0)])
    check("991u B1: a strictly interior move is still a hit", pairs[0]["in_pub"] is True)
    # 991u B2: main() refuses a missing --archive up front instead of exiting 0 with an empty report
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(["score", "--source", "ledger", "--ledger", lp, "--archive", os.path.join(d, "nope")])
    check("991u B2: a missing --archive is refused before any sweep is read",
          rc == 2 and "not an existing directory" in buf.getvalue(), str((rc, buf.getvalue())))
    # 991u B7: a missing --ledger raises LedgerRefusal (main prints a refusal), not OSError
    try:
        E.load_ledger_rows(os.path.join(d, "missing-ledger.json"), d)
        refusal = None
    except E.LedgerRefusal as e:
        refusal = e
    except OSError as e:
        refusal = "OSError %r" % e
    check("991u B7: a missing --ledger is a LedgerRefusal, not an OSError",
          isinstance(refusal, E.LedgerRefusal), str(refusal))
    # 991u B8: the loader row carries the sweep's own level multiplier beside the late-adjusted band input
    check("991u B8: sweep_mult is the sweep's own level multiplier",
          r["sweep_mult"] == ens_mod.RISK_MULT["shock"] and r["mult"] == r["sweep_mult"], str(r))
    _mk_archive(d, "swl", level="shock")
    ep = os.path.join(d, "swl", "ensemble.json")
    e_ = _j.load(open(ep)); e_["base_date"] = "2026-11-12"; _j.dump(e_, open(ep, "w"))
    lp2 = _wl(os.path.join(d, "ledger2.json"), [_lrow("L", "swl")])
    rows2, _, gaps2, _ = E.load_ledger_rows(lp2, d)
    check("991u B8: a late-cutoff row keeps the sweep's own multiplier in sweep_mult while mult is neutral",
          len(rows2) == 1 and rows2[0]["mult"] == 1.0 and rows2[0]["sweep_mult"] == ens_mod.RISK_MULT["shock"]
          and any("neutral level" in g for g in gaps2), str((rows2, gaps2)))


def main():
    for t in (test_991j_f2_descriptive_default_min_cell, test_band_arithmetic, test_exclusions, test_conditions, test_cluster_gate,
              test_output_order_and_words, test_capture_selection_and_guards,
              test_out_of_range_cells_not_read, test_991d_sessions_not_one_excluded, test_ledger_loader,
              test_991l_temporary_directories_are_cleaned, test_991m_f2_pr_roots_are_cleaned,
              test_991a_bounds_before_dedup, test_991a_render_counts_only,
              test_991b_naive_and_finite, test_991b_cutoff_after, test_991h_gaps_and_nonfinite, test_991k_ledger_loader_findings,
              test_995a_overlap_only_coverage, test_995e_non_finite_realised_move, test_995f_nonfinite_interval_score, test_995k_manifest_cutoff_identity, test_995i_findings, test_995j_unsafe_ledger_ticker, test_995l_l1_fit_and_score_report_dropped_rows, test_995m_f1_inverted_bound_is_for_cell_scoring_only, test_995o_incomplete_captures_and_staging_failures, test_995b_scorer_gaps_propagate, test_995k_dropped_rows_accounted, test_991c_inverted_band_and_symlinked_files, test_991n_ledger_findings, test_991o_ledger_identity_dedup_and_source_guard, test_991p_ledger_findings, test_991q_refusal_only_for_ledger_validation, test_991r_findings, test_991s_findings, test_991s_band_candidates_findings, test_991t_findings, test_991u_findings):
        t()
    print("test_replay_ewma94_day: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
