#!/usr/bin/env python3
"""1005b: the scorer callers pass max_cell to capture discovery, so an
out-of-range rerun cannot win the dedup and push the in-range capture out.
Fixed synthetic capture trees; the real find_captures runs, the code after
discovery is cut off with a sentinel."""
import contextlib
import io
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_asymmetric_band_91plus as ASYM  # noqa: E402
import score_conformal_qrf_91plus as CONF  # noqa: E402
import score_hybrid_park_har_91plus as HPH  # noqa: E402
import score_hybrid_qrf_asymmetric_91plus as HQA  # noqa: E402
import score_hybrid_qrf_parkinson_91plus as HQP  # noqa: E402
import score_qrf_width_91plus as WID  # noqa: E402
import score_range_location_shift_91plus as RLS  # noqa: E402
import score_shift_plus_asymmetric_91plus as SPA  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


class Stop(Exception):
    pass


def capture(root, cell, cutoff="2025-10-31", ticker="CCC.CA", later=False):
    # the "later" run sorts lexically after the other one, so without the
    # max_cell skip it wins the dedup
    d = os.path.join(root, "%s%d__w5-backtest-436-cell%d" % ("z" if later else "a", cell, cell), "backtest", cutoff, ticker)
    os.makedirs(os.path.join(d, "digest"))
    for rel in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        with open(os.path.join(d, rel), "w") as f:
            json.dump({}, f)
    return d


def run_main(mod_main, argv, A, stop_after_calls=1):
    """Run main with the real A.find_captures recording every call; stop after the
    expected number of calls. Returns (min_cell, max_cell, result, roots) per call.
    The roots matter under the caps_in contract: caps_in selects the in-range run
    directories itself and hands find_captures only those, with no cell bounds."""
    calls = []
    real = A.find_captures

    def rec(roots, min_cell=None, max_cell=None, rejects=None):   # 1005v v-1: the callers now pass a rejects list
        res = real(roots, min_cell, max_cell, rejects)
        calls.append((min_cell, max_cell, res, list(roots)))
        if stop_after_calls is not None and len(calls) >= stop_after_calls:
            raise Stop()
        return res
    A.find_captures = rec
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                mod_main(argv)
            except Stop:
                pass
    finally:
        A.find_captures = real
    return calls


def cells(res):
    return sorted(int(p.split("-cell")[1].split(os.sep)[0]) for p in res)


def main():
    stubs = []
    S = CONF.S
    for obj, name, val in ((S.RM, "load_decisions", lambda p: ([], [])),
                           (S.DC, "load_counts", lambda p: {}),
                           (CONF.Q, "load_cpi", lambda p, skipped=None: {})):
        stubs.append((obj, name, getattr(obj, name)))
        setattr(obj, name, val)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            capture(tmp, 91)
            capture(tmp, 103, later=True)       # lexically later, out of range
            extra = ["--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"]
            # 1006o caps_in (05:11 decision): ASYM, HPH, WID and RLS go through caps_in,
            # which (1006p) walks the roots recursively and passes both cell bounds to
            # find_captures; HQA, HQP and SPA still call find_captures with both bounds.
            cases = [
                ("1005b-2 asymmetric band", ASYM.main, ["--captures", tmp], ASYM.A, True),
                ("1005b-6 hybrid park-har", HPH.main, ["--captures", tmp], HPH.A, True),
                ("1005d-8 hybrid qrf parkinson", HQP.main, ["--captures", tmp], HQP.A, False),
                ("1005d-8 hybrid qrf asymmetric", HQA.main, ["--captures", tmp], HQA.A, False),
                ("1005b-8 qrf width", WID.main, ["--captures", tmp] + extra, WID.A, True),
                ("1005b-9 range location shift", RLS.main, ["--captures", tmp], RLS.A, True),
                ("1005b-9 shift plus asymmetric", SPA.main, ["--captures", tmp], SPA.SH.A, False),
            ]
            for name, fn, argv, A, via_caps_in in cases:
                calls = run_main(fn, argv, A)
                ok = len(calls) == 1 and cells(calls[0][2]) == [91]
                check("%s: discovery keeps the in-range cell 91 over the out-of-range cell 103" % name, ok, str(calls))
                if via_caps_in:
                    # 1006p #6/B15: caps_in is recursive (find_captures walks every root with os.walk) and passes
                    # both cell bounds, so a cell-103 rerun is skipped inside find_captures before the dedup.
                    check("%s: caps_in hands find_captures the roots with both cell bounds (cell 103 skipped before the dedup)" % name,
                          bool(calls) and calls[0][0] == 91 and calls[0][1] == 102
                          and all("-cell103" not in r for r in calls[0][2]), str(calls))
                else:
                    check("%s: max_cell (default 102) is passed to discovery" % name,
                          bool(calls) and calls[0][1] == 102, str(calls))
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as hist:
            capture(tmp, 91)
            capture(tmp, 103, later=True)
            capture(hist, 80)
            capture(hist, 95, later=True)       # above HIST_MAX_CELL (90), lexically later
            argv = ["--captures", tmp, "--hist-captures", hist, "--store", "x", "--harvest", "x",
                    "--decisions", "x", "--cpi", "x"]
            calls = run_main(CONF.main, argv, CONF.A, stop_after_calls=2)
            check("1005b-4 conformal: two discovery calls", len(calls) == 2, str(calls))
            if len(calls) == 2:
                # 1006o caps_in: both conformal call sites go through caps_in, so each call is
                # handed pre-filtered roots and no cell bounds.
                check("1005b-4 conformal: target discovery (tcaps) keeps cell 91 over 103",
                      cells(calls[0][2]) == [91] and all("-cell103" not in r for r in calls[0][3]), str(calls[0]))
                check("1005b-4 conformal: history discovery (hcaps) keeps cell 80 over 95 (HIST_MAX_CELL)",
                      cells(calls[1][2]) == [80] and all("-cell95" not in r for r in calls[1][3]), str(calls[1]))
    finally:
        for obj, name, orig in stubs:
            setattr(obj, name, orig)
    print("test_1005b_callers: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
