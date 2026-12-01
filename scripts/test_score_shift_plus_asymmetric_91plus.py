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


def test_1006o_rejects_list():
    """1006o follow-up: SPA passes a rejects list to find_captures (the 1004e pattern) and the
    refused captures are listed in the exclusion report."""
    import contextlib, io
    class _Stop(Exception):
        pass
    seen = {}

    def fc(roots, mc=None, xc=None, rejects=None):
        seen["rejects"] = rejects
        if rejects is not None:
            rejects.append("incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json")
        return []

    saved = (M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom, M.SH.shifted_centres,
             M.HA.hybrid_pairs, M.S.evaluate)
    M.SH.A.find_captures = fc
    M.SH.AS.build = lambda caps: ([], [], {})
    M.SH.build_mom = lambda caps, no_base=None, rows=None: {}
    M.SH.shifted_centres = lambda *a, **k: ({}, {})

    def stop(*a, **k):
        raise _Stop()
    M.S.evaluate = stop
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                M.main(["--captures", "x"])
            except _Stop:
                pass
    finally:
        (M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom, M.SH.shifted_centres,
         M.HA.hybrid_pairs, M.S.evaluate) = saved
    out = buf.getvalue()
    check("1006o: SPA passes a rejects list and lists the refused capture",
          seen.get("rejects") is not None
          and "excluded: incomplete capture /r/cell91/2025-08-15/CCC: missing realised.json" in out,
          out[-500:])


def test_1004m_rejected_capture_not_read():
    """1004m: main passes the AS.build rows to build_mom, so a capture build_rows rejected is not read for OHLC."""
    import contextlib
    import io
    saved = (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.shifted_centres, M.HA.hybrid_pairs,
             M.SH.bs.load_json, M.SH.R.read_ohlc)
    _caps = ["/r/a-cell91/2025-08-15/AAA", "/r/b-cell92/2025-08-15/BBB"]
    _reads = []
    M.HA.load_centres = lambda: {}
    M.SH.A.find_captures = lambda roots, lo, hi=None, rejects=None: list(_caps)
    M.SH.AS.build = lambda caps: ([{"cell": 92, "as_of": "2025-08-15", "ticker": "BBB", "horizon": "day"}], [], {})
    M.SH.bs.load_json = lambda path: {"base_date": "2025-08-15"}
    M.SH.R.read_ohlc = lambda cap, base: (_reads.append(os.path.basename(cap)), [(10.0, 12.0, 8.0, 12.0)] * 20)[1]
    M.SH.shifted_centres = lambda *a, **k: ({}, None)
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], [])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            M.main(["--captures", "x"])
    finally:
        (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.shifted_centres, M.HA.hybrid_pairs,
         M.SH.bs.load_json, M.SH.R.read_ohlc) = saved
    check("1004m: only the capture that produced a row is read for OHLC", _reads == ["BBB"], str(_reads))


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
    test_1006o_rejects_list()
    test_1004m_rejected_capture_not_read()
    print("test_score_shift_plus_asymmetric_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
