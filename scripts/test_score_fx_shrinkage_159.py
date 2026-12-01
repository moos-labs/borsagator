"""Tests for scripts/score_fx_shrinkage_159.py: fixed synthetic inputs only."""
import datetime
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_shrinkage_159 as Z  # noqa: E402

D = Z.D
CHECKS = {"pass": 0, "fail": 0}


def check(name, cond, detail=""):
    if cond:
        CHECKS["pass"] += 1
    else:
        CHECKS["fail"] += 1
        print("FAIL", name, detail)


def close(a, b, t=1e-9):
    return abs(a - b) < t


def test_quantile_and_baseline():
    v = [float(i) for i in range(11)]
    check("quantile p10/p90 of 0..10 are 1 and 9", close(Z.quantile(v, 0.10), 1.0) and close(Z.quantile(v, 0.90), 9.0))
    check("quantile interpolates linearly between order statistics", close(Z.quantile([0.0, 10.0], 0.10), 1.0))
    g = math.log(1.001)
    closes = [100.0 * math.exp(g * k) for k in range(400)]
    flags = [False] * 400
    bl = Z.baseline(closes, flags, 399, 1, False)
    check("window caps at 250 moves; constant growth gives equal quantiles", bl[2] == 250 and close(bl[0], g * 100) and close(bl[1], g * 100), str(bl))
    check("125 matured moves are enough", Z.baseline(closes, flags, 1 + 124, 1, False) is not None)
    check("124 matured moves are short history", Z.baseline(closes, flags, 1 + 123, 1, False) is None)
    check("week step: moves need t + 5 <= cutoff", Z.baseline(closes, flags, 5 + 124, 5, False)[2] == 125 and Z.baseline(closes, flags, 5 + 123, 5, False) is None)
    c2 = list(closes)
    for k in range(300, 400):
        c2[k] = 1.0
    check("closes after the cutoff never enter the baseline", Z.baseline(c2, flags, 299, 1, False)[:2] == Z.baseline(closes, flags, 299, 1, False)[:2])
    # exact count, small case: cutoff 140, step 5 -> moves t=0..135 (136), flag at 100 hits t=95..99 (5 moves)
    a = Z.baseline(closes, fl2 if False else [i == 100 for i in range(400)], 140, 5, False)[2]
    b = Z.baseline(closes, [i == 100 for i in range(400)], 140, 5, True)[2]
    check("flag at 100, week step: exactly 5 moves removed", a == 136 and b == 131, str((a, b)))


def test_990f_f3_candidate_window_first():
    g = math.log(1.001)
    closes = [100.0 * math.exp(g * k) for k in range(401)]
    fl = [k == 300 for k in range(401)]
    bl = Z.baseline(closes, fl, 400, 5, True)
    check("990f f-3: candidates are starts 146..395; the flag at 300 removes starts 295..299; no backfill (245 moves, not 250)",
          bl is not None and bl[2] == 245, str(bl))
    check("990f f-3: without drop_flagged all 250 candidate starts are used", Z.baseline(closes, fl, 400, 5, False)[2] == 250)
    # starts 141..145 are outside the 250 candidates and must not enter the quantiles
    b_ref = Z.baseline(closes, fl, 400, 5, True)
    # starts 141..145 have windows ending at 146..150; they are outside the 250 candidates
    mv = sorted(math.log(closes[t + 5] / closes[t]) * 100 for t in range(146, 396) if not (295 <= t <= 299))
    check("990f f-3: the 10th/90th percentiles equal the ones of exactly the 245 registered moves",
          close(b_ref[0], Z.quantile(mv, 0.10), 1e-9) and close(b_ref[1], Z.quantile(mv, 0.90), 1e-9) and len(mv) == 245)
    # the minimum applies to the filtered set: flags every 5th index from 200 leave 49 usable moves among the 250 candidates
    flm = [k >= 200 and k % 5 == 0 for k in range(401)]
    check("990f f-3: under 125 usable moves among the candidates -> None, even with plenty of older unflagged history",
          Z.baseline(closes, flm, 400, 5, True) is None and Z.baseline(closes, flm, 400, 5, False)[2] == 250)
    fl125 = [151 <= k < 276 for k in range(401)]    # day step: 125 flags remove 125 of the 250 candidate starts
    fl126 = [151 <= k < 277 for k in range(401)]
    r125, r126 = Z.baseline(closes, fl125, 400, 1, True), Z.baseline(closes, fl126, 400, 1, True)
    check("990f f-3: exactly 125 usable moves of the candidates is enough, 124 is not (boundary)",
          r125 is not None and r125[2] == 125 and r126 is None, str((r125, r126)))


def test_baseline_quantiles_and_flag_edges():
    # day moves 100 x log(c[t+1]/c[t]) = (t % 50) x 0.1 exactly by construction
    closes = [100.0]
    for t in range(399):
        closes.append(closes[-1] * math.exp((t % 50) * 0.001))
    bl = Z.baseline(closes, [False] * 400, 399, 1, False)
    mv = sorted((t % 50) * 0.1 for t in range(149, 399))
    e10 = mv[24] + (mv[25] - mv[24]) * 0.9      # (250-1) x 0.10 = 24.9
    e90 = mv[224] + (mv[225] - mv[224]) * 0.1   # (250-1) x 0.90 = 224.1
    check("10th and 90th percentiles of a known move set", close(bl[0], e10, 1e-6) and close(bl[1], e90, 1e-6), str((bl, e10, e90)))
    fl_end = [i == 140 for i in range(400)]
    check("a flag on the cutoff index removes the one move that ends there",
          Z.baseline(closes, fl_end, 140, 5, False)[2] - Z.baseline(closes, fl_end, 140, 5, True)[2] == 1)
    fl_start = [i == 0 for i in range(400)]
    check("a flag on the first index starts no move window (the return INTO index 0 is not in any window)",
          Z.baseline(closes, fl_start, 140, 5, False)[2] == Z.baseline(closes, fl_start, 140, 5, True)[2])


def test_challenger_and_fit():
    r, half, qlo, qhi = 0.5, 2.0, -1.0, 1.0
    check("a = b = 1 is the frozen v2 interval", close(Z.challenger_is(r, half, qlo, qhi, 1.0, 1.0)[0], D.winkler(r, -half, half)))
    check("a = b = 0 is the baseline quantile interval", close(Z.challenger_is(r, half, qlo, qhi, 0.0, 0.0)[0], D.winkler(r, qlo, qhi)))
    s, cov, cr = Z.challenger_is(r, half, qlo, qhi, 0.5, 0.5)
    check("a = b = 0.5: edges are the midpoints (-1.5, 1.5)", close(s, D.winkler(r, -1.5, 1.5)) and cov and not cr)
    s, cov, cr = Z.challenger_is(0.1, 2.0, 5.0, -5.0, 0.0, 0.0)
    check("crossed edges fall back to the v2 interval and are flagged", cr and close(s, D.winkler(0.1, -2.0, 2.0)) and cov)
    s, cov, cr = Z.challenger_is(0.1, 2.0, 0.0, 0.0, 0.0, 0.0)
    check("equal edges count as crossed and fall back to v2", cr and close(s, D.winkler(0.1, -2.0, 2.0)))
    check("coverage is the inclusive edge test", Z.challenger_is(1.0, 2.0, -1.0, 1.0, 0.0, 0.0)[1] and not Z.challenger_is(1.01, 2.0, -1.0, 1.0, 0.0, 0.0)[1])
    base = [{"real": (0.5 if i % 2 else -0.5), "half": 10.0, "qlo": -1.0, "qhi": 1.0} for i in range(100)]
    p = Z.fit_pair(base)
    check("tight baseline beats a wide v2: pair (0, 0)", p[:2] == (0.0, 0.0), str(p))
    wide = [{"real": (0.9 if i % 2 else -0.9), "half": 1.0, "qlo": -10.0, "qhi": 10.0} for i in range(100)]
    p = Z.fit_pair(wide)
    check("tight v2 beats a wide baseline: pair (1, 1)", p[:2] == (1.0, 1.0), str(p))
    same = [{"real": 0.3, "half": 1.0, "qlo": -1.0, "qhi": 1.0} for i in range(100)]
    p = Z.fit_pair(same)
    check("every pair ties: the larger weights win", p[:2] == (1.0, 1.0), str(p))
    check("99 rows: no fit", Z.fit_pair(base[:99]) is None and Z.fit_pair(base) is not None)


def synth_closes(n, seed):
    x, out = 100.0, []
    for _ in range(n):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x *= math.exp(((seed / 2 ** 31) - 0.5) * 0.02)
        out.append(x)
    return out


def write_series(data_dir, name, seed, tweak_holdout=False):
    d, rows = datetime.date(2021, 1, 4), []
    cl = synth_closes(1500, seed)
    k = 0
    while d <= datetime.date(2026, 6, 30):
        if d.weekday() < 5:
            c = cl[k]
            if tweak_holdout and d >= datetime.date(2026, 1, 1):
                c *= 1.5 + 0.001 * k
            rows.append("%s,%f,%f,%f,0,%f" % (d.isoformat(), c * 1.001, c * 0.999, c, c))
            k += 1
        d += datetime.timedelta(days=1)
    with open(os.path.join(data_dir, name + ".csv"), "w") as f:
        f.write("date,high,low,close,volume,adjclose\n" + "\n".join(rows) + "\n")


def test_fit_is_training_only_and_end_to_end():
    names = [c[0] for c in Z.H.CELLS]
    outs = []
    for tweak in (False, True):
        with tempfile.TemporaryDirectory() as d:
            for i, n in enumerate(names):
                write_series(d, n, 7 + i, tweak)
            for extra in ("USDSAR", "USDAED"):
                write_series(d, extra, 99, tweak)
            outs.append(Z.run(d, "2026-07-01", reps=50))
    a, b = outs
    check("fit pair is on the registered grid and pooled rows >= 100", a["fit"]["a"] in Z.GRID and a["fit"]["b"] in Z.GRID and a["fit"]["covered_rows_pooled"] >= 100, str(a["fit"]))
    check("changing every hold-out close leaves the fit identical (no hold-out row is read for the fit)",
          (a["fit"]["a"], a["fit"]["b"], a["fit"]["covered_rows_pooled"], a["fit"]["mean_is_train"]) ==
          (b["fit"]["a"], b["fit"]["b"], b["fit"]["covered_rows_pooled"], b["fit"]["mean_is_train"]), str((a["fit"], b["fit"])))
    check("fit uses only the three registered cells", a["fit_cells"] == ["EURUSD", "USDJPY", "USDEGP"]
          and sorted({k.split("/")[0] for k in a["fit"]["per_cell_horizon"]}) == ["EURUSD", "USDEGP", "USDJPY"])
    hs = a["cells"]["EURUSD"]["horizons"]
    check("EURUSD day cell scored on hold-out rows with every registered key",
          "day/all_rows" in hs and hs["day/all_rows"]["n"] > 0 and ("range_skill_ch_vs_naive" in hs["day/all_rows"]
                                                                  or hs["day/all_rows"].get("counts_only") is True))
    check("hold-out cells differ when the hold-out data differs", a["cells"]["EURUSD"]["horizons"] != b["cells"]["EURUSD"]["horizons"])
    rc = Z.main(["--data", "/nonexistent", "--asof", "2026-11-28", "--out-json", "/tmp/x.json", "--reps", "10"])
    check("non-registered reps refused", rc == 2)


def test_no_fit_gate_status():
    names = [c[0] for c in Z.H.CELLS]
    with tempfile.TemporaryDirectory() as d:
        for i, n in enumerate(names):
            write_series(d, n, 7 + i, False)
        for extra in ("USDSAR", "USDAED"):
            write_series(d, extra, 99, False)
        saved = Z.fit_pair
        Z.fit_pair = lambda rows: None          # force the NO FIT path
        try:
            res = Z.run(d, "2026-07-01", reps=50)
            out = os.path.join(d, "o.json")
            rc = Z.main(["--data", d, "--asof", "2026-07-01", "--out-json", out])
        finally:
            Z.fit_pair = saved
        check("NO FIT returns a complete gate status (not evaluated), no KeyError (item 14)",
              "NO FIT" in res["fit"]["result"] and res["gate"]["stop_positive_skill"] is False and res["gate"]["evaluated"] is False, str(res["gate"]))
        check("main writes the NO FIT json and exits 0 (a fitted run that fails the gate still exits 3)", rc == 0 and os.path.exists(out))
        # 990n n-3: the NO FIT report carries the hold-out counts (counts only), not empty horizons
        hz = res["cells"][names[0]]["horizons"]
        check("990n n-3: every cell has hold-out horizons on the NO FIT path",
              all(res["cells"][n]["horizons"] for n in names), str({n: len(res["cells"][n]["horizons"]) for n in names}))
        one = next(iter(hz.values()))
        check("990n n-3: each is counts-only with the maturity counts and no challenger statistic",
              one["counts_only"] is True and "NO FIT" in one["keep_rule"] and one["rows_intended"] > 0
              and one["clusters_total"] >= one["clusters_mature"] and "range_skill_ch_vs_naive" not in one and res["rows"] == [], str(one))
        check("990n n-3: the gate stays unevaluated and exit stays 0", res["gate"]["evaluated"] is False and rc == 0)


def write_const(data_dir, name, last):
    d, rows = datetime.date(2021, 1, 4), []
    while d <= last:
        if d.weekday() < 5:
            rows.append("%s,1.0,1.0,1.0,0,1.0" % d.isoformat())
        d += datetime.timedelta(days=1)
    with open(os.path.join(data_dir, name + ".csv"), "w") as f:
        f.write("date,high,low,close,volume,adjclose\n" + "\n".join(rows) + "\n")


def test_990b():
    import contextlib
    import io
    names = [c[0] for c in Z.H.CELLS]
    # b-4 zero naive loss end to end: constant closes, ten hold-out months
    with tempfile.TemporaryDirectory() as d:
        for n in names + ["USDSAR", "USDAED"]:
            write_const(d, n, datetime.date(2026, 11, 27))
        out = os.path.join(d, "o.json")
        res = Z.run(d, "2026-11-28", reps=50)
        eligible = [i for c in res["cells"].values() for i in c["horizons"].values() if i.get("counts_only") is False]
        check("zero naive loss: run completes with undefined skill blocks (the fixture has eligible groups)", eligible
              and all(i["range_skill_ch_vs_naive"] is None and i["delta_ch_minus_v2"] is None and i["skill_undefined_replicates"] == 50
                      and i["keep_rule"] in ("NOT KEEP-ELIGIBLE (RangeSkill undefined)", "DESCRIPTIVE ONLY (derived cross-rate)")
                      and i["coverage_ch_ci95"] is not None for i in eligible), str(eligible[:1]))
        el = {(c, hk.split("/")[0], hk.split("/")[1]) for c, cell in res["cells"].items() for hk, i in cell["horizons"].items() if i.get("counts_only") is False}
        efull = [r for r in res["rows"] if (r["cell"], r["horizon"], r["variant"]) in el]
        check("eligible groups list full rows with the usable flag and their cutoff", efull and all(r["usable"] is True and "cutoff" in r and "is_ch" in r for r in efull if r["matured"]))
        rc = Z.main(["--data", d, "--asof", "2026-11-28", "--out-json", out])
        check("main writes the JSON (no NaN token) on zero naive loss", rc == 0 and os.path.exists(out) and "NaN" not in open(out).read())
    # b-9 row audit on the synthetic end-to-end data
    with tempfile.TemporaryDirectory() as d:
        for i, n in enumerate(names):
            write_series(d, n, 7 + i, False)
        for extra in ("USDSAR", "USDAED"):
            write_series(d, extra, 99, False)
        res = Z.run(d, "2026-07-01", reps=50)
        groups = {(c, hk): i for c, cell in res["cells"].items() for hk, i in cell["horizons"].items()}
        listed = {}
        for r in res["rows"]:
            listed[(r["cell"], r["horizon"], r["variant"])] = listed.get((r["cell"], r["horizon"], r["variant"]), 0) + 1
        check("a row audit exists for every group, one record per intended row",
              res["rows"] and all(listed.get((c, hk.split("/")[0], hk.split("/")[1]), 0) + i["rows_dropped_for_jump_days"] + len(i["cutoffs_dropped_no_warmup"]) == i["rows_intended"] for (c, hk), i in groups.items()), str(list(listed.items())[:3]))
        sc = {"real", "sigma", "is_ch", "is_v2", "is_naive", "in_ch", "in_v2", "half_v2", "half_naive", "q_lo", "q_hi", "cluster"}   # 990c: cutoff is carried
        co_keys = {(c, hk.split("/")[0], hk.split("/")[1]) for (c, hk), i in groups.items() if i["counts_only"]}
        check("counts-only groups carry flags only", co_keys and all(not (sc & set(r)) and {"matured", "in_mature_cluster"} <= set(r) for r in res["rows"] if (r["cell"], r["horizon"], r["variant"]) in co_keys))
        check("990c: counts-only rows carry the cutoff and exactly cell, horizon, variant, matured, in_mature_cluster, cutoff",
              all(set(r) == {"cell", "horizon", "variant", "matured", "in_mature_cluster", "cutoff"} and r["cutoff"]
                  for r in res["rows"] if (r["cell"], r["horizon"], r["variant"]) in co_keys))
        full = [r for r in res["rows"] if (r["cell"], r["horizon"], r["variant"]) not in co_keys]
        check("eligible groups: full rows with the usable flag", full is not None and (not full or all("usable" in r and "cutoff" in r for r in full)))
    # NO FIT message and strict asof
    with tempfile.TemporaryDirectory() as d:
        for n in names + ["USDSAR", "USDAED"]:
            write_series(d, n, 7, False)
        saved = Z.fit_pair
        Z.fit_pair = lambda rows: None
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = Z.main(["--data", d, "--asof", "2026-07-01", "--out-json", os.path.join(d, "o.json")])
        finally:
            Z.fit_pair = saved
        check("NO FIT: the message names the unevaluated gate and counts only, rc 0", rc == 0 and buf.getvalue().strip() == "NO FIT: zero-move gate not evaluated; counts only", buf.getvalue())
        with open(os.path.join(d, "EURUSD.csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose\n2025-01-02,1,1,1.0,0,1\n2025-01-03,1,1,1e309,0,1\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = Z.main(["--data", d, "--asof", "2026-07-01", "--out-json", os.path.join(d, "o3.json")])
        check("non-finite close: refused (rc 2) with file and date, nothing written", rc == 2 and "EURUSD.csv" in buf.getvalue() and "2025-01-03" in buf.getvalue()
              and not os.path.exists(os.path.join(d, "o3.json")), buf.getvalue())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = Z.main(["--data", d, "--asof", "2026-7-1", "--out-json", os.path.join(d, "o2.json")])
        check("loose --asof refused (rc 2), nothing written", rc == 2 and "YYYY-MM-DD" in buf.getvalue() and not os.path.exists(os.path.join(d, "o2.json")))

    # allow_nan=False is the second guard: a NaN reaching the writer raises and no token is written
    d = tempfile.mkdtemp()
    out = os.path.join(d, "o.json")
    saved_run = Z.run
    Z.run = lambda *a, **k: {"gate": {"stop_positive_skill": False}, "x": float("nan")}
    raised = None
    try:
        Z.main(["--data", d, "--asof", "2026-07-01", "--out-json", out])
    except ValueError as e:
        raised = e
    finally:
        Z.run = saved_run
    txt = open(out).read() if os.path.exists(out) else ""
    check("Z main: a NaN reaching the JSON writer is refused and no NaN token is written", raised is not None and "NaN" not in txt, repr(raised))


def test_990g_g3_row_level_exclusion():
    rows = [{"cluster": "2026-03", "usable": True, "id": 1}, {"cluster": "2026-03", "usable": False, "id": 2},
            {"cluster": "2026-03", "usable": True, "id": 3}, {"cluster": "2026-04", "usable": True, "id": 4},
            {"cluster": "2026-05", "usable": True, "id": 5}]
    mature = {"2026-03", "2026-04"}
    got = Z.select_scored(rows, mature)
    check("990g g-3: the unusable row is excluded, the other usable rows of its month stay scored",
          [r["id"] for r in got] == [1, 3, 4], str([r["id"] for r in got]))
    check("990g g-3: rows of a non-mature cluster are still not scored", all(r["cluster"] in mature for r in got))
    check("990g g-3: a mature cluster with only unusable rows contributes no scored rows, and does not remove others",
          [r["id"] for r in Z.select_scored([{"cluster": "a", "usable": False, "id": 1}, {"cluster": "b", "usable": True, "id": 2}], {"a", "b"})] == [2])
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "score_fx_shrinkage_159.py")).read()
    check("990g g-3: no cluster-level exclusion of mature clusters remains (maturity from all rows)",
          "bad = {r[\"cluster\"]" not in src and src.count("scored = select_scored(rows, mature)") == 2
          and "mature = H.mature_clusters(rows)\n                prepared.append(" in src)


def test_990p_f3_f4():
    import json
    names = [c[0] for c in Z.H.CELLS]
    with tempfile.TemporaryDirectory() as d:
        for i, n in enumerate(names):
            write_series(d, n, 7 + i, False)
        for extra in ("USDSAR", "USDAED"):
            write_series(d, extra, 99, False)
        class _Rows(list):
            pass
        orig_br = Z.H.build_rows
        def wrapped(*a, **k):
            rws, dr = orig_br(*a, **k)
            lst = _Rows(rws)
            lst.warmup_dropped = [{"cutoff": "2026-01-02", "reason": "warm-up marker"}]
            return lst, dr
        saved = Z.fit_pair
        Z.H.build_rows = wrapped
        try:
            fitted = Z.run(d, "2026-07-01", reps=50)
            Z.fit_pair = lambda rows: None
            nofit = Z.run(d, "2026-07-01", reps=50)
        finally:
            Z.fit_pair = saved
            Z.H.build_rows = orig_br
        for label, res in (("fitted", fitted), ("NO FIT", nofit)):
            infos = [i for c in res["cells"].values() for i in c["horizons"].values()]
            check("990p F3 (%s): every horizon summary carries cutoffs_dropped_no_warmup as a list" % label,
                  infos and all(isinstance(i.get("cutoffs_dropped_no_warmup"), list) for i in infos), str(infos[:1]))
            check("990p F3 (%s): the value is the rows.warmup_dropped list of that group" % label,
                  all(i["cutoffs_dropped_no_warmup"] == [{"cutoff": "2026-01-02", "reason": "warm-up marker"}] for i in infos), str(infos[:1]))
        # 990z (4738188261): rows_intended counts retained + jump-dropped + warm-up-dropped cutoffs in BOTH summaries
        listed = {}
        for r in fitted["rows"]:
            k_ = (r["cell"], r["horizon"], r["variant"])
            listed[k_] = listed.get(k_, 0) + 1
        for label, res in (("fitted", fitted), ("NO FIT", nofit)):
            bad_ = [(c, hk, i["rows_intended"]) for c, cell in res["cells"].items() for hk, i in cell["horizons"].items()
                    if i["rows_intended"] != listed.get((c, hk.split("/")[0], hk.split("/")[1]), 0) + i["rows_dropped_for_jump_days"] + 1]
            check("990z (%s): rows_intended = listed retained rows + jump-dropped + the one injected warm-up cutoff" % label,
                  not bad_ and listed, str(bad_[:2]))
        # F4: atomic publication
        out = os.path.join(d, "report.json")
        open(out, "w").write('{"previous": true}')
        try:
            Z.publish_json(out, {"x": float("nan")})
            raised = False
        except ValueError:
            raised = True
        check("990p F4: a failed write keeps the previous report and leaves no temp file",
              raised and open(out).read() == '{"previous": true}' and not [f for f in os.listdir(d) if f.endswith(".tmp")], str(os.listdir(d)))
        Z.publish_json(out, {"ok": 1})
        check("990p F4: a successful write replaces the report", json.load(open(out)) == {"ok": 1})
        Z.fit_pair = lambda rows: None
        try:
            rc = Z.main(["--data", d, "--asof", "2026-07-01", "--out-json", os.path.join(d, "nf.json")])
        finally:
            Z.fit_pair = saved
        check("990p F4: the NO FIT report is published before its exit code (0)", rc == 0 and os.path.exists(os.path.join(d, "nf.json")))


def test_fitted_gate_trips_exit_3():
    """A fitted run (real fit_pair, not forced to None) where the zero-move gate fires: stop_positive_skill is
    True, the report is published and main exits 3. The gate decision is forced through zero_move_check."""
    import json
    names = [c[0] for c in Z.H.CELLS]
    with tempfile.TemporaryDirectory() as d:
        for i, n in enumerate(names):
            write_series(d, n, 7 + i, False)
        for extra in ("USDSAR", "USDAED"):
            write_series(d, extra, 99, False)
        orig = Z.H.zero_move_check
        Z.H.zero_move_check = lambda tuples: (0.25, True)
        try:
            res = Z.run(d, "2026-07-01", reps=50)
            out = os.path.join(d, "trip.json")
            rc = Z.main(["--data", d, "--asof", "2026-07-01", "--out-json", out])
        finally:
            Z.H.zero_move_check = orig
        check("fitted gate case: a real fit exists (not NO FIT)", "a" in res["fit"] and res["gate"].get("evaluated") is not False, str(res["fit"].get("result")))
        check("fitted gate case: stop_positive_skill is True and a zero-move entry fired",
              res["gate"]["stop_positive_skill"] is True and any(z["positive_skill"] for z in res["gate"]["zero_move"]), str(res["gate"])[:300])
        check("fitted gate case: main exits 3 and publishes the report first", rc == 3 and os.path.exists(out)
              and json.load(open(out))["gate"]["stop_positive_skill"] is True)


def main():
    test_990p_f3_f4()
    test_990g_g3_row_level_exclusion()
    test_990b()
    test_no_fit_gate_status()
    test_quantile_and_baseline()
    test_990f_f3_candidate_window_first()
    test_baseline_quantiles_and_flag_edges()
    test_challenger_and_fit()
    test_fit_is_training_only_and_end_to_end()
    test_fitted_gate_trips_exit_3()
    print("test_score_fx_shrinkage_159: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
