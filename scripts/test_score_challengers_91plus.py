#!/usr/bin/env python3
"""Tests for scripts/score_challengers_91plus.py: fixed synthetic pairs."""
import io
import os
import sys
import contextlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_challengers_91plus as S  # noqa: E402

PASSED = FAILED = 0


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL: %s %s" % (name, detail))


def pair(t, d, h, naive, v2, ch, in_v2, in_ch):
    return {"ticker": t, "as_of": d, "horizon": h, "is_naive": naive, "is_v2": v2,
            "is_ch": ch, "in_v2": in_v2, "in_ch": in_ch}


def main():
    pairs = [pair("A", "d1", "day", 10.0, 8.0, 6.0, False, True),
             pair("B", "d1", "day", 10.0, 8.0, 6.0, True, True),
             pair("A", "d2", "day", 10.0, 10.0, 12.0, True, False),
             pair("B", "d2", "day", 10.0, 10.0, 12.0, True, False),
             pair("NV", "d1", "day", 10.0, 9.0, 9.0, True, True)]
    want = {("A", "d1", "day"), ("B", "d1", "day"), ("A", "d2", "day"), ("B", "d2", "day")}
    kept = S.keep_rows(pairs, want)
    check("rows outside the 179 set are dropped, the rest kept", len(kept) == 4 and all(p["ticker"] != "NV" for p in kept))
    check("a row differing only in horizon is not in the set", S.keep_rows([pair("A", "d1", "week", 1, 1, 1, True, True)], want) == [])
    res = S.evaluate(kept, 200, 7)
    d = res["day"]
    check("counts", (d["n"], d["cutoffs"], d["tickers"]) == (4, 2, 2), str(d))
    check("RangeSkill values", abs(d["rs_ch"] - (1 - 36.0 / 40.0)) < 1e-12 and abs(d["rs_v2"] - (1 - 36.0 / 40.0)) < 1e-12, str(d))
    check("coverage values", d["cov_ch"] == 0.5 and d["cov_v2"] == 0.75, str(d))
    check("delta is ch minus v2", abs(d["delta"] - (d["rs_ch"] - d["rs_v2"])) < 1e-12 and abs(d["delta"]) < 1e-12)
    check("empty horizons report n=0 and no statistic", res["week"]["n"] == 0 and res["week"]["rs_ch"] is None)
    skew = [pair("A", "d1", "day", 10.0, 8.0, 4.0, True, True), pair("A", "d2", "day", 10.0, 8.0, 8.0, True, True)]
    r2 = S.evaluate(skew, 300, 7)["day"]
    check("a better challenger has a positive delta (point and the CI sits at or above 0)",
          r2["delta"] > 0 and r2["delta_ci_cutoff"][0] >= 0, str(r2))
    check("same seed gives the same CI", S.evaluate(skew, 300, 7)["day"]["delta_ci_cutoff"] == r2["delta_ci_cutoff"])
    for args, name in ((["--captures", "x", "--only", "log_har", "--json", "o", "--seed", "1"], "seed"),
                       (["--captures", "x", "--only", "log_har", "--json", "o", "--reps", "10"], "reps")):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = S.main(args)
        check("refuses a non-default %s" % name, rc == 2 and "refusing" in buf.getvalue())
    check("f3 formats", S.f3(None) == "n/a" and S.f3(0.12345) == "0.1235")
    print("test_score_challengers_91plus: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
