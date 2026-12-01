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
import disclosure_counts as DC  # noqa: E402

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


def test_counts_roll():
    dates = ["2022-01-02", "2022-01-04", "2022-01-05"]
    out = S.counts_by_bar({"2022-01-02": 1, "2022-01-03": 2, "2022-01-06": 5}, dates)
    check("a session date with no bar rolls to the next bar", out == {"2022-01-02": 1, "2022-01-04": 2})


def test_1006j_j4_partial_bucket_after_remap():
    src = S.DC.TickerCounts({"2022-01-02": 2, "2022-01-04": 1})
    src.start = "2022-01-01"
    cb = S.counts_by_bar(src, ["2022-01-03", "2022-01-04"])
    check("1006j j-4: the Jan 2 count moved into the Jan 3 bar makes that bar partial; first full bar is Jan 4",
          cb == {"2022-01-03": 2, "2022-01-04": 1} and cb.first_full_bar == "2022-01-04", str((dict(cb), cb.first_full_bar)))
    check("1006j j-4: effective_start follows the first full bar (not the partial Jan 3)", S.Q.effective_start(cb) == "2022-01-04", S.Q.effective_start(cb))
    src2 = S.DC.TickerCounts({})
    src2.start = "2022-01-01"
    cb2 = S.counts_by_bar(src2, ["2021-12-30", "2022-01-03", "2022-01-04"])
    check("1006j j-4: an absent bar session with NO count (Sun Jan 2, before the first full session) also makes the next bar partial",
          cb2.first_full_bar == "2022-01-04", str(cb2.first_full_bar))
    src3 = S.DC.TickerCounts({"2022-01-04": 1, "2022-01-05": 1})
    src3.start = "2022-01-01"
    cb3 = S.counts_by_bar(src3, ["2022-01-04", "2022-01-05", "2022-01-06"])
    # 1006k k-2 changed this expectation: the first bar's bucket has no known lower boundary, so it is never
    # the first full bar; the next consecutive fully measured bar is.
    check("1006j j-4 (1006k k-2): consecutive fully measured bars stay eligible after the unbounded first bar",
          cb3.first_full_bar == "2022-01-05" and S.Q.effective_start(cb3) == "2022-01-05", str(cb3.first_full_bar))
    check("1006j j-4: a plain dict has no start and no first_full_bar",
          S.counts_by_bar({"2022-01-02": 1}, ["2022-01-03"]).first_full_bar is None)
    src5 = S.DC.TickerCounts({"2022-01-09": 1, "2022-01-10": 1})
    src5.start = "2022-01-06"       # Thu: first full session is Sun Jan 9
    cb5 = S.counts_by_bar(src5, ["2022-01-06", "2022-01-09", "2022-01-10"])
    check("1006j j-4: Fri/Sat between bars are not trading days, so they do not make the Jan 9 bar partial",
          cb5.first_full_bar == "2022-01-09", str(cb5.first_full_bar))
    src4 = S.DC.TickerCounts({"2022-01-04": 1})
    src4.start = "2022-01-01"
    cb4 = S.counts_by_bar(src4, ["2022-01-03", "2022-01-04"])
    check("1006k k-2: the first bar's bucket has no known lower boundary, so Jan 3 is NOT measured; Jan 4 is the first full bar", cb4.first_full_bar == "2022-01-04", str(cb4.first_full_bar))
    cb4b = S.counts_by_bar(src4, ["2022-01-04"])
    check("1006k k-2: a single bar series has no full bar", cb4b.first_full_bar is None, str(cb4b.first_full_bar))


def test_1006_round2_undefined_rows_counted():
    """P2: bar rows with an undefined feature vector stay out of the pool but are counted per ticker."""
    dates = bar_dates()
    items = {dates[i]: 1 for i in range(260, 700, 3)}
    counts = {"AAA.CA": items}
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["AAA.CA"], dates)
        und = {}
        pool, info = S.training_pool(d, counts, DEC, CPI, und)
        pool0, info0 = S.training_pool(d, counts, DEC, CPI)
        check("1006 r2: the undefined rows are counted per ticker and used + undefined = every bar",
              und.get("AAA.CA", 0) > 0 and info["AAA.CA"] + und["AAA.CA"] == len(dates), str((info, und, len(dates))))
        check("1006 r2: counting changes neither the pool nor the info", pool == pool0 and info == info0)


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
            cache = {"1999-01-04 day": {"n": 99, "c": {}, "fp": "stale"}}    # 1006n G4: an inactive cache entry
            pairs, dropped, fit = S.centres(rows, pool, d, counts, DEC, CPI, cache=cache)
        finally:
            S.Q.QRF = orig
        check("1006n G4: fit_info lists only this run's active fit; the inactive entry stays in the cache",
              list(fit) == ["%s day" % dates[500]] and "1999-01-04 day" in cache and "1999-01-04 day" not in fit, str((fit, list(cache))))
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


def test_1006m_m3_cache_keyed_by_leaf_rule():
    tr, need = [([1.0, 2.0], 0.5)], {"AAA.CA": [1.0, 2.0]}
    f0 = S.fingerprint(tr, 10, need)
    old = S.Q.LEAF_RULE
    S.Q.LEAF_RULE = "bootstrap-indices"      # the rule a cache written before 1006m was produced under
    try:
        f_old = S.fingerprint(tr, 10, need)
    finally:
        S.Q.LEAF_RULE = old
    check("m-3: a cache fingerprint depends on the leaf rule (an old-rule cache is refitted)", f0 != f_old and f0 == S.fingerprint(tr, 10, need))
    cache = {"x": {"n": 1, "fp": f_old, "c": {"AAA.CA": 9.9}}}
    check("m-3: the old-rule fingerprint no longer matches the current one", cache["x"]["fp"] != f0)


def test_1006a_f9_cache_fingerprint():
    dates = bar_dates()
    items = {dates[i]: 1 for i in range(260, 700, 3)}
    counts = {"AAA.CA": items}
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["AAA.CA"], dates)
        pool, _ = S.training_pool(d, counts, DEC, CPI)
        rows = [{"ticker": "AAA.CA", "as_of": dates[500], "horizon": "day", "real": 1.0,
                 "naive_half": 2.0, "v2_sigma": 0.01, "mult": 1.0}]
        fits = []
        orig = S.Q.QRF
        class Count(orig):
            def __init__(self, n_trees=100, **kw):
                fits.append(n_trees)
                super().__init__(n_trees=5, **kw)
        S.Q.QRF = Count
        try:
            cache = {}
            S.centres(rows, pool, d, counts, DEC, CPI, cache=cache)
            S.centres(rows, pool, d, counts, DEC, CPI, cache=cache)
            same = len(fits)
            pool2 = {h: [(m, v, y + 1.0) for (m, v, y) in pool[h]] for h in pool}
            S.centres(rows, pool2, d, counts, DEC, CPI, cache=cache)
            changed = len(fits)
            S.centres(rows, pool2, d, counts, DEC, CPI, n_trees=7, cache=cache)
            trees = len(fits)
        finally:
            S.Q.QRF = orig
    check("1006a F9: unchanged inputs reuse the cache (one fit for two runs)", same == 1, str(fits))
    check("1006a F9: same training count but changed labels refits", changed == 2, str(fits))
    check("1006a F9: a different n_trees refits", trees == 3, str(fits))
    f0 = S.fingerprint([([1.0], 1.0)], 3, {"A": [1.0]})
    old_seed = S.SEED
    S.SEED = old_seed + 1
    try:
        f_seed = S.fingerprint([([1.0], 1.0)], 3, {"A": [1.0]})
    finally:
        S.SEED = old_seed
    check("1006q A3: seed change invalidates cache fingerprint", f0 != f_seed)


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


def test_1006c_c4_cpi_at_cutoff():
    """as_of Friday 2025-08-15 with the last bar Thursday 2025-08-14: a CPI published on Friday is used;
    a cutoff that is a bar date is unchanged."""
    cpi = [{"published": "2025-05-15", "observed": "2025-04-01", "value": 1.0},
           {"published": "2025-06-15", "observed": "2025-05-01", "value": 2.0},
           {"published": "2025-07-15", "observed": "2025-06-01", "value": 3.0},
           {"published": "2025-08-15", "observed": "2025-07-01", "value": 5.0}]
    feat = {"d5": 1, "d21": 2, "r21": 3, "regime": 0, "since_dec": 4, "cpi": 3.0, "cpi_chg": 2.0}
    o_lb, o_df = S.load_bars, S.dense_features
    S.load_bars = lambda store, t: [("2025-08-13", 10.0), ("2025-08-14", 10.5)]
    S.dense_features = lambda cb, dates, decisions, c: [dict(feat), dict(feat)]
    try:
        v_fri, _ = S.scored_vector("st", "AAA", "2025-08-15", {"AAA": {}}, [], cpi)
        v_thu, _ = S.scored_vector("st", "AAA", "2025-08-14", {"AAA": {}}, [], cpi)
    finally:
        S.load_bars, S.dense_features = o_lb, o_df
    check("1006c c-4: a Friday release is used at the Friday cutoff (cpi 5.0, change 4.0)", v_fri[5:] == [5.0, 4.0], str(v_fri))
    check("1006c c-4: a bar-date cutoff uses the release published by then (cpi 3.0, no 4th release so change MISSING)",
          v_thu[5] == 3.0 and v_thu[6] == Q.MISSING, str(v_thu))


def test_1006f_f1_dense_respects_start():
    dates = bar_dates()
    cb = S.counts_by_bar({dates[i]: 1 for i in range(0, 700)}, dates)
    i = 400
    first = dates[i - Q.HIST - 20]
    check("f-1 counts_by_bar carries start (None for a plain dict)", cb.start is None)
    check("f-1 plain: r21 defined at 400", S.dense_features(cb, dates, DEC, CPI)[i]["r21"] is not None)
    src = DC.TickerCounts({dates[k]: 1 for k in range(700)})
    src.start = dates[i - Q.HIST - 19]
    cb2 = S.counts_by_bar(src, dates)
    check("f-1 counts_by_bar keeps the harvest start", cb2.start == src.start)
    dense = S.dense_features(cb2, dates, DEC, CPI)
    check("f-1 dense: harvest start one session after the earliest window session -> r21 None",
          dense[i]["r21"] is None and Q.build_features(cb2, dates, i, DEC, CPI)["r21"] is None)
    src.start = first
    cb3 = S.counts_by_bar(src, dates)
    check("1006h dense: start ON the earliest window session -> it is partial, r21 None in both paths",
          S.dense_features(cb3, dates, DEC, CPI)[i]["r21"] is None and Q.build_features(cb3, dates, i, DEC, CPI)["r21"] is None)
    src.start = dates[i - Q.HIST - 21]
    cb3 = S.counts_by_bar(src, dates)
    check("1006h dense: the bar before the earliest window session is a trading day -> that session is the first full one",
          DC.first_full_session(src.start) == first, (src.start, first))
    check("f-1 dense: start on the bar before the earliest window session -> r21 defined and equal to build_features",
          S.dense_features(cb3, dates, DEC, CPI)[i]["r21"] == Q.build_features(cb3, dates, i, DEC, CPI)["r21"]
          and S.dense_features(cb3, dates, DEC, CPI)[i]["r21"] is not None)


def test_1006g_g5_dense_since_dec_non_session_decision():
    sessions = Q.make_sessions("2023-05-01", "2023-07-31")
    dec = [{"published_date": "2023-06-16", "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
    dense = S.dense_features({}, sessions, dec, [])
    got = {d: dense[sessions.index(d)]["since_dec"] for d in ("2023-06-18", "2023-06-19", "2023-06-20", "2023-06-15")}
    check("g-5: the dense path counts the Sunday 06-18 session after a Friday decision (1, then 2, 3)",
          got == {"2023-06-18": 1, "2023-06-19": 2, "2023-06-20": 3, "2023-06-15": None}, str(got))
    ref = [Q.build_features({}, sessions, i, dec, [])["since_dec"] for i in range(len(sessions))]
    check("g-5: the dense and per-index features agree at every session", [f["since_dec"] for f in dense] == ref)


def _make_caps(root):
    def cap(run, cutoff, tk):
        dd = os.path.join(root, "2026-01-01", run, cutoff, tk)
        os.makedirs(os.path.join(dd, "digest"))
        for f in ("manifest.json", "realised.json"):
            open(os.path.join(dd, f), "w").write("{}")
        open(os.path.join(dd, "digest", "ensemble.json"), "w").write("{}")
        return dd
    return cap("x-cell102", "2025-01-01", "A"), cap("x-cell103", "2025-01-01", "A")


def test_1006g_g1_upper_bound_before_dedup():
    with tempfile.TemporaryDirectory() as root:
        c102, c103 = _make_caps(root)
        got = S.caps_in([root], 91, 102)
        check("1006g g-1: the cell-102 capture survives a lexically later cell-103 rerun", got == [c102], str(got))
        check("1006g g-1: the old selection (lower bound only, then filter) loses it",
              [c for c in S.A.find_captures([root], 91) if S.A.cell_number(c) <= 102] == [])
        seen = []
        class Stop(Exception):
            pass
        def stop(a, b, *rest):
            seen.append(list(a))
            raise Stop()
        saved = (S.RM.load_decisions, S.Q.load_cpi, S.DC.load_counts, S.R.build_rows)
        S.RM.load_decisions = lambda p: ([], 0)
        S.Q.load_cpi = lambda p, s=None: []
        S.DC.load_counts = lambda p: {}
        S.R.build_rows = stop
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    S.main(["--captures", root, "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"])
                except Stop:
                    pass
        finally:
            (S.RM.load_decisions, S.Q.load_cpi, S.DC.load_counts, S.R.build_rows) = saved
        check("1006g g-1: main passes the in-range capture to scoring", seen == [[c102]], str(seen))


def test_1006u_f9_end_unknown_through_counts_by_bar():
    dates = bar_dates()
    src = DC.TickerCounts()
    for d in dates:
        src[d] = 1
    src.end_unknown = True
    cb = S.counts_by_bar(src, dates)
    check("1006u F9: counts_by_bar keeps end_unknown", cb.end_unknown is True)
    dense = S.dense_features(cb, dates, DEC, CPI)
    check("1006u F9: dense features emit no measured d5/d21/r21 for an end_unknown ticker",
          all(f["d5"] is None and f["d21"] is None and f["r21"] is None for f in dense), str(dense[500]))
    ref = Q.build_features(cb, dates, 500, DEC, CPI)
    check("1006u F9: dense equals build_features for end_unknown", dense[500] == ref, str((dense[500], ref)))
    src2 = DC.TickerCounts({d: 1 for d in dates})
    cb2 = S.counts_by_bar(src2, dates)
    check("1006u F9: control: without end_unknown it stays False and features are numeric",
          cb2.end_unknown is False and S.dense_features(cb2, dates, DEC, CPI)[500]["d5"] is not None)


def test_1006i_i1_dense_coverage_end():
    import datetime as _dt
    dates = bar_dates()
    cb = DC.TickerCounts()
    for d in dates:
        cb[d] = 1
    k = 400
    cb.end = _dt.datetime.combine(_dt.date.fromisoformat(dates[k]), _dt.time(14, 30))
    dense = S.dense_features(cb, dates, DEC, CPI)
    check("i-1: dense: the bar at the coverage end is measured, the next bar is undefined (not zero)",
          dense[k]["d5"] is not None and dense[k]["r21"] is not None and dense[k + 1]["d5"] is None
          and dense[k + 1]["d21"] is None and dense[k + 1]["r21"] is None, str((dense[k], dense[k + 1])))
    ref = Q.build_features(cb, dates, k + 1, DEC, CPI)
    check("i-1: dense equals build_features after the end", dense[k + 1] == ref, str((dense[k + 1], ref)))
    cb2 = S.counts_by_bar(cb, dates)
    check("i-1: counts_by_bar keeps the coverage end", cb2.end == cb.end)


def _mk_nested(root, cell=91):
    """worker-runs/<date>/run-cell<N>/backtest/<cutoff>/<TICKER>: a third directory level."""
    cap = os.path.join(root, "worker-runs", "2026-02-13", "run-cell%d" % cell, "backtest", "2025-08-15", "AAA")
    os.makedirs(os.path.join(cap, "digest"))
    for n in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
        open(os.path.join(cap, n), "w").write("{}")
    return cap


def test_1006p_caps_in_recursive():
    with tempfile.TemporaryDirectory() as root:
        cap = _mk_nested(root)
        got = S.caps_in([root], 91, 102)
        check("1006p #6: caps_in finds a capture under worker-runs/<date>/run-cell91/backtest/<cutoff>/<T>", got == [cap], str(got))
        rej = []
        _mk_nested(root, 103)
        got = S.caps_in([root], 91, 102, rej)
        check("1006p #6: a later cell-103 rerun still does not hide the in-range capture", got == [cap], str(got))


def test_1006p_load_bars_keeps_missing_adjclose():
    dates = bar_dates()
    with tempfile.TemporaryDirectory() as d:
        write_store(d, ["AAA.CA"], dates)
        counts = {"AAA.CA": {dates[i]: 1 for i in range(260, 700, 3)}}
        base, _ = S.training_pool(d, counts, DEC, CPI)
        p = os.path.join(d, "AAA_CA.csv")
        lines = open(p).read().split("\n")
        bad = 300
        for k, (idx, junk) in enumerate(((bad, ""),)):
            parts = lines[1 + idx].split(",")
            parts[-1] = junk
            lines[1 + idx] = ",".join(parts)
        open(p, "w").write("\n".join(lines))
        bars = S.load_bars(d, "AAA.CA")
        check("1006p #5: load_bars keeps the row with a missing adjclose (None), positions are not compressed",
              len(bars) == len(dates) and bars[bad][1] is None and bars[bad][0] == dates[bad], str((len(bars), len(dates))))
        pool, _ = S.training_pool(d, counts, DEC, CPI)
        ok = True
        for h, k in S.SESSIONS.items():
            drop = {dates[bad], dates[bad + k]}
            want = [(m, y) for (m, v, y) in base[h] if m not in drop]
            got = [(m, y) for (m, v, y) in pool[h]]
            if want != got:
                ok = False
                print(h, len(want), len(got))
        check("1006p #5: only windows touching the missing endpoint are skipped; every other target is unchanged", ok)
        for junk in ("nan", "-1", "0", "abc"):
            parts = lines[1 + bad].split(",")
            parts[-1] = junk
            lines[1 + bad] = ",".join(parts)
            open(p, "w").write("\n".join(lines))
            b2 = S.load_bars(d, "AAA.CA")
            check("1006p #5: adjclose %r is kept as None" % junk, len(b2) == len(dates) and b2[bad][1] is None)


def test_1006q_a3_model_source_fingerprint():
    original = S._model_code_id
    S._model_code_id = lambda: "different-code"
    try:
        altered = S.fingerprint([([1.0], 1.0)], 3, {"A": [1.0]})
    finally:
        S._model_code_id = original
    base = S.fingerprint([([1.0], 1.0)], 3, {"A": [1.0]})
    check("1006q A3: model source digest invalidates cache fingerprint", altered != base)


def test_1006q_f8_missing_repair_session():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "COMI_CA.csv")
        with open(p, "w") as f:
            f.write("date,adjclose\n2024-04-30,10\n2024-05-02,11\n")
        try:
            S.load_bars(d, "COMI.CA")
            ok = False
        except S.MissingSession:
            ok = True
        check("1006q F8: missing date known to repair table is refused", ok)


def _capture_main(mod, argv, patches):
    saved = [(o, k, getattr(o, k)) for o, k, _ in patches]
    for o, k, v in patches:
        setattr(o, k, v)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = mod.main(argv)
    finally:
        for o, k, v in saved:
            setattr(o, k, v)
    return rc, buf.getvalue()


def test_1006p_b6_b7_repairs_and_rejects():
    seen = {}
    def caps_in(roots, lo, hi, rejects=None):
        seen["rejects"] = rejects
        if rejects is not None:
            rejects.append("incomplete capture /x/2025-08-15/AAA: missing realised.json")
        return ["/x/c"]
    def build_rows(caps, refs, repairs=None, **kw):
        seen["repairs"] = repairs
        if repairs is not None:
            repairs.append("/x/c: realised window rebuilt from price.csv")
            return [], ["/x/d: no price file"]
        return [], ["/x/c: realised window rebuilt from price.csv", "/x/d: no price file"]
    patches = [(S.RM, "load_decisions", lambda p: ([], 0)), (S.Q, "load_cpi", lambda p, s=None: []),
               (S.DC, "load_counts", lambda p: {}), (S, "caps_in", caps_in), (S.R, "build_rows", build_rows),
               (S, "training_pool", lambda *a, **k: ({}, {})), (S, "centres", lambda *a, **k: ([], [], {}))]
    rc, out = _capture_main(S, ["--captures", "x", "--store", "x", "--harvest", "x", "--decisions", "x", "--cpi", "x"], patches)
    check("1006p B7: main passes a rejects list to caps_in", isinstance(seen.get("rejects"), list), str(seen))
    check("1006p B7: an incomplete in-range capture is listed in EXCLUSIONS",
          "excluded: incomplete capture /x/2025-08-15/AAA: missing realised.json" in out, out)
    check("1006p B6: main passes a repairs list to build_rows", isinstance(seen.get("repairs"), list), str(seen))
    check("1006p B6: a rebuilt-window notice is a repair, not an exclusion",
          "excluded: /x/c: realised window rebuilt" not in out and "exclusions=2" in out and "REPAIRS" in out, out)


def test_1006y_f7_repairs_only_scored():
    pairs = [{"ticker": "AAA.CA", "as_of": "2025-08-15", "horizon": "1d"}]
    good = "/x/2025-08-15/AAA.CA: realised window rebuilt to 21 sessions from price.csv"
    bad = "/x/2025-08-15/BBB.CA: realised window rebuilt to 21 sessions from price.csv"
    other = "/x/2025-08-16/AAA.CA: realised window rebuilt to 21 sessions from price.csv"
    sc, un = S.split_repairs([good, bad, other], pairs)
    check("1006y F7: only repairs of captures with a scored pair go under the REPAIRS heading", sc == [good] and un == [bad, other], str((sc, un)))
    check("1006y F7: no pairs -> nothing is claimed scored", S.split_repairs([good], [])[0] == [])


def main():
    test_1006p_b6_b7_repairs_and_rejects()

    test_1006q_a3_model_source_fingerprint()
    test_1006q_f8_missing_repair_session()
    test_1006p_caps_in_recursive()
    test_1006p_load_bars_keeps_missing_adjclose()
    test_1006g_g1_upper_bound_before_dedup()
    test_1006i_i1_dense_coverage_end()
    test_1006u_f9_end_unknown_through_counts_by_bar()
    test_1006g_g5_dense_since_dec_non_session_decision()
    test_1006f_f1_dense_respects_start()
    test_dense_equals_build_features()
    test_1006c_c4_cpi_at_cutoff()
    test_counts_roll()
    test_1006j_j4_partial_bucket_after_remap()
    test_pool_walk_forward_and_scored_rows()
    test_1006_round2_undefined_rows_counted()
    test_1006a_f9_cache_fingerprint()
    test_1006m_m3_cache_keyed_by_leaf_rule()
    test_boot_and_refusals()
    test_1006y_f7_repairs_only_scored()
    print("test_score_qrf_centre_91plus: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
