#!/usr/bin/env python3
"""Tests for scripts/score_qrf_centre_91plus.py on fixed synthetic inputs
(no real prices, captures or harvest)."""
import contextlib
import datetime as dt
import io
import json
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


def test_986i_dense_r21_gated_on_measured_history():
    dates = bar_dates()
    ed = Q.HIST + 20
    k = 300
    cb0 = {dates[k + 5]: 4, dates[k + ed + 3]: 2}
    counts = S.DC.TickerCounts(cb0)
    counts.start = dates[k]
    cb = S.counts_by_bar(counts, dates)
    check("986i: counts_by_bar keeps the harvest start", cb.start == dates[k])
    dense = S.dense_features(cb, dates, DEC, CPI)
    ref = [Q.build_features(cb, dates, i, DEC, CPI) for i in (k + ed - 1, k + ed, k + ed + 4)]
    got = [dense[i] for i in (k + ed - 1, k + ed, k + ed + 4)]
    check("986i: dense features equal build_features with a start", got == ref)
    check("986i: r21 None before the window is measured, defined from the start",
          dense[k + ed - 1]["r21"] is None and dense[k + ed + 4]["r21"] is not None)
    plain = S.dense_features(dict(cb0), dates, DEC, CPI)
    check("986i: without a start the DATA_START rule gives r21 there (old behaviour)",
          plain[k + ed - 1]["r21"] is not None)


def test_986e_b_dense_friday_decision_counts_one():
    dates = bar_dates()
    d = dates[300]
    fri = (dt.date.fromisoformat(d) + dt.timedelta(days=-2)).isoformat()   # a Sunday session minus 2 days: Friday
    while dt.date.fromisoformat(fri).weekday() != 4:
        d = dates[dates.index(d) + 1]
        fri = (dt.date.fromisoformat(d) + dt.timedelta(days=-2)).isoformat()
    dec = [{"published_date": fri, "change_bps": -50, "source_url": "u", "source_name": "n"}]
    i = dates.index(d)   # the first session after the Friday
    dense = S.dense_features({}, dates, dec, [])
    ref = Q.build_features({}, dates, i, dec, [])
    check("986e B: the dense since_dec is 1 on the first session after a Friday decision", dense[i]["since_dec"] == 1, str(dense[i]["since_dec"]))
    check("986e B: dense and build_features agree there", dense[i]["since_dec"] == ref["since_dec"] == 1)


def test_986c_p2_dense_matches_at_the_data_start_boundary():
    days = [(dt.date(2021, 12, 1) + dt.timedelta(n)).isoformat() for n in range(800)]
    kd = days.index(Q.DATA_START)
    ed = Q.HIST + 20
    cb = {days[kd + ed - 1]: 5, days[kd + ed]: 5, days[kd + ed + 1]: 2, days[kd + ed - 30]: 7}
    dense = S.dense_features(cb, days, DEC, CPI)
    ok = True
    for i in (kd + ed - 1, kd + ed, kd + ed + 1):
        if dense[i] != Q.build_features(cb, days, i, DEC, CPI):
            ok = False
    check("986c P2: dense equals build_features around the DATA_START boundary", ok)
    check("986c P2: dense r21 None one bar before the boundary, defined on it",
          dense[kd + ed - 1]["r21"] is None and dense[kd + ed]["r21"] is not None)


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


def test_986a_g7_cache_identity():
    """Cached centres are reused only when model settings, training rows and
    the scored vector match."""
    orig_sv, orig_q = S.scored_vector, S.Q.QRF
    fits = []

    class Fake:
        def __init__(self, n_trees=100, seed=0, **kw):
            fits.append(n_trees)

        def fit(self, X, y):
            return self

        def quantile(self, x, q):
            return x[0]
    S.Q.QRF = Fake
    vec = {"v": [0.5]}
    S.scored_vector = lambda store, t, a, c, d, p: (list(vec["v"]), None)
    rows = [{"ticker": "AAA", "as_of": "2025-08-15", "horizon": "day", "real": 1.0,
             "naive_half": 2.0, "v2_sigma": 0.01, "mult": 1.0}]
    pool = {"day": [("2025-08-01", [float(i)], 0.01 * i) for i in range(9)], "week": [], "month": []}
    try:
        cache = {}
        pairs, _, _ = S.centres(rows, pool, None, None, None, None, cache=cache)
        e = cache["2025-08-15 day"]
        check("986a G7: first call fits once and stores identity and vector fingerprints",
              fits == [100] and e.get("id") and e["xs"].get("AAA") and pairs[0]["centre"] == 0.5, str(cache))
        S.centres(rows, pool, None, None, None, None, cache=cache)
        check("986a G7: unchanged inputs resume without a refit", fits == [100], str(fits))
        S.centres(rows, pool, None, None, None, None, n_trees=5, cache=cache)
        check("986a G7: a 5-tree run does not reuse 100-tree centres (and vice versa)", fits == [100, 5], str(fits))
        p100, _, _ = S.centres(rows, pool, None, None, None, None, n_trees=100, cache=cache)
        check("986a G7: back to 100 trees refits (the entry now holds the 5-tree identity)", fits == [100, 5, 100], str(fits))
        pool2 = dict(pool, day=pool["day"] + [("2025-08-02", [7.0], 0.5)])
        S.centres(rows, pool2, None, None, None, None, cache=cache)
        check("986a G7: a changed training row invalidates the entry", len(fits) == 4, str(fits))
        vec["v"] = [0.8]
        p2, _, _ = S.centres(rows, pool2, None, None, None, None, cache=cache)
        check("986a G7: a changed scored feature vector is refitted, not served stale",
              len(fits) == 5 and p2[0]["centre"] == 0.8, str((fits, p2[0]["centre"])))
        legacy = {"2025-08-15 day": {"n": 9, "c": {"AAA": -9.0}}}
        p3, _, _ = S.centres(rows, pool2, None, None, None, None, cache=legacy)
        check("986a G7: an entry with no fingerprints is never reused", len(fits) == 6 and p3[0]["centre"] == 0.8)
        # a ticker added later reuses the same fit identity but fits for the new vector
        rows2 = rows + [dict(rows[0], ticker="BBB")]
        S.centres(rows2, pool2, None, None, None, None, cache=cache)
        check("986a G7: a second ticker on a cached fit is computed, the first is kept",
              set(cache["2025-08-15 day"]["c"]) == {"AAA", "BBB"}, str(cache))
    finally:
        S.scored_vector, S.Q.QRF = orig_sv, orig_q


def test_986a_g5_needs_fit():
    pool = {"day": [("2025-08-01", [float(i)], 0.1 * i) for i in range(5)], "week": [], "month": []}
    need = {"AAA": [0.5], "BBB": [0.6]}
    tr = [(v, y) for (m, v, y) in pool["day"] if m <= "2025-08-15"]
    tid = S.train_identity(tr, 100)
    good = {"2025-08-15 day": {"n": 5, "id": tid, "c": {"AAA": 1.0, "BBB": 2.0},
                               "xs": {t: S.vector_identity(v) for t, v in need.items()}}}
    check("986a G5: every scorable ticker cached: no fit left", S.needs_fit("2025-08-15", "day", need, pool, good) is False)
    part = {"2025-08-15 day": dict(good["2025-08-15 day"], c={"AAA": 1.0})}
    check("986a G5: a scorable ticker with no cached centre: a fit remains", S.needs_fit("2025-08-15", "day", need, pool, part) is True)
    check("986a G5: no scorable ticker (all unscorable): complete with an empty cache", S.needs_fit("2025-08-15", "day", {}, pool, {}) is False)
    check("986a G5: no training rows: nothing can be fitted, complete", S.needs_fit("2025-08-15", "week", need, pool, {}) is False)
    stale = {"2025-08-15 day": dict(good["2025-08-15 day"], id="x" * 64)}
    check("986a G5: a cached entry with another identity still needs a fit", S.needs_fit("2025-08-15", "day", need, pool, stale) is True)
    check("986a G5: no cache entry at all needs a fit", S.needs_fit("2025-08-15", "day", need, pool, {}) is True)


def _two_cell_tree(root):
    """Same (cutoff, ticker) twice: run-a-cell91 (in range) and run-z-cell103 (out of range, lexically later)."""
    out = {}
    for run, cell in (("run-a", 91), ("run-z", 103)):
        d = os.path.join(root, "%s-cell%d" % (run, cell), "2026-01-01", "AAA.CA")
        os.makedirs(os.path.join(d, "digest"))
        for fn in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(d, fn), "w").write("{}")
        out[cell] = d
    return out


def test_986d_p3_cell_bounds_before_dedup():
    import tempfile as _tf
    with _tf.TemporaryDirectory() as root:
        d = _two_cell_tree(root)
        got = S.A.find_captures([root], 91, 102)
        check("986d P3: find_captures with both bounds keeps the in-range cell91 capture", got == [d[91]], str(got))
        check("986d P3: with no upper bound the lexically later cell103 still wins (ranking unchanged)",
              S.A.find_captures([root], 91) == [d[103]])
        check("986d P3: among in-range captures the lexically latest path still wins",
              S.A.find_captures([root], 91, 103) == [d[103]])
    with _tf.TemporaryDirectory() as root2:
        got2 = {}
        for run, cell in (("run-a", 95), ("run-b", 91)):
            p = os.path.join(root2, "%s-cell%d" % (run, cell), "2026-01-01", "AAA.CA")
            os.makedirs(os.path.join(p, "digest"))
            for fn in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
                open(os.path.join(p, fn), "w").write("{}")
            got2[cell] = p
        check("986d P3: inside the range the lexically latest path wins (run-b-cell91 over run-a-cell95)",
              S.A.find_captures([root2], 91, 102) == [got2[91]], str(S.A.find_captures([root2], 91, 102)))
    with _tf.TemporaryDirectory() as root:
        d = _two_cell_tree(root)
        seen = []
        class Stop(Exception):
            pass
        def fake_build(caps, *a, **k):
            seen.append(list(caps))
            raise Stop()
        saved = (S.R.build_rows, S.RM.load_decisions, S.Q.load_cpi, S.DC.load_counts)
        S.R.build_rows = fake_build
        S.RM.load_decisions = lambda p: ([], 0)
        S.Q.load_cpi = lambda p: []
        S.DC.load_counts = lambda p: {}
        try:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    S.main(["--captures", root, "--store", "/x", "--harvest", "/x", "--decisions", "/x", "--cpi", "/x"])
            except Stop:
                pass
        finally:
            S.R.build_rows, S.RM.load_decisions, S.Q.load_cpi, S.DC.load_counts = saved
        check("986d P3: the centre scorer scores the cell91 capture, not nothing", seen == [[d[91]]], str(seen))


def test_986c_p3_rebuild_notes_not_exclusions():
    note = S.R.RebuildNote("/c/1: realised window rebuilt to 21 sessions from price.csv")
    same_words = "/c/2: realised window rebuilt to 21 sessions from price.csv"
    fail = "/c/3: scoring failed: boom"
    rebuilt, removed = S.split_gaps([note, same_words, fail])
    check("986c P3: rebuild notes split from removals by record type", rebuilt == [note] and removed == [same_words, fail], str((rebuilt, removed)))
    saved = (S.R.build_rows, S.A.find_captures, S.A.cell_number, S.RM.load_decisions, S.Q.load_cpi,
             S.DC.load_counts, S.training_pool, S.centres)
    S.R.build_rows = lambda caps, *a, **k: ([], [note, fail])
    S.A.find_captures = lambda *a, **k: ["/c/cell91/x"]
    S.A.cell_number = lambda c: 91
    S.RM.load_decisions = lambda p: ([], 0)
    S.Q.load_cpi = lambda p: []
    S.DC.load_counts = lambda p: {}
    S.training_pool = lambda *a, **k: ({}, {})
    S.centres = lambda *a, **k: ([], ["dropped: row Z"], {})
    try:
        import tempfile as _tf
        with _tf.TemporaryDirectory() as d:
            jf = os.path.join(d, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = S.main(["--captures", "/x", "--store", "/x", "--harvest", "/x", "--decisions", "/x", "--cpi", "/x", "--json", jf])
            out = buf.getvalue(); js = json.load(open(jf))
    finally:
        (S.R.build_rows, S.A.find_captures, S.A.cell_number, S.RM.load_decisions, S.Q.load_cpi,
         S.DC.load_counts, S.training_pool, S.centres) = saved
    head, _, tail = out.partition("EXCLUSIONS (every one listed")
    check("986c P3: exclusion count counts removals only (2: one gap + one dropped row)", "exclusions=2 " in out, out)
    check("986c P3: the rebuild note is printed under REBUILT WINDOWS, not in the exclusion list",
          "rebuilt: /c/1" in head and "/c/1" not in tail, out)
    check("986c P3: JSON: excluded lacks the note, rebuilt_captures has it",
          not any("/c/1" in e for e in js["excluded"]) and len(js["excluded"]) == 2 and js["rebuilt_captures"] == [str(note)], str(js["excluded"]))


def test_986_3_fit_info_current_keys_only():
    orig_sv, orig_q = S.scored_vector, S.Q.QRF
    class Fake:
        def __init__(self, n_trees=100, seed=0, **kw): pass
        def fit(self, X, y): return self
        def quantile(self, x, q): return x[0]
    S.Q.QRF = Fake
    S.scored_vector = lambda store, t, a, c, d, p: ([0.5], None)
    rows = [{"ticker": "AAA", "as_of": "2025-08-15", "horizon": "day", "real": 1.0,
             "naive_half": 2.0, "v2_sigma": 0.01, "mult": 1.0}]
    pool = {"day": [("2025-08-01", [float(i)], 0.01 * i) for i in range(9)], "week": [], "month": []}
    try:
        cache = {"2020-01-01 week": {"n": 77, "id": "old", "c": {"ZZZ": 1.0}, "xs": {}}}
        pairs, dropped, info = S.centres(rows, pool, None, None, None, None, cache=cache)
    finally:
        S.scored_vector, S.Q.QRF = orig_sv, orig_q
    check("986-3: fit_info lists only this run's fit", info == {"2025-08-15 day": 9}, str(info))
    check("986-3: the inactive cache entry stays in the cache for resume", cache.get("2020-01-01 week", {}).get("n") == 77, str(cache))
    check("986-3: pairs and dropped are unchanged (one pair, nothing dropped)", len(pairs) == 1 and dropped == [], str((len(pairs), dropped)))


def test_986k_k3_known_missing_sessions_refused():
    def store_with(rows):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "COMI_CA.csv"), "w") as f:
            f.write("date,adjclose\n")
            for dd, v in rows:
                f.write("%s,%s\n" % (dd, v))
        return d
    base = [("2024-04-30", "10"), ("2024-05-02", "11"), ("2024-06-27", "12"), ("2024-07-02", "13")]
    for label, rows in (("absent row", base), ("empty adjclose",
                        base + [("2024-05-01", ""), ("2024-07-01", "12.5")])):
        try:
            S.load_bars(store_with(rows), "COMI.CA"); got = None
        except S.MissingSession as e:
            got = str(e)
        check("986k k-3: %s on 2024-05-01 is refused, naming ticker and date" % label,
              got is not None and "COMI.CA" in got and "2024-05-01" in got, str(got))
    ok = base + [("2024-05-01", "10.5"), ("2024-07-01", "12.5")]
    check("986k k-3: with both sessions present the bars load",
          len(S.load_bars(store_with(ok), "COMI.CA")) == 6)
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "NVDA.csv"), "w") as f:
        f.write("date,adjclose\n2024-04-30,1\n2024-05-02,2\n")
    check("986k k-3: a ticker with no repair entry is not refused (no other date is invented)",
          len(S.load_bars(d, "NVDA")) == 2)
    check("986k k-3: a file that ends before the date is not refused",
          len(S.load_bars(store_with([("2024-04-01", "1"), ("2024-04-30", "2")]), "COMI.CA")) == 2)
    check("986k k-3: the repair table is the backtest.py table (no second copy)",
          S.BT.EGX_CLOSE_REPAIRS is __import__("backtest").EGX_CLOSE_REPAIRS)


def main():
    test_986d_p3_cell_bounds_before_dedup()
    test_986k_k3_known_missing_sessions_refused()
    test_dense_equals_build_features()
    test_986e_b_dense_friday_decision_counts_one()
    test_986i_dense_r21_gated_on_measured_history()
    test_986c_p2_dense_matches_at_the_data_start_boundary()
    test_counts_roll()
    test_pool_walk_forward_and_scored_rows()
    test_boot_and_refusals()
    test_986a_g7_cache_identity()
    test_986a_g5_needs_fit()
    test_986c_p3_rebuild_notes_not_exclusions()
    test_986_3_fit_info_current_keys_only()
    print("test_score_qrf_centre_91plus: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
