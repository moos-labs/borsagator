#!/usr/bin/env python3
"""Tests for scripts/score_qrf_centre_91plus.py on fixed synthetic inputs
(no real prices, captures or harvest)."""
import contextlib
import datetime as dt
import io
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_qrf_centre_91plus as S  # noqa: E402
import qrf_centre as Q  # noqa: E402

PASSED = FAILED = 0


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL: %s %s" % (name, detail))


def bar_dates(first="2021-12-01", n=700):
    d = dt.date.fromisoformat(first)
    out = []
    while len(out) < n:
        if d.weekday() in (6, 0, 1, 2, 3):
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


DEC = [{"published_date": "2022-03-21", "change_bps": 100, "source_url": "u", "source_name": "n"},
       {"published_date": "2023-05-18", "change_bps": -50, "source_url": "u", "source_name": "n"}]
CPI = [{"value": 10.0 + i, "observed": "2022-%02d-01" % (i + 1), "published": "2022-%02d-10" % (i + 1)} for i in range(8)]


def write_store(d, tickers, dates):
    for t in tickers:
        with open(os.path.join(d, t.replace(".", "_") + ".csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose\n")
            for i, x in enumerate(dates):
                p = 10.0 + 0.01 * i + (0.5 if i % 7 == 0 else 0.0)
                f.write("%s,%f,%f,%f,100,%f\n" % (x, p + 1, p - 1, p, p))


def test_dense_equals_build_features():
    dates = bar_dates()
    cb = {dates[i]: (i % 3) for i in range(0, 700, 4)}
    dense = S.dense_features(cb, dates, DEC, CPI)
    ok = True
    for i in (0, 4, 20, 250, 251, 300, 520, 699):
        ref = Q.build_features(cb, dates, i, DEC, CPI)
        if dense[i] != ref:
            ok = False
            print(i, dense[i], ref)
    check("dense features equal qrf_centre.build_features at sampled indices", ok)
    check("r21 undefined before 250 sessions of history, defined after",
          dense[100]["r21"] is None and dense[400]["r21"] is not None)


def test_1005i_2_dense_r21_registered_denominator():
    dates = Q.make_sessions("2022-01-03", "2023-12-29")
    k = len(dates) - 1
    cb = {dates[k - 1]: 1}
    dense = S.dense_features(cb, dates, DEC, CPI)
    check("1005i i-2: dense r21 uses the registered rolling-mean denominator (250, not 250/21)",
          dense[k]["r21"] is not None and abs(dense[k]["r21"] - 250.0) < 1e-9, str(dense[k]["r21"]))
    ref = Q.build_features(cb, dates, k, DEC, CPI)["r21"]
    check("1005i i-2: dense and build_features agree on it", ref == dense[k]["r21"], "%s %s" % (ref, dense[k]["r21"]))


def test_1005n_n3_dense_r21_needs_lookback_history():
    """1005n n-3: with all history on or after DATA_START, r21 is None for HIST <= i < HIST + 20
    (the earliest denominator window looks back 20 more sessions) in dense_features, exactly as
    in build_features, and defined from HIST + 20."""
    dates = Q.make_sessions("2022-01-03", "2023-12-29")
    cb = {d: 1 for d in dates}
    dense = S.dense_features(cb, dates, DEC, CPI)
    for i in (Q.HIST, Q.HIST + 5, Q.HIST + 19):
        check("1005n n-3: dense r21 None at i=HIST+%d" % (i - Q.HIST), dense[i]["r21"] is None, str(dense[i]["r21"]))
        check("1005n n-3: build_features agrees at i=HIST+%d" % (i - Q.HIST), Q.build_features(cb, dates, i, DEC, CPI)["r21"] is None)
    i = Q.HIST + 20
    check("1005n n-3: dense r21 defined at i=HIST+20 and equal to build_features",
          dense[i]["r21"] is not None and dense[i]["r21"] == Q.build_features(cb, dates, i, DEC, CPI)["r21"])


def test_1005b_1_dense_since_non_session_day():
    sess = Q.make_sessions("2023-06-01", "2023-06-30")
    fri = [{"published_date": "2023-06-16", "change_bps": 50.0, "source_url": "u", "source_name": "n"}]
    i = sess.index("2023-06-18")
    dense = S.dense_features({}, sess, fri, [])
    check("1005b-1: dense since_dec for a Friday decision at the Sunday session is 1", dense[i]["since_dec"] == 1, str(dense[i]["since_dec"]))
    check("1005b-1: dense equals build_features at the Sunday and Monday sessions",
          all(dense[k]["since_dec"] == Q.build_features({}, sess, k, fri, [])["since_dec"] for k in (i, i + 1)))


def test_counts_roll():
    dates = ["2022-01-02", "2022-01-04", "2022-01-05"]
    out = S.counts_by_bar({"2022-01-02": 1, "2022-01-03": 2, "2022-01-06": 5}, dates)
    check("a session date with no bar rolls to the next bar", out == {"2022-01-02": 1, "2022-01-04": 2})


def test_pool_walk_forward_and_scored_rows():
    dates = bar_dates()
    items = {dates[i]: 1 for i in range(260, 700, 3)}
    counts = {"AAA.CA": items, "BBB.CA": items}
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["AAA.CA", "BBB.CA", "NVDA"], dates)
        pool, info = S.training_pool(d, counts, DEC, CPI)
        check("pool has rows for every horizon", all(pool[h] for h in S.SESSIONS))
        check("a bar without enough bars ahead gets no target", max(m for m, _, _ in pool["month"]) <= dates[-1])
        # target is the adjclose move over h bars
        m0, v0, y0 = min(pool["day"], key=lambda r: r[0])
        i = dates.index(m0)
        p = lambda k: 10.0 + 0.01 * k + (0.5 if k % 7 == 0 else 0.0)
        check("target = adjclose move over h bars", abs(y0 - (p(i) / p(i - 1) - 1) * 100) < 1e-9, str((y0, i)))
        cut = dates[500]
        n_le = sum(1 for m, _, _ in pool["week"] if m <= cut)
        n_lt = sum(1 for m, _, _ in pool["week"] if m < cut)
        check("a row maturing exactly on the cutoff is eligible", n_le == n_lt + 2, str((n_le, n_lt)))
        rows = [{"ticker": "AAA.CA", "as_of": dates[500], "horizon": "day", "real": 1.0, "naive_half": 2.0, "v2_sigma": 0.01, "mult": 1.0},
                {"ticker": "NVDA", "as_of": dates[500], "horizon": "day", "real": 1.0, "naive_half": 2.0, "v2_sigma": 0.01, "mult": 1.0},
                {"ticker": "AAA.CA", "as_of": dates[100], "horizon": "week", "real": 1.0, "naive_half": 2.0, "v2_sigma": 0.01, "mult": 1.0},
                {"ticker": "AAA.CA", "as_of": dates[500], "horizon": "week", "real": 1.0, "naive_half": 2.0, "v2_sigma": 0, "mult": 1.0}]
        orig = S.Q.QRF
        class Tiny(orig):
            def __init__(self, n_trees=100, **kw):
                super().__init__(n_trees=5, **kw)
        S.Q.QRF = Tiny
        try:
            cache = {}
            pairs, dropped, fit = S.centres(rows, pool, d, counts, DEC, CPI, cache=cache)
        finally:
            S.Q.QRF = orig
        check("one scored row", len(pairs) == 1 and pairs[0]["ticker"] == "AAA.CA", str(pairs))
        check("NVDA dropped and listed with its reason", any("NVDA" in x and "no disclosure file" in x for x in dropped), str(dropped))
        check("undefined-feature row dropped and listed", any("feature undefined" in x and "r21" in x for x in dropped), str(dropped))
        check("zero v2_sigma row dropped and listed", any("missing or zero v2_sigma" in x for x in dropped), str(dropped))
        check("three rows dropped", len(dropped) == 3, str(dropped))
        p = pairs[0]
        half = S.R.half_pct(0.01, "day", S.ens_mod.V2_BAND_K["day"], 1.0)
        check("half-width is frozen v2's", abs(p["half"] - half) < 1e-12)
        check("QRF IS uses the shifted band", abs(p["is_ch"] - S.bs.winkler_is(1.0, p["centre"] - half, p["centre"] + half)) < 1e-12)
        check("v2 IS uses centre 0", abs(p["is_v2"] - S.bs.winkler_is(1.0, -half, half)) < 1e-12)
        # resume: a second call with the cache must not refit and must return the same centre
        calls = []
        class Count(orig):
            def __init__(self, n_trees=100, **kw):
                calls.append(1)
                super().__init__(n_trees=5, **kw)
        S.Q.QRF = Count
        try:
            pairs2, _, _ = S.centres(rows, pool, d, counts, DEC, CPI, cache=cache)
        finally:
            S.Q.QRF = orig
        check("cached predictions are reused without a refit", not calls and pairs2[0]["centre"] == p["centre"], str(calls))
        # fixed centre 0.7 so band shift and coverage use a known centre
        seen_q = []
        class Fixed:
            def __init__(self, **kw):
                pass
            def fit(self, X, y):
                return self
            def quantile(self, x, q):
                seen_q.append(q)
                return 0.7
        k = S.ens_mod.V2_BAND_K["day"]
        row = {"ticker": "AAA.CA", "as_of": dates[500], "horizon": "day", "real": 3.0, "naive_half": 2.0,
               "v2_sigma": 2.7 / (k * 100.0), "mult": 1.0}
        S.Q.QRF = Fixed
        try:
            fp, _, _ = S.centres([row], pool, d, counts, DEC, CPI, cache={})
        finally:
            S.Q.QRF = orig
        f = fp[0]
        check("centre is the model's predicted median", f["centre"] == 0.7 and seen_q == [0.5], str(seen_q))
        check("QRF band is centre +- v2 half", abs(f["is_ch"] - S.bs.winkler_is(3.0, 0.7 - 2.7, 0.7 + 2.7)) < 1e-9 and f["is_ch"] != f["is_v2"], str(f))
        check("coverage: v2 misses 3.0 with half 2.7, QRF centre 0.7 covers it", f["in_v2"] is False and f["in_ch"] is True, str(f))
        exact = sum(1 for m, _, _ in pool["day"] if m <= dates[500])
        check("fit uses exactly the rows maturing on or before the cutoff", fit["%s day" % dates[500]] == exact and 0 < exact < len(pool["day"]), str((fit, exact)))
        check("training count recorded per cutoff and horizon", fit["%s day" % dates[500]] > 0 and "%s week" % dates[100] not in fit)


def test_1005a_9_dividend_windows_excluded():
    dates = bar_dates(n=400)
    items = {dates[i]: 1 for i in range(260, 400, 3)}
    counts = {"AAA.CA": items}
    with tempfile.TemporaryDirectory() as d:
        # adjclose factor steps down at bar 300 (a dividend): windows that
        # straddle it have adjclose move != close move.
        with open(os.path.join(d, "AAA_CA.csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose\n")
            for i, x in enumerate(dates):
                p = 10.0 + 0.01 * i + (0.5 if i % 7 == 0 else 0.0)
                f.write("%s,%f,%f,%f,100,%f\n" % (x, p + 1, p - 1, p, p * (0.95 if i < 300 else 1.0)))
        pool, info = S.training_pool(d, counts, DEC, CPI)
        key = [k for k in info if "dividend-gap" in k]
        check("1005a-9: the excluded windows are listed with a count", len(key) == 1 and info[key[0]] > 0, str(info))
        # every kept label equals the plain close move (= the ledger move) over its window
        p = lambda k: 10.0 + 0.01 * k + (0.5 if k % 7 == 0 else 0.0)
        bad = 0
        for h, k in S.SESSIONS.items():
            for m, v, y in pool[h]:
                j = dates.index(m)
                if abs(y - (p(j) / p(j - k) - 1) * 100) > 1e-6:
                    bad += 1
                if j - k < 300 <= j:
                    bad += 1
        check("1005a-9: no label spans a dividend window or differs from the realised move", bad == 0 and any(pool[h] for h in S.SESSIONS), str(bad))


def test_1005a_10_cache_fingerprint():
    dates = bar_dates()
    items = {dates[i]: 1 for i in range(260, 700, 3)}
    counts = {"AAA.CA": items}
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["AAA.CA"], dates)
        pool, _ = S.training_pool(d, counts, DEC, CPI)
        rows = [{"ticker": "AAA.CA", "as_of": dates[500], "horizon": "day", "real": 1.0, "naive_half": 2.0, "v2_sigma": 0.01, "mult": 1.0}]
        fits = []
        orig = S.Q.QRF
        class Rec:
            def __init__(self, **kw):
                pass
            def fit(self, X, y):
                fits.append(list(y))
                self.m = sum(y) / len(y)
                return self
            def quantile(self, x, q):
                return self.m
        S.Q.QRF = Rec
        try:
            cache = {}
            p1, _, _ = S.centres(rows, pool, d, counts, DEC, CPI, cache=cache)
            S.centres(rows, pool, d, counts, DEC, CPI, cache=cache)
            check("1005a-10: unchanged inputs reuse the cache", len(fits) == 1, str(len(fits)))
            pool2 = {h: [(m, v, y + (50.0 if n == 0 else 0.0)) for n, (m, v, y) in enumerate(r)] for h, r in pool.items()}
            p2, _, _ = S.centres(rows, pool2, d, counts, DEC, CPI, cache=cache)
            check("1005a-10: one changed training label rebuilds the stale entry",
                  len(fits) == 2 and p2[0]["centre"] != p1[0]["centre"], str((len(fits), p1[0]["centre"], p2[0]["centre"])))
            old = {k: {"n": e["n"], "c": dict(e["c"])} for k, e in cache.items()}
            for e in old.values():
                e["c"] = {t: 99.0 for t in e["c"]}
            p3, _, _ = S.centres(rows, pool2, d, counts, DEC, CPI, cache=old)
            check("1005a-10: an entry with no fingerprint is rebuilt", len(fits) == 3 and p3[0]["centre"] != 99.0, str(len(fits)))
            S.centres(rows, pool2, d, counts, DEC, CPI, n_trees=7, cache=cache)
            check("1005a-10: a changed model config rebuilds", len(fits) == 4, str(len(fits)))
            # 1005x F2: the model SOURCE is part of the fingerprint (Q.QRF is a stub here, so only the
            # source digest differs): a changed qrf_centre.py rebuilds, an unchanged one reuses
            real_file = S.Q.__file__
            n0 = len(fits)
            with tempfile.TemporaryDirectory() as md:
                fa, fb = os.path.join(md, "a.py"), os.path.join(md, "b.py")
                open(fa, "w").write("# model A\n")
                open(fb, "w").write("# model B\n")
                try:
                    S.Q.__file__ = fa
                    S.centres(rows, pool2, d, counts, DEC, CPI, n_trees=7, cache=cache)
                    check("1005x F2: a changed model source rebuilds the cached predictions", len(fits) == n0 + 1, str((len(fits), n0)))
                    S.centres(rows, pool2, d, counts, DEC, CPI, n_trees=7, cache=cache)
                    check("1005x F2: unchanged code and inputs still reuse the cache", len(fits) == n0 + 1, str((len(fits), n0)))
                    S.Q.__file__ = fb
                    S.centres(rows, pool2, d, counts, DEC, CPI, n_trees=7, cache=cache)
                    check("1005x F2: a second source change rebuilds again", len(fits) == n0 + 2, str((len(fits), n0)))
                    need = {"AAA.CA": [1.0]}
                    S.Q.__file__ = fa
                    fp_a = S.fingerprint([([1.0], 1.0)], 7, need)
                    S.Q.__file__ = fb
                    fp_b = S.fingerprint([([1.0], 1.0)], 7, need)
                    check("1005x F2: the fingerprint differs only by the model source", fp_a != fp_b)
                finally:
                    S.Q.__file__ = real_file
            check("1005x F2: the model id is the sha256 of the real qrf_centre.py",
                  S._model_code_id() == __import__("hashlib").sha256(open(real_file, "rb").read()).hexdigest())
        finally:
            S.Q.QRF = orig


def test_boot_and_refusals():
    pairs = []
    for a, base in (("2025-08-15", 1.0), ("2025-11-14", 2.0)):
        for j in range(4):
            pairs.append({"ticker": "T%d" % j, "as_of": a, "horizon": "day", "is_naive": 4.0 + base, "is_v2": 2.0 + base,
                          "is_ch": 1.5 + base, "in_v2": True, "in_ch": j % 2 == 0})
    res = S.evaluate(pairs, 200, 7)
    c = res["day"]
    check("counts: 8 rows, 2 clusters, 4 tickers", (c["n"], c["cutoffs"], c["tickers"]) == (8, 2, 4), str(c))
    check("point RangeSkill values", abs(c["rs_qrf"] - (1 - 24.0 / 44.0)) < 1e-12 and abs(c["rs_v2"] - (1 - 28.0 / 44.0)) < 1e-12, str(c))
    check("coverage point values", abs(c["cov_qrf"] - 0.5) < 1e-12 and c["cov_v2"] == 1.0, str(c))
    check("empty horizons report n=0 and no statistic", res["week"]["n"] == 0 and res["week"]["rs_qrf"] is None)
    for argv, name in (([ "--min-cell", "90"], "cell 90"), (["--max-cell", "103"], "cell 103"), (["--reps", "100"], "reps"), (["--seed", "1"], "seed")):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = S.main(["--captures", "/x", "--store", "/x", "--harvest", "/x", "--decisions", "/x", "--cpi", "/x"] + argv)
        check("refuses %s" % name, rc == 2 and "refusing" in buf.getvalue())


def test_1005e_4_fit_info_current_run_only():
    cache = {"2025-08-15 day": {"n": 5, "c": {"AAA": 1.0}, "fp": "x"}}
    pairs, dropped, info = S.centres([], {}, None, None, None, None, cache=cache)
    check("1005e e-4: a run with no rows reports no fits from other cache entries", info == {}, str(info))
    check("1005e e-4: the other cache entries stay in the cache", "2025-08-15 day" in cache and cache["2025-08-15 day"]["n"] == 5)


def test_1005q_unmeasurable_close_and_rejected_rows():
    dates = bar_dates()
    items = {dates[i]: 1 for i in range(260, 700, 3)}
    counts = {"AAA.CA": items}
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["AAA.CA"], dates)
        base_pool, base_info = S.training_pool(d, counts, DEC, CPI)
        path = os.path.join(d, "AAA_CA.csv")
        lines = open(path).read().split("\n")
        hdr = lines[0].split(",")
        ci = hdr.index("close")
        bad = 400
        parts = lines[1 + bad].split(",")
        check("q-1 fixture: bar %d is dated %s" % (bad, dates[bad]), parts[0] == dates[bad])
        parts[ci] = ""
        lines[1 + bad] = ",".join(parts)
        open(path, "w").write("\n".join(lines))
        rej = []
        pool, info = S.training_pool(d, counts, DEC, CPI, rej)
        drop = {h: len(base_pool[h]) - len(pool[h]) for h in S.SESSIONS}
        exp = {h: 2 for h in S.SESSIONS}   # endpoint i or i+k is the bad bar: two windows per horizon
        check("q-1: windows with the bad bar as either endpoint leave every horizon's pool (2 each)", drop == exp, str(drop))
        key = "AAA.CA windows with an unmeasurable close excluded from the labels"
        check("q-1: the exclusion is counted per ticker (6 windows)", info.get(key) == 6, str(info))
        check("q-1: a stored blank close is not read as free of adjustments (unmeasurable_adjustment)",
              S.unmeasurable_adjustment((dates[0], 1.0, None), (dates[1], 1.0, 1.0))
              and S.unmeasurable_adjustment((dates[0], 1.0, 1.0), (dates[1], 1.0, None))
              and not S.unmeasurable_adjustment((dates[0], 1.0, 1.0), (dates[1], 1.0, 1.0)))
        check("q-2: rejected rows are recorded with ticker, date and missing features",
              len(rej) > 0 and rej[0][0] == "AAA.CA" and rej[0][1] == dates[0]
              and "d5" in rej[0][2] and all(set(m) <= set(S.FEATURES) and m for _, _, m in rej), str(rej[:2]))
        n_used = info["AAA.CA"]
        check("q-2: every bar is either a used row or a recorded rejection", n_used + len(rej) == len(dates), str((n_used, len(rej), len(dates))))
        check("q-2: r21 is among the missing features for a bar before the history is complete",
              any("r21" in m and "d5" not in m and "d21" not in m for _, dd, m in rej if dd == dates[100]))
        check("q-2 default: omitting the list works as before", S.training_pool(d, counts, DEC, CPI)[1] == info)


def test_1005r_review_r1_missing_adjclose_keeps_positions():
    dates = bar_dates()
    items = {dates[i]: 1 for i in range(260, 700, 3)}
    counts = {"AAA.CA": items}
    def px(i):
        return 10.0 + 0.01 * i + (0.5 if i % 7 == 0 else 0.0)
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["AAA.CA"], dates)
        base_pool, base_info = S.training_pool(d, counts, DEC, CPI)
        path = os.path.join(d, "AAA_CA.csv")
        lines = open(path).read().split("\n")
        ai = lines[0].split(",").index("adjclose")
        for bad, val in ((400, ""), (450, "0"), (500, "nan"), (550, "-3"), (600, "inf")):
            parts = lines[1 + bad].split(",")
            parts[ai] = val
            lines[1 + bad] = ",".join(parts)
        open(path, "w").write("\n".join(lines))
        bars = S.load_bars(d, "AAA.CA")
        check("r-1: every session stays in the sequence", [b[0] for b in bars] == dates, str(len(bars)))
        check("r-1: the five unusable adjclose values are None, the neighbours are not",
              all(bars[i][1] is None for i in (400, 450, 500, 550, 600)) and all(bars[i][1] is not None for i in (399, 401, 449, 451)))
        pool, info = S.training_pool(d, counts, DEC, CPI)
        pos = {x: i for i, x in enumerate(dates)}
        ok = True
        for h, k in S.SESSIONS.items():
            for mat, v, y in pool[h]:
                j = pos[mat]
                exp = (px(j) / px(j - k) - 1.0) * 100.0
                if abs(y - exp) > 1e-9:
                    ok = False
        check("r-1: every label spans exactly the registered number of sessions (1, 5, 21)", ok)
        drop = {h: len(base_pool[h]) - len(pool[h]) for h in S.SESSIONS}
        check("r-1: windows with an unusable endpoint leave the pool (2 per bad bar and horizon)",
              drop == {h: 10 for h in S.SESSIONS}, str(drop))
        check("r-1: valid consecutive-session targets are unchanged (the day target 399->400 is gone, 401->402 stays)",
              all(pos[m] not in (400, 401) for m, _, _ in pool["day"]) and any(pos[m] == 402 for m, _, _ in pool["day"]))
        check("r-1: the exclusion is counted", info.get("AAA.CA windows with an unmeasurable close excluded from the labels", 0) >= 10, str(info))
        counts_ok = len(base_pool["day"]) - len(pool["day"]) == 10
        check("r-1: the feature sequence is not compressed (bar count equals the date count)", counts_ok)


def test_1005t_t1_cpi_at_cutoff_date():
    dates = bar_dates()
    k = next(i for i in range(400, 420) if dt.date.fromisoformat(dates[i]).weekday() == 3)
    thu = dates[k]
    fri = (dt.date.fromisoformat(thu) + dt.timedelta(days=1)).isoformat()
    check("t-1 fixture: the cutoff is a Friday and not a bar", dt.date.fromisoformat(fri).weekday() == 4 and fri not in dates)
    prev = {"value": 5.0, "observed": "2022-01-01", "published": "2022-02-10"}
    cpi = [prev, {"value": 7.5, "observed": "2022-02-01", "published": fri}]
    cb = {dates[i]: (i % 3) for i in range(0, 700, 4)}
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["T.CA"], dates)
        v_fri, why = S.scored_vector(d, "T.CA", fri, {"T.CA": cb}, DEC, cpi)
        v_thu, _w = S.scored_vector(d, "T.CA", thu, {"T.CA": cb}, DEC, cpi)
        check("t-1: the vector is usable", v_fri is not None and v_thu is not None, str(why))
        check("t-1: a Friday cutoff sees the CPI published that Friday", v_fri[5] == 7.5, str(v_fri))
        check("t-1: the session-day cutoff (Thursday) still sees the earlier CPI", v_thu[5] == 5.0, str(v_thu))
        check("t-1: price and disclosure features are the same for Friday and the preceding Thursday",
              v_fri[:5] == v_thu[:5], str((v_fri, v_thu)))
        v_sess, _w = S.scored_vector(d, "T.CA", dates[k - 1], {"T.CA": cb}, DEC, cpi)
        ref = Q.build_features(cb, dates, k - 1, DEC, cpi)
        check("t-1: a session-day cutoff is unchanged (cpi equals build_features at that bar)",
              v_sess[5] == (Q.MISSING if ref["cpi"] is None else float(ref["cpi"])), str(v_sess))
        v_pre, _w = S.scored_vector(d, "T.CA", thu, {"T.CA": cb}, DEC, [{"value": 9.0, "observed": "2022-01-01", "published": fri}])
        check("t-1: a CPI published after the cutoff is not used (MISSING)", v_pre[5] == Q.MISSING, str(v_pre))


def test_1005v_v2_absent_known_lost_session_refused():
    """1005v v-2: a session in EGX_CLOSE_REPAIRS for the ticker with no row is refused before any
    label is built; a kept row with an unusable adjclose, another ticker, and a date outside the
    file's range are not."""
    dates = bar_dates()
    lost = "2024-05-01"
    check("v-2 fixture: the lost date is a session inside the synthetic range", lost in dates and dates[0] < lost < dates[-1])
    def without(d, t, day):
        path = os.path.join(d, t.replace(".", "_") + ".csv")
        lines = open(path).read().split("\n")
        open(path, "w").write("\n".join(l for l in lines if not l.startswith(day + ",")))
    counts = {"COMI.CA": {dates[i]: 1 for i in range(260, 600, 3)}}
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["COMI.CA", "AAA.CA"], dates)
        check("v-2: the complete file loads", len(S.load_bars(d, "COMI.CA")) == len(dates))
        without(d, "COMI.CA", lost)
        refused = False
        try:
            S.load_bars(d, "COMI.CA")
        except S.MissingSession as e:
            refused = lost in str(e)
        check("v-2: load_bars refuses the known lost session with no row", refused)
        built = []
        orig = S.dense_features
        S.dense_features = lambda *a, **k: built.append(1) or orig(*a, **k)
        try:
            raised = False
            try:
                S.training_pool(d, counts, DEC, CPI)
            except S.MissingSession:
                raised = True
        finally:
            S.dense_features = orig
        check("v-2: training_pool refuses before features or labels are built", raised and not built)
        raised = False
        try:
            S.scored_vector(d, "COMI.CA", "2024-06-01", counts, DEC, CPI)
        except S.MissingSession:
            raised = True
        check("v-2: scored_vector refuses too", raised)
        without(d, "AAA.CA", lost)
        check("v-2: a ticker not in the repair table for that date is not refused", S.load_bars(d, "AAA.CA") is not None)
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["COMI.CA"], dates)
        path = os.path.join(d, "COMI_CA.csv")
        lines = open(path).read().split("\n")
        ai = lines[0].split(",").index("adjclose")
        for k, l in enumerate(lines):
            if l.startswith(lost + ","):
                parts = l.split(",")
                parts[ai] = ""
                lines[k] = ",".join(parts)
        open(path, "w").write("\n".join(lines))
        check("v-2: a row with a blank adjclose is a kept session, not an absent one", len(S.load_bars(d, "COMI.CA")) == len(dates))
    with tempfile.TemporaryDirectory() as d:
        short = [x for x in dates if x < lost]
        write_store(d, ["COMI.CA"], short)
        check("v-2: a lost date after the file's last row is outside its range and not refused",
              len(S.load_bars(d, "COMI.CA")) == len(short))


def test_1005v_v3_dense_guard_uses_effective_start():
    """1005v v-3: for a late-harvest ticker the dense r21 guard equals build_features (it compares
    the look-back with the harvest start, not DATA_START), through counts_by_bar."""
    dates = bar_dates(n=700)
    counts = S.DC.TickerCounts()
    counts.start = "2023-03-01"
    for i in range(0, len(dates), 2):
        counts[dates[i]] = 1
    cb = S.counts_by_bar(counts, dates)
    check("v-3: counts_by_bar keeps the harvest start", getattr(cb, "start", None) == "2023-03-01")
    dense = S.dense_features(cb, dates, DEC, CPI)
    bad = []
    n_none_late = n_def = 0
    for i in range(len(dates)):
        ref = Q.build_features(counts, dates, i, DEC, CPI)["r21"]
        if (ref is None) != (dense[i]["r21"] is None):
            bad.append(i)
        if i >= Q.HIST + 20 and dates[i - Q.HIST - 20] < "2023-03-01" and dense[i]["r21"] is None:
            n_none_late += 1
        if dense[i]["r21"] is not None:
            n_def += 1
    check("v-3: dense r21 is defined exactly where build_features defines it", not bad, str(bad[:5]))
    check("v-3 fixture: rows exist whose look-back starts before the harvest start but after DATA_START", n_none_late > 0, str(n_none_late))
    check("v-3 fixture: some rows are defined", n_def > 0)


def main():
    test_1005v_v2_absent_known_lost_session_refused()
    test_1005v_v3_dense_guard_uses_effective_start()
    test_1005t_t1_cpi_at_cutoff_date()
    test_1005r_review_r1_missing_adjclose_keeps_positions()
    test_1005q_unmeasurable_close_and_rejected_rows()
    test_dense_equals_build_features()
    test_1005b_1_dense_since_non_session_day()
    test_1005i_2_dense_r21_registered_denominator()
    test_1005n_n3_dense_r21_needs_lookback_history()
    test_counts_roll()
    test_pool_walk_forward_and_scored_rows()
    test_1005a_9_dividend_windows_excluded()
    test_1005a_10_cache_fingerprint()
    test_boot_and_refusals()
    test_1005e_4_fit_info_current_run_only()
    test_1005f_f3_repairs_not_exclusions()
    test_1004k_f1_repair_by_type_not_wording()
    print("test_score_qrf_centre_91plus: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


def test_1004k_f1_repair_by_type_not_wording():
    marker = "realised window rebuilt"
    plain = "/cap/%s/x: capture rejected: no ensemble" % marker
    real = S.R.RebuildNote("/cap/y: %s to 21 sessions from price.csv" % marker)
    rep, ex = S.split_gaps([plain, real, "z: no capture"])
    check("1004k F1: a rejection whose capture path contains the marker is NOT a repair",
          rep == [real] and isinstance(rep[0], S.R.RebuildNote) and plain in ex and "z: no capture" in ex, str((rep, ex)))
    rep2, ex2 = S.gap_report([plain], [])
    check("1004k F1: gap_report lists the marker-path rejection as excluded",
          rep2 == [] and ex2 == ["excluded: " + plain], str((rep2, ex2)))
    # the same note after a str round trip (message text only) is no longer a repair
    rep3, _ = S.split_gaps([str(real)])
    check("1004k F1: wording alone never classifies a repair", rep3 == [], str(rep3))


def test_1005f_f3_repairs_not_exclusions():
    gaps = [S.R.RebuildNote("POUL 2025-01-02 day: realised window rebuilt from the bars"), "NVDA 2025-01-02 day: no capture"]
    rep, ex = S.gap_report(gaps, ["excluded row X: missing"])
    check("1005f f-3: a rebuilt-window gap is a repair, not an exclusion", len(rep) == 1 and "rebuilt" in rep[0], str(rep))
    check("1005f f-3: only the true gap and the dropped row are exclusions",
          ex == ["excluded: NVDA 2025-01-02 day: no capture", "excluded row X: missing"], str(ex))
    # main: the printed COUNTS exclusion number and EXCLUSIONS list leave the repair out
    saved = (S.RM.load_decisions, S.Q.load_cpi, S.DC.load_counts, S.A.find_captures, S.R.build_rows,
             S.training_pool, S.centres, S.evaluate)
    class _Stop(Exception):
        pass
    def stop(*a, **k):
        raise _Stop()
    S.RM.load_decisions = lambda p: ({}, 0)
    S.Q.load_cpi = lambda p, s=None: {}
    S.DC.load_counts = lambda p: {}
    S.A.find_captures = lambda c, lo, hi: []
    S.R.build_rows = lambda a, b: ([], list(gaps))
    S.training_pool = lambda *a: ({}, {})
    S.centres = lambda *a, **k: ([], [], {})
    S.evaluate = stop
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            try:
                S.main(["--captures", "x", "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"])
            except _Stop:
                pass
    finally:
        (S.RM.load_decisions, S.Q.load_cpi, S.DC.load_counts, S.A.find_captures, S.R.build_rows,
         S.training_pool, S.centres, S.evaluate) = saved
    out = buf.getvalue()
    check("1005f f-3: main counts one exclusion and one repair", "exclusions=1" in out and "REPAIRS (rows kept and scored; not exclusions): 1" in out, out)
    check("1005f f-3: the repair is not listed as excluded", "excluded: POUL" not in out and "repaired: POUL" in out, out)


if __name__ == "__main__":
    sys.exit(main())
