#!/usr/bin/env python3
"""Tests for benchmarks/run_experiment_e_quantiles.py and
benchmarks/score_experiment_e.py. Fixed synthetic inputs, stdlib only,
no model is loaded."""
import datetime
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
sys.path.insert(0, HERE)
import run_experiment_e_quantiles as RUN  # noqa: E402
import score_experiment_e as SC  # noqa: E402

FAILS = []
PASSED = [0]


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
    else:
        FAILS.append(name)
        print("FAIL: %s %s" % (name, detail))


def make_capture(root, cell, cutoff, ticker, n_closes):
    cap = os.path.join(root, "w-cell%d" % cell, "backtest", cutoff, ticker)
    os.makedirs(os.path.join(cap, "digest"))
    for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        with open(os.path.join(cap, f), "w") as fh:
            fh.write("{}")
    with open(os.path.join(cap, "price.csv"), "w") as fh:
        fh.write("date,close\n")
        for i in range(n_closes):
            d = (datetime.date(2023, 1, 1) + datetime.timedelta(days=i)).isoformat()
            fh.write("%s,%s\n" % (d, 100 + i))
        # a post-base row that must never enter the context
        fh.write("%s,%s\n" % ("2026-01-01", 9999))
    return cap


def stub(lo_mult, hi_mult):
    def fc(ctx):
        last = ctx[-1]
        return {k: (last * (1 + lo_mult * k / 100.0), last * (1 + hi_mult * k / 100.0))
                for k in range(1, 22)}
    return fc


def test_runner():
    check("guard: cell 47 refused", "outside" in (RUN.guard_reason("/x/w-cell47/b/2025-09-30/T") or ""))
    check("guard: cell 91 refused", "outside" in (RUN.guard_reason("/x/w-cell91/b/2025-09-30/T") or ""))
    check("guard: cell 90 base 2025-10-20 refused (boundary)", "not before" in (RUN.guard_reason("/x/w-cell90/b/2025-10-20/T") or ""))
    check("guard: cell 48 base 2025-10-19 allowed (boundary)", RUN.guard_reason("/x/w-cell48/b/2025-10-19/T") is None)
    check("guard: unnumbered refused", RUN.guard_reason("/x/w/b/2025-09-30/T") == "no cell number")
    h = RUN.to_horizons(100.0, {k: (90.0 + k, 110.0 + k) for k in (1, 5, 21)})
    check("to_horizons maps step 1/5/21 to percent moves",
          h["day"] == {"range_low_pct": -9.0, "range_high_pct": 11.0}
          and h["week"] == {"range_low_pct": -5.0, "range_high_pct": 15.0}
          and abs(h["month"]["range_low_pct"] - 11.0) < 1e-9 and abs(h["month"]["range_high_pct"] - 31.0) < 1e-9, str(h))
    h2 = RUN.to_horizons(100.0, {1: (float("nan"), 101.0), 5: (99.0, float("inf")), 21: (98.0, 102.0)})
    check("non-finite price becomes null, nothing repaired",
          h2["day"]["range_low_pct"] is None and h2["week"]["range_high_pct"] is None
          and h2["month"] == {"range_low_pct": -2.0, "range_high_pct": 2.0})
    good = [[0.0] + [float(i) for i in range(1, 10)]] * 3
    RUN.assert_timesfm_levels(good)
    bad = [[0.0, 1, 2, 3, 4, 5, 6, 7, 9, 8]]
    try:
        RUN.assert_timesfm_levels(bad); raised = False
    except AssertionError:
        raised = True
    check("TimesFM level order assertion rejects a decreasing column", raised)
    root = tempfile.mkdtemp(); out = tempfile.mkdtemp()
    c1 = make_capture(root, 48, "2025-09-30", "AAA.CA", 600)
    make_capture(root, 49, "2025-09-30", "SHORT.CA", 100)
    make_capture(root, 91, "2025-11-14", "LATE.CA", 600)
    make_capture(root, 50, "2025-10-20", "EDGE.CA", 600)
    seen = {}
    def fc(ctx):
        seen["n"], seen["last"] = len(ctx), ctx[-1]
        return stub(-1.0, 1.0)(ctx)
    written, lines = RUN.run([root], out, ["chronos-2"], forecasters={"chronos-2": fc},
                             revisions={"chronos-2": "abc"}, packages={"chronos-2": {"p": "1"}})
    txt = "\n".join(lines)
    check("runner writes only the in-scope full-context capture", len(written) == 1 and written[0].endswith("2025-09-30/AAA.CA/chronos-2.json"), str(written))
    check("context is exactly 512 closes and excludes the post-base close", seen.get("n") == 512 and seen.get("last") != 9999, str(seen))
    check("short context listed with reason", "SHORT.CA: context under 512" in txt, txt)
    check("cell 91 and base-date-edge captures refused and listed", "LATE.CA: cell 91" in txt and "EDGE.CA: base date 2025-10-20" in txt, txt)
    d = json.load(open(written[0]))
    check("file records the last context date and last close (fixed synthetic series)", d["last_close_date"] == "2024-08-22" and d["last_close"] == 699.0, str(d))
    check("file records revision, packages, context and bands", d["weights_revision"] == "abc" and d["packages"] == {"p": "1"}
          and d["context_sessions"] == 512 and d["horizons"]["day"]["range_low_pct"] == -1.0 and d["horizons"]["week"]["range_high_pct"] == 5.0, str(d))
    w2, l2 = RUN.run([root], out, ["chronos-2"], forecasters={"chronos-2": fc})
    check("an existing file is kept without --force", w2 == [] and any(l.startswith("kept:") for l in l2), str(l2))
    def boom(ctx):
        raise RuntimeError("x")
    w3, l3 = RUN.run([root], tempfile.mkdtemp(), ["chronos-2"], forecasters={"chronos-2": boom})
    check("a forecaster error is listed, nothing written", w3 == [] and any(l.startswith("failed:") for l in l3), str(l3))


def test_scorer_pieces():
    check("scorer guard: base 2025-10-20 refused, 2025-10-19 allowed, cells 47/91 refused",
          "not before" in (SC.guard_reason("/x/w-cell90/b/2025-10-20/T") or "")
          and SC.guard_reason("/x/w-cell48/b/2025-10-19/T") is None
          and "outside" in (SC.guard_reason("/x/w-cell47/b/2025-09-30/T") or "")
          and "outside" in (SC.guard_reason("/x/w-cell91/b/2025-09-30/T") or "")
          and SC.guard_reason("/x/w/b/2025-09-30/T") == "no cell number")
    qd = {"context_sessions": 512, "horizons": {"day": {"range_low_pct": -1.0, "range_high_pct": 2.0}}}
    check("band_reason ok", SC.band_reason(qd, "day") == (-1.0, 2.0, None))
    def r(lo, hi, cs=512):
        return SC.band_reason({"context_sessions": cs, "horizons": {"day": {"range_low_pct": lo, "range_high_pct": hi}}}, "day")[2]
    check("band_reason crossed", r(2.0, -1.0) == "crossed")
    check("band_reason collapsed", r(0.0, 0.0) == "collapsed" and r(0.0000001, -0.0000001) == "crossed")
    check("band_reason one-sided zero is not collapsed", r(0.0, 1.0) is None)
    check("band_reason non-finite and null", r(None, 1.0) == "non-finite" and r(float("nan"), 1.0) == "non-finite")
    check("band_reason context under 512", r(-1.0, 1.0, cs=511) == "context under 512")
    check("band_reason missing file", SC.band_reason(None, "day")[2] == "no quantile file")
    check("band_reason missing horizon", SC.band_reason({"context_sessions": 512, "horizons": {}}, "day")[2] == "no day band in file")
    rows = [{"as_of": "d%d" % i, "ticker": "T", "horizon": "day", "real": real,
             "v2": (-1.0, 1.0), "bands": {"m": (-2.0, 3.0)}} for i, real in enumerate([0.0, 2.5, -4.0])]
    s = SC._stats(rows, "m")
    # widths: model 5, v2 2 -> diff 3. Winkler model: 5, 5, 5+10*2 = 25 -> mean 11.667; v2: 2, 2+10*1.5=17, 2+10*3=32 -> mean 17
    check("stats: widths and paired diff", s["width_model"] == 5.0 and s["width_v2"] == 2.0 and s["width_diff"] == 3.0, str(s))
    check("stats: coverage counts", s["cov_model"] == 2 and s["cov_v2"] == 1, str(s))
    check("stats: Winkler means and paired diff", abs(s["winkler_model"] - 35.0 / 3) < 1e-9 and abs(s["winkler_v2"] - 17.0) < 1e-9
          and abs(s["winkler_diff"] - (35.0 / 3 - 17.0)) < 1e-9, str(s))
    one = [dict(r_, as_of="same") for r_ in rows]
    check("bootstrap: one cutoff date gives no interval", SC.boot_ci(one, [1, 2, 3], 50, 1) is None)
    two = [dict(rows[0], as_of="a"), dict(rows[1], as_of="b")]
    ci = SC.boot_ci(two, [1.0, 3.0], 400, 20261125)
    check("bootstrap: two dates, interval within the date means", ci is not None and ci[0] == 1.0 and ci[1] == 3.0, str(ci))
    check("bootstrap: same seed same interval", SC.boot_ci(two, [1.0, 3.0], 400, 7) == SC.boot_ci(two, [1.0, 3.0], 400, 7))
    # rows of a drawn date travel together: dates a (two rows, diffs 0 and 10), b (one row, diff 100)
    grp = [dict(rows[0], as_of="a"), dict(rows[0], as_of="a"), dict(rows[0], as_of="b")]
    ci2 = SC.boot_ci(grp, [0.0, 10.0, 100.0], 600, 3)
    check("bootstrap resamples dates, not rows (means only from {5, 100, 52.5-type mixes})",
          ci2 is not None and ci2[0] >= 5.0 - 1e-9 and ci2[1] <= 100.0 + 1e-9 and ci2[0] < ci2[1], str(ci2))


def test_scorer_build():
    import replay_band_candidates as R
    root = tempfile.mkdtemp(); q = tempfile.mkdtemp()
    for cell, tk in ((48, "AAA.CA"), (49, "BBB.CA"), (91, "LATE.CA")):
        make_capture(root, cell, "2025-09-30" if cell < 91 else "2025-11-14", tk, 10)
    def put(tk, model, lo, hi, cs=512, cutoff="2025-09-30"):
        p = os.path.join(q, cutoff, tk); os.makedirs(p, exist_ok=True)
        hz = {h: {"range_low_pct": lo, "range_high_pct": hi} for h in ("day", "week", "month")}
        json.dump({"model": model, "context_sessions": cs, "horizons": hz}, open(os.path.join(p, model + ".json"), "w"))
    put("AAA.CA", "chronos-2", -2.0, 3.0); put("AAA.CA", "timesfm-2.5", -2.0, 3.0)
    put("BBB.CA", "chronos-2", -2.0, 3.0)
    put("BBB.CA", "timesfm-2.5", 3.0, -2.0)            # crossed for timesfm only
    seen = {}
    def fake(caps, ref):
        seen["caps"] = [os.path.basename(c) for c in caps]
        rows = []
        for c in caps:
            for h in ("day", "week", "month"):
                rows.append({"ticker": os.path.basename(c), "as_of": "2025-09-30", "horizon": h,
                             "real": 0.5, "mult": 1.0, "v2_sigma": 0.01})
        return rows, []
    o = R.build_rows
    R.build_rows = fake
    try:
        rows, rep = SC.build([root], q, ["chronos-2", "timesfm-2.5"])
    finally:
        R.build_rows = o
    check("only in-scope captures reach the row builder", sorted(seen["caps"]) == ["AAA.CA", "BBB.CA"], str(seen))
    check("cell 91 capture refused and listed", len(rep["refused"]) == 1 and "LATE.CA" in rep["refused"][0] and "cell 91" in rep["refused"][0], str(rep["refused"]))
    check("same rows: a row crossed for one model is dropped for v2 and both models",
          sorted({r["ticker"] for r in rows}) == ["AAA.CA"] and len(rows) == 3
          and len(rep["excluded_rows"]) == 3 and all("timesfm-2.5: crossed" in e and "BBB.CA" in e for e in rep["excluded_rows"]), str(rep))
    check("v2 band is centred on 0 and uses the frozen k", all(abs(r["v2"][0] + r["v2"][1]) < 1e-12 and r["v2"][1] > 0 for r in rows))
    check("model band is carried un-centred and unscaled", all(r["bands"]["chronos-2"] == (-2.0, 3.0) for r in rows))
    # counts print first, and no verdict word appears
    buf = io.StringIO()
    qd = os.path.join(root, "unused")
    R.build_rows = fake
    try:
        with redirect_stdout(buf):
            rc = SC.main(["--captures", root, "--quantiles", q, "--reps", "50"])
    finally:
        R.build_rows = o
    out = buf.getvalue()
    check("scorer exits 0", rc == 0)
    check("counts print before any statistic", out.index("COUNTS") < out.index("mean width") and out.index("rows excluded") < out.index("DESCRIPTIVE"), out[:300])
    import re
    words = set(re.findall(r"[a-z]+", re.sub(r"/\S+", " ", out.lower())))
    hit = sorted(words & {"keep", "kept", "adopt", "pass", "passed", "fail", "failed", "win", "won", "better", "worse"})
    check("no verdict word in the output", not hit, str(hit))
    check("scorer lists each excluded row", out.count("excluded: row BBB.CA") == 3, out)


def test_997a():
    nan = float("nan")
    # item 1: a NaN alone is accepted, a finite crossing across a NaN is not, the shape is still checked
    RUN.assert_timesfm_levels([[0.0, 1, 2, nan, 4, 5, 6, 7, 8, 9]])
    RUN.assert_timesfm_levels([[0.0, nan, 2, 3, 4, 5, 6, 7, 8, nan]])
    def raises(q):
        try:
            RUN.assert_timesfm_levels(q); return False
        except AssertionError:
            return True
    check("997a-1: finite crossing across a NaN is rejected", raises([[0.0, 1, 2, nan, 4, 5, 6, 7, 9, 8]]))
    check("997a-1: finite crossing that skips a NaN (4 then 3) is rejected", raises([[0.0, 1, 2, 4, nan, 3, 6, 7, 8, 9]]))
    check("997a-1: wrong column count is still rejected even with a NaN", raises([[0.0, 1, 2, nan, 4]]))
    # a NaN endpoint reaches the file as null instead of failing the capture
    root = tempfile.mkdtemp(); out = tempfile.mkdtemp()
    make_capture(root, 48, "2025-09-30", "AAA.CA", 600)
    def fc_nan(ctx):
        q = [[0.0] + [float(i) for i in range(1, 10)]] * 21
        q = [[float("nan") if (j == 1 and i == 0) else v for j, v in enumerate(r)] for i, r in enumerate(q)]
        RUN.assert_timesfm_levels(q)
        last = ctx[-1]
        return {k: (last * (1 + q[k - 1][1] / 100.0), last * (1 + q[k - 1][9] / 100.0)) for k in range(1, 22)}
    w, l = RUN.run([root], out, ["timesfm-2.5"], forecasters={"timesfm-2.5": fc_nan}, revisions={"timesfm-2.5": "r"}, packages={"timesfm-2.5": {}})
    d = json.load(open(w[0])) if w else {}
    check("997a-1: NaN endpoint written as null, other horizons kept, no failed line",
          len(w) == 1 and d["horizons"]["day"]["range_low_pct"] is None and d["horizons"]["day"]["range_high_pct"] == 9.0
          and d["horizons"]["week"]["range_low_pct"] is not None and not any(x.startswith("failed") for x in l), str((d, l)))
    # item 2: duplicate dates are rejected, so 512 closes mean 512 distinct sessions
    root = tempfile.mkdtemp(); out = tempfile.mkdtemp()
    cap = make_capture(root, 48, "2025-09-30", "DUP.CA", 600)
    with open(os.path.join(cap, "price.csv"), "w") as fh:
        fh.write("date,close\n")
        for i in range(600):         # 600 rows over only 336 distinct dates
            fh.write("2024-%02d-%02d,%s\n" % (1 + (i // 28) % 12, 1 + i % 28, 100 + i))
    seen = []
    w, l = RUN.run([root], out, ["chronos-2"], forecasters={"chronos-2": lambda c: seen.append(1) or stub(-1.0, 1.0)(c)})
    check("997a-2: 600 rows over 336 dates are excluded as duplicate dates, not run",
          w == [] and seen == [] and any("DUP.CA: duplicate dates (600 closes, 336 distinct dates" in x for x in l), str((w, l)))
    root = tempfile.mkdtemp()
    make_capture(root, 48, "2025-09-30", "OK.CA", 512)
    w, l = RUN.run([root], tempfile.mkdtemp(), ["chronos-2"], forecasters={"chronos-2": stub(-1.0, 1.0)}, revisions={}, packages={})
    check("997a-2: exactly 512 distinct sessions is accepted", len(w) == 1, str(l))
    root = tempfile.mkdtemp()
    make_capture(root, 48, "2025-09-30", "S511.CA", 511)
    w, l = RUN.run([root], tempfile.mkdtemp(), ["chronos-2"], forecasters={"chronos-2": stub(-1.0, 1.0)})
    check("997a-2: 511 distinct sessions is still short", w == [] and any("S511.CA: context under 512" in x for x in l), str(l))
    # item 3: a model that fails to initialise lists every affected capture and the next model still runs
    root = tempfile.mkdtemp(); out = tempfile.mkdtemp()
    make_capture(root, 48, "2025-09-30", "AAA.CA", 600)
    make_capture(root, 49, "2025-09-30", "BBB.CA", 600)
    def bad_factory():
        raise ImportError("no module named chronos")
    old = dict(RUN.FACTORIES)
    made = []
    RUN.FACTORIES["chronos-2"] = bad_factory
    RUN.FACTORIES["timesfm-2.5"] = lambda: made.append(1) or stub(-1.0, 1.0)
    try:
        w, l = RUN.run([root], out, ["chronos-2", "timesfm-2.5"],
                       revisions={"timesfm-2.5": "r"}, packages={"timesfm-2.5": {}})
    finally:
        RUN.FACTORIES.clear(); RUN.FACTORIES.update(old)
    check("997a-3: each affected capture listed with the init error",
          sum(1 for x in l if x.startswith("failed:") and "chronos-2: model init: ImportError" in x) == 2
          and sum(1 for x in l if x.startswith("failed:") and " chronos-2:" in x) == 2
          and any("AAA.CA" in x for x in l) and any("BBB.CA" in x for x in l), str(l))
    check("997a-3: the later model still runs on both captures, loaded once", len(w) == 2 and all(x.endswith("timesfm-2.5.json") for x in w) and len(made) == 1, str((w, made)))


def test_997b():
    import replay_band_candidates as R
    # b-1: scope before dedup. Cells 48 and 91 hold the same (cutoff, ticker); cell 91 sorts later.
    root = tempfile.mkdtemp(); out = tempfile.mkdtemp()
    make_capture(root, 48, "2025-09-30", "AAA.CA", 600)
    make_capture(root, 91, "2025-09-30", "AAA.CA", 600)
    written, lines = RUN.run([root], out, ["chronos-2"], forecasters={"chronos-2": stub(-1.0, 1.0)},
                             revisions={"chronos-2": "r"}, packages={"chronos-2": {}})
    txt = "\n".join(lines)
    check("997b b-1 runner: the eligible cell-48 capture is run, not displaced by cell 91",
          len(written) == 1 and written[0].endswith("2025-09-30/AAA.CA/chronos-2.json"), str((written, lines)))
    check("997b b-1 runner: the cell-91 duplicate is listed as refused with its reason",
          "refused: " in txt and "w-cell91" in txt and "cell 91 outside 48-90" in txt, txt)
    el, ref, sup = RUN.scoped_captures([root])
    check("997b b-1: scoped_captures keeps cell 48 and refuses cell 91",
          [os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(c)))) for c in el] == ["w-cell48"]
          and len(ref) == 1 and "w-cell91" in ref[0][0] and sup == [], str((el, ref, sup)))
    # two eligible reruns: the latest wins and the loser is listed
    root2 = tempfile.mkdtemp()
    make_capture(root2, 48, "2025-09-30", "AAA.CA", 600)
    make_capture(root2, 50, "2025-09-30", "AAA.CA", 600)
    el2, ref2, sup2 = RUN.scoped_captures([root2])
    check("997b b-1: among eligible reruns the lexically latest wins and the loser is listed",
          len(el2) == 1 and "w-cell50" in el2[0] and ref2 == [] and len(sup2) == 1 and "w-cell48" in sup2[0][0], str((el2, sup2)))
    # scorer, same ordering
    q = tempfile.mkdtemp()
    seen = {}
    def fake(caps, ref_):
        seen["caps"] = list(caps)
        return [], []
    o = R.build_rows
    R.build_rows = fake
    try:
        rows, rep = SC.build([root], q, ["chronos-2"])
    finally:
        R.build_rows = o
    check("997b b-1 scorer: cell 48 reaches the row builder and the cell-91 duplicate is refused",
          len(seen.get("caps", [])) == 1 and "w-cell48" in seen["caps"][0]
          and len(rep["refused"]) == 1 and "w-cell91" in rep["refused"][0] and rep["captures_eligible"] == 1, str((seen, rep)))
    # b-2: a publication failure is one capture's failure
    root3 = tempfile.mkdtemp(); out3 = tempfile.mkdtemp()
    make_capture(root3, 48, "2025-09-30", "AAA.CA", 600)
    make_capture(root3, 49, "2025-09-30", "BBB.CA", 600)
    real_w = RUN.write_json
    def flaky(path, obj):
        if "AAA.CA" in path:
            raise PermissionError(13, "Permission denied")
        return real_w(path, obj)
    RUN.write_json = flaky
    try:
        w3, l3 = RUN.run([root3], out3, ["chronos-2", "timesfm-2.5"],
                         forecasters={"chronos-2": stub(-1.0, 1.0), "timesfm-2.5": stub(-1.0, 1.0)},
                         revisions={"chronos-2": "r", "timesfm-2.5": "r"}, packages={"chronos-2": {}, "timesfm-2.5": {}})
    finally:
        RUN.write_json = real_w
    t3 = "\n".join(l3)
    check("997b b-2: the unwritable capture is a failed: entry for each model and is not in written",
          not any("AAA.CA" in w for w in w3) and t3.count("failed: ") == 2 and "PermissionError" in t3
          and "AAA.CA chronos-2" in t3 and "AAA.CA timesfm-2.5" in t3, str((w3, l3)))
    check("997b b-2: the later capture and the second model are still written",
          sorted(os.path.basename(w) for w in w3 if "BBB.CA" in w) == ["chronos-2.json", "timesfm-2.5.json"] and len(w3) == 2, str(w3))
    # b-3: a model file holding [] is an excluded row, not a crash
    root4 = tempfile.mkdtemp(); q4 = tempfile.mkdtemp()
    make_capture(root4, 48, "2025-09-30", "AAA.CA", 10)
    make_capture(root4, 49, "2025-09-30", "BBB.CA", 10)
    for tk, content in (("AAA.CA", []), ("BBB.CA", {"context_sessions": 512, "horizons": {h: {"range_low_pct": -2.0, "range_high_pct": 3.0} for h in ("day", "week", "month")}})):
        p = os.path.join(q4, "2025-09-30", tk); os.makedirs(p)
        json.dump(content, open(os.path.join(p, "chronos-2.json"), "w"))
    def fake2(caps, ref_):
        return [{"ticker": os.path.basename(c), "as_of": "2025-09-30", "horizon": h, "real": 0.5, "mult": 1.0,
                 "v2_sigma": 0.01} for c in caps for h in ("day", "week", "month")], []
    R.build_rows = fake2
    try:
        rows4, rep4 = SC.build([root4], q4, ["chronos-2"])
    finally:
        R.build_rows = o
    check("997b b-3: the [] file gives 3 excluded rows with an explicit reason; the valid capture is scored",
          sorted({r["ticker"] for r in rows4}) == ["BBB.CA"] and len(rows4) == 3 and len(rep4["excluded_rows"]) == 3
          and all("AAA.CA" in e and "chronos-2: quantile file is not a JSON object" in e for e in rep4["excluded_rows"]), str(rep4))
    check("997b b-3: band_reason on a list and on a string", SC.band_reason([], "day")[2] == "quantile file is not a JSON object"
          and SC.band_reason("x", "day")[2] == "quantile file is not a JSON object")


def main():
    test_runner()
    test_997a()
    test_scorer_pieces()
    test_scorer_build()
    test_997b()
    print("test_experiment_e: %d passed, %d failed" % (PASSED[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
