import os, sys, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "benchmarks"))
import score_shrinkage_mechanism as M  # noqa: E402

CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def mk(real, q=(-1.0, 1.0), half=2.0, base="2025-10-01", tk="A"):
    return {"ticker": tk, "base": base, "as_of": base, "horizon": "week", "real": real,
            "naive_half": 3.0, "mult": 1.0, "half": half, "q_lo": q[0], "q_hi": q[1]}


def run_all():
    import contextlib, io, json, tempfile
    rows = [mk(0.5), mk(-0.3, base="2025-11-01"), mk(1.5, tk="B")]
    for k in ("full", "centre", "width"):
        d = M.diff(rows, 1.0, 1.0, k)
        check("weights 1 reproduce v2 for %s" % k, d is not None and abs(d) < 1e-12, str(d))
    lo, hi = M.edges(mk(0.0), 0.1, 1.0)
    check("edges: a=0.1 pulls only the lower edge toward q_lo", abs(lo - (-0.2 + -0.9)) < 1e-12 and abs(hi - 2.0) < 1e-12, str((lo, hi)))
    sh, wr = M.summary([mk(0.0)], 0.1, 1.0)
    check("mean shift and width ratio", abs(sh - (-1.1 + 2.0) / 2) < 1e-12 and abs(wr - 3.1 / 4.0) < 1e-12, str((sh, wr)))
    c = M.variant_rows([mk(0.0)], 0.1, 1.0, "centre")[0]
    w = M.variant_rows([mk(0.0)], 0.1, 1.0, "width")[0]
    f = M.variant_rows([mk(0.0)], 0.1, 1.0, "full")[0]
    check("centre variant keeps v2 width 4.0 (IS 4.0 when inside)", abs(c["is_x"] - 4.0) < 1e-12, str(c))
    check("width variant is centred (IS = width 3.1 when inside)", abs(w["is_x"] - 3.1) < 1e-12, str(w))
    check("full variant IS = width 3.1", abs(f["is_x"] - 3.1) < 1e-12, str(f))
    outside = M.variant_rows([mk(4.0)], 0.1, 1.0, "full")[0]
    check("real above the upper edge is outside the full interval", outside["in_x"] is False)
    x = [mk(0.0, q=(-1.0, -0.5), half=0.2)]  # crossed edges fall back to v2
    lo, hi = M.edges(x[0], 1.0, 0.0)
    check("crossed edges fall back to v2", (lo, hi) == (-0.2, 0.2), str((lo, hi)))
    # 969b G2: an empty horizon neither divides by zero nor prints a None diff
    check("969b G2: summary of no rows is (None, None)", M.summary([], 0.1, 1.0) == (None, None))
    import contextlib, io, json, tempfile
    saved = (M.T.cell_caps, M.R.build_rows, M.T.prepare, M.T.load_closes)
    M.T.cell_caps = lambda roots, lo, hi: ([], [])
    M.R.build_rows = lambda caps: ([], [])
    M.T.prepare = lambda rows, closes: ([], [])
    with tempfile.TemporaryDirectory() as d:
        wf = os.path.join(d, "w.json"); json.dump({"weights": [0.1, 1.0]}, open(wf, "w"))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = M.main(["--captures", "x", "--ohlcv-dir", d, "--weights", wf])
        except (ZeroDivisionError, TypeError) as e:
            rc = repr(e)
        finally:
            M.T.cell_caps, M.R.build_rows, M.T.prepare, M.T.load_closes = saved
    check("969b G2: main on an empty horizon prints a counts-only line and returns 0",
          rc == 0 and "COUNTS ONLY: no week rows" in buf.getvalue(), str((rc, buf.getvalue())))
    # 969b G7: a non-v2 ordered interval must fail the exact-fallback check
    check("969b G7: the exact v2 fallback is (-half, half), not any ordered interval",
          M.edges(mk(0.0, q=(-1.0, -0.5), half=0.2), 1.0, 0.0) == (-0.2, 0.2)
          and M.edges(mk(0.0, q=(-1.0, 1.0), half=0.2), 1.0, 0.0) != (-0.2, 0.2))
    # 969d M1: every crossing is collected and printed (before the statistics); the row stays in scoring
    cx = []
    r_x = mk(0.0, q=(-1.0, -0.5), half=0.2, base="2025-10-08", tk="X")
    r_x["as_of"] = "1999-01-01"   # the cutoff reported is the row's base, never as_of
    r_ok = mk(0.0, q=(-1.0, 1.0), half=0.2, base="2025-10-01", tk="OK")
    got = M.edges(r_x, 1.0, 0.0, cx)
    M.edges(r_ok, 1.0, 0.0, cx)
    check("969d M1: edges() records each crossing as (ticker, cutoff, horizon, reason) and still returns the v2 interval",
          got == (-0.2, 0.2) and cx == [("X", "2025-10-08", "week", M.CROSS_REASON)], str(cx))
    check("969d M1: crossed_rows lists only the crossed rows", M.crossed_rows([r_x, r_ok, r_x], 1.0, 0.0) == [cx[0], cx[0]])
    saved = (M.T.cell_caps, M.R.build_rows, M.T.prepare, M.T.load_closes)
    M.T.cell_caps = lambda roots, lo, hi: ([], [])
    M.R.build_rows = lambda caps: ([], [])
    M.T.prepare = lambda rows, closes: ([r_x, r_ok, mk(0.1, q=(-1.0, 1.0), half=0.2, base="2025-10-15", tk="OK")], [])
    with tempfile.TemporaryDirectory() as d:
        wf = os.path.join(d, "w.json"); json.dump({"weights": [1.0, 0.0]}, open(wf, "w"))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = M.main(["--captures", "x", "--ohlcv-dir", d, "--weights", wf])
        finally:
            M.T.cell_caps, M.R.build_rows, M.T.prepare, M.T.load_closes = saved
    out = buf.getvalue()
    line = "  X 2025-10-08 week (reason: crossed edges under the frozen pair, v2 interval used)"
    check("969d M1: the CLI prints the crossed row with its reason and the 1-of-3 count",
          rc == 0 and line in out and "CROSSED-EDGE ROWS (kept in scoring with the v2 interval): 1 of 3" in out, out)
    stat = min([out.find(k) for k in ("DECOMPOSITION", "COUNTS ONLY: RangeSkill") if k in out] or [len(out)])
    check("969d M1: the crossed listing comes before the statistics", 0 <= out.find(line) < stat, out)
    check("969d M1: no crossing, no listed row", "  OK " not in out.split("DECOMPOSITION")[0])


class Suite(unittest.TestCase):
    def test_checks(self):
        run_all()
        self.assertEqual(CHECKS["fail"], 0)


if __name__ == "__main__":
    run_all()
    print("test_shrinkage_mechanism: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)
