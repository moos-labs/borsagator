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


def run_main(mod_main, argv, A, stop_after_roots=None):
    """Run main with the real A.find_captures recording every call; stop after
    the last expected call. Returns the list of (min_cell, max_cell, result)."""
    calls = []
    real = A.find_captures

    def rec(roots, min_cell=None, max_cell=None, rejects=None):   # 1005v v-1: the callers now pass a rejects list
        res = real(roots, min_cell, max_cell, rejects)
        calls.append((min_cell, max_cell, res))
        if stop_after_roots is None or list(roots) == list(stop_after_roots):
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
            cases = [
                ("1005b-2 asymmetric band", ASYM.main, ["--captures", tmp], ASYM.A),
                ("1005b-6 hybrid park-har", HPH.main, ["--captures", tmp], HPH.A),
                ("1005d-8 hybrid qrf parkinson", HQP.main, ["--captures", tmp], HQP.A),
                ("1005d-8 hybrid qrf asymmetric", HQA.main, ["--captures", tmp], HQA.A),
                ("1005b-8 qrf width", WID.main, ["--captures", tmp] + extra, WID.A),
                ("1005b-9 range location shift", RLS.main, ["--captures", tmp], RLS.A),
                ("1005b-9 shift plus asymmetric", SPA.main, ["--captures", tmp], SPA.SH.A),
            ]
            for name, fn, argv, A in cases:
                calls = run_main(fn, argv, A)
                ok = len(calls) == 1 and cells(calls[0][2]) == [91]
                check("%s: discovery keeps the in-range cell 91 over the out-of-range cell 103" % name, ok, str(calls))
                ok2 = bool(calls) and calls[0][1] == 102
                check("%s: max_cell (default 102) is passed to discovery" % name, ok2, str(calls))
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as hist:
            capture(tmp, 91)
            capture(tmp, 103, later=True)
            capture(hist, 80)
            capture(hist, 95, later=True)       # above HIST_MAX_CELL (90), lexically later
            argv = ["--captures", tmp, "--hist-captures", hist, "--store", "x", "--harvest", "x",
                    "--decisions", "x", "--cpi", "x"]
            calls = run_main(CONF.main, argv, CONF.A, stop_after_roots=[hist])
            check("1005b-4 conformal: two discovery calls", len(calls) == 2, str(calls))
            if len(calls) == 2:
                check("1005b-4 conformal: target discovery (tcaps) keeps cell 91 over 103", cells(calls[0][2]) == [91], str(calls[0]))
                check("1005b-4 conformal: history discovery (hcaps) keeps cell 80 over 95 (HIST_MAX_CELL)",
                      cells(calls[1][2]) == [80] and calls[1][1] == CONF.HIST_MAX_CELL, str(calls[1]))
    finally:
        for obj, name, orig in stubs:
            setattr(obj, name, orig)
    print("test_1005b_callers: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
