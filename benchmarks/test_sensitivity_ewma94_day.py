#!/usr/bin/env python3
"""Tests for benchmarks/sensitivity_ewma94_day.py (1025a). Fixed synthetic pairs, stdlib only."""
import importlib.util
import io
import contextlib
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


spec = importlib.util.spec_from_file_location("sens", os.path.join(HERE, "sensitivity_ewma94_day.py"))
X = importlib.util.module_from_spec(spec)
sys.modules["sens"] = X
spec.loader.exec_module(X)


def pair(d, t, n=2.0, c=1.0):
    return {"as_of": d, "ticker": t, "is_naive": n, "is_ch": c, "is_v2": c, "in_ch": 1, "horizon": "day", "regime": "post"}


def test_sparse():
    for label, pairs in (("empty regime", []),
                         ("one cutoff", [pair("2026-01-01", "A"), pair("2026-01-01", "B")]),
                         ("one ticker", [pair("2026-01-01", "A"), pair("2026-01-02", "A")])):
        try:
            res = X.analyse(pairs, 20, 7)
            out = {"post": res, "pre": res}
            txt = X.render(out)
            err = None
        except Exception as e:      # noqa: BLE001
            res, txt, err = None, "", type(e).__name__
        check("%s: analyse and render do not raise (%s)" % (label, err), err is None)
        if err:
            continue
        if label == "empty regime":
            check("empty regime: leave-one-cutoff-out min/max unavailable", res["leave_one_cutoff_out"]["min"] is None and res["leave_one_cutoff_out"]["max"] is None)
            check("empty regime: no ticker removals", res["leave_one_ticker_out"] == [])
            check("empty regime: the full CI is reported n/a", "CI n/a" in txt, txt)
        if label == "one cutoff":
            check("one cutoff: leave-one-cutoff-out unavailable, the full result is kept",
                  res["leave_one_cutoff_out"]["min"] is None and res["full"]["range_skill"] == 0.5)
            check("one cutoff: two tickers still give two ticker removals", len(res["leave_one_ticker_out"]) == 2)
        if label == "one ticker":
            check("one ticker: no ticker removals, cutoff removals still computed",
                  res["leave_one_ticker_out"] == [] and res["leave_one_cutoff_out"]["min"] == 0.5)
            check("one ticker: render says leave-one-ticker-out is n/a", "leave-one-ticker-out (0 removals): n/a" in txt, txt)
    # populated control: 2 tickers, 3 cutoffs
    pairs = [pair("2026-01-0%d" % d, t) for d in (1, 2, 3) for t in ("A", "B")]
    res = X.analyse(pairs, 20, 7)
    check("control: 2 ticker removals, cutoff min is 0.5", len(res["leave_one_ticker_out"]) == 2 and res["leave_one_cutoff_out"]["min"] == 0.5)


def test_reps():
    for bad in ("0", "-5"):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stderr(buf):
                X.main(["--history", "/nonexistent", "--reps", bad])
            code = None
        except SystemExit as e:
            code = e.code
        check("--reps %s is rejected at argument validation (exit 2)" % bad, code == 2 and "positive" in buf.getvalue(), buf.getvalue()[-120:])
    ok = True
    try:
        X.main(["--history", "/nonexistent", "--reps", "1"])
    except SystemExit:
        ok = False
    except Exception:       # noqa: BLE001
        ok = True           # a later error (no history dir) is fine: validation passed
    check("--reps 1 passes argument validation", ok)


def test_undefined_skill():
    # naive IS 0 on B and on day 2: removals that leave only zero-naive rows have no RangeSkill
    pairs = [pair("2026-01-01", "A"), pair("2026-01-02", "B", n=0.0, c=0.0)]
    try:
        res = X.analyse(pairs, 20, 7)
        txt = X.render({"post": res, "pre": res})
        err = None
    except Exception as e:      # noqa: BLE001
        res, txt, err = None, "", type(e).__name__
    check("undefined RangeSkill removals do not raise (%s)" % err, err is None)
    if err:
        return
    rows = {x["ticker"]: x for x in res["leave_one_ticker_out"]}
    check("removal leaving only zero-naive rows has RangeSkill None and CI lower None", rows["A"]["range_skill"] is None and rows["A"]["ci_lower"] is None)
    check("the other removal keeps its value", rows["B"]["range_skill"] == 0.5)
    check("render counts the unavailable CI", "CI unavailable: 1" in txt, txt)
    c = res["leave_one_cutoff_out"]
    check("cutoff removals: the defined value is min and max (0.5), the undefined one is skipped", c["min"] == 0.5 and c["max"] == 0.5, str(c))


def test_1025b_positive_only():
    # three dates with (is_naive, is_ch) totals (2,1), (2,3), (2,4): contributions +1, -1, -2
    pairs = [pair("2026-01-01", "A", 2.0, 1.0), pair("2026-01-02", "A", 2.0, 3.0), pair("2026-01-03", "A", 2.0, 4.0)]
    res = X.analyse(pairs, 20, 7)
    t5 = res["top_k_cutoffs_removed"]["5"]
    check("1025b b-2: top-5 removes only the positive-contribution date, keeps 2 rows, RangeSkill -0.75",
          t5["n"] == 2 and t5["range_skill"] is not None and abs(t5["range_skill"] - (-0.75)) < 1e-12, str(t5))
    check("1025b b-2: share of total contribution counts only the removed positive date (1 / -2)",
          abs(t5["share_of_total_contribution"] - (1.0 / -2.0)) < 1e-12, str(t5))
    many = [pair("2026-02-%02d" % i, "A", 3.0, 1.0) for i in range(1, 8)]
    r7 = X.analyse(many, 20, 7)["top_k_cutoffs_removed"]
    check("1025b b-2: with 7 positive dates top-5 still removes exactly 5 (selection unchanged)", r7["5"]["n"] == 2, str(r7["5"]))
    ranked = [pair("2026-04-%02d" % i, "A", 1.0 + i, 1.0) for i in range(1, 8)]     # contributions 1..7
    rr = X.analyse(ranked, 20, 7)["top_k_cutoffs_removed"]["5"]
    check("1025b b-2: top-5 removes the five largest contributions (kept dates 1,2: RangeSkill 1 - 2/5)",
          rr["n"] == 2 and abs(rr["range_skill"] - 0.6) < 1e-12, str(rr))
    mixed40 = [pair("2026-05-%02d" % i, "A", 2.0, 1.0) for i in range(1, 11)] + \
              [pair("2026-06-%02d" % i, "A", 2.0, 3.0) for i in range(1, 31)]            # 10 positive, 30 negative dates
    r40 = X.analyse(mixed40, 20, 7)["top_k_cutoffs_removed"]["5pct"]
    check("1025b b-2: 5pct is 5%% of all cutoff dates (2 of 40), not of the positive ones", r40["k"] == 2 and r40["n"] == 38, str(r40))
    zero = [pair("2026-03-01", "A", 2.0, 2.0), pair("2026-03-02", "A", 2.0, 1.0)]
    rz = X.analyse(zero, 20, 7)["top_k_cutoffs_removed"]["5"]
    check("1025b b-2: a zero-contribution date is not removed", rz["n"] == 1, str(rz))

def test_1025d_non_finite_contributions():
    import json
    import math
    # two finite scores of 1e308 on one date sum to inf: the date's contribution is inf - inf = NaN
    bigp = [pair("2026-07-01", "A", 1e308, 1e308), pair("2026-07-01", "B", 1e308, 1e308)]
    fin = [pair("2026-07-02", "A", 2.0, 1.0), pair("2026-07-03", "A", 2.0, 3.0), pair("2026-07-04", "A", 3.0, 1.0)]
    res = X.analyse(bigp + fin, 20, 7)
    try:
        txt = json.dumps(res, allow_nan=False)
        ok = True
    except ValueError as e:
        txt, ok = str(e), False
    check("1025d d-2: the analysis result is strict JSON (no NaN or Infinity literal)", ok, txt[:200])
    check("1025d d-2: the overflowing date is excluded and counted",
          res["non_finite_cutoffs_excluded"] == {"count": 1, "dates": ["2026-07-01"]}, str(res.get("non_finite_cutoffs_excluded")))
    t5 = res["top_k_cutoffs_removed"]["5"]
    check("1025d d-2: the share is finite (from the finite dates) or None, never NaN",
          t5["share_of_total_contribution"] is None or math.isfinite(t5["share_of_total_contribution"]), str(t5))
    loo, contrib, d = X.loo_cutoff(bigp + fin)
    check("1025d d-2: loo_cutoff leaves the excluded date out of every table",
          "2026-07-01" not in loo and "2026-07-01" not in contrib and "2026-07-01" not in d and len(contrib) == 3, str((loo, contrib)))
    clean = X.analyse(fin, 20, 7)
    check("1025d d-2: a clean input reports zero excluded and unchanged shares",
          clean["non_finite_cutoffs_excluded"] == {"count": 0, "dates": []}
          and clean["top_k_cutoffs_removed"]["5"]["share_of_total_contribution"] is not None, str(clean["top_k_cutoffs_removed"]["5"]))
    # a total that is finite per date but overflows when summed is unavailable, not Infinity
    two = [pair("2026-08-01", "A", 1.5e308, 0.0), pair("2026-08-02", "A", 1.5e308, 0.0), pair("2026-08-03", "A", 1.0, 0.5)]
    r2 = X.analyse(two, 20, 7)
    try:
        json.dumps(r2, allow_nan=False)
        ok2 = True
    except ValueError as e:
        ok2 = False
    check("1025d d-2: a summed total that overflows gives strict JSON and a None share",
          ok2 and r2["top_k_cutoffs_removed"]["5"]["share_of_total_contribution"] is None, str(r2["top_k_cutoffs_removed"]["5"]))
    check("1025d d-2: non-finite values set to None are counted; a clean input counts zero",
          res["non_finite_values_unavailable"] >= 1 and clean["non_finite_values_unavailable"] == 0, str(res["non_finite_values_unavailable"]))
    sc, nn = X._scrub({"a": [float("nan"), 1.0, {"b": float("-inf")}], "c": 2, "d": "x", "e": (float("inf"),)})
    check("1025d d-2: _scrub reaches nested lists, dicts and tuples and leaves other values alone",
          nn == 3 and sc == {"a": [None, 1.0, {"b": None}], "c": 2, "d": "x", "e": [None]}, str(sc))
    ov = [pair("2026-09-01", "A", 1.5e308, -1.5e308), pair("2026-09-02", "A", 2.0, 1.0), pair("2026-09-03", "A", 3.0, 1.0)]
    _l, ctb, _d = X.loo_cutoff(ov)
    check("1025d d-2: a date whose sums are finite but whose contribution (difference) overflows is excluded",
          "2026-09-01" not in ctb and len(ctb) == 2 and all(math.isfinite(v) for v in ctb.values()), str(ctb))
    check("1025d d-2: the finite check rejects NaN, inf and keeps zero", X._finite_or_none(float("nan")) is None
          and X._finite_or_none(float("inf")) is None and X._finite_or_none(0.0) == 0.0 and X._finite_or_none(None) is None)



def main():
    test_1025b_positive_only()
    test_1025d_non_finite_contributions()
    test_undefined_skill()
    test_sparse()
    test_reps()
    print("test_sensitivity_ewma94_day: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
