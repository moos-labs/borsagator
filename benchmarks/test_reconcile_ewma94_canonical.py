#!/usr/bin/env python3
"""Tests for reconcile_ewma94_canonical.py (INS-IMPROVE-170 part 2). Fixed
synthetic inputs. __main__ guard deliberate."""
import importlib.util
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
C = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    C["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


spec = importlib.util.spec_from_file_location("rc", os.path.join(HERE, "reconcile_ewma94_canonical.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["rc"] = M
spec.loader.exec_module(M)


def pr(d, t, n, c):
    return {"as_of": d, "ticker": t, "is_naive": n, "is_ch": c}


def test_skill_and_draws():
    pairs = [pr("d1", "A", 10.0, 5.0), pr("d2", "A", 10.0, 15.0), pr("d3", "B", 10.0, 5.0)]
    check("skill = 1 - sum is_ch / sum is_naive", abs(M.skill(pairs) - (1 - 25.0 / 30.0)) < 1e-12)
    d = M.draws(pairs, 1, 300, 7)
    check("1-cluster draws take only single-date values", set(round(x, 6) for x in d) <= {0.5, -0.5})
    check("both values appear", {round(x, 6) for x in d} == {0.5, -0.5}, str(set(d)))
    check("same seed same draws", M.draws(pairs, 2, 50, 3) == M.draws(pairs, 2, 50, 3))
    d2 = {round(x, 6) for x in M.draws(pairs, 2, 200, 3)}
    check("2-cluster draws pool two dates", d2 == {0.0, 0.5}, str(d2))
    import random
    rng = random.Random(7)
    first = rng.sample(["d1", "d2", "d3"], 1)[0]
    exp = {"d1": 0.5, "d2": -0.5, "d3": 0.5}[first]
    check("seed drives the first draw", abs(M.draws(pairs, 1, 1, 7)[0] - exp) < 1e-12)


def test_screen_rows_shape():
    d = tempfile.mkdtemp()
    check("empty history gives no rows", M.screen_rows(d) == [])


def _run_main(pairs, argv):
    import contextlib
    import io
    saved = (M.screen_rows, M.E.score_rows)
    M.screen_rows = lambda h: []
    M.E.score_rows = lambda rows: (pairs, [], 0)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = M.main(["--history", "h"] + argv)
    finally:
        M.screen_rows, M.E.score_rows = saved
    return rc, buf.getvalue()


def pr2(d, t, n, c):
    p = pr(d, t, n, c)
    p["is_v2"] = n          # A.range_skill(pairs, "v2") needs the v2 column too
    return p


def test_995a_sampling_preconditions():
    pairs = [pr2("d%d" % i, "A", 10.0, 5.0) for i in range(8)]
    rc, out = _run_main(pairs, ["--draws", "50"])               # exactly 8 clusters, default 8: valid
    check("8 clusters, 8 requested: runs", rc == 0 and "draws with RS_ch < 0" in out, out)
    rc, out = _run_main(pairs[:7], ["--draws", "50"])           # 7 < 8: no ValueError
    check("7 clusters, 8 requested: insufficient-data error, counts printed first", rc == 3 and out.startswith("COUNTS") and "insufficient data: 7 cutoff clusters available, 8 requested" in out, out)
    rc, out = _run_main([], [])
    check("no pairs: insufficient data, not a crash", rc == 3 and "insufficient data: 0 cutoff clusters" in out, out)
    rc, out = _run_main(pairs, ["--draws", "0"])
    check("--draws 0 refused with a clear message", rc == 2 and "--draws and --clusters must each be at least 1" in out, out)
    rc, out = _run_main(pairs, ["--clusters", "0"])
    check("--clusters 0 refused", rc == 2, out)
    rc, out = _run_main(pairs, ["--draws", "-3"])
    check("negative --draws refused", rc == 2, out)
    # every draw undefined (naive IS sums to 0): no min()/max() of nothing
    zero = [pr2("d%d" % i, "A", 0.0, 0.0) for i in range(8)]
    rc, out = _run_main(zero, ["--draws", "5"])
    check("all draws undefined: reported, no crash", rc == 0 and "no draw had a defined RangeSkill" in out and "RS_ch n/a" in out, out)


def test_995c_non_finite_refused():
    import json
    import tempfile
    # 995g g-1: an overflowed IS (inf) in the candidate column is now an UNDEFINED skill inside
    # A.range_skill (n/a, exit 0, strict JSON null). The refusal guard still covers any other
    # non-finite statistic, so it is exercised by a stand-in raw skill that returns -inf (what
    # the pre-995g range_skill returned for that input)
    pairs = [pr2("d%d" % i, "A", 10.0, 5.0) for i in range(8)]
    pairs[0]["is_ch"] = float("inf")
    undef_path = os.path.join(tempfile.mkdtemp(), "u.json")
    rc_u, out_u = _run_main(pairs, ["--draws", "20", "--json", undef_path])
    check("995g g-1: an overflowed candidate row gives an undefined RS_ch (n/a), exit 0, strict JSON null",
          rc_u == 0 and "RS_ch n/a" in out_u and json.loads(open(undef_path).read())["rs_ch"] is None, out_u)
    out_path = os.path.join(tempfile.mkdtemp(), "o.json")
    real_rs = M.A.range_skill
    M.A.range_skill = lambda ps, name: float("-inf") if name == "ch" else real_rs(ps, name)
    try:
        rc, out = _run_main(pairs, ["--draws", "20", "--json", out_path])
    finally:
        M.A.range_skill = real_rs
    check("non-finite RS_ch: refused rc 4 naming the field", rc == 4 and "refusing: non-finite statistic" in out and "rs_ch" in out, out)
    check("no report file written", not os.path.exists(out_path))
    check("the refused value is not printed as measured", "RS_ch -inf" not in out and "RS_ch nan" not in out, out)
    # finite input still writes strict JSON
    good = [pr2("d%d" % i, "A", 10.0, 5.0) for i in range(8)]
    rc, out = _run_main(good, ["--draws", "20", "--json", out_path])
    d = json.loads(open(out_path).read(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    check("finite input writes strict JSON", rc == 0 and d["rs_ch"] == 0.5, out)
    check("non_finite_fields finds nested and top-level", M.non_finite_fields({"a": float("nan"), "b": {"c": float("inf"), "d": 1.0}}) == ["a", "b.c"])


def test_995c_allow_nan_second_guard():
    import tempfile
    pairs = [pr2("d%d" % i, "A", 10.0, 5.0) for i in range(8)]
    pairs[0]["is_ch"] = float("inf")
    out_path = os.path.join(tempfile.mkdtemp(), "o.json")
    saved = (M.non_finite_fields, M.non_finite_draws, M.A.range_skill)
    real_rs = M.A.range_skill
    M.A.range_skill = lambda ps, name: float("-inf") if name == "ch" else real_rs(ps, name)   # 995g: stand-in for the pre-995g overflow value
    M.non_finite_fields = lambda res, prefix="": []      # first guards removed
    M.non_finite_draws = lambda ds: False
    raised = None
    try:
        _run_main(pairs, ["--draws", "20", "--json", out_path])
    except ValueError as e:
        raised = e
    finally:
        M.non_finite_fields, M.non_finite_draws, M.A.range_skill = saved
    text = open(out_path).read() if os.path.exists(out_path) else ""
    check("first guard removed: allow_nan=False still refuses the dump", raised is not None, repr(raised))
    check("no -Infinity/NaN token in the file", "Infinity" not in text and "NaN" not in text, text[:80])


def test_995c_nan_draw_refused():
    import tempfile
    good = [pr2("d%d" % i, "A", 10.0, 5.0) for i in range(8)]
    out_path = os.path.join(tempfile.mkdtemp(), "o.json")
    saved = M.draws
    M.draws = lambda p, n, d, seed: [0.1, float("nan")]   # min/max skip the NaN, so only the draw check sees it
    try:
        rc, out = _run_main(good, ["--draws", "2", "--json", out_path])
    finally:
        M.draws = saved
    check("a NaN draw alone is refused (min/max would hide it)", rc == 4 and "draws" in out and not os.path.exists(out_path), out)


def test_995l_l3_screen_pairs_parity_nonempty_history():
    """995l l-3: on a fixed nonempty history the canonical rows (screen_rows scored by the day scorer) and the
    screen's own screen_pairs (post regime, ewma94, day) describe the same pairs: same tickers and cutoffs,
    and the same interval score for the challenger band."""
    import csv
    import datetime as dt
    with tempfile.TemporaryDirectory() as d:
        day = dt.date(2022, 1, 3)
        rows = []
        i = 0
        while len(rows) < 300:
            if day.weekday() not in (4, 5):               # Egyptian sessions: Sun-Thu
                c = 20.0 + 0.05 * i + (0.6 if i % 3 == 0 else -0.4 if i % 3 == 1 else 0.1) + (1.5 if i % 17 == 0 else 0.0)
                rows.append((day.isoformat(), c, c + 0.3, c - 0.3, c))
                i += 1
            day += dt.timedelta(days=1)
        with open(os.path.join(d, "AAA.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Date", "Open", "High", "Low", "Close"])
            for r in rows:
                w.writerow([r[0], r[1], r[2], r[3], r[4]])
        canon = M.screen_rows(d)
        pairs, excluded, other = M.E.score_rows(canon)
        scr = [p for p in M.S.screen_pairs(M.S.load(d, []), regime="post")["ewma94"] if p["horizon"] == "day"]
        check("995l l-3: premise: the history yields several post-regime day pairs", len(scr) >= 3, str(len(scr)))
        check("995l l-3: the canonical rows and the screen pairs cover the same (ticker, cutoff) set",
              [(r["ticker"], r["as_of"]) for r in canon] == [(p["ticker"], p["as_of"]) for p in scr],
              str(([(r["ticker"], r["as_of"]) for r in canon][:3], [(p["ticker"], p["as_of"]) for p in scr][:3])))
        check("995l l-3: every canonical row is scored (none excluded)", len(pairs) == len(canon) and not excluded, str(excluded))
        by = {(p["ticker"], p["as_of"]): p for p in pairs}
        worst = max(abs(by[(p["ticker"], p["as_of"])]["is_ch"] - p["is_ch"]) for p in scr)
        check("995l l-3: the challenger interval score matches the screen's, row by row", worst < 1e-9, str(worst))


def main():
    for t in (test_skill_and_draws, test_screen_rows_shape, test_995a_sampling_preconditions, test_995c_non_finite_refused, test_995c_allow_nan_second_guard, test_995c_nan_draw_refused, test_995l_l3_screen_pairs_parity_nonempty_history):
        t()
    print("test_reconcile_ewma94_canonical: %d passed, %d failed" % (C["pass"], C["fail"]))
    return 1 if C["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
