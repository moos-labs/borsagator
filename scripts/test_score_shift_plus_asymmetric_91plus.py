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
    check("reuses the 187 constants", (M.SH.LAMBDA, M.SH.CAP, M.SH.LOOKBACK) == (0.25, 0.25, 20))
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    check("refuses cell below 91", M.main(["--captures", "x", "--min-cell", "90"]) == 2)
    # 1005a-13: an accepted selection with no matching rows prints the report and writes JSON
    import contextlib
    import io
    import json
    import tempfile
    saved = (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
             M.SH.shifted_centres, M.HA.hybrid_pairs)
    M.HA.load_centres = lambda: {}
    M.SH.A.find_captures = lambda roots, lo, hi=None: []
    M.SH.AS.build = lambda caps: ([], [], {})
    M.SH.build_mom = lambda caps: {}
    M.SH.shifted_centres = lambda *a, **k: ({}, None)
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], [])
    try:
        with tempfile.TemporaryDirectory() as d:
            jp = os.path.join(d, "o.json")
            buf = io.StringIO()
            err = None
            try:
                with contextlib.redirect_stdout(buf):
                    rc = M.main(["--captures", "x", "--json", jp])
            except Exception as e:
                rc, err = None, e
            check("1005a-13: an empty selection returns 0 without raising", rc == 0 and err is None, str(err))
            check("1005a-13: the report prints n/a for the empty horizon", "n/a" in buf.getvalue(), buf.getvalue()[-300:])
            check("1005a-13: the JSON is written", err is None and os.path.exists(jp) and "results" in json.load(open(jp)))
    finally:
        (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
         M.SH.shifted_centres, M.HA.hybrid_pairs) = saved
    print("test_score_shift_plus_asymmetric_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
