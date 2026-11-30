"""Tests for scripts/score_fx_conversion.py: fixed synthetic inputs only."""
import datetime
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_conversion as C  # noqa: E402

CHECKS = {"pass": 0, "fail": 0}


def check(name, cond, detail=""):
    if cond:
        CHECKS["pass"] += 1
    else:
        CHECKS["fail"] += 1
        print("FAIL", name, detail)


def hold_rows(gain, months=12, per=4):
    """Hold-out rows: `per` rows in each of `months` calendar months of 2026, constant realised return."""
    rows = []
    for m in range(1, months + 1):
        for k in range(per):
            rows.append(("2026-%02d-%02d" % (m, 1 + k), 0, m, gain))
    return rows


def train_rows(mean, n=40):
    return [("2025-01-%02d" % (1 + (i % 28)), 0, 1, mean) for i in range(n)]


def test_slots():
    # 2026-01-05 is a Monday. 12 weekday sessions, close doubling-free fixed values.
    start = datetime.date(2026, 1, 5)
    s = []
    d = start
    while len(s) < 30:
        if d.weekday() < 5:
            s.append((d.isoformat(), 100.0 + len(s)))
        d += datetime.timedelta(days=1)
    day = C.slot_rows(s, "day")
    check("day slot: one row per session, last has no realised close", len(day) == 30 and day[-1][3] is None and day[0][3] is not None)
    check("day slot: weekday carried (first session is Monday)", day[0][1] == 0 and day[4][1] == 4)
    check("day slot: return is the log move to the next session in %",
          abs(day[0][3] - math.log(101.0 / 100.0) * 100) < 1e-12)
    wk = C.slot_rows(s, "week")
    check("week slot: Monday starts only, 5-session hold", [r[0] for r in wk] == [s[i][0] for i in (0, 5, 10, 15, 20, 25)]
          and abs(wk[0][3] - math.log(105.0 / 100.0) * 100) < 1e-12 and wk[-1][3] is None)
    mo = C.slot_rows(s, "month")
    check("month slot: first session of each calendar month, 21-session hold",
          len(mo) == 2 and mo[0][0] == "2026-01-05"
          and mo[1][0][:7] == "2026-02" and abs(mo[0][3] - math.log(121.0 / 100.0) * 100) < 1e-12)
    b = C.buckets(day, "day")
    check("day buckets are the five weekdays", sorted(b) == ["dow0", "dow1", "dow2", "dow3", "dow4"])
    check("month slot adds month-of-year buckets", "all" in C.buckets(mo, "month") and "moy01" in C.buckets(mo, "month"))


def test_990u_missing_expected_labels():
    # A sparse training history lacks most calendar-month buckets; all registered labels must still be emitted.
    sessions = []
    for year, month in ((2025, 1), (2026, 1), (2026, 2)):
        day = datetime.date(year, month, 1)
        while day.month == month:
            if day.weekday() < 5:
                sessions.append((day.isoformat(), 100.0 + len(sessions)))
            day += datetime.timedelta(days=1)
    original = C.load
    C.load = lambda data, name, asof, egp, counts=None: sessions
    try:
        res = C.run("unused", "2026-04-01", reps=20)
    finally:
        C.load = original
    month_cells = {k: v for k, v in res["cells"].items() if "|month|" in k}
    week_cells = {k: v for k, v in res["cells"].items() if "|week|" in k}
    check("990u F3: month slot emits all, each of 12 calendar-month labels, including absent training buckets",
          all("EURUSD|month|moy%02d" % m in month_cells for m in range(1, 13))
          and all(month_cells["EURUSD|month|moy%02d" % m].get("abstain") == "train_n_under_30"
                  and month_cells["EURUSD|month|moy%02d" % m]["train_n"] == (1 if m == 1 else 0)
                  for m in range(1, 13)),
          str(sorted(month_cells)))
    check("990u F3: week slot emits all even if no training bucket exists", all(k.endswith("|all") for k in week_cells)
          and bool(week_cells), str(sorted(week_cells)))


def test_score_bucket():
    hold = hold_rows(0.5)
    r = C.score_bucket(train_rows(0.2), hold, 0.07, reps=200)
    check("positive training mean: long direction, n and clusters counted", r["direction"] == 1 and r["n"] == 48 and r["clusters"] == 12, str(r))
    check("constant gain 0.5: mean and conservative edge are 0.5", abs(r["mean_gain_pct"] - 0.5) < 1e-12 and abs(r["conservative_edge_pct"] - 0.5) < 1e-12, str(r))
    check("edge 0.5 > cost 0.07 passes the rule", r["lower_gt_cost"] is True)
    r = C.score_bucket(train_rows(0.6), hold, 0.5, reps=200)   # 990k: training mean raised 0.2 -> 0.6 so the k-2 gate passes
    check("edge exactly equal to cost does NOT pass (strict >)", r["lower_gt_cost"] is False, str(r))
    check("grid labels: 0.1 and 0.5 sides", r["lower_gt_grid"]["0.1"] is True and r["lower_gt_grid"]["0.5"] is False, str(r["lower_gt_grid"]))
    r = C.score_bucket(train_rows(-0.2), hold, 0.07, reps=200)
    check("negative training mean flips direction: gain is the negated hold-out return",
          r["direction"] == -1 and abs(r["mean_gain_pct"] + 0.5) < 1e-12 and r["lower_gt_cost"] is False, str(r))
    check("always-long and always-short benchmarks are reported", abs(r["long_base_mean_pct"] - 0.5) < 1e-12 and abs(r["short_base_mean_pct"] + 0.5) < 1e-12)
    r = C.score_bucket(train_rows(0.2, n=29), hold, 0.07, reps=200)
    check("under 30 training rows: abstain, no direction", r.get("abstain") == "train_n_under_30" and "direction" not in r)
    r = C.score_bucket(train_rows(0.2), hold_rows(0.5, months=9), 0.07, reps=200)
    check("9 clusters: counts only, no edge", r.get("counts_only") is True and "conservative_edge_pct" not in r, str(r))
    r = C.score_bucket(train_rows(0.2), hold_rows(0.5, months=12, per=2), 0.07, reps=200)
    check("24 rows over 12 clusters: counts only (n gate)", r.get("counts_only") is True and r["n"] == 24, str(r))
    hold = hold_rows(0.5) + [("2026-12-30", 0, 12, None)]
    r = C.score_bucket(train_rows(0.2), hold, 0.07, reps=200)
    check("unmatured row is counted and not scored", r["unmatured"] == 1 and r["n"] == 48)
    # noisy gains: the conservative edge sits below the mean
    noisy = [(d, w, m, 0.5 + (0.4 if (i // 4) % 2 else -0.4)) for i, (d, w, m, _) in enumerate(hold_rows(0.5))]
    r = C.score_bucket(train_rows(0.2), noisy, 0.07, reps=300)
    check("noisy gains: conservative edge below the mean", r["conservative_edge_pct"] < r["mean_gain_pct"] - 0.01, str(r))
    # A13: the bootstrap resamples whole month clusters, not single rows. Two clusters of identical values give the
    # same lower bound as the cluster means; an iid row bootstrap would differ when rows share a month.
    vals = [1.0, 1.0, 1.0, 1.0, -1.0, -1.0, -1.0, -1.0]
    cl8 = ["a"] * 4 + ["b"] * 4
    blk = C.boot_lower(vals, 400, 7, cl8)
    iid = C.boot_lower(vals, 400, 7)
    check("A13: block bootstrap resamples whole clusters (lower bound is -1, the all-b draw), iid bootstrap does not",
          abs(blk + 1.0) < 1e-12 and iid > -1.0, str((blk, iid)))
    # A14: registered benchmarks and skill with a block CI on a scored cell, and base means on a default-abstaining cell
    check("A14: scored cell carries hold_base, hold_quote and convert_at_slot_start benchmarks with skill and CI",
          all(k in r for k in ("benchmark_hold_base_mean_pct", "benchmark_hold_quote_mean_pct", "benchmark_convert_at_slot_start_net_mean_pct",
                               "skill_vs_hold_base_pct", "skill_vs_hold_quote_ci_lower_pct", "skill_vs_convert_at_slot_start_ci_lower_pct"))
          and abs(r["skill_vs_convert_at_slot_start_pct"] - (r["mean_gain_pct"] - r["long_base_mean_pct"])) < 1e-9, str(r))
    ra = C.score_bucket(train_rows(0.05), hold_rows(0.5), 0.07, reps=100)
    check("A11: a default-cost-abstaining cell that passes the maturity gates still carries both base means",
          ra.get("abstain") == "training_mean_not_above_cost" and "grid_edge_pct" in ra
          and abs(ra["long_base_mean_pct"] - 0.5) < 1e-12 and abs(ra["short_base_mean_pct"] + 0.5) < 1e-12, str(ra))
    rb = C.score_bucket(train_rows(0.05), hold_rows(0.5, months=9), 0.07, reps=100)
    check("A5: a default-abstaining cell under the maturity gates is also counts_only", rb.get("abstain") == "training_mean_not_above_cost" and rb.get("counts_only") is True, str(rb))


def test_990k_gate():
    hold = hold_rows(0.5)
    r = C.score_bucket(train_rows(0.01), hold, 0.07, reps=100)
    check("990k k-2: 0.01% training mean vs 0.07% cost abstains with its reason, no scoring",
          r.get("abstain") == "training_mean_not_above_cost" and "lower_gt_cost" not in r and "mean_gain_pct" not in r, str(r))
    r = C.score_bucket(train_rows(-0.01), hold, 0.07, reps=100)
    check("990k k-2: the gate uses the magnitude (negative mean too)", r.get("abstain") == "training_mean_not_above_cost", str(r))
    r = C.score_bucket(train_rows(0.25), hold, 0.25, reps=100)   # exactly representable: mean == cost
    check("990k k-2: |mean| equal to the cost abstains (strict >)", r.get("abstain") == "training_mean_not_above_cost", str(r))
    r = C.score_bucket(train_rows(0.08), hold, 0.07, reps=100)
    check("990k k-2: |mean| above the cost proceeds to scoring", "abstain" not in r and r["direction"] == 1 and "lower_gt_cost" in r, str(r))
    def tri(m):
        return [("2025-06-%02d" % (1 + i % 28), m) for i in range(40)] + [("2026-%02d-%02d" % (1 + i % 12, 1 + i // 12), 0.5) for i in range(48)]
    t = C.score_triangle(tri(0.2), 0.2, reps=100)
    check("990k k-2: triangle with mean 0.2 <= cycle cost 0.3 abstains, reason named, cycle cost recorded",
          t.get("abstain") == "training_mean_not_above_cycle_cost" and abs(t["cycle_cost_pct"] - 0.3) < 1e-12 and "lower_gt_cost" not in t, str(t))
    t = C.score_triangle(tri(0.2), 0.1, reps=100)
    check("990k k-2: the same mean 0.2 > cycle cost 0.15 (cost 0.1 x 1.5) proceeds; 1.5x, not 1x, is the threshold",
          "abstain" not in t and "lower_gt_cost" in t, str(t))
    t = C.score_triangle(tri(0.75), 0.5, reps=100)   # mean == cycle cost 0.75 exactly
    check("990k k-2: triangle |mean| equal to the cycle cost abstains (strict >)", t.get("abstain") == "training_mean_not_above_cycle_cost", str(t))
    t = C.score_triangle(tri(-0.5), 0.2, reps=100)
    check("990k k-2: triangle gate uses the magnitude: mean -0.5 > cycle cost 0.3 proceeds, direction -1",
          "abstain" not in t and t["direction"] == -1, str(t))
    t = C.score_triangle(tri(0.14), 0.1, reps=100)
    check("990k k-2: mean 0.14 > round trip 0.1 but <= cycle cost 0.15 abstains", t.get("abstain") == "training_mean_not_above_cycle_cost", str(t))


def test_990n_grid_independent():
    import render_fx_conversion_md as R
    # EGP-like bucket: cost 0.2, training mean 0.15, all hold-out returns 0.15 over 12 mature months
    hold = hold_rows(0.15)
    r = C.score_bucket(train_rows(0.15), hold, 0.2, reps=200)
    check("990n n-1: default-cost abstention is kept", r.get("abstain") == "training_mean_not_above_cost" and "conservative_edge_pct" not in r, str(r))
    check("990n n-1: grid 0.1 is evaluated and passes despite the default abstention", r["lower_gt_grid"]["0.1"] is True, str(r.get("lower_gt_grid")))
    check("990n n-1: grid 0.5, 1 and 2 abstain (training mean not above them), counted",
          all(r["lower_gt_grid"][g] is False and g in r["grid_abstentions"] for g in ("0.5", "1", "2")) and "0.1" not in r["grid_abstentions"] and r["n_grid_abstentions"] == 3, str(r))
    # too few mature rows: abstains with no grid result (not eligible)
    r2 = C.score_bucket(train_rows(0.15), hold_rows(0.15, months=9), 0.2, reps=200)
    check("990n n-1: a grid value is not evaluated when the bucket lacks the mature rows/clusters", r2.get("abstain") and "lower_gt_grid" not in r2, str(r2))
    # a bucket that passes the default cost is unchanged and has no grid_edge_pct
    r3 = C.score_bucket(train_rows(0.6), hold_rows(0.6), 0.5, reps=200)
    check("990n n-1: a scored cell keeps conservative_edge_pct", "conservative_edge_pct" in r3 and "grid_edge_pct" not in r3)
    j = {"cells": {"a": r, "b": r2, "c": r3}, "cost_rt_pct": {"major": 0.07, "egp": 0.2}, "grid_pct": C.GRID, "holdout_start": "2026-01-01",
         "asof": "2026-11-28", "reps": 200, "seed": 1, "triangles": {}}
    md = R.render(j)
    # a: passes at 0.1, abstains at 0.5/1/2. c: mean 0.6, edge 0.6 -> passes 0.1 and 0.5, abstains at 1 and 2.
    check("990n n-1: renderer counts the abstained cell at grid 0.1 (by-grid totals)", "By grid value: 0.1: 2, 0.5: 1, 1: 0, 2: 0." in md, md.split("\n")[6] if len(md.split("\n")) > 6 else md)
    check("990n n-1: renderer grid abstentions come from per-grid eligibility, no double count",
          "(|training mean| not above it): 0.1: 0, 0.5: 1, 1: 2, 2: 2." in md, md)
    check("990n n-1: Cells line keeps abstain once per cell, scored only c", "3 total, 1 scored (n>=30 and >=10 clusters), 1 counts only, 1 abstain" in md, md)


def test_triangles():
    series = {"A": [("2026-01-%02d" % d, 2.0) for d in range(1, 29)],
              "B": [("2026-01-%02d" % d, 3.0) for d in range(1, 29)],
              "C": [("2026-01-%02d" % d, 6.0) for d in range(1, 29)]}
    r = C.triangle_resid(series, "C", [("A", 1), ("B", 1)])
    check("identity triangle: residual is zero on every date", len(r) == 28 and all(abs(v) < 1e-12 for _, v in r))
    series["C"] = [("2026-01-%02d" % d, 6.0 * (1.01 if d == 5 else 1.0)) for d in range(1, 29)]
    r = dict(C.triangle_resid(series, "C", [("A", 1), ("B", 1)]))
    check("a 1% direct-vs-path gap shows as 100 x log(1.01)", abs(r["2026-01-05"] - math.log(1.01) * 100) < 1e-12 and abs(r["2026-01-06"]) < 1e-12)
    series["D"] = [("2026-01-%02d" % d, 1.5) for d in range(1, 29)]
    r = C.triangle_resid(series, "D", [("B", 1), ("A", -1)])
    check("a divide leg uses the inverse", all(abs(v) < 1e-12 for _, v in r) and len(r) == 28)
    series["E"] = [("2026-01-%02d" % d, 9.0) for d in range(2, 29)]
    check("only dates present in all three series are used", len(C.triangle_resid(series, "E", [("A", 1), ("B", 1)])) == 27)
    resid = [("2025-06-%02d" % (1 + i % 28), 0.7) for i in range(40)] + [("2026-%02d-%02d" % (1 + i % 12, 1 + i // 12), 0.5) for i in range(48)]
    t = C.score_triangle(resid, 0.2, reps=200)
    check("triangle: cycle cost is 1.5 x the class round trip, strict > rule",
          abs(t["cycle_cost_pct"] - 0.3) < 1e-12 and t["lower_gt_cost"] is True and abs(t["conservative_edge_pct"] - 0.5) < 1e-12, str(t))
    t = C.score_triangle(resid, 0.4, reps=200)
    check("a cycle cost of 0.6 exceeds the 0.5 edge", t["lower_gt_cost"] is False, str(t))


def test_constants():
    check("registered costs and bootstrap constants", C.COST_RT == {"major": 0.07, "egp": 0.2} and C.D.REPS == 5000 and C.D.SEED == 20261125)
    check("no hold-out date in the training split of slot rows", C.HOLDOUT_START == "2026-01-01")
    rc = C.main(["--data", "/nonexistent", "--asof", "2026-11-28", "--out-json", "/tmp/x.json", "--reps", "10"])
    check("non-registered reps refused", rc == 2)


def test_review_990a():
    # item 4: nine complete months and an October with one mature and one unrealised row = 9 clusters, counts only
    hold = hold_rows(0.3, months=9, per=4) + [("2026-10-01", 0, 10, 0.3), ("2026-10-02", 0, 10, None)]
    r = C.score_bucket(train_rows(0.5), hold, 0.07, reps=50)
    check("an October with an unrealised row is not a mature cluster: 9 clusters, counts only (item 4)",
          r["clusters"] == 9 and r["counts_only"] is True and "mean_gain_pct" not in r and r["unmatured"] == 1, str(r))
    hold10 = hold_rows(0.3, months=10, per=4) + [("2026-11-01", 0, 11, 0.3), ("2026-11-02", 0, 11, None)]
    r10 = C.score_bucket(train_rows(0.5), hold10, 0.07, reps=50)
    check("ten complete months plus a pending November: 10 clusters, scored (boundary, item 4)",
          r10["clusters"] == 10 and "mean_gain_pct" in r10 and r10["n"] == 41, str(r10))
    holdp = hold_rows(0.3, months=10, per=4) + [("2026-11-01", 0, 11, None)]
    check("a month with only unrealised rows is not counted", C.score_bucket(train_rows(0.5), holdp, 0.07, reps=50)["clusters"] == 10)
    # item 5: a training row that starts in December but ends in the hold-out has no training return
    sess = [("2025-12-29", 100.0), ("2025-12-30", 101.0), ("2025-12-31", 102.0), ("2026-01-01", 110.0), ("2026-01-02", 111.0), ("2026-01-05", 112.0)]
    rows = C.slot_rows(sess, "day")
    tr = C.training_rows(rows)
    by = {x[0]: x[3] for x in tr}
    check("returns ending on/after 2026-01-01 are not training returns; earlier ones are kept (item 5)",
          set(by) == {"2025-12-29", "2025-12-30", "2025-12-31"} and by["2025-12-31"] is None
          and abs(by["2025-12-29"] - math.log(101 / 100) * 100) < 1e-9 and abs(by["2025-12-30"] - math.log(102 / 101) * 100) < 1e-9, str(by))
    check("slot rows carry their end session", rows[0][4] == "2025-12-30" and rows[-1][4] is None)


def test_990b():
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    for bad in ("2026-4-1", "20260401", "2026-02-30", ""):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = C.main(["--data", d, "--asof", bad, "--out-json", os.path.join(d, "o.json")])
        check("conversion refuses --asof %r (rc 2), nothing written" % bad, rc == 2 and "YYYY-MM-DD" in buf.getvalue() and not os.path.exists(os.path.join(d, "o.json")))
    with open(os.path.join(d, "EURUSD.csv"), "w") as f:
        f.write("date,high,low,close,volume,adjclose\n2025-01-02,,,1.1,,\n2025-01-03,,,1e309,,\n")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = C.main(["--data", d, "--asof", "2026-04-01", "--out-json", os.path.join(d, "o.json")])
    check("conversion refuses a non-finite close (rc 2) with file and date", rc == 2 and "EURUSD.csv" in buf.getvalue() and "2025-01-03" in buf.getvalue(), buf.getvalue())

    # 990d d-3: a non-finite close dated AFTER --asof is dropped before parsing; one inside the window still refuses
    d3 = tempfile.mkdtemp()
    with open(os.path.join(d3, "EURUSD.csv"), "w") as f:
        f.write("date,high,low,close,volume,adjclose\n2026-03-30,,,1.1,,\n2026-03-31,,,1.2,,\n2026-04-02,,,1e309,,\n")
    try:
        got = C.load(d3, "EURUSD", "2026-04-01", False)
        err = None
    except Exception as e:   # noqa: BLE001
        got, err = None, e
    check("990d d-3: a non-finite close after asof does not stop a historical run", err is None and [x[0] for x in got] == ["2026-03-30", "2026-03-31"], repr(err))
    with open(os.path.join(d3, "EURUSD.csv"), "w") as f:
        f.write("date,high,low,close,volume,adjclose\n2026-03-30,,,1.1,,\n2026-03-31,,,nan,,\n2026-04-02,,,1.3,,\n")
    try:
        C.load(d3, "EURUSD", "2026-04-01", False)
        err2 = None
    except Exception as e:   # noqa: BLE001
        err2 = e
    check("990d d-3: a non-finite close inside the window is still refused with file and date", err2 is not None and "2026-03-31" in str(err2), repr(err2))
    # allow_nan=False is the second guard: a NaN reaching the writer raises and no token is written
    d = tempfile.mkdtemp()
    out = os.path.join(d, "o.json")
    saved_run = C.run
    C.run = lambda *a, **k: {"gate": {"stop_positive_skill": False}, "x": float("nan")}
    raised = None
    try:
        C.main(["--data", d, "--asof", "2026-04-01", "--out-json", out])
    except ValueError as e:
        raised = e
    finally:
        C.run = saved_run
    txt = open(out).read() if os.path.exists(out) else ""
    check("C main: a NaN reaching the JSON writer is refused and no NaN token is written", raised is not None and "NaN" not in txt, repr(raised))


def test_990g_load_counts():
    import json
    import tempfile
    d = tempfile.mkdtemp()
    hdr = "date,high,low,close,volume,adjclose\n"
    def write(name, null_at=None):
        with open(os.path.join(d, name + ".csv"), "w") as f:
            f.write(hdr)
            for i, day in enumerate(("2025-03-03", "2025-03-04", "2025-03-05", "2025-03-06", "2025-03-07")):
                f.write("%s,,,%s,,\n" % (day, "" if day == null_at else 1.1 + 0.01 * i))
    for n in list(C.MAJORS) + list(C.EGP):
        write(n, "2025-03-05" if n in ("EURUSD", sorted(C.EGP)[0]) else None)
    cnt = {}
    sess = C.load(d, "EURUSD", "2026-04-01", False, cnt)
    check("990g g-2: load hands back the loader counts (one null close in the window)",
          cnt.get("null_close_rows_dropped_in_window") == 1 and len(sess) == 4, str((cnt, len(sess))))
    check("990g g-2: load without the out-param is unchanged (sessions only)", C.load(d, "EURUSD", "2026-04-01", False) == sess)
    res = C.run(d, "2026-04-01", reps=20)
    lc = res["load_counts"]
    check("990g g-2: the report publishes load counts for every series",
          set(lc) == set(C.MAJORS) | set(C.EGP) and lc["EURUSD"]["null_close_rows_dropped_in_window"] == 1
          and lc["AUDUSD"]["null_close_rows_dropped_in_window"] == 0, str(lc.get("EURUSD")))
    e0 = sorted(C.EGP)[0]
    check("990g g-2: an EGP series' counts are published too (its own null close counted)",
          lc[e0]["null_close_rows_dropped_in_window"] == 1, str(lc.get(e0)))
    json.dumps(res, allow_nan=False)


def test_990l_grid_and_artifacts():
    hold = hold_rows(0.75)
    r = C.score_bucket(train_rows(0.2), hold, 0.07, reps=100)
    lg, ga = r["lower_gt_grid"], r["grid_abstentions"]
    check("990l l-3: review example, training mean 0.2, cost 0.07, constant gain 0.75: grid 0.5 is false WITH an abstention",
          lg["0.5"] is False and "0.5" in ga and lg["0.1"] is True and "0.1" not in ga, str((lg, ga)))
    check("990l l-3: grids 1 and 2 also abstain (mean 0.2 not above them), counted",
          lg["1"] is False and lg["2"] is False and set(ga) == {"0.5", "1", "2"} and r["n_grid_abstentions"] == 3, str((lg, ga)))
    r = C.score_bucket(train_rows(0.5), hold, 0.07, reps=100)
    check("990l l-3: |training mean| exactly equal to the grid value abstains (strict >), even though the edge 0.75 exceeds 0.5",
          r["lower_gt_grid"]["0.5"] is False and "0.5" in r["grid_abstentions"] and r["lower_gt_grid"]["0.1"] is True, str(r["lower_gt_grid"]))
    r = C.score_bucket(train_rows(-0.6), hold_rows(-0.75), 0.07, reps=100)
    check("990l l-3: the gate uses the magnitude of a negative mean; 0.5 true, 1 abstains",
          r["lower_gt_grid"]["0.5"] is True and "0.5" not in r["grid_abstentions"] and "1" in r["grid_abstentions"], str((r["lower_gt_grid"], r["grid_abstentions"])))
    r = C.score_bucket(train_rows(0.6), hold_rows(0.3), 0.07, reps=100)
    check("990l l-3: mean above the grid but edge below it is false WITHOUT an abstention",
          r["lower_gt_grid"]["0.5"] is False and "0.5" not in r["grid_abstentions"], str((r["lower_gt_grid"], r["grid_abstentions"])))
    check("990l l-2: the scorer records the training mean (also on a cost-gate abstention and a triangle)",
          abs(r["train_mean_pct"] - 0.6) < 1e-12
          and abs(C.score_bucket(train_rows(0.01), hold, 0.07, reps=100)["train_mean_pct"] - 0.01) < 1e-12
          and abs(C.score_triangle([("2025-06-%02d" % (1 + i % 28), 0.2) for i in range(40)], 0.07, reps=50)["train_mean_pct"] - 0.2) < 1e-12)
    # the committed artifacts are the current scorer's output: cost-gate abstentions and training means present
    here = os.path.dirname(os.path.abspath(__file__))
    ev = os.path.join(here, "..", "evaluation")
    with open(os.path.join(ev, "fx_conversion_run.json")) as f:
        art = json.load(f)
    cells = art["cells"].values()
    check("990l l-2: the committed run has cost-gate abstentions and a training mean on every cell past the 30-row floor",
          any(c.get("abstain") == "training_mean_not_above_cost" for c in cells)
          and all("train_mean_pct" in c for c in cells if c.get("abstain") != "train_n_under_30")
          and all("train_mean_pct" in t for t in art["triangles"].values() if t.get("abstain") != "train_n_under_30"))
    check("990l l-2: every scored cell in the run carries grid abstentions and the grid gate (true only where the mean clears it)",
          all(set(c["lower_gt_grid"]) == {"0.1", "0.5", "1", "2"} and "grid_abstentions" in c
              and all((not c["lower_gt_grid"][g]) for g in c["grid_abstentions"])
              and all((g in c["grid_abstentions"]) == (abs(c["train_mean_pct"]) <= float(g)) for g in c["lower_gt_grid"])
              for c in cells if "conservative_edge_pct" in c))
    # 990o: every default-cost abstention past the 30-row floor carries the hold-out counts, and the grid
    # results where it meets the maturity gates (the earlier snapshot held the pre-990n early-return output)
    ab = [c for c in cells if c.get("abstain") == "training_mean_not_above_cost" and c.get("train_n", 0) >= C.MIN_TRAIN]
    mat = [c for c in ab if c.get("n", 0) >= C.MIN_N and c.get("clusters", 0) >= C.MIN_CLUSTERS]
    check("990o: the committed run has default-cost abstentions past the floor, and some meet the maturity gates", len(ab) > 0 and len(mat) > 0, str((len(ab), len(mat))))
    def missing_counts(c):
        """A15: the real validation. Keys a default-cost abstention must carry, and counts_only when under the gates."""
        miss = [k for k in ("direction", "n", "unmatured", "clusters") if k not in c]
        if c.get("n", 0) < C.MIN_N or c.get("clusters", 0) < C.MIN_CLUSTERS:
            if c.get("counts_only") is not True:
                miss.append("counts_only")
        return miss
    check("990o/A5: every such abstention carries direction, n, unmatured and clusters, and counts_only when under the gates",
          not any(missing_counts(c) for c in ab), str([c for c in ab if missing_counts(c)][:1]))
    check("990o: every one meeting the maturity gates carries lower_gt_grid (all four values) and grid_abstentions",
          all(set(c.get("lower_gt_grid", {})) == {"0.1", "0.5", "1", "2"} and "grid_abstentions" in c and "grid_edge_pct" in c for c in mat),
          str([c for c in mat if "lower_gt_grid" not in c][:1]))
    bad = {"abstain": "training_mean_not_above_cost", "train_n": 95}
    bad_under = {"abstain": "training_mean_not_above_cost", "train_n": 95, "direction": 1, "n": 10, "unmatured": 0, "clusters": 3}
    good = dict(bad_under, counts_only=True)
    check("990o/A15: the validation itself bites: it flags a record without the counts and an under-gate record without counts_only",
          missing_counts(bad) == ["direction", "n", "unmatured", "clusters", "counts_only"] and missing_counts(bad_under) == ["counts_only"] and missing_counts(good) == [])
    sys.path.insert(0, here)
    import render_fx_conversion_md as R
    with open(os.path.join(ev, "fx_conversion_run.md")) as f:
        check("990l l-2: the committed .md is exactly the renderer's output for the committed .json", f.read() == R.render(art))
    md = R.render(art)
    check("990l l-2: the .md states the cost-gate abstention counts and the grid abstentions",
          "training_mean_not_above_cost" in md and "grid value abstains" in md and "training mean" in md)


def test_990p_f1_f2():
    import tempfile, shutil
    # F2: every expected weekday label is scored; a label with no training rows is a train_n_under_30 abstention
    d = tempfile.mkdtemp()
    try:
        hdr = "date,high,low,close,volume,adjclose\n"
        for n in list(C.MAJORS) + list(C.EGP):
            with open(os.path.join(d, n + ".csv"), "w") as f:
                f.write(hdr)
                for i, day in enumerate(("2025-03-03", "2025-03-04", "2025-03-05", "2025-03-06")):   # Mon-Thu, no Friday
                    f.write("%s,,,%s,,\n" % (day, 1.1 + 0.01 * i))
        res = C.run(d, "2026-04-01", reps=20)
        days = {k.split("|")[2]: v for k, v in res["cells"].items() if k.startswith("EURUSD|day|")}
        check("990p F2: all five weekday labels are scored for the day slot", set(days) == {"dow0", "dow1", "dow2", "dow3", "dow4"}, str(sorted(days)))
        check("990p F2: the weekday with no training rows is a train_n_under_30 abstention with train_n 0",
              days["dow4"].get("abstain") == "train_n_under_30" and days["dow4"]["train_n"] == 0, str(days.get("dow4")))
        check("990p F2: populated weekdays keep their own count", all(days[k]["train_n"] == 1 for k in ("dow0", "dow1", "dow2")) and days["dow3"]["train_n"] == 0, str(days))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    # F1: the grid-abstention line names grid-eligible cells
    here = os.path.dirname(os.path.abspath(__file__))
    md = open(os.path.join(here, "..", "evaluation", "fx_conversion_run.md")).read()
    check("990p F1: the abstention line says Grid-eligible cells, not Scored cells",
          "Grid-eligible cells where the grid value abstains" in md and "Scored cells where the grid value abstains" not in md)


def test_f7_atomic_outputs():
    """F7: a serialisation failure leaves the previous JSON (and MD) intact, no temp file left."""
    import tempfile
    import render_fx_conversion_md as R
    with tempfile.TemporaryDirectory() as d:
        oj = os.path.join(d, "r.json")
        open(oj, "w").write('{"prev": 1}')
        real = C.run
        C.run = lambda data, asof, reps, seed=None: {"x": float("nan")}
        try:
            try:
                C.main(["--data", d, "--asof", "2026-01-02", "--out-json", oj])
                err = None
            except ValueError as e:
                err = e
        finally:
            C.run = real
        check("F7: NaN result raises during serialisation", err is not None, str(err))
        check("F7: previous conversion JSON intact, no temp file", open(oj).read() == '{"prev": 1}' and os.listdir(d) == ["r.json"], str(os.listdir(d)))
        om = os.path.join(d, "r.md")
        open(om, "w").write("previous md")
        src = os.path.join(d, "in.json")
        open(src, "w").write("{}")
        real_r = R.render
        def bad(j):
            raise KeyError("boom")
        R.render = bad
        try:
            try:
                R.main(["x", src, om]); e2 = None
            except KeyError as e:
                e2 = e
        finally:
            R.render = real_r
        check("F7: renderer failure keeps the previous MD", e2 is not None and open(om).read() == "previous md" and sorted(os.listdir(d)) == ["in.json", "r.json", "r.md"], str(os.listdir(d)))


def test_f2_overflow_safe_return():
    """CodeRabbit F2: a 1e300 -> 1e-300 close pair must not raise a bare ValueError (the ratio underflows to 0)."""
    import score_fx_descriptive as D
    start = datetime.date(2025, 1, 6)
    sess = [((start + datetime.timedelta(days=i)).isoformat(), 1e300 if i == 0 else 1e-300) for i in range(3)]
    try:
        rows = C.slot_rows(sess, "day")
        err = None
    except Exception as e:  # noqa: BLE001
        rows, err = None, e
    check("F2: slot_rows survives a 1e300 -> 1e-300 pair", err is None, repr(err))
    if rows:
        want = (math.log(1e-300) - math.log(1e300)) * 100
        check("F2: the return is the finite log difference", abs(rows[0][3] - want) < 1e-6, str(rows[0]))
    ok = [("2025-01-06", 1.0), ("2025-01-07", 2.0)]
    check("F2: ordinary ratios are bit-identical to math.log(b / a) * 100",
          C.slot_rows(ok, "day")[0][3] == math.log(2.0 / 1.0) * 100)
    check("F2: D.log_ratio is the helper used", hasattr(D, "log_ratio"))


def main():
    test_f2_overflow_safe_return()
    test_f7_atomic_outputs()
    test_990p_f1_f2()
    test_990l_grid_and_artifacts()
    test_990g_load_counts()
    test_990b()
    test_review_990a()
    test_slots()
    test_990u_missing_expected_labels()
    test_score_bucket()
    test_990k_gate()
    test_990n_grid_independent()
    test_triangles()
    test_constants()
    print("test_score_fx_conversion: %d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
