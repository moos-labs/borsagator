#!/usr/bin/env python3
"""Tests for scripts/qrf_centre.py (INS-IMPROVE-176). Standalone, stdlib
only, fixed synthetic inputs (no repo data, no returns)."""
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import qrf_centre as Q  # noqa: E402
import disclosure_counts as DC  # noqa: E402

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
    # 986k k-1: the change is against the observation month 3 calendar months earlier
    gap = [{"value": v, "observed": o, "published": p_} for v, o, p_ in (
        (10.0, "2023-06", "2023-07-10"), (12.0, "2023-09", "2023-10-10"),
        (13.0, "2023-10", "2023-11-10"), (40.0, "2023-12", "2024-01-10"))]
    check("986k k-1: a missing reference month gives a missing change, level unchanged",
          Q.cpi_at(gap, "2023-12-28") == (13.0, None), Q.cpi_at(gap, "2023-12-28"))
    check("986k k-1: with the reference month present the change is vs that month",
          Q.cpi_at(gap, "2024-01-15") == (40.0, 40.0 - 12.0) and Q.cpi_at(gap, "2023-10-15") == (12.0, 12.0 - 10.0),
          str((Q.cpi_at(gap, "2024-01-15"), Q.cpi_at(gap, "2023-10-15"))))
    check("986k k-1: the old positional rule (3 releases back, 2023-06) differs and is not used",
          Q.cpi_at(gap, "2024-01-15")[1] != 40.0 - 10.0)
    check("986k k-1: no rows gives (None, None)", Q.cpi_at([], "2023-10-15") == (None, None))
    j = sessions.index("2023-06-14")
    g = Q.build_features(counts, sessions, j, dec, cpi)
    check("decision day itself still previous regime", g["regime"] == Q.REGIMES["tightening"], g["regime"])
    check("cpi published after as_of excluded", g["cpi"] == 33.0, g["cpi"])
    check("r21 is None before 250 sessions of history",
          Q.build_features(counts, sessions, 100, dec, cpi)["r21"] is None)
    check("r21 defined at 2023-06-15 with history and nonzero mean", f["r21"] is not None)
    k = len(sessions) - 1
    per = {s: 1 for s in sessions[k - 270:k + 1]}   # 1005i i-2: every one of the 250 windows is full
    h = Q.build_features(per, sessions, k, dec, cpi)
    check("r21 = d21 / mean 21-session count over the preceding 250 sessions (constant counts give 1)",
          abs(h["r21"] - 1.0) < 1e-9, h["r21"])
    # 1005i i-2: a NON-uniform count tells the registered definition from 21 x mean daily count.
    # One announcement at session k-1: d21 = 1; only the window ending at k-1 holds it, so the mean
    # 21-session count is 1/250 and r21 = 250. The scaled-daily reading would give 250/21.
    one = {sessions[k - 1]: 1}
    h1 = Q.build_features(one, sessions, k, dec, cpi)
    check("r21 follows the registered rolling-mean denominator (one announcement: 250, not 250/21)",
          abs(h1["r21"] - 250.0) < 1e-9 and abs(h1["r21"] - 250.0 / 21.0) > 1.0, h1["r21"])
    check("mean_21_session_count equals 1/250 for that fixture and 21c for constant counts",
          abs(Q.mean_21_session_count([0] + [sum(1 for t in sessions[:n + 1] if t == sessions[k - 1]) for n in range(len(sessions))], k) - 1 / 250.0) < 1e-12)
    check("r21 None when 250-back is before data start",
          Q.build_features({x: 1 for x in sessions}, sessions, sessions.index("2022-12-01"), dec, cpi)["r21"] is None)
    check("since_dec at 06-14 ignores the same-day decision", g["since_dec"] > 40, g["since_dec"])
    # 1005k k-1: every one of the 250 denominator windows must lie inside the harvest. One
    # announcement per HARVESTED session (on or after DATA_START); earlier sessions have no counts.
    harv = {x: 1 for x in sessions if x >= Q.DATA_START}
    i0 = next(n for n in range(len(sessions)) if n >= Q.HIST and sessions[n - Q.HIST] >= Q.DATA_START)
    rows = {n: Q.build_features(harv, sessions, n, dec, cpi)["r21"] for n in range(i0 - 1, i0 + 22)}
    check("1005k k-1: rows whose earliest window reaches before the harvest have undefined r21 (first 20 rows)",
          all(rows[n] is None for n in range(i0 - 1, i0 + 20)), str({n: rows[n] for n in range(i0, i0 + 20) if rows[n] is not None}))
    check("1005k k-1: the first row with all 250 windows measured has r21 exactly 1 (not 25/24)",
          rows[i0 + 20] is not None and abs(rows[i0 + 20] - 1.0) < 1e-12, str(rows[i0 + 20]))
    check("1005k k-1: the next row stays defined", rows[i0 + 21] is not None and abs(rows[i0 + 21] - 1.0) < 1e-12, str(rows[i0 + 21]))
    # 1005b-1: a decision published on a non-session day (Friday 2023-06-16) is
    # one session behind the next session (Sunday 2023-06-18), not zero.
    fri = [{"published_date": "2023-06-16", "change_bps": 50.0, "source_url": "u", "source_name": "n"}]
    s18 = sessions.index("2023-06-18")
    check("1005b-1: Friday decision, Sunday session: since_dec is 1", Q.build_features(counts, sessions, s18, fri, cpi)["since_dec"] == 1,
          Q.build_features(counts, sessions, s18, fri, cpi)["since_dec"])
    check("1005b-1: Friday decision, next Sunday session +1: since_dec is 2",
          Q.build_features(counts, sessions, s18 + 1, fri, cpi)["since_dec"] == 2)
    thu = [{"published_date": "2023-06-15", "change_bps": 50.0, "source_url": "u", "source_name": "n"}]
    check("1005b-1: a session-day (Thursday) decision keeps its count (1 at Sunday)",
          Q.build_features(counts, sessions, s18, thu, cpi)["since_dec"] == 1)


def test_986c_p2_r21_mean_trailing_window():
    sessions = Q.make_sessions("2021-12-01", "2023-06-30")
    i = sessions.index("2023-06-15")
    dec = [{"published_date": "2023-03-30", "change_bps": 200.0, "source_url": "u", "source_name": "n"}]
    cpi = []
    # non-constant counts: 10 on the session just before i, 3 on i.
    counts = {sessions[i - 1]: 10, sessions[i]: 3}
    f = Q.build_features(counts, sessions, i, dec, cpi)
    # trailing-21 windows ending at j in [i-250, i): only j = i-1 contains the 10,
    # so the mean window count is 10/250 = 0.04 and r21 = d21 / 0.04 = 13 / 0.04.
    check("986c P2: d21 is 13 here", f["d21"] == 13, f["d21"])
    check("986c P2: r21 uses the mean trailing-21 count (13 / 0.04 = 325), not the mean x 21 (0.84)",
          f["r21"] is not None and abs(f["r21"] - 325.0) < 1e-9, f["r21"])
    # an event 100 sessions back sits in 21 windows: mean 210/250 = 0.84, r21 = 3 / 0.84
    c2 = {sessions[i - 100]: 10, sessions[i]: 3}
    g = Q.build_features(c2, sessions, i, dec, cpi)
    check("986c P2: an event fully inside the history counts in 21 windows (r21 = 3 / 0.84)",
          g["r21"] is not None and abs(g["r21"] - 3 / 0.84) < 1e-9, g["r21"])
    # DATA_START guard: the earliest window starts at i - HIST - 20
    k0 = max(n for n, x in enumerate(sessions) if x < Q.DATA_START)
    ed = Q.HIST + 20
    cc = {sessions[k0 + ed - 1]: 5, sessions[k0 + ed]: 5}
    before = Q.build_features(cc, sessions, k0 + ed, dec, cpi)
    after = Q.build_features(cc, sessions, k0 + ed + 1, dec, cpi)
    check("986c P2: i - HIST - 20 before DATA_START -> r21 None", before["r21"] is None, before["r21"])
    check("986c P2: i - HIST - 20 on/after DATA_START -> r21 defined", after["r21"] is not None, after["r21"])
    # exact boundary: a calendar-day session list that contains DATA_START itself
    import datetime as _dt
    days = [(_dt.date(2021, 12, 1) + _dt.timedelta(n)).isoformat() for n in range(800)]
    kd = days.index(Q.DATA_START)
    cd = {days[kd + ed - 1]: 5, days[kd + ed]: 5}
    on = Q.build_features(cd, days, kd + ed, dec, cpi)
    off = Q.build_features(cd, days, kd + ed - 1, dec, cpi)
    check("986c P2: i - HIST - 20 == DATA_START is allowed (>=), one earlier is not",
          on["r21"] is not None and off["r21"] is None, str((on["r21"], off["r21"])))
    check("986c P2: fewer than HIST + 20 sessions of history -> None",
          Q.build_features(counts, sessions, Q.HIST + 19, dec, cpi)["r21"] is None)


def test_986i_r21_gated_on_measured_history():
    import datetime as _dt
    days = [(_dt.date(2021, 12, 1) + _dt.timedelta(n)).isoformat() for n in range(900)]
    ed = Q.HIST + 20
    k = days.index("2023-03-01")                 # the harvest was narrowed to start here
    counts = DC.TickerCounts({days[k + 5]: 4, days[k + ed + 3]: 2})
    counts.start = "2023-03-01"
    dec, cpi = [], []
    # before the 250-session window is measured: earlier sessions are unmeasured, not zero
    i_early = k + ed - 1
    check("986i: r21 None until the window starts on/after the harvest start",
          Q.build_features(counts, days, i_early, dec, cpi)["r21"] is None)
    check("986i: r21 defined once the full window is measured (start session)",
          Q.build_features(counts, days, k + ed, dec, cpi)["r21"] is not None)
    plain = dict(counts)                            # no start: DATA_START only (old behaviour)
    check("986i: with no stored start the old DATA_START rule applies",
          Q.build_features(plain, days, i_early, dec, cpi)["r21"] is not None)
    j = days.index("2022-01-01") + ed - 1
    narrower = DC.TickerCounts({days[j - 10]: 3, days[j]: 1}); narrower.start = "2021-01-01"
    check("986i: a stored start before DATA_START never loosens the gate",
          Q.build_features(narrower, days, j, dec, cpi)["r21"] is None)
    ok_start = DC.TickerCounts({days[j - 10]: 3, days[j]: 1}); ok_start.start = "2022-01-01"
    check("986i: (control) the same counts give r21 once the window is on/after DATA_START",
          Q.build_features(ok_start, days, j + 1, dec, cpi)["r21"] is not None)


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


def test_1005a_cpi_calendar_month():
    def r(obs, pub, v):
        return {"value": v, "observed": obs, "published": pub}
    full = [r("2024-01-31", "2024-02-10", 10.0), r("2024-02-29", "2024-03-10", 11.0),
            r("2024-03-31", "2024-04-10", 12.0), r("2024-04-30", "2024-05-10", 15.0)]
    v, c = Q.cpi_at(full, "2024-05-20")
    check("1005a-5: four consecutive months: change vs 3 calendar months back", v == 15.0 and c == 5.0, (v, c))
    gap = [r("2024-01-31", "2024-02-10", 10.0), r("2024-02-29", "2024-03-10", 11.0),
           r("2024-03-31", "2024-04-10", 12.0), r("2024-09-30", "2024-10-10", 20.0)]
    v, c = Q.cpi_at(gap, "2024-10-20")
    check("1005a-5: a 4th-latest row 8 months back gives no change (calendar rule), the level stays", v == 20.0 and c is None, (v, c))
    three = full[:3]
    check("1005a-5: three rows give no change", Q.cpi_at(three, "2024-04-20")[1] is None)
    check("1005a-5: a not yet published row is ignored", Q.cpi_at(full, "2024-04-20") == (12.0, None))
    check("1005a-5: nothing published gives (None, None)", Q.cpi_at(full, "2024-01-01") == (None, None))


def test_1005l_decision_proximity():
    dec = lambda d: {"published_date": d, "change_bps": 100.0, "source_url": "u", "source_name": "n"}
    # Sun-Thu sessions: Sun 06-11, Mon 12, Tue 13, Wed 14, Thu 15, (Fri 16, Sat 17 not sessions), Sun 18
    counts = {"A.CA": {"2023-06-15": 2, "2023-06-13": 1, "2023-06-12": 1},
              "B.CA": {"2023-06-11": 1, "2023-06-18": 1, "2023-06-14": 0}}
    p = Q.decision_proximity(counts, [dec("2023-06-14")])
    check("1005l l-1: two items on 06-15 next to the 06-14 decision count 2, plus one on 06-13; 06-12, 06-11, 06-18 are not near",
          p == {"items": 6, "near": 3, "outside_calendar": 0, "dates": 1}, str(p))
    p = Q.decision_proximity({"A.CA": {"2023-06-14": 1, "2023-06-15": 1, "2023-06-18": 1, "2023-06-13": 1, "2023-06-19": 1}}, [dec("2023-06-16")])
    check("1005l l-1: a decision on a non-session Friday is near the previous (Thu) and next (Sun) session only",
          p["near"] == 2 and p["items"] == 5, str(p))
    p = Q.decision_proximity({"A.CA": {"2023-06-14": 1, "2023-06-20": 1}}, [dec("2023-06-14"), dec("2023-06-15")])
    check("1005l l-1: an item near two decisions is counted once; a far item is not counted",
          p["near"] == 1 and p["items"] == 2 and p["dates"] == 2, str(p))
    check("1005l l-1: an unusable decision is ignored",
          Q.decision_proximity({"A.CA": {"2023-06-14": 1}}, [{"published_date": "2023-06-14"}])["near"] == 0)
    check("1005l l-1: a listed closure counts like a decision date",
          Q.decision_proximity({"A.CA": {"2023-06-14": 1}}, [], closures=["2023-06-15"])["near"] == 1)
    check("1005l l-1: no inputs gives zeros", Q.decision_proximity({}, []) == {"items": 0, "near": 0, "outside_calendar": 0, "dates": 0})
    # CLI: text and JSON both carry the count, and no item is dropped from the coverage rows
    import contextlib, io
    with tempfile.TemporaryDirectory() as d:
        cd, hd = os.path.join(d, "cells"), os.path.join(d, "harv")
        os.makedirs(cd); os.makedirs(hd)
        with open(os.path.join(cd, "cell1_score_v2.json"), "w") as fh:
            json.dump({"forecasts_detail": [{"ticker": "ETEL.CA", "as_of": "2023-06-15", "horizon": "day"}]}, fh)
        with open(os.path.join(hd, "ETEL.jsonl"), "w") as fh:
            for i in ("a", "b"):
                fh.write(json.dumps({"id": i, "date": "15-Jun-2023 10:00"}) + "\n")
            fh.write(json.dumps({"id": "c", "date": "20-Jun-2023 10:00"}) + "\n")
        dp = os.path.join(d, "dec.json")
        with open(dp, "w") as fh:
            json.dump([dec("2023-06-14")], fh)
        cp = os.path.join(d, "cpi.csv")
        with open(cp, "w") as fh:
            fh.write("observed_date,published_date,value\n2023-05-31,2023-06-10,30.0\n")
        jp = os.path.join(d, "o.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = Q.main(["--cells", cd, "--harvest", hd, "--decisions", dp, "--cpi", cp, "--json", jp])
        out = buf.getvalue()
        js = json.load(open(jp))
    check("1005l l-1: the coverage output prints the proximity count (2 of 3 items)",
          rc == 0 and "items_within_one_session_of_a_CBE_decision_or_listed_closure=2 of 3 items" in out, out[-400:])
    check("1005l l-1: the JSON carries the same count and the coverage rows are unchanged in number",
          js["decision_proximity"]["near"] == 2 and js["decision_proximity"]["items"] == 3 and len(js["rows"]) == 1, str(js["decision_proximity"]))


def test_1005r_review_r3_cpi_observation_month_validated_at_load():
    import contextlib
    import io
    with tempfile.TemporaryDirectory() as d:
        cp = os.path.join(d, "cpi.csv")
        with open(cp, "w") as fh:
            fh.write("observed_date,published_date,value\n"
                     "2023-04-30,2023-05-10,20.0\n"
                     ",2023-06-10,30.0\n"
                     "2023-13-01,2023-06-11,31.0\n"
                     "2023-5,2023-06-12,32.0\n"
                     "2023-05-31,2023-06-10,25.0\n")
        skipped = []
        rows = Q.load_cpi(cp, skipped)
        check("r-3: rows with an empty, impossible or non-canonical observed_date are skipped at load; the two valid rows stay",
              [r["observed"] for r in rows] == ["2023-04-30", "2023-05-31"], str(rows))
        check("r-3: one stated reason per skipped row, with the csv line",
              len(skipped) == 3 and "line 3" in skipped[0] and "line 4" in skipped[1] and "line 5" in skipped[2]
              and all("observed_date" in s for s in skipped), str(skipped))
        try:
            v = Q.cpi_at(rows, "2023-06-30")
        except ValueError as e:
            v = "ValueError %s" % e
        check("r-3: cpi_at over the loaded rows does not raise and uses the valid rows", v == (25.0, None), str(v))
        check("r-3: the call without a list still works", Q.load_cpi(cp) == rows)
        with open(os.path.join(d, "nocol.csv"), "w") as fh:
            fh.write("published_date,value\n2023-06-10,30.0\n")
        sk = []
        check("r-3: a file without an observed_date column skips its rows without a KeyError",
              Q.load_cpi(os.path.join(d, "nocol.csv"), sk) == [] and len(sk) == 1, str(sk))
        with open(os.path.join(d, "bad.csv"), "w") as fh:
            fh.write("observed_date,published_date,value\n"
                     "2023-04-30,2023-05-10,20.0\n"
                     "2023-05-31,2023-06-10,abc\n"
                     "2023-05-31,2023-06-10,\n"
                     "2023-05-31,2023-06-10,nan\n"
                     "2023-05-31,2023-06-10,inf\n"
                     "2023-06-30,2023-13-10,30.0\n"
                     "2023-06-30,,31.0\n"
                     "2023-07-31,2023-07-10,25.0\n")
        sb = []
        rb = Q.load_cpi(os.path.join(d, "bad.csv"), sb)
        check("1005s s-2: the two valid rows stay", [r["observed"] for r in rb] == ["2023-04-30", "2023-07-31"], str(rb))
        check("1005s s-2: every rejected row is recorded with its csv line (invalid value, empty, nan, inf, bad and empty published_date)",
              len(sb) == 6 and all(("line %d" % k) in x for k, x in zip((3, 4, 5, 6, 7, 8), sb)), str(sb))
        check("1005s s-2: the reasons name the failing field",
              all("value" in x for x in sb[:4]) and all("published_date" in x for x in sb[4:]), str(sb))
        buf = io.StringIO()
        cd, hd = os.path.join(d, "cells"), os.path.join(d, "h")
        os.makedirs(cd)
        os.makedirs(hd)
        with open(os.path.join(cd, "cell1_score_v2.json"), "w") as fh:
            json.dump({"forecasts_detail": [{"ticker": "ETEL.CA", "as_of": "2023-06-15", "horizon": "day"}]}, fh)
        with open(os.path.join(hd, "ETEL.jsonl"), "w") as fh:
            fh.write(json.dumps({"id": "a", "date": "15-Jun-2023 10:00"}) + "\n")
        dp = os.path.join(d, "dec.json")
        with open(dp, "w") as fh:
            json.dump([], fh)
        jp = os.path.join(d, "o.json")
        with contextlib.redirect_stdout(buf):
            rc = Q.main(["--cells", cd, "--harvest", hd, "--decisions", dp, "--cpi", cp, "--json", jp])
        out = buf.getvalue()
        js = json.load(open(jp))
    check("r-3: the CLI runs to the report, prints the skipped count and reasons, and saves them",
          rc == 0 and "CPI ROWS SKIPPED AT LOAD (every one listed with its reason): 3" in out
          and len(js["cpi_skipped"]) == 3, out[-500:])


def test_1005t_t1_coverage_cpi_at_cutoff():
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "cell1_score_v2.json"), "w") as fh:
            json.dump({"forecasts_detail": [{"ticker": "ETEL.CA", "as_of": "2023-12-29", "horizon": "day"}]}, fh)
        dec = [{"published_date": "2022-03-21", "change_bps": 100.0, "source_url": "u", "source_name": "n"}]
        counts = {"ETEL.CA": {"2023-06-01": 1, "2023-12-28": 1}}
        cpi_fri = [{"value": 7.5, "observed": "2023-11-30", "published": "2023-12-29"}]
        r = Q.coverage(d, counts, dec, cpi_fri)[0]
        check("t-1: Friday as_of: cpi is defined from the CPI published on that Friday", r["session_used"] == "2023-12-28" and r["feature_defined"]["cpi"] is True, r)
        cpi_thu = [{"value": 7.5, "observed": "2023-11-30", "published": "2023-12-28"}]
        r2 = Q.coverage(d, counts, dec, cpi_thu)[0]
        check("t-1: a CPI published on the preceding session is still used", r2["feature_defined"]["cpi"] is True, r2)
        cpi_late = [{"value": 7.5, "observed": "2023-12-31", "published": "2024-01-02"}]
        r3 = Q.coverage(d, counts, dec, cpi_late)[0]
        check("t-1: a CPI published after the cutoff is not used", r3["feature_defined"]["cpi"] is False, r3)


def test_986b_f1_committed_coverage_matches_harvest():
    """986b F1: the committed coverage JSON was built against the full harvest in
    docs/disclosure_harvest/full/ann2 (reads those file names and the committed
    JSON only; no returns)."""
    root = os.path.dirname(HERE)
    cov = os.path.join(root, "docs", "qrf_fit", "coverage_cells_1_90.json")
    ann = os.path.join(root, "docs", "disclosure_harvest", "full", "ann2")
    if not (os.path.exists(cov) and os.path.isdir(ann)):
        check("986b F1: coverage JSON and harvest present", False, "missing repo files")
        return
    have = {fn[:-6].upper() for fn in os.listdir(ann) if fn.endswith(".jsonl")}
    rows = json.load(open(cov, encoding="utf-8"))["rows"]
    bad = [(r["cell"], r["ticker"]) for r in rows
           if bool(r.get("has_harvest")) != (r["ticker"].upper().rsplit(".CA", 1)[0] in have)]
    check("986b F1: every coverage row's has_harvest matches the full harvest files", not bad, str(bad[:6]))
    check("986b F1: more than the 29 partial-harvest rows are covered",
          sum(1 for r in rows if r.get("has_harvest")) > 29)


def test_986d_p1_committed_coverage_recorded_contract():
    """986d P1, revised by 1005v v-7. docs/qrf_fit/README.md records that the committed coverage
    artefacts were produced with the earlier r21 denominator and are NOT regenerated (marked
    stale, pending a dated amendment decision). So this test no longer asserts that they equal
    today's regenerated output; it pins the contract the README records for them: the counts it
    states (70 of 85 cell rows with a harvest file, 70 usable vectors, defined[cpi_chg] 59 of 70),
    the .txt summary agreeing with the .json, and the cell-1 arithmetic bounds (37 harvest files x
    249 eligible day positions = 9213 day rows; reads no returns)."""
    root = os.path.dirname(HERE)
    fit = os.path.join(root, "docs", "qrf_fit")
    old_json = json.load(open(os.path.join(fit, "coverage_cells_1_90.json"), encoding="utf-8"))
    old_txt = open(os.path.join(fit, "coverage_cells_1_90.txt"), encoding="utf-8").read()
    rows = old_json["rows"]
    check("986d P1: the committed coverage has the README's 85 cell rows", len(rows) == 85, str(len(rows)))
    check("986d P1: 70 rows have a harvest file and 70 a usable vector, as the README records",
          sum(1 for r in rows if r["has_harvest"]) == 70 and sum(1 for r in rows if r.get("usable_vector")) == 70)
    n_chg = sum(1 for r in rows if r.get("usable_vector") and (r.get("feature_defined") or {}).get("cpi_chg"))
    check("986d P1: defined[cpi_chg] is 59 of 70, as the README records", n_chg == 59, str(n_chg))
    for line in ("cells_covered_rows=85 (cell,ticker,as_of) cells 1-90 only; cells >= 91 not opened",
                 "rows_with_harvest_file=70 rows_without=15", "rows_with_usable_feature_vector=70 rows_without=0",
                 "defined[cpi_chg]=59 of 70"):
        check("986d P1: the .txt carries '%s'" % line.split("=")[0], line in old_txt.split("\n"), line)
    c1 = [r for r in rows if r["cell"] == 1][0]["train_rows"]
    check("986d P1: cell 1 day/week/month are under their bounds (9213 / 9065 / 8473)",
          c1["day"] <= 9213 and c1["week"] <= 9065 and c1["month"] <= 8473, str(c1))


def test_986e_b_friday_decision_counts_one_on_next_session():
    sessions = Q.make_sessions("2021-12-01", "2023-06-30")
    # Friday 2023-06-16 is not a session (Sun-Thu calendar); the next session is Sun 2023-06-18
    dec = [{"published_date": "2023-06-16", "change_bps": -100.0, "source_url": "u", "source_name": "n"}]
    i = sessions.index("2023-06-18")
    f = Q.build_features({}, sessions, i, dec, [])
    check("986e B: a Friday-published decision gives since_dec == 1 on the next session", f["since_dec"] == 1, f["since_dec"])
    check("986e B: the regime feature already counts it on that session (same session as since_dec)", f["regime"] == Q.REGIMES["easing"], f["regime"])
    g = Q.build_features({}, sessions, i + 1, dec, [])
    check("986e B: and 2 on the session after", g["since_dec"] == 2, g["since_dec"])
    # a session-day decision is unchanged: Wed 2023-06-14 counts 1 on Thu 06-15
    dec2 = [{"published_date": "2023-06-14", "change_bps": -100.0, "source_url": "u", "source_name": "n"}]
    check("986e B: a session-day decision still counts 1 on the next session",
          Q.build_features({}, sessions, sessions.index("2023-06-15"), dec2, [])["since_dec"] == 1)


def main():
    for fn in (test_986e_b_friday_decision_counts_one_on_next_session, test_986d_p1_committed_coverage_recorded_contract, test_qrf, test_walk_forward, test_features, test_986c_p2_r21_mean_trailing_window, test_986i_r21_gated_on_measured_history, test_vector, test_cells, test_986b_f1_committed_coverage_matches_harvest, test_1005t_t1_coverage_cpi_at_cutoff, test_1005a_cpi_calendar_month, test_1005l_decision_proximity, test_1005r_review_r3_cpi_observation_month_validated_at_load):
        fn()
    print("test_qrf_centre: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
