#!/usr/bin/env python3
"""Tests for scripts/score_variant_b_91plus.py (INS-IMPROVE-189). Stdlib only."""
import json
import math
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import score_variant_b_91plus as M  # noqa: E402

N = {"pass": 0, "fail": 0}
B188 = os.path.join(ROOT, "docs", "shift_plus_asymmetric_91plus", "score_shift_asym_91_102.json")
B189 = os.path.join(ROOT, "docs", "variant_b_91plus", "score_variant_b_91_102.json")
CAPS = "/tmp/caps91"


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def main():
    check("arms are the 188 arm and B", M.ARMS == (("lambda_0.25_cap_0.25", 0.25, 0.25), ("lambda_0.5_cap_0.5", 0.5, 0.5)))
    rows = [{"cell": 1, "ticker": "AAA", "as_of": "2025-08-15", "horizon": h} for h in ("day", "week", "month")]
    cen = {("AAA", "2025-08-15", h): 0.5 for h in ("day", "week", "month")}
    sg = {1: (0.02, 0.03, 0.01, 30, 30, [])}
    for h, sq in (("day", 1), ("week", 5), ("month", 21)):
        k = ("AAA", "2025-08-15", h)
        u = 0.02 * math.sqrt(sq) * 100
        c5 = M.arm_centres(rows, cen, sg, {1: 0.4}, 0.5, 0.5)[k]
        c25 = M.arm_centres(rows, cen, sg, {1: 0.4}, 0.25, 0.25)[k]
        check("B shift = 0.5 x M x unit %s" % h, abs(c5 - 0.5 - 0.5 * 0.4 * u) < 1e-9)
        check("B shift is twice the 188 shift %s" % h, abs((c5 - 0.5) - 2 * (c25 - 0.5)) < 1e-9)
        cc = M.arm_centres(rows, cen, sg, {1: 1.0}, 1.0, 0.5)[k]
        check("cap 0.5 binds at 0.5 unit %s" % h, abs(cc - 0.5 - 0.5 * u) < 1e-9)
    check("no M leaves the centre", M.arm_centres(rows, cen, sg, {1: None}, 0.5, 0.5) == cen)
    # committed 188 JSON vs the committed 189 JSON, lambda 0.25 arm, every number
    with open(B188, encoding="utf-8") as f:
        j8 = json.load(f)["results"]
    with open(B189, encoding="utf-8") as f:
        j9 = json.load(f)
    a25 = j9["arms"]["lambda_0.25_cap_0.25"]["results"]
    keys = ("n", "cutoffs", "tickers", "rs", "rs_ci", "cov", "cov_ci", "upper_cov", "lower_cov",
            "rs_v2", "cov_v2", "delta", "delta_ci")
    for h in ("day", "week", "month"):
        check("189 lambda 0.25 arm equals 188 committed numbers, all keys %s" % h,
              all(a25[h][k] == j8[h][k] for k in keys), str([k for k in keys if a25[h][k] != j8[h][k]]))
    check("JSON carries RS and coverage CIs for both arms and every horizon",
          all(len(j9["arms"][a]["results"][h][k]) == 2 for a in j9["arms"] for h in ("day", "week", "month")
              for k in ("rs_ci", "cov_ci", "delta_ci")))
    check("B arm is lambda 0.5 cap 0.5 in the JSON", j9["arms"]["lambda_0.5_cap_0.5"]["lambda"] == 0.5
          and j9["arms"]["lambda_0.5_cap_0.5"]["cap"] == 0.5)
    # live run, when the captures exist here: both arms, every number, vs the committed JSON
    if os.path.isdir(CAPS):
        out = os.path.join(tempfile.mkdtemp(), "x.json")
        old = sys.stdout
        sys.stdout = open(os.devnull, "w")
        try:
            rc = M.main(["--captures", CAPS, "--json", out])
        finally:
            sys.stdout.close()
            sys.stdout = old
        with open(out, encoding="utf-8") as f:
            live = json.load(f)
        check("live run exits 0", rc == 0)
        check("live run equals the committed 189 JSON arms", live["arms"] == j9["arms"])
        check("live lambda 0.25 arm equals 188's committed numbers",
              all(live["arms"]["lambda_0.25_cap_0.25"]["results"][h][k] == j8[h][k] for h in j8 for k in keys))
    else:
        print("note: %s absent, the live-run pin was not executed" % CAPS)
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    print("test_score_variant_b_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
