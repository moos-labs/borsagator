"""Fixed synthetic checks for scripts/score_fx_descriptive.py."""
import contextlib
import csv
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_descriptive as S  # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL", name, detail)


def write(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "high", "low", "close", "volume", "adjclose"])
        for d, c in rows:
            w.writerow([d, "", "", "" if c is None else c, "", ""])


def run():
    check("winkler inside = width; below adds 10 x distance; above adds 10 x distance; edges inside",
          S.winkler(0.5, -1, 1) == 2 and abs(S.winkler(-1.5, -1, 1) - 7.0) < 1e-12
          and abs(S.winkler(1.2, -1, 1) - 4.0) < 1e-12 and S.winkler(1, -1, 1) == 2 and S.winkler(-1, -1, 1) == 2)
    check("next_monday: Sat 2023-01-07 and Sun 2023-01-08 -> 2023-01-09; Monday is itself",
          S.next_monday("2023-01-07") == "2023-01-09" and S.next_monday("2023-01-08") == "2023-01-09"
          and S.next_monday("2023-01-09") == "2023-01-09")
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.csv")
        write(p, [("2023-01-06", 1.0), ("2023-01-07", 9.0), ("2023-01-08", 9.0), ("2023-01-09", 2.0),
                  ("2023-01-14", 9.0), ("2023-01-16", None), ("2025-12-31", 3.0), ("2026-01-01", 99.0), ("2026-01-05", 99.0)])
        sess, cnt = S.load_sessions(p)
        check("weekend bars merge into Monday (Monday close used), orphan weekend bar counted, null close skipped, hold-out dropped at load",
              sess == [("2023-01-06", 1.0), ("2023-01-09", 2.0), ("2025-12-31", 3.0)]
              and cnt == {"weekend_bars_merged": 2, "weekend_bars_dropped_no_monday": 1, "holdout_rows_dropped_at_load": 2,
                         "null_close_rows_dropped_in_window": 1}, str((sess, cnt)))
        # 990e e-2: a null close before the training start or on/after the hold-out is NOT counted here
        write(p, [("2018-12-31", None), ("2019-01-02", 1.0), ("2019-01-03", None), ("2026-01-02", None)])
        cnt2 = S.load_sessions(p)[1]
        check("990e e-2: only the in-window null close is counted (pre-start and hold-out null rows stay outside)",
              cnt2["null_close_rows_dropped_in_window"] == 1 and cnt2["holdout_rows_dropped_at_load"] == 1, str(cnt2))
        write(p, [("2018-12-31", 5.0), ("2019-01-01", 1.0)])
        check("rows before the training start are not loaded", S.load_sessions(p)[0] == [("2019-01-01", 1.0)])
    closes = [1.0 * (1.01 ** i) * (1 if i % 2 else 1.001) for i in range(200)]
    sess = [("d%03d" % i, c) for i, c in enumerate(closes)]
    rows, ex = S.build_rows(sess, 5, False, False)
    # cutoffs at 60, 65, ..., last with i+5 < 200 -> 60..190 step 5 => 27 rows... i+5<200 => i<=194 -> 60..190 = 27
    check("non-overlapping cutoffs every h sessions from index 60, matured only", len(rows) == 27 and rows[0]["cutoff"] == "d060"
          and rows[1]["cutoff"] == "d065" and rows[-1]["cutoff"] == "d190", str((len(rows), rows[0]["cutoff"], rows[-1]["cutoff"])))
    check("realised move is log(close[i+h]/close[i]) in pp", abs(rows[0]["real"] - math.log(closes[65] / closes[60]) * 100) < 1e-12)
    # exact band maths on one row
    r = [{"cutoff": "2023-01-02", "cluster": "2023-01", "real": 3.0, "sigma": 0.01}]
    cl = S.score(r, "day")
    half_v, half_n = 1.15 * 0.01 * 100, 1.2816 * 0.01 * 100
    check("score: v2 half 1.15 x sigma x 100 and naive half 1.2816 x sigma x 100; miss penalised 10 x distance",
          abs(cl[0][1] - (2 * half_v + 10 * (3.0 - half_v))) < 1e-9 and abs(cl[0][2] - (2 * half_n + 10 * (3.0 - half_n))) < 1e-9
          and cl[0][3] == 0 and cl[0][4] == 0)
    cl2 = S.score([{"cutoff": "a", "cluster": "m1", "real": 0.5, "sigma": 0.01}, {"cutoff": "b", "cluster": "m2", "real": -0.2, "sigma": 0.01}], "week")
    st = S.stats(cl2)
    check("stats: n, clusters, coverage and RangeSkill from the cluster sums", st["n"] == 2 and st["clusters"] == 2
          and st["coverage_v2"] == 1.0 and st["share_up"] == 0.5 and abs(st["rw_mean_abs_move_pp"] - 0.35) < 1e-12
          and abs(st["range_skill_v2_vs_naive"] - (1 - (1.28 / 1.2816))) < 1e-9, str(st))
    b1, b2 = S.boot(cl2, reps=200), S.boot(cl2, reps=200)
    check("bootstrap is deterministic for the fixed seed and brackets the point estimate order", b1 == b2
          and b1["range_skill_ci95"][0] <= b1["range_skill_ci95"][1])
    # jump flags: flat series with one jump
    flat = [1.0 + 0.0001 * (i % 3) for i in range(100)]
    flat[80] = 1.5
    fl = S.jump_flags(flat)
    check("jump flag marks only the jump bar (the day after the jump is a reversal, also flagged), none before", fl[80] and fl[81] and not any(fl[:80]))
    # EGP regime filter: sessions before 2024-03-07 and 2024-03-06 are not used
    es = [("2024-03-0%d" % k, 30.0) for k in (4, 5, 6)] + [("2024-03-07", 49.0)]
    check("EGP rows: nothing before the float and no 2024-03-06 survive", S.build_rows(es, 1, True, False)[0] == [])
    # hold-out rows cannot change the output
    with tempfile.TemporaryDirectory() as d:
        base = [("2025-%02d-%02d" % (m, dd), 1.1 + 0.001 * (m * 31 + dd) + 0.0003 * ((m + dd) % 4)) for m in range(1, 13) for dd in (1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 15, 16, 17, 18, 19, 22, 23, 24, 25, 26) ]
        base = [x for x in base if __import__("datetime").date.fromisoformat(x[0]).weekday() < 5]
        for name in ("EURUSD", "USDJPY", "USDEGP"):
            write(os.path.join(d, name + ".csv"), base)
        a = S.run(d, reps=50)
        write(os.path.join(d, "EURUSD.csv"), base + [("2026-02-02", 500.0), ("2026-02-03", 1.0)])
        b = S.run(d, reps=50)
        check("hold-out rows (2026 dates) do not change any number", a["cells"]["EURUSD"]["horizons"] == b["cells"]["EURUSD"]["horizons"]
              and b["cells"]["EURUSD"]["load_counts"]["holdout_rows_dropped_at_load"] == 2)
        import datetime as _dt
        long_ = []
        day = _dt.date(2023, 1, 2)
        while day <= _dt.date(2025, 12, 31):
            if day.weekday() < 5:
                k = len(long_)
                long_.append((day.isoformat(), 1.1 + 0.0004 * k + 0.003 * ((k * 7) % 5)))
            day += _dt.timedelta(days=1)
        write(os.path.join(d, "EURUSD.csv"), long_)
        a = S.run(d, reps=50)
        write(os.path.join(d, "EURUSD.csv"), base)
        check("counts-only boundary: 9 clusters yes, 10 no", S.counts_only(9) and not S.counts_only(10) and S.MIN_CLUSTERS == 10)
        hz = [h for c in a["cells"].values() for h in c["horizons"].values() if h.get("n")]
        co = [h for h in hz if h.get("counts_only")]
        full = [h for h in hz if not h.get("counts_only")]
        check("both kinds exist on this fixture (test is not vacuous)", len(co) > 0 and len(full) > 0, str([(h["clusters"], h.get("counts_only")) for h in hz]))
        check("under 10 mature clusters: counts only, no estimate and no bootstrap interval (item 6)",
              all(h["clusters"] < 10 and "range_skill_v2_vs_naive" not in h and "range_skill_ci95" not in h
                  and "coverage_v2" not in h and h["n"] > 0 and "first_cutoff" in h and "rows_dropped_for_jump_days" in h for h in co), str(co))
        check("10 or more clusters keep the statistics", all(h["clusters"] >= 10 and "range_skill_ci95" in h for h in full))
        check("render marks counts-only rows and prints no statistic for them", "mature clusters, under 10, no statistic" in S.render(a))
        a = S.run(d, reps=50)
        md = S.render(a).lower()
        check("rendered output carries no verdict word", not any(w in md for w in ("pass", "fail", "keep", "adopt", "reject")))
    return 0 if FAIL == 0 else 1


def wk(start, n):
    import datetime as dt
    d, out = dt.date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def test_990b():
    import datetime as dt
    fails0 = FAIL     # 990n n-4: check() only counts, so this test asserts its own checks passed (pytest)
    # b-2 loader: non-finite closes are refused with file and date; finite values keep working
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.csv")
        for bad in ("1e309", "nan", "inf"):
            write(p, [("2025-01-02", 1.0), ("2025-01-03", bad)])
            try:
                S.load_sessions(p)
                msg = None
            except S.DataError as e:
                msg = str(e)
            check("non-finite close %s refused with file and date" % bad, msg is not None and "x.csv" in msg and "2025-01-03" in msg, str(msg))
        write(p, [("2025-01-02", 1.0), ("2025-01-03", 2.0)])
        check("finite closes still load", S.load_sessions(p)[0] == [("2025-01-02", 1.0), ("2025-01-03", 2.0)])
        # 990k k-3: zero and negative non-NULL closes raise; NULL and positive unchanged
        for bad in ("0", "0.0", "-1.5"):
            write(p, [("2025-01-02", 1.0), ("2025-01-05", bad), ("2025-01-06", 2.0)])
            try:
                S.load_sessions(p)
                msg = None
            except S.DataError as e:
                msg = str(e)
            check("990k k-3: non-positive close %s raises DataError with file and date" % bad,
                  msg is not None and "x.csv" in msg and "2025-01-05" in msg, str(msg))
        write(p, [("2025-01-02", 1.0), ("2025-01-03", None), ("2025-01-06", 2.0)])
        s3, c3 = S.load_sessions(p)
        check("990k k-3: a NULL close is still dropped and counted, positive closes load",
              s3 == [("2025-01-02", 1.0), ("2025-01-06", 2.0)] and c3["null_close_rows_dropped_in_window"] == 1, str((s3, c3)))
        write(p, [("2025-01-02", 1.0), ("2026-01-05", "inf")])
        check("a hold-out row is dropped before parsing, so a bad hold-out close is never read", S.load_sessions(p)[0] == [("2025-01-02", 1.0)])
        for n in ("EURUSD", "USDJPY", "USDEGP"):
            write(os.path.join(d, n + ".csv"), [("2025-01-02", 1.0), ("2025-01-03", "1e309")])
        rc = S.main(["--data", d, "--out-json", os.path.join(d, "o.json"), "--out-md", os.path.join(d, "o.md")])
        check("main refuses (rc 2) and writes nothing on a non-finite close", rc == 2 and not os.path.exists(os.path.join(d, "o.json")))
    # b-3 stats and bootstrap with zero naive loss
    zero = [[2, 0.0, 0.0, 1, 1, 0.0, 0] for _ in range(10)]
    st = S.stats(zero)
    check("zero naive loss: skill None, coverage and counts kept, no ZeroDivisionError",
          st["range_skill_v2_vs_naive"] is None and st["coverage_v2"] == 0.5 and st["n"] == 20 and st["clusters"] == 10, str(st))
    bz = S.boot(zero, reps=100)
    check("all replicates undefined: null skill interval, coverage interval present, count stated",
          bz["range_skill_ci95"] is None and bz["skill_undefined_replicates"] == 100 and bz["coverage_v2_ci95"] == [0.5, 0.5], str(bz))
    mixed = [[1, 0.0, 0.0, 1, 1, 0.0, 0] for _ in range(9)] + [[1, 3.0, 4.0, 1, 0, 0.0, 0]]
    bm = S.boot(mixed, reps=300)
    check("some replicates undefined: skipped and counted, interval from the defined ones only",
          0 < bm["skill_undefined_replicates"] < 300 and bm["range_skill_ci95"] == [0.25, 0.25], str(bm))
    vals = list(range(100))
    check("percentile index uses the number of defined values (100 values: 2.5% -> index 2, 97.5% -> 97)", S.percentile_ci(vals) == [2, 97]
          and S.percentile_ci([5.0]) == [5.0, 5.0] and S.percentile_ci([]) is None)
    check("render shows undefined skill explicitly",
          "undefined (zero naive loss)" in S.render({"train_start": "a", "holdout_start": "b", "v2_k": {}, "naive_k": 1, "reps": 1, "seed": 1,
                                                    "cells": {"X": {"horizons": {"day/all_rows": dict(st, **bz, rows_dropped_for_jump_days=0, first_cutoff="a", last_cutoff="b")}}}}))
    # b-2 maturity: a partial last month is not a mature cluster
    sess = [(d, 1.0 + 0.001 * ((i * 7) % 5) + 0.0004 * i) for i, d in enumerate(wk("2025-01-01", 262))]
    sess = [s for s in sess if s[0] <= "2025-12-31"]
    check("fixture ends on 2025-12-31 (the intended last cutoff has no realised close)", sess[-1][0] == "2025-12-31")
    rows, _ = S.build_rows(sess, 1, False, False)
    check("rows span Mar..Dec: 10 calendar months", len({r["cluster"] for r in rows}) == 10 and rows[-1]["cutoff"] == "2025-12-30")
    check("the Dec 31 cutoff is pending, so December is not mature", S.pending_clusters(sess, 1, False) == {"2025-12"})
    check("week and month grids: pending months follow the cutoff grid, not the last session",
          S.pending_clusters(sess[:100], 5, False) == {sess[i][0][:7] for i in range(60, 100, 5) if i + 5 >= 100}
          and S.pending_clusters(sess[:60], 1, False) == set())
    with tempfile.TemporaryDirectory() as d:
        for n in ("EURUSD", "USDJPY", "USDEGP"):
            write(os.path.join(d, n + ".csv"), sess)
        r = S.run(d, reps=50)["cells"]["EURUSD"]["horizons"]["day/all_rows"]
        check("10 clusters but only 9 mature: counts only, no statistic (b-2)",
              r["counts_only"] is True and r["clusters"] == 10 and r["clusters_mature"] == 9 and "range_skill_ci95" not in r, str(r))
        # b-5 all-excluded EGP cell keeps the jump count
        post = wk("2024-03-07", 62)
        egp = [(dd, 30.0 * (1 + 0.001 * (i % 3))) for i, dd in enumerate(post)]
        egp[61] = (egp[61][0], 45.0)
        write(os.path.join(d, "USDEGP.csv"), egp)
        out = S.run(d, reps=50)["cells"]["USDEGP"]["horizons"]
        check("all-excluded cell: zero clusters and the jump-exclusion count are recorded",
              out["day/jump_days_excluded"] == {"n": 0, "clusters": 0, "clusters_mature": 0, "rows_dropped_for_jump_days": 1}
              and out["day/all_rows"]["n"] == 1, str(out["day/jump_days_excluded"]))
        check("render states the exclusion", "jump-excluded: 1" in S.render(S.run(d, reps=50)))
    # b-12 EGP regime filter: a fixture that produces rows, so the filter is observable
    pre = wk("2023-12-01", 70)
    pre = [p for p in pre if p < "2024-03-06"] + ["2024-03-06"]
    pre_s = [(p, 30.0 * (1 + 0.002 * (i % 4))) for i, p in enumerate(pre)]
    post_s = [(p, 49.0 * (1 + 0.001 * ((i * 3) % 5))) for i, p in enumerate(wk("2024-03-07", 64))]
    rws, _ = S.build_rows(pre_s + post_s, 1, True, False)
    rets = [math.log(post_s[j][1] / post_s[j - 1][1]) for j in range(1, 61)]
    m = sum(rets) / 60
    sg = math.sqrt(sum((x - m) ** 2 for x in rets) / 59)
    check("EGP: first cutoff is post-float session 60 with its own return and post-float sigma",
          rws and rws[0]["cutoff"] == post_s[60][0] and abs(rws[0]["real"] - math.log(post_s[61][1] / post_s[60][1]) * 100) < 1e-12
          and abs(rws[0]["sigma"] - sg) < 1e-12 and len(rws) == 3, str(rws[:1]))
    rws_all, _ = S.build_rows(pre_s + post_s, 1, False, False)
    check("without the EGP filter the same fixture gives a different first cutoff (the test is not vacuous)", rws_all[0]["cutoff"] != rws[0]["cutoff"])

    # allow_nan=False is the second guard: a NaN reaching the writer raises and no token is written
    d = tempfile.mkdtemp()
    out = os.path.join(d, "o.json")
    saved_run = S.run
    S.run = lambda *a, **k: {"gate": {"stop_positive_skill": False}, "x": float("nan")}
    raised = None
    try:
        S.main(["--data", d, "--out-json", out, "--out-md", out + ".md"])
    except ValueError as e:
        raised = e
    finally:
        S.run = saved_run
    txt = open(out).read() if os.path.exists(out) else ""
    check("S main: a NaN reaching the JSON writer is refused and no NaN token is written", raised is not None and "NaN" not in txt, repr(raised))
    assert FAIL == fails0, "test_990b: %d check(s) failed (see FAIL lines above)" % (FAIL - fails0)


def test_990s_mature_bounds():
    """990s finding 2: the statistical branch's first/last cutoff name the rows the statistics describe
    (the mature rows), not a pending month that stats() and boot() exclude. The counts-only branch keeps
    `rows` on purpose and is not changed."""
    fails0 = FAIL
    sess = [(d, 1.0 + 0.001 * ((i * 7) % 5) + 0.0004 * i) for i, d in enumerate(wk("2024-06-03", 500))]
    sess = [s for s in sess if s[0] <= "2025-12-31"]
    rows, _ = S.build_rows(sess, 1, False, False)
    pend = S.pending_clusters(sess, 1, False)
    mature = [r for r in rows if r["cluster"] not in pend]
    check("990s fixture: a pending month exists and its cutoff is the last row", bool(pend) and rows[-1]["cluster"] in pend
          and bool(mature) and mature[-1]["cutoff"] < rows[-1]["cutoff"],
          str((pend, rows[-1]["cutoff"], mature[-1]["cutoff"] if mature else None)))
    with tempfile.TemporaryDirectory() as d:
        for n in ("EURUSD", "USDJPY", "USDEGP"):
            write(os.path.join(d, n + ".csv"), sess)
        h = S.run(d, reps=50)["cells"]["EURUSD"]["horizons"]["day/all_rows"]
        check("990s fixture: the day cell is statistical (not counts only), so its bounds are the ones checked",
              not h.get("counts_only") and h.get("n", 0) > 0, str(h.get("clusters_mature")))
        check("990s: last_cutoff is the last MATURE cutoff, not the pending month's cutoff",
              h["last_cutoff"] == mature[-1]["cutoff"] and h["last_cutoff"] != rows[-1]["cutoff"],
              str((h["last_cutoff"], mature[-1]["cutoff"], rows[-1]["cutoff"])))
        check("990s: first_cutoff is the first mature cutoff", h["first_cutoff"] == mature[0]["cutoff"], str(h["first_cutoff"]))
    sess2 = [s for s in sess if s[0] >= "2025-01-01"]
    rows2, _ = S.build_rows(sess2, 1, False, False)
    with tempfile.TemporaryDirectory() as d:
        for n in ("EURUSD", "USDJPY", "USDEGP"):
            write(os.path.join(d, n + ".csv"), sess2)
        h2 = S.run(d, reps=50)["cells"]["EURUSD"]["horizons"]["day/all_rows"]
        check("990s: the counts-only branch still reports every row's bounds (rows, deliberately unchanged)",
              bool(h2.get("counts_only")) and h2["last_cutoff"] == rows2[-1]["cutoff"],
              str((h2.get("counts_only"), h2.get("last_cutoff"), rows2[-1]["cutoff"])))
    assert FAIL == fails0, "test_990s_mature_bounds: %d check(s) failed" % (FAIL - fails0)



def test_990t_stranded_store():
    """990t (the one 990s partial, CodeRabbit review 6106560007 arch Trivial 2): the descriptive scorer
    reads the store under the store's publish pin, so a generation stranded by a publish killed between
    its two renames is restored before the read instead of the run dying on a missing store."""
    import fetch_fx_metals_store as F
    fails0 = FAIL
    with tempfile.TemporaryDirectory() as d:
        store = os.path.join(d, "store")
        os.mkdir(store)
        open(os.path.join(store, F.STORE_MARKER), "w").close()
        rows = [("2018-12-03", 1.1), ("2018-12-04", 1.2)]   # pre-start: loadable, zero sessions kept
        for n in ("EURUSD", "USDJPY", "USDEGP"):
            write(os.path.join(store, n + ".csv"), rows)
        # a publish killed between its two renames: final absent, the previous generation stranded,
        # and (6112464884 ARCH-2) the publication record naming it, which the restore follows
        stranded = store + ".old-4321-deadbeef"
        os.rename(store, stranded)
        import json as _json
        open(store + ".publish.lock", "w").write(_json.dumps({"seq": 3, "state": "moving", "old": os.path.basename(stranded)}))
        seen = []
        orig = F.pinned_store

        @contextlib.contextmanager
        def rec(path):
            seen.append(os.path.realpath(path))
            with orig(path) as p:
                yield p

        S.F.pinned_store = rec
        try:
            res = S.run(store, reps=10)
        finally:
            S.F.pinned_store = orig
        check("990t: run() reads the store under pinned_store",
              seen == [os.path.realpath(store)], str(seen))
        check("990t: a stranded generation is restored before the read (cells returned, no FileNotFoundError)",
              isinstance(res, dict) and set(res["cells"]) == {"EURUSD", "USDJPY", "USDEGP"}, str(type(res)))
        check("990t: the restore is real on disk (final exists again, the stranded directory is consumed)",
              os.path.isdir(store) and not os.path.lexists(stranded))
        check("990t: the recovered store is the one read (its pre-start rows load and filter to 0 sessions)",
              isinstance(res, dict) and all(c["sessions"] == 0 for c in res["cells"].values()))
    assert FAIL == fails0, "test_990t_stranded_store: %d check(s) failed" % (FAIL - fails0)


def test_990t_other_readers_pinned():
    """990t: the other direct store readers take the same pin on their whole store read."""
    import fetch_fx_metals_store as F
    import score_fx_conversion as C
    import score_fx_metals_157 as M
    import score_fx_shrinkage_159 as K
    fails0 = FAIL
    with tempfile.TemporaryDirectory() as d:
        store = os.path.join(d, "store")
        for label, fn in (("conversion", lambda: C.run(store, "2026-04-01", reps=2)),
                          ("metals_157 fx", lambda: M.run_fx(store, "2026-04-01", reps=2)),
                          ("metals_157 metals", lambda: M.run_metals(store, "2026-04-01", reps=2)),
                          ("shrinkage_159", lambda: K.run(store, "2026-04-01", reps=2))):
            seen, inside = [], []
            orig = F.pinned_store

            @contextlib.contextmanager
            def rec(path):
                seen.append(os.path.realpath(path))
                with orig(path) as p:
                    try:
                        yield p
                    except BaseException as e:     # 990x F14: the read's failure is observed INSIDE the pin, then re-raised
                        inside.append(type(e).__name__)
                        raise

            F.pinned_store = rec
            try:
                try:
                    fn()
                    raised = None
                except (FileNotFoundError, S.DataError) as e:     # the expected empty-store failure only; anything else surfaces
                    raised = type(e).__name__
            finally:
                F.pinned_store = orig
            check("990t: %s reads the store under pinned_store" % label,
                  seen == [os.path.realpath(store)], str(seen))
            check("990x F14: %s's empty-store read failure happened while the pin was held" % label,
                  raised is not None and inside == [raised], str((raised, inside)))
    assert FAIL == fails0, "test_990t_other_readers_pinned: %d check(s) failed" % (FAIL - fails0)


def test_a3_committed_json_stale_flag():
    """A3: the committed descriptive JSON carries a machine-readable stale marker while its report says stale."""
    import json
    ev = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "evaluation")
    j = json.load(open(os.path.join(ev, "fx_first_cells_descriptive.json")))
    md = open(os.path.join(ev, "fx_first_cells_descriptive.md")).read()
    check("A3: the report is marked stale and the JSON has stale.pending_regeneration true",
          "STALENESS CAVEAT" in md and j.get("stale", {}).get("pending_regeneration") is True, str(j.get("stale")))


def test_990x_f10_atomic_report():
    """990x F10: a NaN in the result must not destroy the previous valid report."""
    fails0 = FAIL
    with tempfile.TemporaryDirectory() as d:
        oj, om = os.path.join(d, "r.json"), os.path.join(d, "r.md")
        open(oj, "w").write('{"prev": 1}')
        open(om, "w").write("previous md")
        real_run = S.run
        S.run = lambda data: {"cells": {"x": {"v": float("nan")}}}
        real_render = S.render
        S.render = lambda res: "md"
        try:
            try:
                S.main(["--data", d, "--out-json", oj, "--out-md", om])
                err = None
            except ValueError as e:
                err = e
        finally:
            S.run, S.render = real_run, real_render
        check("990x F10: a NaN raises during serialisation", err is not None, str(err))
        check("990x F10: the previous JSON and MD reports are intact and no temp file is left",
              open(oj).read() == '{"prev": 1}' and open(om).read() == "previous md" and sorted(os.listdir(d)) == ["r.json", "r.md"], str(os.listdir(d)))
        S.run, S.render = (lambda data: {"ok": 1}), (lambda res: "new md")
        try:
            rc = S.main(["--data", d, "--out-json", oj, "--out-md", om])
        finally:
            S.run, S.render = real_run, real_render
        check("990x F10: a valid run replaces both reports", rc == 0 and '"ok": 1' in open(oj).read() and open(om).read() == "new md"
              and sorted(os.listdir(d)) == ["r.json", "r.md"], str(os.listdir(d)))
        # A10: the MD replace fails after the JSON replace: the JSON is rolled back, so the pair stays one generation
        open(oj, "w").write('{"prev": 2}')
        open(om, "w").write("previous md 2")
        real_replace = os.replace
        def failing_replace(src, dst):
            if dst == om:
                raise OSError("simulated MD replace failure")
            return real_replace(src, dst)
        os.replace = failing_replace
        S.run, S.render = (lambda data: {"ok": 3}), (lambda res: "newer md")
        try:
            try:
                S.main(["--data", d, "--out-json", oj, "--out-md", om])
                err2 = None
            except OSError as e:
                err2 = e
        finally:
            os.replace = real_replace
            S.run, S.render = real_run, real_render
        check("A10: an MD replace failure rolls the JSON back to the previous generation, no temp or rollback file left",
              err2 is not None and open(oj).read() == '{"prev": 2}' and open(om).read() == "previous md 2"
              and sorted(os.listdir(d)) == ["r.json", "r.md"], str((err2, os.listdir(d))))
    assert FAIL == fails0, "test_990x_f10_atomic_report: %d check(s) failed (see FAIL lines above)" % (FAIL - fails0)


def test_f8_log_ratio():
    """F8: a ratio that underflows or overflows must not crash a return."""
    fails0 = FAIL     # 6112464884 F8: check() only increments FAIL; assert none of these failed
    check("F8: 1e300 -> 1e-300 is a finite return, not 0.0 / ValueError", abs(S.log_ratio(1e300, 1e-300) - (math.log(1e-300) - math.log(1e300))) < 1e-9)
    r_up = S.log_ratio(1e-300, 1e300)
    # 6112464884 F8: '> 0' would accept inf; require a finite result matching the expected log difference
    check("F8: 1e-300 -> 1e300 is finite and equals the expected log difference",
          math.isfinite(r_up) and abs(r_up - (math.log(1e300) - math.log(1e-300))) < 1e-9, str(r_up))
    check("F8: ordinary ratio is bit-identical to math.log(b / a)", S.log_ratio(2.0, 3.0) == math.log(3.0 / 2.0))
    try:
        S.log_ratio(0.0, 1.0); bad = False
    except S.DataError:
        bad = True
    check("F8: non-positive close is a DataError", bad)
    # 6112464884 F9: the extreme pair is adjacent ON the daily cutoff grid, so the realised move itself
    # needs the fallback (direct division underflows to 0.0); later cutoffs keep the sigma window over it.
    sess = [("2024-%02d-%02d" % (1 + i // 28, 1 + i % 28), 1.0) for i in range(80)]
    sess[70] = (sess[70][0], 1e300)
    sess[71] = (sess[71][0], 1e-300)
    sess.append(("2025-01-01", 1.0))
    check("F9: the fixture really exercises the fallback (direct division underflows to 0.0)", 1e-300 / 1e300 == 0.0)
    rows_f9, _ = S.build_rows(sess, 1, False, False)
    exp_move = (math.log(1e-300) - math.log(1e300)) * 100
    hit = [r for r in rows_f9 if r["cutoff"] == sess[70][0]]
    check("F9: the 1e300 -> 1e-300 realised move is finite and equals the expected log difference",
          len(hit) == 1 and math.isfinite(hit[0]["real"]) and abs(hit[0]["real"] - exp_move) < 1e-6, str(hit))
    later = [r for r in rows_f9 if r["cutoff"] > sess[71][0]]
    check("F9: later cutoffs keep a sigma window over the extreme return, and every number stays finite",
          len(later) >= 5 and all(math.isfinite(r["sigma"]) and math.isfinite(r["real"]) for r in rows_f9),
          str((len(later), [r["cutoff"] for r in later[:2]])))
    assert FAIL == fails0, "test_f8_log_ratio: %d check(s) failed (see FAIL lines above)" % (FAIL - fails0)


def test_f3_shared_destination():
    """6112464884 F3: --out-json and --out-md resolving to one path must be refused before either write
    (otherwise the MD replaces the JSON and the run still exits 0)."""
    fails0 = FAIL
    with tempfile.TemporaryDirectory() as d:
        for n in ("EURUSD", "USDJPY", "USDEGP"):
            write(os.path.join(d, n + ".csv"), [("2025-01-02", 1.0)])
        shared = os.path.join(d, "report.out")
        rc = S.main(["--data", d, "--out-json", shared, "--out-md", shared])
        check("F3: a shared JSON/MD destination is refused and neither report is written",
              rc == 2 and not os.path.lexists(shared), str(rc))
        rc2 = S.main(["--data", d, "--out-json", shared, "--out-md", os.path.join(d, ".", "report.out")])
        check("F3: spelling variants of one destination are refused too", rc2 == 2 and not os.path.lexists(shared), str(rc2))
        okj, okm = os.path.join(d, "o.json"), os.path.join(d, "o.md")
        rc3 = S.main(["--data", d, "--out-json", okj, "--out-md", okm])
        check("F3: distinct destinations still write both reports (the guard is not vacuous)",
              rc3 == 0 and os.path.exists(okj) and os.path.exists(okm), str(rc3))
    assert FAIL == fails0, "test_f3_shared_destination: %d check(s) failed" % (FAIL - fails0)


def test_f3_non_numeric_close():
    """CodeRabbit F3: an in-window non-numeric close is a DataError naming the CSV and the session."""
    fails0 = FAIL
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x.csv")
        write(p, [("2025-01-02", 1.0), ("2025-01-03", 1.1)])
        txt = open(p).read().replace("1.1", "N/A")
        open(p, "w").write(txt)
        try:
            S.load_sessions(p)
            err = None
        except S.DataError as e:
            err = e
        except Exception as e:  # noqa: BLE001
            err = ("wrong type", e)
        check("F3: 'N/A' close raises DataError naming the file and date",
              isinstance(err, S.DataError) and p in str(err) and "2025-01-03" in str(err), repr(err))
        write(p, [("2025-01-02", 1.0), ("2025-01-03", None), ("2025-01-06", 1.2)])
        sess, counts = S.load_sessions(p)
        check("F3: valid numbers and empty closes unchanged", sess == [("2025-01-02", 1.0), ("2025-01-06", 1.2)]
              and counts["null_close_rows_dropped_in_window"] == 1, str((sess, counts)))
    assert FAIL == fails0, "test_f3_non_numeric_close: %d check(s) failed" % (FAIL - fails0)


if __name__ == "__main__":
    test_f3_non_numeric_close()
    test_990x_f10_atomic_report()
    test_a3_committed_json_stale_flag()
    test_990b()
    test_990s_mature_bounds()
    test_f8_log_ratio()
    test_f3_shared_destination()
    test_990t_stranded_store()
    test_990t_other_readers_pinned()
    rc = run()
    print("test_score_fx_descriptive: %d passed, %d failed" % (PASS, FAIL))
    sys.exit(rc)
