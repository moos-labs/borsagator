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


def main():
    test_undefined_skill()
    test_sparse()
    test_reps()
    print("test_sensitivity_ewma94_day: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    return 1 if CHECKS["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
