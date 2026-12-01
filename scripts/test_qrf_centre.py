#!/usr/bin/env python3
"""Tests for scripts/qrf_centre.py (INS-IMPROVE-176). Standalone, stdlib
only, fixed synthetic inputs (no repo data, no returns)."""
import datetime as dt
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import disclosure_counts as DC
import qrf_centre as Q  # noqa: E402

CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


def step_data():
    X, y = [], []
    for i in range(120):
        x = float(i % 10)
        X.append([x, float(i % 3)])
        y.append((0.0 if x < 5 else 10.0) + (i % 4) * 0.01)
    return X, y


def test_qrf():
    X, y = step_data()
    a = Q.QRF(n_trees=20, mtry=2).fit(X, y)
    b = Q.QRF(n_trees=20, mtry=2).fit(X, y)
    check("same seed, same median", a.quantile([2.0, 0.0], 0.5) == b.quantile([2.0, 0.0], 0.5))
    check("same seed, same weights", a.weights([8.0, 1.0]) == b.weights([8.0, 1.0]))
    check("low side median near 0", abs(a.quantile([2.0, 0.0], 0.5)) < 0.1,
          a.quantile([2.0, 0.0], 0.5))
    check("high side median near 10", abs(a.quantile([8.0, 1.0], 0.5) - 10.0) < 0.1)
    q = [a.quantile([8.0, 1.0], p) for p in (0.1, 0.5, 0.9)]
    check("quantiles ordered", q[0] <= q[1] <= q[2])
    w = a.weights([2.0, 0.0])
    check("weights sum to 1", abs(sum(w.values()) - 1.0) < 1e-9, sum(w.values()))
    c = Q.QRF(n_trees=20, mtry=2, seed=1).fit(X, y)
    check("default seed constant", Q.SEED == 20261125 and a.seed == 20261125)
    check("other seed builds a different forest", c.weights([8.0, 1.0]) != a.weights([8.0, 1.0]))
    try:
        Q.QRF(n_trees=2).fit([[1.0]], [float("nan")])
        check("non-finite target rejected", False)
    except ValueError:
        check("non-finite target rejected", True)
    check("centre_prediction is the median",
          Q.centre_prediction(X, y, [2.0, 0.0], n_trees=20) < 1.0)


def test_1006m_m3_leaves_hold_original_rows():
    import random as _r
    # the review's case: identical predictors, targets [0,10,20], bootstrap draws [2,2,0]
    X3, y3 = [[1.0], [1.0], [1.0]], [0.0, 10.0, 20.0]
    tree = Q._build(X3, y3, [2, 2, 0], _r.Random(1), 1, 5, 12, 0, 16)
    check("m-3: before populating, the leaf holds the bootstrap draws (duplicates, row 1 missing)",
          sorted(tree.rows) == [0, 2, 2])
    Q._populate(tree, X3)
    check("m-3: after populating, the leaf holds each original row once, out-of-bag row included", sorted(tree.rows) == [0, 1, 2], str(tree.rows))
    m = Q.QRF(n_trees=1, min_leaf=5)
    m.y, m.trees = list(y3), [tree]
    check("m-3: the weights are equal per original row and the median is 10 (it was 20 with the draws)",
          m.weights([1.0]) == {0: 1 / 3.0, 1: 1 / 3.0, 2: 1 / 3.0} and m.quantile([1.0], 0.5) == 10.0, str(m.weights([1.0])))
    # the real fit: every tree's leaves partition the original rows exactly once
    X, y = step_data()
    f = Q.QRF(n_trees=8, mtry=2, min_leaf=5).fit(X, y)
    ok = True
    for tr in f.trees:
        got = sorted(i for lf in Q._leaves(tr) for i in lf.rows)
        ok = ok and got == list(range(len(X))) and all(lf.rows for lf in Q._leaves(tr))
    check("m-3: in a fitted forest each tree's leaves hold every original row exactly once and none is empty", ok)
    # routing is by the split rule: a row lies in the leaf its own features reach
    tr = f.trees[0]
    check("m-3: every original row sits in the leaf its features reach",
          all(i in Q._leaf(tr, X[i]) for i in range(len(X))))
    w = f.weights([2.0, 0.0])
    check("m-3: weights still sum to 1", abs(sum(w.values()) - 1.0) < 1e-9)
    check("m-3: the leaf rule is a versioned constant", isinstance(Q.LEAF_RULE, str) and Q.LEAF_RULE)


def test_walk_forward():
    pos = list(range(0, 130))
    for h, ok_last in ((1, 99), (5, 95), (21, 79)):
        el = Q.eligible_training(pos, 100, h)
        check("h=%d last eligible start" % h, max(el) == ok_last, max(el))
        check("h=%d window ends by cutoff" % h, all(s + h <= 100 for s in el))
    check("start 96 excluded at h=5", 96 not in Q.eligible_training(pos, 100, 5))
    check("start 95 included at h=5", 95 in Q.eligible_training(pos, 100, 5))


def test_features():
    sessions = Q.make_sessions("2021-12-01", "2023-06-30")
    check("sessions are Sun-Thu", all(__import__("datetime").date.fromisoformat(s).weekday() in (6, 0, 1, 2, 3) for s in sessions))
    i = sessions.index("2023-06-15")
    counts = {sessions[i]: 2, sessions[i - 1]: 1, sessions[i - 30]: 4}
    dec = [{"published_date": "2023-03-30", "change_bps": 200.0, "source_url": "u", "source_name": "n"},
           {"published_date": "2023-06-14", "change_bps": -100.0, "source_url": "u", "source_name": "n"}]
    cpi = [{"value": v, "observed": o, "published": p} for v, o, p in (
        (30.0, "2023-01", "2023-02-10"), (31.0, "2023-02", "2023-03-10"),
        (32.0, "2023-03", "2023-04-10"), (33.0, "2023-04", "2023-05-10"),
        (99.0, "2023-05", "2023-06-15"))]
    f = Q.build_features(counts, sessions, i, dec, cpi)
    check("d5 counts last 5 sessions incl cutoff", f["d5"] == 3, f["d5"])
    check("d21 excludes item 30 sessions back", f["d21"] == 3, f["d21"])
    check("regime easing from the next session after 14 Jun", f["regime"] == Q.REGIMES["easing"], f["regime"])
    check("since_dec counts sessions since 2023-06-14", f["since_dec"] == 1, f["since_dec"])
    check("cpi published on as_of is usable, latest point in time", f["cpi"] == 99.0, f["cpi"])
    check("cpi change vs 3 releases earlier", f["cpi_chg"] == 99.0 - 31.0, f["cpi_chg"])
    j = sessions.index("2023-06-14")
    g = Q.build_features(counts, sessions, j, dec, cpi)
    check("decision day itself still previous regime", g["regime"] == Q.REGIMES["tightening"], g["regime"])
    check("cpi published after as_of excluded", g["cpi"] == 33.0, g["cpi"])
    check("r21 is None before 250 sessions of history",
          Q.build_features(counts, sessions, 100, dec, cpi)["r21"] is None)
    check("r21 defined at 2023-06-15 with history and nonzero mean", f["r21"] is not None)
    k = len(sessions) - 1
    per = {s: 1 for s in sessions[k - 270:k + 1]}
    h = Q.build_features(per, sessions, k, dec, cpi)
    check("r21 = d21 / own mean trailing 21-session count over the preceding 250 sessions (all windows full: 1.0)",
          abs(h["r21"] - 21 / 21.0) < 1e-9, h["r21"])
    # 1006a F3: an item on session k-3 lies in only 3 of the 250 trailing windows
    # (j = k-3..k-1), so the registered m = 3/250, while 21 x the mean daily count
    # would give 21/250. d21 at k is 2 (items k-3 and k).
    per2 = {sessions[k - 3]: 1, sessions[k]: 1}
    h2 = Q.build_features(per2, sessions, k, dec, cpi)
    check("1006a F3: r21 uses 1/250 of the summed trailing windows (m = 3/250)",
          h2["r21"] is not None and abs(h2["r21"] - 2.0 / (3.0 / 250.0)) < 1e-9, h2["r21"])
    check("r21 None when 250-back is before data start",
          Q.build_features({x: 1 for x in sessions}, sessions, sessions.index("2022-12-01"), dec, cpi)["r21"] is None)
    check("since_dec at 06-14 ignores the same-day decision", g["since_dec"] > 40, g["since_dec"])


def test_vector():
    f = {"d5": 1, "d21": 2, "r21": 1.5, "regime": 2, "since_dec": 3, "cpi": None, "cpi_chg": None}
    v = Q.to_vector(f)
    check("missing cpi is the MISSING level", v[5] == Q.MISSING and v[6] == Q.MISSING)
    f2 = dict(f, r21=None)
    check("undefined r21 makes the row unusable", Q.to_vector(f2) is None)
    check("regime None unusable", Q.to_vector(dict(f, regime=None)) is None)


def test_cells():
    with tempfile.TemporaryDirectory() as d:
        def cell(n, rows, raw=None):
            with open(os.path.join(d, "cell%d_score_v2.json" % n), "w") as fh:
                fh.write(raw if raw is not None else json.dumps({"forecasts_detail": rows}))
        row = lambda t, a, h: {"ticker": t, "as_of": a, "horizon": h}
        cell(1, [row("ETEL.CA", "2023-12-29", "day"), row("ETEL.CA", "2023-12-29", "week")])
        cell(90, [row("COMI.CA", "2024-03-31", "day")])
        cell(91, None, raw="{not json")
        cell(102, None, raw="{not json")
        keys = Q.cell_keys(d)
        check("cells 1 and 90 read, one row per ticker/as_of", keys == [
            (1, "ETEL.CA", "2023-12-29"), (90, "COMI.CA", "2024-03-31")], keys)
        check("cell 91+ never opened (invalid JSON does not raise)", True)
        dec = [{"published_date": "2022-03-21", "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
        counts = {"ETEL.CA": {"2023-06-01": 1, "2023-12-28": 1}}
        rows = Q.coverage(d, counts, dec, [])
        r0 = rows[0]
        check("Friday as_of uses prior Thursday session", r0["session_used"] == "2023-12-28", r0)
        check("harvest ticker has a usable vector", r0["usable_vector"] is True, r0)
        check("cpi absent is reported, not filled", r0["feature_defined"]["cpi"] is False)
        check("ticker without a harvest file listed as such", rows[1]["has_harvest"] is False)
        check("no train rows computed without harvest", "train_rows" not in rows[1])
        check("train rows grow with horizon shorter", r0["train_rows"]["day"] > r0["train_rows"]["month"], r0["train_rows"])


def test_1006b_3_coverage_empty():
    # 1006b-3: an empty cells directory has no keys; coverage returns [] instead of max() of nothing
    d = tempfile.mkdtemp()
    try:
        r = Q.coverage(d, {}, [], []); err = None
    except ValueError as e:
        r, err = None, e
    check("1006b-3: coverage() on a directory with no cell files returns []", r == [], str(err))


def test_1006d_d6_disclosure_proximity():
    # decision on Tue 2023-06-13? use the registered example: Wed 2023-06-14; sessions Sun-Thu
    dec = [{"published_date": "2023-06-14", "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
    per = {"2023-06-11": 1,   # Sun, 3 sessions before: not near
           "2023-06-13": 2,   # Tue, one before: near
           "2023-06-14": 3,   # the decision day itself: near
           "2023-06-15": 4,   # Thu, one after: near
           "2023-06-18": 5}   # Sun, two after: not near
    px = Q.disclosure_proximity({"T.CA": per}, dec)
    check("d-6: items within one session of the decision date (2+3+4) are counted, others not",
          px["items_total"] == 15 and px["items_near_decision"] == 9 and px["items_near_either"] == 9
          and px["items_near_closure"] == 0 and px["decisions_used"] == 1, str(px))
    # a decision on a non-session day (Fri 2023-06-16): the sessions either side are near
    dec2 = [{"published_date": "2023-06-16", "change_bps": 50.0, "source_url": "u", "source_name": "n"}]
    px2 = Q.disclosure_proximity({"T.CA": {"2023-06-14": 1, "2023-06-15": 2, "2023-06-18": 4, "2023-06-19": 8}}, dec2)
    check("d-6: a non-session decision date counts the session before (Thu) and after (Sun) only",
          px2["items_near_decision"] == 6, str(px2))
    # a listed closure (Sun 2023-06-18: Thu 15th 4 + Sun 18th 5 = 9) is counted separately, an unusable decision is not used, no drops
    bad = {"published_date": "2023-06-14", "change_bps": None, "source_url": "u", "source_name": "n"}
    px3 = Q.disclosure_proximity({"T.CA": per}, [bad], closures=["2023-06-18"])
    check("d-6: a closure window is counted on its own; an unusable decision does not count",
          px3["items_near_decision"] == 0 and px3["items_near_closure"] == 9 and px3["items_near_either"] == 9
          and px3["items_total"] == 15 and px3["closures_listed"] == 1, str(px3))
    check("d-6: two decisions near one item count it once",
          Q.disclosure_proximity({"T.CA": {"2023-06-14": 7}}, dec + [dict(dec[0], published_date="2023-06-13")])["items_near_decision"] == 7)
    px4 = Q.disclosure_proximity({"T.CA": {"2023-06-14": 7}}, dec, closures=["2023-06-15"])
    check("d-6: an item near both a decision and a closure is in near_either once",
          px4["items_near_decision"] == 7 and px4["items_near_closure"] == 7 and px4["items_near_either"] == 7, str(px4))
    check("d-6: no items gives zeros", Q.disclosure_proximity({}, dec)["items_near_either"] == 0)


def test_1006d_d6_main_prints_it():
    import contextlib, io
    d = tempfile.mkdtemp()
    cells, harv = os.path.join(d, "cells"), os.path.join(d, "harv")
    os.makedirs(cells); os.makedirs(harv)
    with open(os.path.join(harv, "T.jsonl"), "w") as f:
        for i, dd in enumerate(("13-Jun-2023 10:00", "14-Jun-2023 10:00", "20-Jun-2023 10:00")):
            f.write(json.dumps({"id": str(i), "date": dd}) + "\n")
    dp = os.path.join(d, "dec.json")
    json.dump([{"published_date": "2023-06-14", "change_bps": 100.0, "source_url": "u", "source_name": "n"}], open(dp, "w"))
    cp = os.path.join(d, "cpi.csv"); open(cp, "w").write("date,value\n")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            Q.main(["--cells", cells, "--harvest", harv, "--decisions", dp, "--cpi", cp])
        except Exception as e:
            print("EXC", e)
    out = buf.getvalue()
    check("d-6: the CLI prints the proximity diagnostic from the loaded counts and decisions",
          "disclosure_proximity" in out and "items_total=3" in out and "near_cbe_decision=2" in out, out[-500:])


def test_1006_round2_json_keeps_cpi_skipped():
    import contextlib, io
    d = tempfile.mkdtemp()
    cells, harv = os.path.join(d, "cells"), os.path.join(d, "harv")
    os.makedirs(cells); os.makedirs(harv)
    with open(os.path.join(harv, "T.jsonl"), "w") as f:
        f.write(json.dumps({"id": "0", "date": "13-Jun-2023 10:00"}) + "\n")
    dp = os.path.join(d, "dec.json")
    json.dump([{"published_date": "2023-06-14", "change_bps": 100.0, "source_url": "u", "source_name": "n"}], open(dp, "w"))
    cp = os.path.join(d, "cpi.csv")
    open(cp, "w").write("date,value\nnot-a-date,3.0\n")
    out = os.path.join(d, "o.json")
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        Q.main(["--cells", cells, "--harvest", harv, "--decisions", dp, "--cpi", cp, "--json", out])
    doc = json.load(open(out))
    printed = buf.getvalue().split("CPI ROWS SKIPPED AT LOAD")[1].split("\n")[0]
    n = int(printed.split(":")[1])
    check("1006 r2: --json carries the same cpi_skipped list the console prints",
          "cpi_skipped" in doc and len(doc["cpi_skipped"]) == n and n >= 1, str((doc.get("cpi_skipped"), printed)))


def test_1006f_f1_measured_start():
    sessions = Q.make_sessions("2021-12-01", "2024-01-31")
    i = sessions.index("2023-06-15")
    first = sessions[i - Q.HIST - 20]
    cnt = {x: 1 for x in sessions if x >= first}
    plain = Q.build_features(cnt, sessions, i, [], [])
    check("f-1 plain dict: window start on/after DATA_START -> r21 defined", plain["r21"] is not None, plain["r21"])
    late = (dt.date.fromisoformat(first) + dt.timedelta(days=1)).isoformat()
    per = DC.TickerCounts(cnt)
    per.start = late
    check("f-1 harvest start one day after the earliest window session -> r21 None",
          Q.build_features(per, sessions, i, [], [])["r21"] is None)
    prev = sessions[sessions.index(first) - 1]
    per.start = prev
    check("1006h harvest start on the trading day BEFORE the earliest window session -> that session is fully covered, r21 defined",
          DC.first_full_session(prev) == first and Q.build_features(per, sessions, i, [], [])["r21"] is not None)
    per.start = first
    check("1006h harvest start equal to the earliest window session -> it is partial, r21 None (was defined under 1006f)",
          Q.build_features(per, sessions, i, [], [])["r21"] is None)
    per.start = "2020-01-01"
    check("f-1 an earlier stored start never goes below DATA_START",
          Q.effective_start(per) == Q.DATA_START and Q.effective_start({}) == Q.DATA_START)
    per.start = "2023-02-01"
    check("1006h effective_start is the later of DATA_START and the first fully covered session (2023-02-01 Wed -> 2023-02-02)",
          Q.effective_start(per) == "2023-02-02" == DC.first_full_session("2023-02-01"), Q.effective_start(per))
    per.start = "2023-02-02"   # Thursday
    check("1006h a Thursday start gives the next trading day (Sun), skipping the weekend",
          Q.effective_start(per) == DC.first_full_session("2023-02-02") and Q.effective_start(per) > "2023-02-02", Q.effective_start(per))
    per.start = "2022-01-01"   # Saturday: first trading day on or after it is partial, next is full
    check("1006h a start at DATA_START is raised to its first full session, not left at the raw date",
          Q.effective_start(per) == DC.first_full_session("2022-01-01") and Q.effective_start(per) > Q.DATA_START, Q.effective_start(per))
    per.start = "garbage"
    check("1006h an unparseable start falls back to DATA_START", Q.effective_start(per) == Q.DATA_START)


def test_1006g_g5_since_dec_non_session_decision():
    sessions = Q.make_sessions("2023-05-01", "2023-07-31")
    def dec(d):
        return [{"published_date": d, "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
    def since(d, asof):
        return Q.build_features({}, sessions, sessions.index(asof), dec(d), [])["since_dec"]
    check("g-5: a Friday 06-16 decision gives the Sunday 06-18 session since_dec 1", since("2023-06-16", "2023-06-18") == 1)
    check("g-5: and Monday 06-19 gives 2", since("2023-06-16", "2023-06-19") == 2)
    check("g-5: a Thursday 06-15 decision with a Sunday 06-18 cutoff still gives 1", since("2023-06-15", "2023-06-18") == 1)
    check("g-5: a Sunday 06-18 decision (a session) with a Monday cutoff gives 1", since("2023-06-18", "2023-06-19") == 1)
    check("g-5: a decision on the cutoff session itself is not yet published (None)", since("2023-06-18", "2023-06-18") is None)


def test_1006i_i1_coverage_end_unmeasured():
    import datetime as _dt
    sess = Q.make_sessions("2022-01-01", "2024-06-30")
    i = 400
    cb = {s: 1 for s in sess}
    dec = [{"published_date": "2022-03-21", "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
    plain = Q.build_features(cb, sess, i, dec, [])
    check("i-1: a plain dict has no end, the row is as before", plain["d5"] is not None and plain["r21"] is not None, plain)
    def with_end(end):
        per = DC.TickerCounts(); per.update(cb); per.end = end
        return per
    cut = _dt.datetime.combine(_dt.date.fromisoformat(sess[i]), _dt.time(14, 30))
    f_ok = Q.build_features(with_end(cut), sess, i, dec, [])
    check("i-1: a session that closed exactly at the coverage end is measured", f_ok == plain, f_ok)
    f_bad = Q.build_features(with_end(cut - _dt.timedelta(minutes=1)), sess, i, dec, [])
    check("i-1: one minute short of the session close: d5, d21, r21 are undefined, not zero",
          f_bad["d5"] is None and f_bad["d21"] is None and f_bad["r21"] is None, f_bad)
    check("i-1: the other features are untouched", f_bad["regime"] == plain["regime"] and f_bad["since_dec"] == plain["since_dec"])
    check("i-1: the row is unusable (no vector)", Q.to_vector(f_bad) is None)
    f_prev = Q.build_features(with_end(cut - _dt.timedelta(minutes=1)), sess, i - 1, dec, [])
    check("i-1: the previous session stays measured", f_prev["d5"] is not None and f_prev["r21"] is not None, f_prev)
    early = with_end(_dt.datetime(2023, 1, 5, 12, 0))
    late_i = sess.index("2023-06-04")
    check("i-1: a harvest that ended 2023-01-05 leaves 2023-06-04 unmeasured",
          Q.build_features(early, sess, late_i, dec, [])["d5"] is None)
    check("i-1: effective_end of a plain dict is None", Q.effective_end({}) is None)


def test_1006p_b5_coverage_cpi_at_cutoff():
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "cell1_score_v2.json"), "w") as fh:
            fh.write(json.dumps({"forecasts_detail": [{"ticker": "ETEL.CA", "as_of": "2023-12-29", "horizon": "day"}]}))
        cpi = [{"value": 30.0 + i, "observed": "2023-0%d-01" % (i + 6), "published": p}
               for i, p in enumerate(["2023-09-10", "2023-10-10", "2023-11-10", "2023-12-29"])]
        counts = {"ETEL.CA": {"2023-06-01": 1, "2023-12-28": 1}}
        r0 = Q.coverage(d, counts, [], cpi)[0]
        check("1006p B5: Friday as_of with a fourth CPI release published that Friday: cpi_chg is defined (cutoff-date CPI, as scored_vector)",
              r0["session_used"] == "2023-12-28" and r0["feature_defined"]["cpi_chg"] is True and r0["feature_defined"]["cpi"] is True, r0)


def test_1006r_cpi_at_publication_order():
    # 4735943572: a revision of an older observation published later is the latest release
    cpi = [{"value": 10.0, "observed": "2023-01-01", "published": "2023-02-10"},
           {"value": 11.0, "observed": "2023-02-01", "published": "2023-03-10"},
           {"value": 12.0, "observed": "2023-03-01", "published": "2023-04-10"},
           {"value": 13.0, "observed": "2023-04-01", "published": "2023-05-10"},
           {"value": 99.0, "observed": "2023-03-01", "published": "2023-06-10"}]   # revision of March, published last
    cpi.sort(key=lambda r: (r["observed"], r["published"]))   # the loader's observation-date order
    v, chg = Q.cpi_at(cpi, "2023-06-30")
    check("1006r 4735943572: latest = last PUBLISHED row (the revision), change vs 3 releases earlier",
          v == 99.0 and chg == 99.0 - 11.0, str((v, chg)))


def test_1006u_f3_end_unknown_unmeasured():
    sess = Q.make_sessions("2022-01-01", "2024-06-30")
    i = 400
    dec = [{"published_date": "2022-03-21", "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
    per = DC.TickerCounts({s: 1 for s in sess}); per.end_unknown = True
    check("1006u F3: end_unknown leaves effective_end None (the bound alone cannot fire)", Q.effective_end(per) is None)
    f = Q.build_features(per, sess, i, dec, [])
    check("1006u F3: an end_unknown ticker has no numeric d5/d21/r21", f["d5"] is None and f["d21"] is None and f["r21"] is None, f)
    check("1006u F3: the row is unusable (no vector)", Q.to_vector(f) is None)
    ok = DC.TickerCounts({s: 1 for s in sess})
    check("1006u F3: control: the same counts without end_unknown are numeric", Q.build_features(ok, sess, i, dec, [])["d5"] is not None)


def test_1006y_f5_cpi_observed_date():
    with tempfile.TemporaryDirectory() as d:
        pth = os.path.join(d, "cpi.csv")
        with open(pth, "w") as f:
            f.write("observed_date,published_date,value\n2023-01-01,2023-02-10,10\n,2023-03-10,11\n"
                    "2023-3,2023-04-10,12\ngarbage,2023-05-10,13\n2023-05-01,2023-06-10,14\n")
        rows = Q.load_cpi(pth)
        check("1006y F5: rows with a missing or invalid observed date are rejected before the sort",
              [r["value"] for r in rows] == [10.0, 14.0], str(rows))
        with open(pth, "w") as f:
            f.write("published_date,value\n2023-02-10,10\n")
        check("1006y F5: a CSV with no observed_date column yields no rows, not a KeyError", Q.load_cpi(pth) == [])


def test_1006z_r2_committed_cpi_csv():
    # 1006z: the regression this round fixes. The committed CSV stores the reference MONTH as
    # YYYY-MM, so an observed_date rule that only takes canonical YYYY-MM-DD drops every row and
    # every scored row silently loses cpi and cpi_chg (they become the MISSING level).
    pth = os.path.join(os.path.dirname(HERE), "evaluation", "macro_series",
                       "cpi_annual_urban_headline.csv")
    skipped = []
    cpi = Q.load_cpi(pth, skipped)
    with open(pth, encoding="utf-8") as f:
        n_rows = sum(1 for _ in f) - 1
    check("1006z r2: the committed CPI csv loads every row (no skips)",
          len(cpi) == n_rows and skipped == [],
          "%d of %d rows, skipped %s" % (len(cpi), n_rows, skipped))
    sess = Q.make_sessions("2024-01-01", "2026-11-30")
    i = len(sess) - 1
    dec = [{"published_date": "2026-10-01", "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
    f = Q.build_features(DC.TickerCounts({s: 1 for s in sess}), sess, i, dec, cpi)
    check("1006z r2: cpi and cpi_chg are defined at a session after the last release",
          f["cpi"] is not None and f["cpi_chg"] is not None, str(f))
    v = Q.to_vector(f)
    check("1006z r2: the model vector's cpi and cpi_chg are numbers, not the MISSING level",
          v is not None and v[5] != Q.MISSING and v[6] != Q.MISSING, str(v))


def main():
    test_1006z_r2_committed_cpi_csv()
    test_1006u_f3_end_unknown_unmeasured()
    test_1006r_cpi_at_publication_order()
    test_1006p_b5_coverage_cpi_at_cutoff()
    test_1006g_g5_since_dec_non_session_decision()
    test_1006i_i1_coverage_end_unmeasured()
    test_1006f_f1_measured_start()
    test_1006d_d6_disclosure_proximity()
    test_1006d_d6_main_prints_it()
    test_1006_round2_json_keeps_cpi_skipped()
    test_1006b_3_coverage_empty()
    test_1006y_f5_cpi_observed_date()
    for fn in (test_qrf, test_1006m_m3_leaves_hold_original_rows, test_walk_forward, test_features, test_vector, test_cells):
        fn()
    print("test_qrf_centre: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
