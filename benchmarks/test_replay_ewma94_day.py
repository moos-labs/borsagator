#!/usr/bin/env python3
"""Tests for benchmarks/replay_ewma94_day.py (INS-IMPROVE-168). Standalone,
stdlib only, fixed synthetic inputs. __main__ guard deliberate."""
import contextlib
import importlib.util
import io
import math
import os
import re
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


def _fake_rows(n_clusters, per=2):
    rows = []
    for i in range(n_clusters):
        for j in range(per):
            rows.append(row("T%d" % j, "2026-01-%02d" % (i + 1), 0.5 + 0.1 * ((i + j) % 5), 0.012, 0.011))
    return rows


def _run_with(rows, descriptive, reps=200):
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None: (rows, ["capX: no usable pre-cutoff OHLC history"])
    d = tempfile.mkdtemp()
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


def test_991j_f2_descriptive_default_min_cell():
    d = tempfile.mkdtemp()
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


def test_out_of_range_cells_not_read():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x-cell95", "2026-01-05", "T0")
    os.makedirs(os.path.join(p, "digest"))
    for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(p, f), "w").write("{}")
    seen = []
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None: seen.append(list(caps)) or ([], [])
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


def test_991d_sessions_not_one_excluded():
    import json
    d = tempfile.mkdtemp()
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


def test_ledger_loader():
    import json
    d = tempfile.mkdtemp()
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


def test_991a_bounds_before_dedup():
    """991a: an out-of-range rerun of the same (cutoff, ticker) must not displace the in-range
    capture. Paths sort so the OUT-of-range one is lexically later (it would win the dedup)."""
    d = tempfile.mkdtemp()
    p91 = _mk_capture(d, "a", 91, "2026-01-05", "AAA")
    p90 = _mk_capture(d, "z", 90, "2026-01-05", "AAA")
    kept, excl = E.select_captures([d], 91)
    check("min-cell: the cell91 capture is kept though the cell90 path sorts later", kept == [p91], str(kept))
    check("min-cell: the cell90 capture is listed with its reason", len(excl) == 1 and excl[0][0] == p90 and "below min-cell 91" in excl[0][1], str(excl))
    d2 = tempfile.mkdtemp()
    p90b = _mk_capture(d2, "a", 90, "2026-01-05", "BBB")
    p91b = _mk_capture(d2, "z", 91, "2026-01-05", "BBB")
    kept2, excl2 = E.select_captures([d2], 48, 90)
    check("max-cell: the cell90 capture is kept though the cell91 rerun sorts later", kept2 == [p90b], str(kept2))
    check("max-cell: the cell91 rerun is listed with its reason", len(excl2) == 1 and excl2[0][0] == p91b and "above max-cell 90" in excl2[0][1], str(excl2))
    # dedup among eligible reruns is preserved: the later in-range path wins, the loser is listed
    d3 = tempfile.mkdtemp()
    q1 = _mk_capture(d3, "a", 60, "2026-01-05", "CCC")
    q2 = _mk_capture(d3, "z", 70, "2026-01-05", "CCC")
    kept3, excl3 = E.select_captures([d3], 48, 90)
    check("991a eligible reruns: the later path wins", kept3 == [q2], str(kept3))
    check("991a eligible reruns: the loser is listed as superseded", len(excl3) == 1 and excl3[0][0] == q1 and "superseded" in excl3[0][1], str(excl3))
    # one capture per (cutoff, ticker) across different keys is untouched; non-dated and .tmp- paths ignored
    d4 = tempfile.mkdtemp()
    k1 = _mk_capture(d4, "a", 60, "2026-01-05", "DDD")
    k2 = _mk_capture(d4, "a", 61, "2026-01-12", "DDD")
    _mk_capture(d4, "a", 62, "not-a-date", "DDD")
    os.makedirs(os.path.join(d4, "x-cell63.tmp-1", "2026-01-05", "EEE", "digest"))
    kept4, excl4 = E.select_captures([d4], 48, 90)
    check("distinct keys all kept, bad cutoff names ignored", kept4 == [k1, k2] and excl4 == [], str((kept4, excl4)))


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
    E.run = lambda *a_, **k_: ({"rows": 10, "clusters": 10, "tickers": 1}, [], 0, None, None, info)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            E.main(["score", "--captures", tempfile.mkdtemp(), "--counts-only"])
    finally:
        E.run = orig
    check("991a: main() passes the flag: the printed report names --counts-only, not a threshold shortfall",
          "--counts-only" in buf.getvalue() and "10 cutoff clusters < 10" not in buf.getvalue(), buf.getvalue())


def test_991b_naive_and_finite():
    import json
    d = tempfile.mkdtemp()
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


def test_991b_cutoff_after():
    d = tempfile.mkdtemp()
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
    R.build_rows = lambda caps, refs=None: seen.append([os.path.basename(os.path.dirname(x)) for x in caps]) or ([], [])
    try:
        E.run([d], "cells", 91, None, False, 10, 1)
        E.run([d], "cells", 91, None, True, 10, 1)
    finally:
        R.build_rows = orig
    check("991b: the pre-registered run passes only the 2023-12-29 capture; the descriptive run keeps all three",
          seen == [["2023-12-29"], ["2023-12-27", "2023-12-28", "2023-12-29"]], str(seen))


def test_991h_gaps_and_nonfinite():
    import json
    import tempfile as _t
    # h-1: a capture whose manifest names another ticker is rejected by the real score_capture;
    # the real build_rows -> run chain must report the reason, not count it as kept silently
    d = _t.mkdtemp()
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
          pairs == [] and len(excluded) == 10 and all(e["reason"] == "non-finite interval score (overflow)" for e in excluded), str(excluded[:1]))
    # only the challenger score overflows (naive and v2 stay finite): still excluded
    r1 = row("T0", "2026-01-01", 2e307, 1e-9, 3e304, naive=3e307)
    pairs, excluded, _o = E.score_rows([r1])
    check("991h h-2: a row whose challenger score alone overflows is excluded",
          pairs == [] and len(excluded) == 1 and excluded[0]["reason"] == "non-finite interval score (overflow)", str(excluded))
    # finite scores whose SUM overflows: every row is kept, the statistics are sanitised
    rows = [row("T%d" % (j), "2026-01-%02d" % (i + 1), 1e307, 0.012, 0.011, naive=1e-3)
            for i in range(10) for j in range(2)]
    pairs, excluded, _o = E.score_rows(rows)
    check("991h h-2: finite per-row scores are kept", len(pairs) == 20 and not excluded, str(len(pairs)))
    c = E.counts(pairs)
    res = A and R.evaluate(pairs, 50, A.DEFAULT_SEED)["day"]
    raw_nonfinite = any(isinstance(v, float) and not math.isfinite(v) for v in (res["ch"]["range_skill"], res["v2"]["range_skill"]))
    check("fixture really overflows the aggregate (RangeSkill non-finite before sanitising)", raw_nonfinite, str(res["ch"]))
    clean = E.finite_or_none(res)
    check("991h h-2: finite_or_none turns non-finite statistics to None and keeps finite ones",
          clean["ch"]["range_skill"] is None and clean["v2"]["range_skill"] is None and clean["n"] == res["n"]
          and E.finite_or_none([1.0, float("inf"), (float("nan"), 2)]) == [1.0, None, [None, 2]])
    # end to end: the JSON file is standard JSON
    orig = R.build_rows
    R.build_rows = lambda caps, refs=None: (rows, [])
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
    R.build_rows = lambda caps, refs=None: (rows, [])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                E.main(["score", "--captures", d, "--descriptive", "--reps", "50", "--json", os.path.join(d, "o2.json")])
                refused = False
            except ValueError:
                refused = True
    finally:
        E.finite_or_none = keep
        R.build_rows = orig
    check("991h h-2: allow_nan=False refuses a non-finite statistic instead of writing NaN", refused)
    check("991h h-2: the written JSON has no NaN or Infinity and parses strictly",
          rc == 0 and "NaN" not in txt and "Infinity" not in txt
          and json.loads(txt, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))["stats"]["ch"]["range_skill"] is None, txt[:300])


def test_991k_ledger_loader_findings():
    import json
    d = tempfile.mkdtemp()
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
    outside = tempfile.mkdtemp()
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


def main():
    for t in (test_991j_f2_descriptive_default_min_cell, test_band_arithmetic, test_exclusions, test_conditions, test_cluster_gate,
              test_output_order_and_words, test_capture_selection_and_guards,
              test_out_of_range_cells_not_read, test_991d_sessions_not_one_excluded, test_ledger_loader,
              test_991a_bounds_before_dedup, test_991a_render_counts_only,
              test_991b_naive_and_finite, test_991b_cutoff_after, test_991h_gaps_and_nonfinite, test_991k_ledger_loader_findings):
        t()
    print("test_replay_ewma94_day: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
