#!/usr/bin/env python3
"""Tests for scripts/score_shift_plus_asymmetric_91plus.py (INS-IMPROVE-188). Stdlib only."""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_shift_plus_asymmetric_91plus as M  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def main():
    hp = [{"above": True, "below": False}, {"above": False, "below": False},
          {"above": False, "below": True}, {"above": False, "below": False}]
    check("upper-edge coverage = 1 - share above (1 of 4 above)", abs(M.side_coverage(hp, "above") - 0.75) < 1e-12)
    check("lower-edge coverage = 1 - share below (1 of 4 below)", abs(M.side_coverage(hp, "below") - 0.75) < 1e-12)
    hp2 = [{"above": True, "below": False}, {"above": True, "below": False}, {"above": False, "below": False}]
    check("the two sides are independent", abs(M.side_coverage(hp2, "above") - 1 / 3) < 1e-12
          and M.side_coverage(hp2, "below") == 1.0)
    check("no rows gives None", M.side_coverage([], "above") is None)
    check("1006a F11: an empty horizon gives None coverage and None (not TypeError) beyond-share",
          M.beyond(M.side_coverage([], "above")) is None and abs(M.beyond(0.75) - 0.25) < 1e-12)
    check("reuses the 187 constants", (M.SH.LAMBDA, M.SH.CAP, M.SH.LOOKBACK) == (0.25, 0.25, 20))
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    check("refuses cell below 91", M.main(["--captures", "x", "--min-cell", "90"]) == 2)
    print("test_score_shift_plus_asymmetric_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
