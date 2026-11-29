"""Tests for benchmarks/replay_loghar_quantile.py: fixed synthetic inputs."""
import contextlib
import importlib.util
import io
import math
import os
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.join(HERE, "..", "benchmarks")
sys.path.insert(0, BENCH)
sys.path.insert(0, HERE)


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(BENCH, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


Q = _load("replay_loghar_quantile")
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL: %s %s" % (name, detail))


def test_constants():
    check("tau", Q.TAU == 0.80)
    check("floor", Q.MOVE_FLOOR == 0.01)
    check("min rows", Q.MIN_TRAIN_ROWS == 8)
    check("train max", Q.TRAIN_MAX_CELL == 47)
    check("clean min", Q.CLEAN_MIN_CELL == 91)


def test_pinball():
    pts = [(0.0, 1.0), (1.0, 3.0)]
    check("pinball under-prediction weighted tau", abs(Q.pinball(pts, 0.0, 0.0) - 0.8 * 4.0) < 1e-12)
    check("pinball over-prediction weighted 1-tau", abs(Q.pinball(pts, 5.0, 0.0) - (0.2 * 4.0 + 0.2 * 2.0)) < 1e-12)


def test_fit_exact_line():
    pts = [(float(i), 2.0 + 0.5 * i) for i in range(10)]
    f = Q.fit_quantile(pts)
    check("recovers exact line", abs(f["a"] - 2.0) < 1e-9 and abs(f["b"] - 0.5) < 1e-9 and f["loss"] < 1e-9)
    check("too few rows", Q.fit_quantile(pts[:7]) is None)
    check("exactly min rows fits", Q.fit_quantile(pts[:8]) is not None)


def test_fit_quantile_level():
    # one clean line plus one outlier above: tau 0.8 line keeps 80% at or below
    pts = [(float(i), float(i)) for i in range(9)] + [(4.5, 40.0)]
    f = Q.fit_quantile(pts)
    below = sum(1 for x, y in pts if y <= f["a"] + f["b"] * x + 1e-9)
    check("at least tau share on or below", below / len(pts) >= 0.8, str(below))
    check("optimum no worse than neighbours",
          all(Q.pinball(pts, f["a"] + da, f["b"] + db) >= Q.pinball(pts, f["a"], f["b"]) - 1e-9
              for da in (-0.1, 0.0, 0.1) for db in (-0.05, 0.0, 0.05)))


def test_tie_break():
    pts = [(float(i), 1.0) for i in range(5)] + [(float(i) + 10.0, 1.0) for i in range(5)]
    f = Q.fit_quantile(pts)
    check("flat data gives b=0", abs(f["b"]) < 1e-9 and abs(f["a"] - 1.0) < 1e-9)


def test_tie_break_smaller_a():
    pts = [(2.0, 3.0), (3.0, 3.0), (2.0, 4.0), (1.0, 1.0)]
    old = Q.MIN_TRAIN_ROWS
    Q.MIN_TRAIN_ROWS = 2
    try:
        f = Q.fit_quantile(pts)
    finally:
        Q.MIN_TRAIN_ROWS = old
    check("equal loss and |b-1| tie goes to smaller a", abs(f["a"] + 2.0) < 1e-9 and abs(f["b"] - 3.0) < 1e-9, str(f))
    check("min rows restored", Q.MIN_TRAIN_ROWS == old)


def _row(h, sig, real, mult=1.0, cell=1):
    return {"horizon": h, Q.KEY: sig, "real": real, "mult": mult, "cell": cell,
            "v2_sigma": sig, "ticker": "T", "as_of": "d", "naive_half": 5.0}


def test_points_and_half():
    r = _row("day", 0.02, -3.0)
    u = Q.unit_pct(r)
    check("unit is half_pct at k=1", abs(u - 0.02 * 1.0 * 100) < 1e-9)
    pts = Q.train_points([r, _row("week", 0.02, 1.0), _row("day", None, 1.0)], "day")
    check("points filter by horizon and forecast", len(pts) == 1)
    check("point uses abs move in log", abs(pts[0][1] - math.log(3.0)) < 1e-12)
    pts = Q.train_points([_row("day", 0.02, 0.0)], "day")
    check("zero move floored", abs(pts[0][1] - math.log(0.01)) < 1e-12)
    check("quantile half formula", abs(Q.quantile_half(r, {"a": 0.0, "b": 1.0}) - u) < 1e-9)
    check("quantile half with a", abs(Q.quantile_half(r, {"a": math.log(2.0), "b": 1.0}) - 2 * u) < 1e-9)


def test_constant_unit_and_overflow():
    pts = [(1.5, 1.0 + 0.1 * i) for i in range(10)]
    f = Q.fit_quantile(pts)
    check("constant unit still fits", f is not None and f["b"] == 1.0 and f["n"] == 10)
    # tau 0.8 optimum of y - x over ten evenly spaced values is the 8th value
    check("constant unit intercept is the 0.8 quantile of y-x", abs(f["a"] - (1.0 + 0.7 - 1.5)) < 1e-9, str(f))
    check("constant unit below min rows", Q.fit_quantile(pts[:7]) is None)
    flat = [(1.5, 0.5)] * 8
    f = Q.fit_quantile(flat)
    check("identical points fit", f is not None and abs(f["a"] + 1.0) < 1e-9)
    frozen = {"quantile": {"day": Q.fit_quantile(pts), "week": None, "month": None}}
    out = Q.score_rows([_row("day", 0.02, 1.0)], frozen)
    check("constant-unit horizon is scored", len(out) == 1)
    r2 = _row("day", 0.02, 1.0)
    u2 = Q.unit_pct(r2)
    h2 = Q.quantile_half(r2, {"a": 800.0, "b": -(800.0 / math.log(u2))})
    check("combined log-width is exponentiated once", abs(h2 - 1.0) < 1e-6, str(h2))


def test_usage_shows_frozen_for_describe():
    check("describe usage lists --frozen",
          "describe --frozen FILE" in (Q.__doc__ or ""))


def test_score_skips_unfit_horizon():
    frozen = {"quantile": {"day": {"a": 0.0, "b": 1.0}, "week": None, "month": None}}
    out = Q.score_rows([_row("day", 0.02, 1.0), _row("week", 0.02, 1.0)], frozen)
    check("unfit horizon not scored", [o["horizon"] for o in out] == ["day"])
    check("inside band flagged", out[0]["in_ch"] is True)
    out = Q.score_rows([_row("day", 0.02, 5.0)], frozen)
    check("outside band flagged", out[0]["in_ch"] is False)


def test_score_refuses_training_cells():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = Q.main(["score", "--frozen", "x", "--captures", "/nonexistent", "--min-cell", "90"])
    check("refuses min-cell below 91", rc == 2 and "refusing" in buf.getvalue())


def _train_rows(horizons=("day", "week", "month")):
    """Fixed synthetic rows: 12 per horizon, 4 as_of dates, sigma 0.01..0.03."""
    rows = []
    for h in horizons:
        for i in range(12):
            sig = 0.01 + 0.002 * (i % 6)
            r = _row(h, sig, (1.0 + 0.3 * i) * (-1 if i % 2 else 1))
            r["as_of"] = "d%d" % (i % 4)
            r["ticker"] = "T%d" % (i % 3)
            rows.append(r)
    return rows


def test_944_f1_fit_scores_control_and_prints_tie_loss():
    rows = _train_rows()
    fz = Q.fit(rows)
    lines = Q.fit_report(rows, fz, 50)
    ctl = [l for l in lines if "plain log-HAR control (in-sample)" in l]
    check("944 F1: one in-sample control line per horizon", len(ctl) == 3, str(ctl))
    check("944 F1: each control line has coverage, RangeSkill and an explicit tie/loss/beat word",
          all("coverage" in l and "RangeSkill" in l and any(w in l for w in ("TIE", "LOSS", "beats", "NO COMPARISON")) for l in ctl), str(ctl))
    check("944 F1: the in-sample warning line is printed", any(l.startswith("IN-SAMPLE:") for l in lines))
    # tie case: the quantile band equals the control band (same k via a=ln k, b=1), so the scores are equal
    k = 1.3
    fz2 = {"spec": {}, "quantile": {h: {"a": math.log(k), "b": 1.0, "n": 12} for h in Q.HORIZONS},
           "plain_k_control": {h: k for h in Q.HORIZONS}, "fit_cells": [1, 1]}
    lines = Q.fit_report(rows, fz2, 50)
    ctl = [l for l in lines if "plain log-HAR control (in-sample)" in l]
    check("944 F1: identical band is printed as a TIE for every horizon", len(ctl) == 3 and all("TIE with the plain log-HAR control" in l for l in ctl), str(ctl))
    check("944 F1: tie_loss words", Q.tie_loss(0.10, 0.20) == "LOSS to the plain log-HAR control"
          and Q.tie_loss(0.30, 0.20) == "quantile beats the plain log-HAR control"
          and Q.tie_loss(0.2, 0.2 + 5e-10).startswith("TIE") and Q.tie_loss(None, 0.2).startswith("NO COMPARISON")
          and not Q.tie_loss(0.2, 0.2 + 2e-9).startswith("TIE"))


def test_944_f2_describe_skips_unfitted_control_horizon():
    rows = _train_rows(("day", "week", "month"))
    k = {"day": 1.2, "week": 1.4, "month": None}
    cr, skipped = Q.control_rows(rows, k)
    check("944 F2: control rows keep only fitted horizons", {r["horizon"] for r in cr} == {"day", "week"} and skipped == ["month"], str(skipped))
    try:
        ctl, sk = Q.control_eval(rows, k, 50)
        err = None
    except TypeError as e:
        ctl, sk, err = None, None, e
    check("944 F2: a None month coefficient does not raise", err is None and sk == ["month"], str(err))
    check("944 F2: fitted horizons are still scored", ctl is not None and ctl["day"]["n"] == 12 and ctl["week"]["n"] == 12 and ctl["month"]["n"] == 0)
    # end to end through main(): describe prints which horizon was skipped
    import tempfile, json as _json
    saved = (Q.A.find_captures, Q.H.build_rows, Q.A.cell_number, Q.windowed_captures)
    Q.A.find_captures = lambda roots, x: ["c47", "c60"]
    Q.A.cell_number = lambda c: int(c[1:])
    Q.windowed_captures = lambda roots, lo, hi=None: [c for c in ["c47", "c60"] if lo <= int(c[1:]) and (hi is None or int(c[1:]) <= hi)]
    Q.H.build_rows = lambda caps, allc: (rows, None)
    try:
        with tempfile.TemporaryDirectory() as d:
            fz = {"frozen": {"spec": {}, "quantile": {h: {"a": 0.0, "b": 1.0, "n": 12} for h in Q.HORIZONS},
                             "plain_k_control": k, "fit_cells": [1, 47]}}
            fp = os.path.join(d, "f.json"); _json.dump(fz, open(fp, "w"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = Q.main(["describe", "--frozen", fp, "--captures", "x", "--reps", "50"])
        out = buf.getvalue()
    finally:
        Q.A.find_captures, Q.H.build_rows, Q.A.cell_number, Q.windowed_captures = saved
    check("944 F2: describe returns 0 and names the skipped horizon", rc == 0 and "month plain log-HAR control: skipped, no fitted k" in out, out[-300:])
    check("944 F2: day and week control lines are printed", "day plain log-HAR control" in out and "week plain log-HAR control" in out)


def test_944f_empty_fitted_keys_refuse():
    import tempfile, json as _json
    fz = {"frozen": {"spec": {}, "quantile": {h: {"a": 0.0, "b": 1.0, "n": 12} for h in Q.HORIZONS},
                     "plain_k_control": {"day": 1.2, "week": 1.4, "month": 1.6}, "fit_cells": [1, 47]}}
    saved = (Q.A.find_captures, Q.H.build_rows, Q.A.cell_number, Q.windowed_captures)
    Q.A.find_captures = lambda roots, x: ["c91", "c92"]
    Q.A.cell_number = lambda c: int(c[1:])
    # captures roots with cells >= 91 only: nothing in cells 1-47
    Q.windowed_captures = lambda roots, lo, hi=None: [c for c in ["c91", "c92"] if lo <= int(c[1:]) and (hi is None or int(c[1:]) <= hi)]
    built = []
    Q.H.build_rows = lambda caps, allc: built.append(1) or ([], None)
    def run(frozen):
        with tempfile.TemporaryDirectory() as d:
            fp = os.path.join(d, "f.json"); _json.dump(frozen, open(fp, "w"))
            jp = os.path.join(d, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = Q.main(["score", "--frozen", fp, "--captures", "x", "--reps", "50", "--json", jp])
            return rc, buf.getvalue(), os.path.exists(jp)
    try:
        rc, out, wrote = run(fz)
        fz2 = {"frozen": dict(fz["frozen"], fit_keys=[])}
        rc2, out2, wrote2 = run(fz2)
    finally:
        Q.A.find_captures, Q.H.build_rows, Q.A.cell_number, Q.windowed_captures = saved
    check("944f: score with no fit-window captures (rebuilt set empty) refuses, exit 2, named, nothing scored or written",
          rc == 2 and "refusing: no fitted keys" in out and not built and not wrote, out[-300:])
    check("944f: a present-but-empty frozen fit_keys refuses the same way",
          rc2 == 2 and "refusing: no fitted keys (frozen fit_keys)" in out2 and not built and not wrote2, out2[-300:])


def test_944c_counts_only_output():
    import tempfile, json as _json
    k = {"day": 1.2, "week": 1.4, "month": 1.6}
    few = _train_rows()                                  # 4 as_of dates per horizon: under 10 clusters
    many = _train_rows()
    for i, r in enumerate(many):
        r["as_of"] = "d%d" % (i % 12)                     # 12 clusters on every horizon
    fz = {"frozen": {"spec": {}, "quantile": {h: {"a": 0.0, "b": 1.0, "n": 12} for h in Q.HORIZONS},
                     "plain_k_control": k, "fit_cells": [1, 47],
                     "fit_keys": [["2024-01-01", "ZZZ"]]}}   # 944f: a score run needs a non-empty fitted-key set
    saved = (Q.A.find_captures, Q.H.build_rows, Q.A.cell_number, Q.windowed_captures)
    Q.A.find_captures = lambda roots, x: ["c91", "c92"]
    Q.A.cell_number = lambda c: int(c[1:])
    Q.windowed_captures = lambda roots, lo, hi=None: [c for c in ["c91", "c92"] if lo <= int(c[1:]) and (hi is None or int(c[1:]) <= hi)]
    def run(rows):
        Q.H.build_rows = lambda caps, allc: (rows, None)
        with tempfile.TemporaryDirectory() as d:
            fp = os.path.join(d, "f.json"); _json.dump(fz, open(fp, "w"))
            jp = os.path.join(d, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = Q.main(["score", "--frozen", fp, "--captures", "x", "--reps", "50", "--json", jp])
            return rc, buf.getvalue(), _json.load(open(jp))
    try:
        rc, out, js = run(few)
        rc2, out2, js2 = run(many)
    finally:
        Q.A.find_captures, Q.H.build_rows, Q.A.cell_number, Q.windowed_captures = saved
    check("944c: a COUNTS ONLY run returns 0 and prints the verdict with its reasons",
          rc == 0 and "LOOP BAR: COUNTS ONLY (day has 4 cutoff clusters, need 10" in out, out[-400:])
    check("944c: stdout has no coverage, RangeSkill or CI text",
          not any(w in out for w in ("coverage", "RangeSkill", "CI")), out)
    check("944c: stdout still has rows and cutoff clusters per horizon",
          all("%s: n=12 cutoffs=4" % h in out for h in Q.HORIZONS), out)
    txt = _json.dumps(js)
    check("944c: the JSON keeps verdict and reasons",
          js.get("verdict") == "COUNTS ONLY" and len(js.get("reasons", [])) == 3, txt)
    check("944c: the JSON has counts only per horizon, no coverage, RangeSkill or CI values",
          all(set(js["results"][h]) == {"n", "cutoffs"} for h in Q.HORIZONS)
          and not any(w in txt for w in ("coverage", "range_skill", "ci_cutoff", "ch_ci")), txt)
    check("944c: a run with >= 10 clusters on every horizon still prints the full lines",
          rc2 == 0 and js2["verdict"] != "COUNTS ONLY" and out2.count("coverage") >= 3 and "RangeSkill" in out2 and "CI cutoff" in out2, out2[-400:])
    check("944c: and its JSON keeps the full per-horizon results",
          all("ch" in js2["results"][h] and "ch_ci_cutoff" in js2["results"][h] for h in Q.HORIZONS))


def test_944b_fit_excludes_cell0():
    import tempfile
    saved = (Q.A.find_captures, Q.H.build_rows, Q.fit, Q.fit_report, Q.windowed_captures)
    seen = []
    _all = ["r/cell0", "r/cell1", "r/cell47", "r/cell48", "r/notacell"]
    Q.A.find_captures = lambda roots, x: _all
    Q.windowed_captures = lambda roots, lo, hi=None: [c for c in _all if Q.A.cell_number(c) is not None and lo <= Q.A.cell_number(c) <= (hi if hi is not None else 10 ** 9)]
    def spy(caps, allc):
        seen.append(list(caps))
        return [], None
    Q.H.build_rows = spy
    Q.fit = lambda rows: {"fit_cells": [1, 47]}
    Q.fit_report = lambda rows, fz, reps: []
    try:
        with tempfile.TemporaryDirectory() as d:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = Q.main(["fit", "--captures", "x", "--out", os.path.join(d, "o.json")])
    finally:
        Q.A.find_captures, Q.H.build_rows, Q.fit, Q.fit_report, Q.windowed_captures = saved
    check("944b: the fit path takes cells 1-47 only (cell0, cell48 and unnumbered are excluded)",
          rc == 0 and seen == [["r/cell1", "r/cell47"]], str(seen))


def _mk_cap(root, run, cutoff, ticker):
    d = os.path.join(root, run, "backtest", cutoff, ticker)
    os.makedirs(os.path.join(d, "digest"))
    for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(d, f), "w").write("{}")
    return d


def test_944d_window_before_dedup_real_order():
    """The real find_captures/windowed order: no stubbed capture lookup."""
    import tempfile, json as _json
    saved = (Q.H.build_rows, Q.fit, Q.fit_report)
    seen = []

    def spy(caps, allc):
        seen.append((list(caps), list(allc)))
        return [], None
    Q.H.build_rows = spy
    Q.fit = lambda rows: {"fit_cells": [1, 47]}
    Q.fit_report = lambda rows, fz, reps: []
    try:
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            # fit half: the same (cutoff, ticker) in cell 47 and a rerun in cell 48
            c47 = _mk_cap(root, "r1__cell47", "2025-06-30", "AAA.CA")
            c48 = _mk_cap(root, "r2__cell48", "2025-06-30", "AAA.CA")
            with contextlib.redirect_stdout(io.StringIO()):
                rc = Q.main(["fit", "--captures", root, "--out", os.path.join(out, "o.json")])
            check("944d fit: the in-window cell47 capture is kept, the cell48 rerun does not displace it",
                  rc == 0 and seen and seen[-1][0] == [c47], str(seen))
            check("944d fit: allc (reference set) is still the full-dedup list, cell48 wins there",
                  seen[-1][1] == [c48], str(seen[-1][1]))
        seen.clear()
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            # descriptive/score half: in-window cell102 vs a cell47 rerun ('cell47' > 'cell102' lexically)
            c102 = _mk_cap(root, "r1__cell102", "2025-08-15", "BBB.CA")
            c47 = _mk_cap(root, "r2__cell47", "2025-08-15", "BBB.CA")
            fz = {"frozen": {"spec": {}, "quantile": {h: {"a": 0.0, "b": 1.0, "n": 12} for h in Q.HORIZONS},
                             "plain_k_control": {h: 1.0 for h in Q.HORIZONS}, "fit_cells": [1, 47]}}
            fp = os.path.join(out, "f.json"); _json.dump(fz, open(fp, "w"))
            Q.R.evaluate = Q.R.evaluate
            saved_eval, saved_score, saved_ctl = Q.R.evaluate, Q.score_rows, Q.control_eval
            Q.R.evaluate = lambda rows, reps: {h: {"v2": {"coverage": 0.0, "range_skill": 0.0}} for h in Q.HORIZONS}
            Q.score_rows = lambda rows, fz: []
            Q.control_eval = lambda rows, k, reps: ({}, list(Q.HORIZONS))
            Q.print_report = getattr(Q, "print_report", None)
            try:
                for mode_args in (["describe", "--frozen", fp, "--captures", root, "--reps", "5"],
                                  ["score", "--frozen", fp, "--captures", root, "--reps", "5"]):
                    seen.clear()
                    try:
                        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                            Q.main(mode_args)
                    except Exception:
                        pass     # only the capture selection passed to build_rows matters here
                    # 944e: describe keeps the cell102 capture; score now drops it,
                    # because the same (cutoff, ticker) was fitted on in cell 47
                    # (the pre-944e expectation [c102] for score encoded the leak).
                    want_caps = [c102] if mode_args[0] == "describe" else []
                    check("944d %s: the in-window cell102 capture is selected, the cell47 rerun does not displace it%s"
                          % (mode_args[0], "" if mode_args[0] == "describe" else " (944e: then dropped as fitted)"),
                          seen and seen[0][0] == want_caps, str(seen))
            finally:
                Q.R.evaluate, Q.score_rows, Q.control_eval = saved_eval, saved_score, saved_ctl
    finally:
        Q.H.build_rows, Q.fit, Q.fit_report = saved


def test_944e_fitted_keys_excluded_from_clean_scoring():
    import tempfile, json as _json
    saved = (Q.H.build_rows, Q.fit, Q.fit_report, Q.R.evaluate, Q.score_rows)
    seen = []

    def spy(caps, allc):
        seen.append(list(caps))
        return [], None
    Q.H.build_rows = spy
    Q.R.evaluate = lambda rows, reps: {h: {"n": 0, "cutoffs": 0, "v2": {"coverage": 0.0, "range_skill": 0.0}} for h in Q.HORIZONS}
    Q.score_rows = lambda rows, fz: []
    try:
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            c47 = _mk_cap(root, "r1__cell47", "2025-06-30", "AAA.CA")      # fitted
            c91 = _mk_cap(root, "r2__cell91", "2025-06-30", "AAA.CA")      # rerun of the fitted key, clean window
            c95 = _mk_cap(root, "r3__cell95", "2025-09-30", "CCC.CA")      # never fitted
            body = {"spec": {}, "quantile": {h: {"a": 0.0, "b": 1.0, "n": 12} for h in Q.HORIZONS},
                    "plain_k_control": {h: 1.0 for h in Q.HORIZONS}, "fit_cells": [1, 47]}
            fp = os.path.join(out, "f.json"); _json.dump({"frozen": body}, open(fp, "w"))   # committed shape: no fit_keys
            jp = os.path.join(out, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                Q.main(["score", "--frozen", fp, "--captures", root, "--reps", "5", "--json", jp])
            check("944e: committed-shape frozen (no fit_keys): the cell91 rerun of a fitted key never reaches build_rows",
                  seen and seen[-1] == [c95], str(seen))
            check("944e: the dropped capture is listed with its reason and the keys came from the rebuild",
                  "rebuilt from cells 1-47" in buf.getvalue() and "dropped 2025-06-30 AAA.CA" in buf.getvalue()
                  and "1 scored capture(s) dropped" in buf.getvalue(), buf.getvalue())
            check("944e: the reason names the fitted window", "fitted on in cells 1-47" in buf.getvalue(), buf.getvalue())
            check("944e: --json lists the excluded key", _json.load(open(jp)).get("excluded_fitted") == [["2025-06-30", "AAA.CA"]],
                  str(_json.load(open(jp))))
            # recorded keys are authoritative even when the cell-47 captures are not on disk
            with tempfile.TemporaryDirectory() as root2:
                d91 = _mk_cap(root2, "r2__cell91", "2025-06-30", "AAA.CA")
                d95 = _mk_cap(root2, "r3__cell95", "2025-09-30", "CCC.CA")
                body2 = dict(body, fit_keys=[["2025-06-30", "AAA.CA"]])
                fp2 = os.path.join(out, "f2.json"); _json.dump({"frozen": body2}, open(fp2, "w"))
                seen.clear()
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    Q.main(["score", "--frozen", fp2, "--captures", root2, "--reps", "5"])
                check("944e: recorded fit_keys exclude the fitted key and keep the other",
                      seen and seen[-1] == [d95] and "frozen fit_keys" in buf.getvalue(), str((seen, buf.getvalue())))
            # the key is case-insensitive on the ticker, as windowed_captures dedups it
            with tempfile.TemporaryDirectory() as root3:
                _mk_cap(root3, "r1__cell47", "2025-06-30", "AAA.CA")
                e91 = _mk_cap(root3, "r2__cell91", "2025-06-30", "aaa.ca")
                seen.clear()
                with contextlib.redirect_stdout(io.StringIO()):
                    Q.main(["score", "--frozen", fp, "--captures", root3, "--reps", "5"])
                check("944e: a lower-case ticker dir for the same key is still dropped", seen and seen[-1] == [], str(seen))
            # fit mode records the fitted keys
            Q.H.build_rows = lambda caps, allc: ([], None)
            Q.fit = lambda rows: {"fit_cells": [1, 47]}
            Q.fit_report = lambda rows, fz, reps: []
            op = os.path.join(out, "fit.json")
            with contextlib.redirect_stdout(io.StringIO()):
                Q.main(["fit", "--captures", root, "--out", op])
            check("944e: fit records the fitted (cutoff, ticker) keys in the frozen file",
                  _json.load(open(op))["frozen"].get("fit_keys") == [["2025-06-30", "AAA.CA"]], str(_json.load(open(op))))
            # describe still runs end to end with fit_keys present (real evaluate and score_rows)
            Q.R.evaluate, Q.score_rows = saved[3], saved[4]
            trows = _train_rows(("day", "week", "month"))
            Q.H.build_rows = lambda caps, allc: (trows, None)
            body3 = dict(body, fit_keys=[["2025-06-30", "AAA.CA"]], plain_k_control={"day": 1.2, "week": 1.4, "month": 1.1})
            fp3 = os.path.join(out, "f3.json"); _json.dump({"frozen": body3}, open(fp3, "w"))
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = Q.main(["describe", "--frozen", fp3, "--captures", root, "--reps", "5"])
                crashed = None
            except Exception as e:
                rc, crashed = None, e
            check("944e: describe mode does not crash on a frozen file with fit_keys and still reports",
                  crashed is None and rc == 0 and "DESCRIPTIVE ONLY" in buf.getvalue(), repr(crashed))
    finally:
        Q.H.build_rows, Q.fit, Q.fit_report, Q.R.evaluate, Q.score_rows = saved


def test_944h_exact_unrounded_pinball_ranking():
    # 944h: a fixed 10-point set scaled by 1e-9. Every candidate loss is below
    # 1e-8, so a 9-place rounded ranking cannot separate them; the exact loss can.
    base = [(0.0, 0.1), (1.0, 0.3), (2.0, 0.2), (3.0, 0.9), (4.0, 0.5),
            (5.0, 1.4), (6.0, 0.8), (7.0, 1.0), (8.0, 2.2), (9.0, 1.1)]
    sc = 1e-9
    f0 = Q.fit_quantile(base)
    f = Q.fit_quantile([(x * sc, y * sc) for x, y in base])
    check("944h: scaled data keeps the same optimum (b and a/scale)",
          abs(f["b"] - f0["b"]) < 1e-9 and abs(f["a"] / sc - f0["a"]) < 1e-6, str((f, f0)))
    pts = [(x * sc, y * sc) for x, y in base]
    check("944h: chosen line has the minimum exact loss over every two-point line",
          all(Q.pinball(pts, f["a"], f["b"]) <= Q.pinball(pts, y2 - ((y2 - y1) / (x2 - x1)) * x2, (y2 - y1) / (x2 - x1)) + 1e-24
              for i, (x1, y1) in enumerate(pts) for (x2, y2) in pts[i + 1:] if x1 != x2))
    check("944h: stored loss is rounded to 9 places for display only",
          f["loss"] == round(Q.pinball(pts, f["a"], f["b"]), 9), str(f["loss"]))
    flat = [(1.0, y * sc) for y in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0)]
    g = Q.fit_quantile(flat)
    check("944h: constant-unit path ranks exactly too (a is the 0.8 quantile of y - x)",
          g["b"] == 1.0 and abs(g["a"] - (7.0 * sc - 1.0)) < 1e-18, str(g))


def test_1037b_exact_line_retains_a_bounded_candidate_set():
    # exact line y = 2 + 0.5 x on 60 integer x (all float-exact): every one of the C(60,2) = 1770 pairs
    # yields the same zero-loss (a, b)
    pts = [(float(x), 2.0 + 0.5 * x) for x in range(60)]
    made = []
    orig = Q._Near
    class Spy(orig):
        def __init__(self):
            super().__init__()
            made.append(self)
    Q._Near = Spy
    try:
        f = Q.fit_quantile(pts)
    finally:
        Q._Near = orig
    check("1037b: the fit still recovers the exact line", f is not None and f["a"] == 2.0 and f["b"] == 0.5 and f["loss"] == 0.0, str(f))
    check("1037b: exact-line pairs keep ONE candidate, not C(n,2)", len(made) >= 1 and len(made[0].cands) == 1, str([len(m.cands) for m in made]))
    n = orig()
    for _ in range(1000):
        n.add(0.0, 0.5, 2.0, 0.5)
    check("1037b: 1000 identical tuples retain one", len(n.cands) == 1 and n.result() == (0.0, 0.5, 2.0, 0.5), str(len(n.cands)))
    # distinct tuples and the tie-break are unchanged: equal loss, db 1.0 vs 0.5 -> smaller db; equal db -> smaller a
    n = orig()
    for t in ((1.0, 1.0, 5.0, 2.0), (1.0, 0.5, 3.0, 1.5), (1.0, 0.5, 3.0, 1.5), (1.0, 0.5, 2.0, 1.5), (2.0, 0.0, 0.0, 1.0)):
        n.add(*t)
    check("1037b: distinct tied tuples are all kept, the winner is the smaller |b-1| then a", len(n.cands) == 3 and n.result() == (1.0, 0.5, 2.0, 1.5), str((n.cands, n.result())))
    # a lower loss prunes the kept set and a later duplicate of a pruned tuple is not resurrected wrongly
    n = orig()
    n.add(1.0, 0.5, 3.0, 1.5)
    n.add(0.5, 0.9, 4.0, 1.9)
    n.add(1.0, 0.5, 3.0, 1.5)
    check("1037b: a duplicate of a pruned tuple is judged against the new minimum (stays out)", n.cands == [(0.5, 0.9, 4.0, 1.9)], str(n.cands))
    check("1037b: the dedup set is re-seeded on pruning, so it stays the size of the kept set (bounded memory)",
          n._seen == set(n.cands), str(n._seen))


def test_944h_tie_rule_order():
    # tie = losses within TIE_REL; then smaller |b - 1| first, then smaller a
    check("944h: tied loss, closer-to-1 slope wins even with larger a",
          Q._better((2.0, 0.0, 0.9), (2.0, 0.5, 0.1)) and not Q._better((2.0, 0.5, 0.1), (2.0, 0.0, 0.9)))
    check("944h: tied loss and slope distance, smaller a wins",
          Q._better((2.0, 0.5, 0.1), (2.0, 0.5, 0.9)) and not Q._better((2.0, 0.5, 0.9), (2.0, 0.5, 0.1)))
    check("944h: a loss lower beyond the tolerance wins over a better tie-break",
          Q._better((1.9, 0.9, 0.9), (2.0, 0.0, 0.1)))
    check("944h: a loss differing by float noise (1e-15 relative) is a tie",
          Q._better((2.0 * (1 + 1e-15), 0.0, 0.9), (2.0, 0.5, 0.1)))


def test_1037a_pick_is_order_independent():
    """1037a a-1: the tie is measured against the global minimum loss, so the pick does not depend on
    enumeration order. The review's input: three candidates, (a=0, b=0) at 3.2, (1, -1) at 3.2 - 0.8d
    and (~1, ~1) at 3.2 + 0.8d (d = 3e-12 scaled); the old moving-best scan returned the last one
    for the input order and (0, 0) for the reverse."""
    import itertools
    d = 3e-12
    pts = [(1.0, 0.0)] * 4 + [(-1.0, 0.0)] * 4 + [(-1.0, 2.0), (1.0 - d, 2.0)]
    orders = [pts, pts[::-1], pts[3:] + pts[:3], pts[5:] + pts[:5], sorted(pts), sorted(pts, reverse=True)]
    got = [Q.fit_quantile(o) for o in orders]
    check("1037a: the review input gives (a=0, b=0) in every point order",
          all(abs(g["a"]) < 1e-9 and abs(g["b"]) < 1e-9 for g in got), str(got))
    lmin = min(Q.pinball(pts, y1 - ((y2 - y1) / (x2 - x1)) * x1, (y2 - y1) / (x2 - x1))
               for i, (x1, y1) in enumerate(pts) for (x2, y2) in pts[i + 1:] if x1 != x2)
    chosen = Q.pinball(pts, got[0]["a"], got[0]["b"])
    check("1037a: the chosen line is within TIE_REL of the global minimum loss",
          chosen <= lmin + Q.TIE_REL * max(abs(chosen), abs(lmin)), "%r %r" % (chosen, lmin))
    # the selector on its own, every enumeration order of the three candidates
    cands = [(3.2, 1.0, 0.0, 0.0), (3.2 - 2.4e-12, 2.0, 1.0, -1.0), (3.2 + 2.4e-12, 0.0, 1.0, 1.0)]
    res = set()
    for perm in itertools.permutations(cands):
        n = Q._Near()
        for c in perm:
            n.add(*c)
        res.add(n.result())
    check("1037a: _Near returns one candidate for all 6 orders, within tolerance of the minimum, not the outranked one",
          res == {cands[0]}, str(res))
    n = Q._Near()
    for c in (cands[2], cands[1]):
        n.add(*c)
    check("1037a: a candidate outranked beyond TIE_REL by the global minimum is never returned",
          n.result() == cands[1], str(n.result()))
    n = Q._Near()
    n.add(3.0, 0.0, 0.0, 1.0)
    n.add(2.0, 0.0, 0.0, 1.0)
    check("1037a: a candidate beyond the tolerance of a new lower minimum is dropped (kept set stays bounded)",
          len(n.cands) == 1 and n.cands[0][0] == 2.0, str(n.cands))
    n = Q._Near()
    n.add(2.0, 0.0, 0.9, 1.0)
    n.add(2.0, 0.5, 0.1, 1.5)
    check("1037a: among tied candidates the smaller |b - 1| wins even with the larger a", n.result()[2] == 0.9)
    old_min = Q.MIN_TRAIN_ROWS
    Q.MIN_TRAIN_ROWS = 2
    try:
        tp = [(4.0, 4.0), (3.0, 1.0), (2.0, 1.0), (3.0, 3.0)]   # tied optima: (a=0, b=1) and (a=-3, b=2)
        tg = [Q.fit_quantile(o) for o in (tp, tp[::-1], tp[2:] + tp[:2])]
    finally:
        Q.MIN_TRAIN_ROWS = old_min
    check("1037a: through fit_quantile, exactly tied optima go to the slope closest to 1 in every order",
          all(abs(g["a"]) < 1e-9 and abs(g["b"] - 1.0) < 1e-9 for g in tg), str(tg))
    check("1037a: _Near with no candidate returns None", Q._Near().result() is None)
    flat = [(1.0, float(y)) for y in (1, 2, 3, 4, 5, 6, 7, 8)]
    check("1037a: the constant-unit path still gives b = 1", Q.fit_quantile(flat)["b"] == 1.0)


def run_all():
    for fn in (test_1037a_pick_is_order_independent, test_constants, test_pinball, test_fit_exact_line, test_fit_quantile_level,
               test_tie_break, test_tie_break_smaller_a, test_constant_unit_and_overflow,
               test_usage_shows_frozen_for_describe, test_points_and_half, test_score_skips_unfit_horizon,
               test_score_refuses_training_cells, test_944_f1_fit_scores_control_and_prints_tie_loss,
               test_944_f2_describe_skips_unfitted_control_horizon,
               test_944b_fit_excludes_cell0, test_944c_counts_only_output, test_944f_empty_fitted_keys_refuse,
               test_944h_exact_unrounded_pinball_ranking, test_944h_tie_rule_order, test_1037b_exact_line_retains_a_bounded_candidate_set,
               test_944d_window_before_dedup_real_order, test_944e_fitted_keys_excluded_from_clean_scoring):
        fn()


class Suite(unittest.TestCase):
    def test_checks(self):
        CHECKS["pass"] = CHECKS["fail"] = 0
        run_all()
        self.assertEqual(CHECKS["fail"], 0)
        self.assertGreater(CHECKS["pass"], 0)


def main():
    CHECKS["pass"] = CHECKS["fail"] = 0
    run_all()
    print("test_loghar_quantile: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
