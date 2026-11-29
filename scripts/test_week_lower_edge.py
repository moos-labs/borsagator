import contextlib, io, json, os, sys, tempfile, unittest
from pathlib import Path
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "benchmarks"))
import score_week_lower_edge as W  # noqa: E402

CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def mk(real=0.5, q=(-1.0, 1.0), half=2.0, rdate="2025-01-01", h="week", base="2024-12-01", tk="A"):
    return {"ticker": tk, "base": base, "as_of": base, "horizon": h, "real": real, "naive_half": 3.0,
            "mult": 1.0, "half": half, "q_lo": q[0], "q_hi": q[1], "rdate": rdate,
            "key": "%s %s %s" % (tk, base, h)}


def test_fit():
    ok = [mk() for _ in range(100)]
    n, ex, a = W.fit_a(ok)
    check("100 pooled covered fits", n == 100 and a is not None and not ex)
    n, ex, a = W.fit_a(ok[:99])
    check("99 pooled covered does not fit", n == 99 and a is None)
    mixed = [mk(h="day") for _ in range(40)] + [mk(h="week") for _ in range(30)] + [mk(h="month") for _ in range(30)]
    n, ex, a = W.fit_a(mixed)
    check("all horizons pooled into the count", n == 100 and a is not None)
    n, ex, a = W.fit_a(ok[:99] + [mk(rdate="2025-08-15")])
    check("freeze date itself excluded and listed", n == 99 and a is None and len(ex) == 1)
    # identical edges: every a ties -> larger a
    tie = [mk(real=0.0, q=(-2.0, 2.0), half=2.0) for _ in range(100)]
    check("ties go to the larger a", W.fit_a(tie)[2] == 1.0)
    # real always 0, tight baseline: a = 0 best
    tight = [mk(real=0.0, q=(-0.5, 0.5), half=2.0) for _ in range(100)]
    check("tight baseline lower edge gives a = 0", W.fit_a(tight)[2] == 0.0)
    check("b is fixed at 1: upper edge is the v2 edge", W.T.mix_edges(2.0, -1.0, 1.0, 0.3, 1.0)[1] == 2.0)


def test_maturity():
    caps = ["/x/c1/2026-01-01/A.CA", "/x/c1/2026-01-01/B.CA", "/x/c2/2026-02-01/A.CA", "/x/c2/2026-02-01/B.CA"]
    rows = [mk(base="2026-01-01", tk="A.CA"), mk(base="2026-01-01", tk="B.CA"), mk(base="2026-02-01", tk="A.CA")]
    mature, allc = W.mature_clusters(caps, rows)
    check("a cluster missing one intended row is not mature", mature == {"2026-01-01"} and allc == {"2026-01-01", "2026-02-01"}, str(mature))
    rows.append(mk(base="2026-02-01", tk="B.CA"))
    check("complete cluster counts", W.mature_clusters(caps, rows)[0] == {"2026-01-01", "2026-02-01"})


def test_score_counts_only_below_ten():
    saved = (W.load, )
    caps = ["/x/c/2026-0%d-01/A.CA" % i for i in range(1, 4)]
    rows = [mk(base="2026-0%d-01" % i, tk="A.CA") for i in range(1, 4)]
    W.load = lambda roots, lo, hi, d: (caps, rows, [], [])
    with tempfile.TemporaryDirectory() as d:
        af = os.path.join(d, "a.json")
        json.dump({"a": 0.1}, open(af, "w"))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = W.main(["score", "--captures", "x", "--ohlcv-dir", d, "--a-file", af])
        finally:
            W.load = saved[0]
    out = buf.getvalue()
    check("score with 3 mature clusters is counts only, no statistic", rc == 0 and "COUNTS ONLY: 3 fully mature clusters < 10" in out and "RangeSkill" not in out and "KEEP RULE" not in out, out)
    check("day and month are marked not KEEP-eligible", out.count("not KEEP-eligible") == 2)


def test_969f_n1_ten_cluster_boundary_scores_mature_only():
    """969f N1: exactly ten mature cutoffs plus one incomplete cutoff. The wk list
    fed to T.evaluate_pairs (no bootstrap runs) holds only week rows of the ten
    mature cutoffs, and score prints the four-condition KEEP RULE line."""
    bases = ["2026-%02d-01" % m for m in range(1, 12)]          # 11 cutoffs
    mature_bases, incomplete_base = bases[:10], bases[10]
    caps = ["/x/c/%s/%s.CA" % (b, t) for b in bases for t in ("A", "B")]
    rows = []
    for b in mature_bases:
        rows += [mk(base=b, tk="A.CA"), mk(base=b, tk="B.CA"), mk(base=b, tk="A.CA", h="day")]
    rows.append(mk(base=incomplete_base, tk="A.CA"))             # B.CA of this cutoff has no row
    seen = []
    res = {"n": 0, "cutoffs": 10, "crossed": 0, "cov_ch": 0.7, "rs_ch": 0.1, "cov_v2": 0.7, "rs_v2": 0.1,
           "cov_ci_cutoff": (0.60, 0.80), "delta_ci_cutoff": (-0.05, 0.2)}
    saved = W.load, W.T.evaluate_pairs
    W.load = lambda roots, lo, hi, d: (caps, rows, [], [])

    def fake_eval(wk, edge_pair, reps, seed):
        seen.append(list(wk))
        return {"week": dict(res, n=len(wk))}
    W.T.evaluate_pairs = fake_eval
    with tempfile.TemporaryDirectory() as d:
        af = os.path.join(d, "a.json")
        json.dump({"a": 0.1}, open(af, "w"))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = W.main(["score", "--captures", "x", "--ohlcv-dir", d, "--a-file", af])
        finally:
            W.load, W.T.evaluate_pairs = saved
    out = buf.getvalue()
    check("969f N1: the evaluator is called exactly once", rc == 0 and len(seen) == 1, str((rc, len(seen))))
    wk = seen[0] if seen else []
    check("969f N1: the evaluator input holds only week rows (the day rows are left out)",
          len(wk) == 20 and all(r["horizon"] == "week" for r in wk), str(len(wk)))
    check("969f N1: the evaluator input holds rows of exactly the ten mature cutoffs, none of the incomplete one",
          {r["base"] for r in wk} == set(mature_bases) and incomplete_base not in {r["base"] for r in wk}, str(sorted({r["base"] for r in wk})))
    check("969f N1: ten mature of eleven cutoffs is scored, not counts only",
          "week fully mature cutoff clusters=10 of 11" in out and "COUNTS ONLY" not in out and "SCORED week: n=20, 10 cutoffs" in out, out)
    line = [l for l in out.splitlines() if l.startswith("KEEP RULE (all four)")]
    check("969f N1: score prints the KEEP RULE (all four) line with all four conditions in order",
          line == ["KEEP RULE (all four): RS-diff lower bound > 0: False; coverage CI overlaps [0.75, 0.85]: True; "
                   "width <= 0.15: False; >= 10 mature clusters: True"], str(line))
    # a coverage CI wholly above 0.85 does not overlap [0.75, 0.85] (pins "and" in the overlap test)
    res["cov_ci_cutoff"] = (0.86, 0.95)
    W.load, W.T.evaluate_pairs = (lambda roots, lo, hi, d: (caps, rows, [], [])), fake_eval
    with tempfile.TemporaryDirectory() as d:
        af = os.path.join(d, "a.json")
        json.dump({"a": 0.1}, open(af, "w"))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                W.main(["score", "--captures", "x", "--ohlcv-dir", d, "--a-file", af])
        finally:
            W.load, W.T.evaluate_pairs = saved
    line2 = [l for l in buf.getvalue().splitlines() if l.startswith("KEEP RULE (all four)")]
    check("969f N1: a coverage CI above 0.85 prints overlap False and width True",
          line2 == ["KEEP RULE (all four): RS-diff lower bound > 0: False; coverage CI overlaps [0.75, 0.85]: False; "
                    "width <= 0.15: True; >= 10 mature clusters: True"], str(line2))


def test_refusals():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r1 = W.main(["fit", "--captures", "x", "--ohlcv-dir", "x", "--reps", "10"])
        r2 = W.main(["fit", "--captures", "x", "--ohlcv-dir", "x", "--seed", "3"])
    check("reps and seed refused", r1 == 2 and r2 == 2)


def _cap(root, run, cutoff, tk, complete=True):
    d = os.path.join(root, run, cutoff, tk)
    os.makedirs(os.path.join(d, "digest"))
    open(os.path.join(d, "manifest.json"), "w").write("{}")
    if complete:
        open(os.path.join(d, "realised.json"), "w").write("{}")
        open(os.path.join(d, "digest", "ensemble.json"), "w").write("{}")
    else:
        open(os.path.join(d, "realised.json"), "w").write("{}")   # ensemble.json missing
    return d


def test_969b_g1_cell_bounds_before_dedup():
    with tempfile.TemporaryDirectory() as root:
        c48 = _cap(root, "run-cell48", "2026-01-01", "A.CA")
        _cap(root, "run-cell91", "2026-01-01", "A.CA")   # lexically later rerun, out of range
        _, caps = W.T.cell_caps([root], 48, 90)
        check("969b G1: a cell-91 rerun does not hide the cell-48 observation", caps == [c48], str(caps))
        _, caps91 = W.T.cell_caps([root], 91, 10 ** 6)
        check("969b G1: the cell-91 range still sees its own capture", len(caps91) == 1 and "cell91" in caps91[0], str(caps91))


def test_969b_g3_incomplete_capture_stays_intended():
    with tempfile.TemporaryDirectory() as root:
        _cap(root, "run-cell48", "2026-01-01", "A.CA")
        _cap(root, "run-cell48", "2026-01-01", "B.CA", complete=False)
        _cap(root, "run-cell48", "2026-02-01", "A.CA")
        _cap(root, "run-cell48", "2026-02-01", "B.CA")
        closes = os.path.join(root, "ohlcv"); os.makedirs(closes)
        caps, _, _, _ = W.load([root], 48, 90, closes)
        names = sorted((os.path.basename(os.path.dirname(c)), os.path.basename(c)) for c in caps)
        check("969b G3: load returns the incomplete B.CA among the intended captures",
              ("2026-01-01", "B.CA") in names and len(names) == 4, str(names))
        rows = [mk(base="2026-01-01", tk="A.CA"), mk(base="2026-02-01", tk="A.CA"), mk(base="2026-02-01", tk="B.CA")]
        mature, allc = W.mature_clusters(caps, rows)
        check("969b G3: a cutoff with one complete and one incomplete ticker is not mature",
              mature == {"2026-02-01"} and allc == {"2026-01-01", "2026-02-01"}, str((mature, allc)))


def test_969b_g4_empty_week_describe():
    saved = W.load
    W.load = lambda roots, lo, hi, d: ([], [], [], [])
    with tempfile.TemporaryDirectory() as d:
        af = os.path.join(d, "a.json"); json.dump({"a": 0.1}, open(af, "w"))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = W.main(["describe", "--captures", "x", "--ohlcv-dir", d, "--a-file", af])
        except KeyError as e:
            rc = "KeyError %s" % e
        finally:
            W.load = saved
    out = buf.getvalue()
    check("969b G4: describe with no week rows prints a counts-only line and returns 0",
          rc == 0 and "COUNTS ONLY: no week rows" in out and "RangeSkill" not in out, str((rc, out)))


def test_969c_m1_m2():
    note = W.T.REBUILD_NOTE
    # M1: a rebuild notice is reported as a rebuilt window, a rejection stays an exclusion
    rows = [mk(tk="A") for _ in range(100)]
    saved = W.R.build_rows, W.T.cell_caps, W.T.prepare, W.T.incomplete_reasons
    W.R.build_rows = lambda caps, *a, **k: (rows, ["A 2024-12-01 week: %s" % note, "B 2024-12-01 week: bad capture"])
    W.T.cell_caps = lambda roots, lo, hi: (None, ["/x/c/2024-12-01/A.CA"])
    W.T.prepare = lambda rws, closes: (rws, [])
    W.T.incomplete_reasons = lambda roots, lo, hi: []
    try:
        with tempfile.TemporaryDirectory() as d:
            _, _, ex, rebuilt = W.load(["x"], 1, 47, d)
            check("969c M1: rebuild notice is not in excluded", not any(note in e for e in ex) and len(ex) == 1 and "bad capture" in ex[0], str(ex))
            check("969c M1: rebuild notice is returned as a rebuilt window", len(rebuilt) == 1 and note in rebuilt[0], str(rebuilt))
            # CLI and JSON
            jf = os.path.join(d, "fit.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = W.main(["fit", "--captures", "x", "--ohlcv-dir", d, "--json", jf])
            out = buf.getvalue(); js = json.load(open(jf))
            head, _, tail = out.partition("EXCLUSIONS")
            check("969c M1: CLI lists the rebuilt window under its own heading, not under EXCLUSIONS",
                  rc == 0 and "REBUILT WINDOWS (scored, not exclusions)" in head and note in head and note not in tail, out)
            check("969c M1: JSON excluded holds only genuine rejections; rebuilt_windows is separate",
                  len(js["excluded"]) == 1 and "bad capture" in js["excluded"][0] and len(js["rebuilt_windows"]) == 1, str(js))
    finally:
        W.R.build_rows, W.T.cell_caps, W.T.prepare, W.T.incomplete_reasons = saved
    # M2: crossed rows under the frozen a are disclosed in the fit output and JSON; a is unchanged
    good = [mk(tk="G%d" % i, real=0.0, q=(-0.5, 0.5), half=2.0) for i in range(100)]   # fits a = 0
    # lower edge goes above the upper edge only for a > 0 here: q_lo above half
    cross = mk(tk="X", real=0.0, q=(5.0, 6.0), half=2.0, base="2024-12-02")
    W.T.row_scores  # exists
    onfreeze = mk(tk="F", real=0.0, q=(5.0, 6.0), half=2.0, base="2024-12-03", rdate=W.T.FREEZE)   # not a training row
    rows2 = good + [cross, onfreeze]
    saved = W.R.build_rows, W.T.cell_caps, W.T.prepare, W.T.incomplete_reasons
    W.R.build_rows = lambda caps, *a, **k: (rows2, [])
    W.T.cell_caps = lambda roots, lo, hi: (None, ["/x/c/2024-12-01/A.CA"])
    W.T.prepare = lambda rws, closes: (rws, [])
    W.T.incomplete_reasons = lambda roots, lo, hi: []
    try:
        with tempfile.TemporaryDirectory() as d:
            jf = os.path.join(d, "fit.json"); buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = W.main(["fit", "--captures", "x", "--ohlcv-dir", d, "--json", jf])
            out = buf.getvalue(); js = json.load(open(jf))
            a_ref = W.fit_a(rows2)[2]
            xs = [r for r in rows2 if W.T.row_scores(r, a_ref, 1.0)[2]]
            check("969c M2: fixture has one covered crossed row plus one crossed row on the freeze date", len(xs) == 2 and a_ref is not None, str((a_ref, len(xs))))
            check("969c M2: the crossed key is printed with the inherited reason",
                  "X 2024-12-02 week (reason: crossed edges under the frozen a, v2 interval used)" in out and "covered rows: 1 of 101" in out, out)
            check("969c M2: the crossed key is in the fit JSON and a is the same as fit_a gives",
                  js["crossed_rows"] == ["X 2024-12-02 week (reason: crossed edges under the frozen a, v2 interval used)"] and js["a"] == a_ref, str(js))
    finally:
        W.R.build_rows, W.T.cell_caps, W.T.prepare, W.T.incomplete_reasons = saved


def test_969d_m2_incomplete_reason_kept():
    saved = W.R.build_rows, W.T.cell_caps, W.T.prepare, W.T.incomplete_reasons
    W.R.build_rows = lambda caps, *a, **k: ([mk(tk="A")], [])
    W.T.cell_caps = lambda roots, lo, hi: (None, ["/x/c/2024-12-01/A.CA"])
    W.T.prepare = lambda rws, closes: (rws, [])
    W.T.incomplete_reasons = lambda roots, lo, hi: [("/x/c/2024-12-01/B.CA", "realised.json, digest/ensemble.json")]
    try:
        with tempfile.TemporaryDirectory() as d:
            caps, usable, ex, _ = W.load(["x"], 1, 47, d)
            check("969d M2: the incomplete capture stays intended (listed in caps)", "/x/c/2024-12-01/B.CA" in caps, str(caps))
            check("969d M2: the incomplete capture is not scored", all(r["ticker"] == "A" for r in usable) and len(usable) == 1)
            check("969d M2: its path and missing files are in the exclusions",
                  any("/x/c/2024-12-01/B.CA" in e and "missing realised.json, digest/ensemble.json" in e for e in ex), str(ex))
    finally:
        W.R.build_rows, W.T.cell_caps, W.T.prepare, W.T.incomplete_reasons = saved


def test_969g_g1_width_tolerance():
    check("969g G1: [0.70, 0.85] (registered width 0.15) passes", W.width_ok(0.70, 0.85))
    check("969g G1: exactly 0.15 passes", W.width_ok(0.0, 0.15))
    check("969g G1: width 0.150001 still fails", not W.width_ok(0.70, 0.850001))
    check("969g G1: a clearly wider interval fails", not W.width_ok(0.6, 0.85))


def test_969g_docs():
    doc = (Path(__file__).resolve().parent.parent / "docs" / "round100_index_event_check_and_parked_gaps.md").read_text().split("\n")
    i = next(k for k, l in enumerate(doc) if l.startswith("EGX30, EGX70 EWI, EGX100 EWI, EGX33 and EGX35-LV full tables"))
    check("969g G2: a blank line separates the table from the Feb 2026 paragraph", doc[i - 1] == "" and doc[i - 2].startswith("|"), repr(doc[i - 1][:40]))
    r = next(l for l in doc if l.startswith("By construction the route is counts-only"))
    check("969g G3: the Reading totals are qualified as observed in the inspected sources only",
          "in the inspected sources only" in r and "MSCI" in r and r.index("in the inspected sources only") < r.index("6 cell-name index events") + 400, r[:200])


def run_all():
    for fn in (test_fit, test_maturity, test_score_counts_only_below_ten, test_969f_n1_ten_cluster_boundary_scores_mature_only, test_refusals,
               test_969b_g1_cell_bounds_before_dedup, test_969b_g3_incomplete_capture_stays_intended,
               test_969b_g4_empty_week_describe, test_969c_m1_m2, test_969d_m2_incomplete_reason_kept, test_969g_g1_width_tolerance, test_969g_docs):
        fn()


class Suite(unittest.TestCase):
    def test_checks(self):
        run_all()
        self.assertEqual(CHECKS["fail"], 0)


if __name__ == "__main__":
    run_all()
    print("test_week_lower_edge: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)
