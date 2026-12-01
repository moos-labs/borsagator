"""Fixed synthetic checks for scripts/score_fx_holdout.py. Mutation-checked."""
import contextlib
import csv
import datetime
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_holdout as H  # noqa: E402
import score_fx_descriptive as D  # noqa: E402

PASS = FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL", name, detail)


def weekdays(start, end):
    d = datetime.date.fromisoformat(start)
    e = datetime.date.fromisoformat(end)
    while d <= e:
        if d.weekday() < 5:
            yield d.isoformat()
        d += datetime.timedelta(days=1)


def write(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "high", "low", "close", "volume", "adjclose"])
        for d, c in rows:
            w.writerow([d, "", "", c, "", ""])


def series(end, flat_from=None, drop=()):
    out, c = [], 1.0
    for i, d in enumerate(weekdays("2025-08-01", end)):
        if flat_from is None or d < flat_from:
            c *= 1.0 + (0.004 if i % 2 == 0 else -0.003) * (1 + (i % 7) / 7.0)
        if d not in drop:
            out.append((d, c))
    return out


_TMP = contextlib.ExitStack()          # 990s finding 5: suite-owned temp dirs, cleaned up on success and failure


def tmpdir():
    """990s: a directory inside a suite-owned TemporaryDirectory, removed on success and on failure. It is
    nested on purpose: a store's publish lock is a SIBLING of the store directory
    (fetch_fx_metals_store.publish_dir), so the lock file a scorer takes lands inside the owned dir too."""
    sub = os.path.join(_TMP.enter_context(tempfile.TemporaryDirectory()), "t")
    os.makedirs(sub)
    return sub


def cleanup_tmpdirs():
    _TMP.close()


def run_dir(end="2026-03-31", flat_from=None, asof="2026-04-01", drop_sar=()):
    d = tmpdir()
    base = series(end, flat_from)
    for n in ("EURUSD", "USDJPY", "USDEGP", "USDSAR", "USDAED"):
        write(os.path.join(d, n + ".csv"), base)
    write(os.path.join(d, "USDSAR.csv"), series(end, flat_from, drop_sar))
    for n in ("SAREGP_DERIVED", "AEDEGP_DERIVED"):
        write(os.path.join(d, n + ".csv"), base)
    return H.run(d, asof, reps=200), d


def test_990d():
    # d-1: a jump-excluded PENDING cutoff still keeps its month out of the mature set
    sess = series("2026-03-31")
    sess = sess[:-1] + [(sess[-1][0], sess[-1][1] * 1.3)]      # a jump on the last session
    rows_all, d_all = H.build_rows(sess, 5, True, False)
    rows_dj, d_dj = H.build_rows(sess, 5, True, True)
    check("990d d-1: the jump variant drops the pending last cutoff (fixture check)", d_dj >= 1 and len(rows_dj) < len(rows_all), str((d_all, d_dj)))
    check("990d d-1: the dropped pending cutoff's month is recorded as pending", "2026-03" in rows_dj.pending and "2026-03" in rows_all.pending, str(rows_dj.pending))
    mc_all, mc_dj = H.mature_clusters(rows_all), H.mature_clusters(rows_dj)
    check("990d d-1: the jump variant has the same mature clusters as the unfiltered one on the intended grid (March not mature)",
          mc_dj == mc_all and "2026-03" not in mc_dj and {"2026-01", "2026-02"} <= mc_dj, str((mc_all, mc_dj)))
    check("990d d-1: the dropped cutoff stays out of the scored rows", all(r["cutoff"] != rows_all[-1]["cutoff"] for r in rows_dj))
    check("990d d-1: a plain list (no metadata) behaves as before", H.mature_clusters([dict(r) for r in rows_all]) == mc_all)
    # d-2: warm-up per cutoff, not per file
    sh = [x for x in series("2026-04-30") if x[0] >= "2025-12-15"]
    dates = [x[0] for x in sh]
    i0 = next(k for k, x in enumerate(dates) if x >= "2026-01-01")
    rows, dropped = H.build_rows(sh, 5, False, False)
    first_ok = next(k for k in range(i0, len(dates), 5) if k >= 60)
    check("990d d-2: the fixture first cutoff lacks warm-up and a later one has it", i0 < 60 <= first_ok < len(dates), str((i0, first_ok)))
    check("990d d-2: cutoffs with a full warm-up are still scored, on the grid anchored at the first 2026 session",
          rows and rows[0]["cutoff"] == dates[first_ok] and (first_ok - i0) % 5 == 0, str([r["cutoff"] for r in rows[:2]]))
    wd = rows.warmup_dropped
    check("990d d-2: every skipped cutoff is listed with its reason, in order, from the first cutoff",
          [w["cutoff"] for w in wd] == [dates[k] for k in range(i0, first_ok, 5)] and all("SIGMA_WINDOW" in w["reason"] for w in wd), str(wd))
    check("990d d-2: nothing before 2026-01-01 and no skipped cutoff in the rows", all(r["cutoff"] >= "2026-01-01" for r in rows) and not ({w["cutoff"] for w in wd} & {r["cutoff"] for r in rows}))
    d = tmpdir()
    for n in ("EURUSD", "USDJPY", "USDEGP", "USDSAR", "USDAED", "SAREGP_DERIVED", "AEDEGP_DERIVED"):
        write(os.path.join(d, n + ".csv"), sh)
    res = H.run(d, "2026-05-01", reps=50)
    c0 = next(iter(res["cells"].values()))
    info = next(iter(c0["horizons"].values()))
    check("990d d-2: the run reports the skipped cutoffs under the horizon info", info["cutoffs_dropped_no_warmup"] == H.build_rows(sh, 1, False, False)[0].warmup_dropped and len(info["cutoffs_dropped_no_warmup"]) == 47, str(len(info["cutoffs_dropped_no_warmup"])))
    r1, dj1 = H.build_rows(sh, 1, False, False)
    check("990v F3: rows_intended counts retained + warm-up-dropped + jump-dropped cutoffs",
          info["rows_intended"] == len(r1) + dj1 + len(r1.warmup_dropped) and info["rows_intended"] > len(r1), str((info["rows_intended"], len(r1), dj1, len(r1.warmup_dropped))))
    # a file whose every cutoff lacks warm-up: empty rows, all listed (explained, not silent)
    tiny = [x for x in series("2026-02-27") if x[0] >= "2025-12-29"]
    rt, _ = H.build_rows(tiny, 5, False, False)
    check("990d d-2: with no cutoff having warm-up the rows are empty and each cutoff is listed", len(rt) == 0 and len(rt.warmup_dropped) > 0, str(len(rt.warmup_dropped)))


def test_all():
    check("zero-move interval score is 10 x |real|", H.zero_is(0.5) == 5.0 and H.zero_is(-0.25) == 2.5 and H.zero_is(0) == 0)
    # partial day dropped: a bar dated on/after asof is removed, an earlier one is kept
    d = tmpdir()
    p = os.path.join(d, "x.csv")
    write(p, [("2026-03-26", 1.0), ("2026-03-27", 1.1), ("2026-03-30", 1.2)])
    s, c = H.load_all(p, "2026-03-30")
    check("partial-day bar (date == asof) dropped, earlier bars kept", [x[0] for x in s] == ["2026-03-26", "2026-03-27"] and c["partial_day_sessions_dropped"] == 1, str((s, c)))
    s2, _ = H.load_all(p, "2026-03-31")
    check("asof after the last bar drops nothing", len(s2) == 3)
    # rows: first cutoff is the first session >= HOLDOUT_START; cutoffs every h sessions; immature flagged
    sess = series("2026-03-31")
    rows, dropped = H.build_rows(sess, 5, False, False)
    dates = [x[0] for x in sess]
    i0 = next(k for k, x in enumerate(dates) if x >= "2026-01-01")
    check("first cutoff is the first session on/after 2026-01-01 (Jan 1 is a Thursday)", rows[0]["cutoff"] == dates[i0] == "2026-01-01", rows[0]["cutoff"])
    check("cutoffs step by 5 sessions", [r["cutoff"] for r in rows[:3]] == [dates[i0], dates[i0 + 5], dates[i0 + 10]])
    check("no cutoff before the hold-out start", all(r["cutoff"] >= "2026-01-01" for r in rows))
    check("last cutoffs without a realised close are intended, not matured",
          rows[-1]["matured"] is False and rows[-1]["real"] is None and sum(not r["matured"] for r in rows) == 1, str([(r["cutoff"], r["matured"]) for r in rows[-3:]]))
    check("matured boundary: i+h == last index is matured (week)", all(r["matured"] for r in rows[:-1]))
    rows1, _ = H.build_rows(sess, 1, False, False)
    check("day: only the final session lacks a realised close", sum(not r["matured"] for r in rows1) == 1 and rows1[-1]["cutoff"] == dates[-1])
    mc = H.mature_clusters(rows1)
    check("a cluster with an unrealised intended row is not mature; others are", "2026-03" not in mc and {"2026-01", "2026-02"} <= mc, str(mc))
    # frozen bands and scoring
    H.fill(rows1, "day")
    r = rows1[0]
    check("v2 half = 1.15 x sigma x 100, naive half = 1.2816 x sigma x 100 (day)",
          abs(r["half_v2"] - 1.15 * r["sigma"] * 100) < 1e-9 and abs(r["half_naive"] - 1.2816 * r["sigma"] * 100) < 1e-9)
    H.fill(rows1[:6], "month")
    check("month half scales with sqrt(21)", abs(rows1[0]["half_v2"] - 1.20 * rows1[0]["sigma"] * math.sqrt(21) * 100) < 1e-9)
    # full run: gate passes on a noisy series, numbers present, cross-rate counts beside the cross rows
    res, _d = run_dir()
    check("gate passes: every zero-move skill is negative", not res["gate"]["stop_positive_skill"] and all(g["range_skill_zero_move_vs_naive"] < 0 for g in res["gate"]["zero_move"] if not g["value_withheld_counts_only"]) and len(res["gate"]["zero_move"]) > 0)
    # A12: a counts-only group keeps its gate decision but publishes no zero-move number
    zm = res["gate"]["zero_move"]
    cnt = {(c, h) for c, v in res["cells"].items() for h, x in v["horizons"].items() if x.get("counts_only") is True}
    wh = [g for g in zm if (g["cell"], g["horizon"] + "/" + g["rows"]) in cnt]
    check("A12: counts-only groups withhold range_skill_zero_move_vs_naive but keep positive_skill",
          all(g["range_skill_zero_move_vs_naive"] is None and g["value_withheld_counts_only"] and "positive_skill" in g for g in wh)
          and all(g["range_skill_zero_move_vs_naive"] is not None for g in zm if g not in wh), str((len(wh), len(zm))))
    day = res["cells"]["EURUSD"]["horizons"]["day/all_rows"]
    check("under 10 mature clusters (Jan-Mar = 2 of 3) the cell is counts only, no skill or CI", day["counts_only"] is True and "range_skill_v2_vs_naive" not in day and "range_skill_ci95" not in day, str(day))
    check("rows list carries every row with cell and maturity flag", any(x["cell"] == "EURUSD" and not x["matured"] for x in res["rows"]))
    cc = res["cells"]["SAREGP_DERIVED"]["cross_rate_counts"]
    check("cross-rate counts: full overlap, nothing dropped", cc["dropped_total"] == 0 and cc["overlap_rate_common_over_union"] == 1.0 and cc["common_dates_kept"] > 50, str(cc))
    res2, _ = run_dir(drop_sar=("2026-01-14", "2026-02-03"))
    cc2 = res2["cells"]["SAREGP_DERIVED"]["cross_rate_counts"]
    check("two dates missing in USDSAR: 2 dropped (usdegp only), overlap = common/union",
          cc2["dropped_usdegp_only"] == 2 and cc2["dropped_usdsar_only"] == 0 and cc2["dropped_total"] == 2
          and abs(cc2["overlap_rate_common_over_union"] - cc2["common_dates_kept"] / (cc2["common_dates_kept"] + 2)) < 1e-12, str(cc2))
    # falsification: flat hold-out (real = 0) gives the zero band a perfect score -> STOP, no v2 numbers
    res3, _ = run_dir(flat_from="2026-01-01")
    check("zero-move gate fires on a leakage-like series and stops before any v2 number",
          res3["gate"]["stop_positive_skill"] is True and all("range_skill_v2_vs_naive" not in h for c in res3["cells"].values() for h in c["horizons"].values()) and res3["rows"] == [])
    _o = tmpdir()
    out_json, out_md = os.path.join(_o, "o.json"), os.path.join(_o, "o.md")
    d3 = _d
    rc = H.main(["--data", d3, "--asof", "2026-04-01", "--out-json", out_json, "--out-md", out_md])
    check("main returns 0 on a passing gate", rc == 0 and os.path.exists(os.path.join(H.PC.resolve_dir(os.path.join(_o, "published")), "o.json")))
    check("main refuses non-registered reps", H.main(["--data", d3, "--asof", "2026-04-01", "--out-json", out_json, "--out-md", out_md, "--reps", "10"]) == 2)
    check("gate fires on any positive skill, not on zero or negative", H.gate_positive(1e-9) and not H.gate_positive(0.0) and not H.gate_positive(-0.2))
    # call-site pin: clusters whose zero band scores marginally BETTER than naive must fire the gate
    cl_pos = [[10, 5.0, 10.0, 8, 8, 9.99]]      # zero IS 9.99 < naive 10 -> skill +0.001
    cl_neg = [[10, 5.0, 10.0, 8, 8, 10.01]]     # zero IS 10.01 > naive 10 -> skill -0.001
    cl_eq = [[10, 5.0, 10.0, 8, 8, 10.0]]
    check("zero_move_check fires at +0.001, not at 0 or -0.001 (threshold pinned at the call site)",
          H.zero_move_check(cl_pos)[1] is True and H.zero_move_check(cl_neg)[1] is False and H.zero_move_check(cl_eq)[1] is False,
          str((H.zero_move_check(cl_pos), H.zero_move_check(cl_neg), H.zero_move_check(cl_eq))))
    res4, _ = run_dir(end="2026-11-27", asof="2026-11-28")
    e_day = res4["cells"]["EURUSD"]["horizons"]["day/all_rows"]
    e_mon = res4["cells"]["EURUSD"]["horizons"]["month/all_rows"]
    check("10 mature clusters: statistics present with keep-rule conditions", e_day["clusters"] == 10 and e_day["counts_only"] is False
          and "range_skill_ci95" in e_day and set(e_day["keep_rule_conditions"]) == {"range_skill_ge_0.10", "coverage_ci_overlaps_0.75_0.85", "n_ge_30", "clusters_ge_10"}, str(e_day))
    check("9 mature clusters: counts only", e_mon["clusters"] == 9 and e_mon["counts_only"] is True and "range_skill_v2_vs_naive" not in e_mon, str(e_mon))
    # keep rule conditions
    s = {"range_skill_v2_vs_naive": 0.10, "coverage_v2_ci95": [0.85, 0.9], "n": 30, "clusters": 10}
    check("keep boundaries inclusive: skill 0.10, cov CI edge 0.85, n 30, clusters 10", H.keep_block(s)["all_met"])
    for k, v in (("range_skill_v2_vs_naive", 0.0999), ("coverage_v2_ci95", [0.851, 0.9]), ("n", 29), ("clusters", 9)):
        check("keep fails when %s just misses" % k, not H.keep_block(dict(s, **{k: v}))["all_met"])
    check("coverage CI below the band edge: overlap at 0.75 is inclusive", H.keep_block(dict(s, coverage_v2_ci95=[0.6, 0.75]))["conditions"]["coverage_ci_overlaps_0.75_0.85"])


def test_review_990a():
    # item 7: asof is applied BEFORE the weekend merge. Sunday + Monday(asof): Sunday is an orphan
    # of the window, not merged into a Monday that is dropped
    d = tmpdir()
    p = os.path.join(d, "w.csv")
    write(p, [("2026-03-26", 1.0), ("2026-03-27", 1.1), ("2026-03-29", 1.15), ("2026-03-30", 1.2)])
    s, c = H.load_all(p, "2026-03-30")
    check("Sunday before the asof Monday is not counted as merged (item 7)",
          c["weekend_bars_merged"] == 0 and c["weekend_bars_dropped_no_monday"] == 1
          and c["partial_day_sessions_dropped"] == 1 and [x[0] for x in s] == ["2026-03-26", "2026-03-27"], str((s, c)))
    s2, c2 = H.load_all(p, "2026-03-31")
    check("with asof after Monday the same Sunday merges", c2["weekend_bars_merged"] == 1 and len(s2) == 3, str(c2))
    # items 8, 9: zero naive loss is undefined, never a ZeroDivisionError and never a pass
    cl0 = [[5, 0.0, 0.0, 5, 5, 0.0]]
    check("skill undefined (None) on zero naive loss; gate does not fire, value None (item 8)",
          H.skill(cl0) is None and H.zero_move_check(cl0) == (None, False))
    mixed = [[5, 0.0, 0.0, 5, 5, 0.0]] * 9 + [[5, 4.0, 10.0, 4, 4, 12.0]]
    b = H.boot(mixed, 300, 1)
    check("bootstrap: zero-loss resamples are counted, not fatal, and CI uses the defined replicates (item 9)",
          b["skill_undefined_replicates"] > 0 and b["range_skill_ci95"] is not None and b["coverage_v2_ci95"] is not None, str(b))
    import random
    rng, kk, exp = random.Random(1), len(mixed), []
    for _ in range(300):
        sm = [mixed[rng.randrange(kk)] for _ in range(kk)]
        sk = H.skill(sm)
        if sk is not None:
            exp.append(sk)
    exp.sort()
    mm = len(exp)
    check("CI percentiles use the number of DEFINED replicates", b["range_skill_ci95"] == [exp[int(0.025 * mm)], exp[min(mm - 1, int(0.975 * mm))]]
          and mm < 300 and int(0.025 * mm) != int(0.025 * 300), str((mm, b)))
    ks = {"range_skill_v2_vs_naive": None, "coverage_v2_ci95": [0.8, 0.8], "n": 99, "clusters": 99}
    check("an undefined RangeSkill never meets the keep condition", not H.keep_block(ks)["conditions"]["range_skill_ge_0.10"])
    allzero = H.boot([[5, 0.0, 0.0, 5, 5, 0.0]] * 3, 50, 1)
    check("all resamples undefined: CI is None and the count is reps", allzero["skill_undefined_replicates"] == 50 and allzero["range_skill_ci95"] is None)
    ok = H.boot([[5, 4.0, 10.0, 4, 4, 12.0], [5, 3.0, 9.0, 4, 4, 11.0]], 100, 1)
    check("no undefined replicates on a positive-loss history", ok["skill_undefined_replicates"] == 0)
    # constant series: a mature cluster with zero volatility runs end to end
    d2 = tmpdir()
    flat = [(x, 1.0) for x in weekdays("2025-08-01", "2026-11-27")]
    for n in ("EURUSD", "USDJPY", "USDEGP", "USDSAR", "USDAED", "SAREGP_DERIVED", "AEDEGP_DERIVED"):
        write(os.path.join(d2, n + ".csv"), flat)
    rflat = H.run(d2, "2026-11-28", reps=50)
    g = rflat["gate"]["zero_move"]
    check("constant series: run returns, gate rows flagged undefined, stop False (item 8)",
          rflat["gate"]["stop_positive_skill"] is False and g and all(x["undefined_zero_naive_loss"] for x in g))
    md = H.render(rflat)
    check("render reports undefined, no crash", "undefined (zero naive loss)" in md)
    # items 10, 11: counts-only groups keep audit identifiers and maturity flags, no scores
    res, d3 = run_dir(end="2026-01-02", asof="2026-01-03")
    e = res["cells"]["EURUSD"]["horizons"]["day/all_rows"]
    rows = [x for x in res["rows"] if x["cell"] == "EURUSD" and x["horizon"] == "day"]
    check("no mature cluster: the intended rows are still listed, flagged not mature (item 10)",
          e["n"] == 0 and len(rows) == 2 and sum(x["matured"] for x in rows) == 1 and not any(x["in_mature_cluster"] for x in rows), str((e, rows)))
    scoring = {"real", "sigma", "half_v2", "half_naive", "is_v2", "is_naive", "is_zero", "in_v2", "in_naive"}
    check("counts-only rows carry no score or coverage field (items 10, 11)", all(not (scoring & set(x)) for x in rows))
    res5, _ = run_dir()
    co = [x for x in res5["rows"] if x["cell"] == "EURUSD" and x["horizon"] == "day"]
    check("9-cluster style counts-only group: rows present with maturity flags, scores withheld, no cutoff or cluster identity (item 11, 990b b-6)",
          len(co) > 10 and all(not (scoring & set(x)) and "in_mature_cluster" in x and "matured" in x
                               and "cluster" not in x and "cutoff" not in x for x in co))
    full, _ = run_dir(end="2026-11-27", asof="2026-11-28")
    fr = [x for x in full["rows"] if x["cell"] == "EURUSD" and x["horizon"] == "day" and x["matured"]]
    check("group with 10 mature clusters keeps its row scores", fr and all("is_v2" in x and "in_naive" in x for x in fr))
    # item 12: --asof must be a real zero-padded date
    out_json, out_md = os.path.join(tmpdir(), "o.json"), os.path.join(tmpdir(), "o.md")
    check("valid_asof accepts 2026-02-01 and refuses 2026-2-01, 20260201, 2026-02-30, empty",
          H.valid_asof("2026-02-01") and not H.valid_asof("2026-2-01") and not H.valid_asof("20260201")
          and not H.valid_asof("2026-02-30") and not H.valid_asof(""))
    check("main refuses a malformed --asof before any run and writes nothing",
          H.main(["--data", d3, "--asof", "2026-2-01", "--out-json", out_json, "--out-md", out_md]) == 2 and not os.path.exists(out_json))
    # item 15: a realisation exactly on the final session is matured; one session earlier it is pending
    for end, want in (("2026-03-26", True), ("2026-03-25", False)):
        sess = series(end)
        dates = [x[0] for x in sess]
        i0 = dates.index("2026-01-01")
        rws, _ = H.build_rows(sess, 5, False, False)
        c55 = [r for r in rws if r["cutoff"] == dates[i0 + 55]]
        check("cutoff at relative 55 (realises at 60) with %s as the final session: matured=%s (item 15)" % (end, want),
              len(dates) - 1 - i0 == (60 if want else 59) and len(c55) == 1 and c55[0]["matured"] is want, str((len(dates) - 1 - i0, c55)))


def test_990b():
    import random
    # b-6: counts-only audit rows carry no cutoff or cluster identity, so no join can rebuild a score
    rows = [{"cutoff": "2026-01-02", "cluster": "2026-01", "matured": True, "real": 1.0, "is_v2": 2.0},
            {"cutoff": "2026-01-05", "cluster": "2026-01", "matured": False, "real": None}]
    co = H.counts_only_rows(rows, "USDEGP", "day", "jump_days_excluded", {"2026-01"})
    check("counts-only rows: exactly cell, horizon, variant and flags",
          co == [{"cell": "USDEGP", "horizon": "day", "matured": True, "in_mature_cluster": True, "variant": "jump_days_excluded"},
                 {"cell": "USDEGP", "horizon": "day", "matured": False, "in_mature_cluster": True, "variant": "jump_days_excluded"}], str(co))
    check("no variant key when the group has no variants", "variant" not in H.counts_only_rows(rows, "X", "day", None, set())[0])
    # b-2: non-finite closes refused in the loader, the cross-rate counts and the CLI
    res, d = run_dir()
    p = os.path.join(d, "EURUSD.csv")
    good = series("2026-03-31")
    for bad in ("1e309", "nan"):
        write(p, good[:-1] + [(good[-1][0], bad)])
        try:
            H.run(d, "2026-04-01", reps=50)
            msg = None
        except H.D.DataError as e:
            msg = str(e)
        check("hold-out loader refuses a %s close with file and date" % bad, msg is not None and "EURUSD.csv" in msg and good[-1][0] in msg, str(msg))
    check("CLI exits 2 and writes no report on a non-finite close",
          H.main(["--data", d, "--asof", "2026-04-01", "--out-json", os.path.join(d, "o.json"), "--out-md", os.path.join(d, "o.md")]) == 2
          and not os.path.exists(os.path.join(d, "o.json")))
    write(p, good)
    write(os.path.join(d, "USDSAR.csv"), good[:-1] + [(good[-1][0], "1e309")])
    try:
        H.cross_counts(d, "SAREGP_DERIVED", "2026-04-01")
        msg = None
    except H.D.DataError as e:
        msg = str(e)
    check("cross-rate counts refuse a non-finite close too", msg is not None and "USDSAR.csv" in msg, str(msg))
    # b-4 (bootstrap percentile index by the defined count): independent recomputation
    cl = [[1, 0.1 * (i + 1), 0.0, 1, 1, 0.0] for i in range(11)] + [[1, 0.37, 2.0, 1, 1, 0.0]]
    reps, seed = 400, 5
    rng = random.Random(seed)
    defined = []
    for _ in range(reps):
        s = [cl[rng.randrange(12)] for _ in range(12)]
        r = H.skill(s)
        if r is not None:
            defined.append(r)
    defined.sort()
    m = len(defined)
    b = H.boot(cl, reps, seed)
    check("fixture has many undefined and many distinct defined replicates (not vacuous)", 0 < b["skill_undefined_replicates"] and len(set(defined)) > 20
          and int(0.025 * m) != int(0.025 * reps) and m == reps - b["skill_undefined_replicates"], str((m, len(set(defined)))))
    check("percentile indexes follow the defined-replicate count",
          b["range_skill_ci95"] == [defined[int(0.025 * m)], defined[min(m - 1, int(0.975 * m))]], str(b["range_skill_ci95"]))

    # allow_nan=False is the second guard: a NaN reaching the writer raises and no token is written
    d = tmpdir()
    out = os.path.join(d, "o.json")
    saved_run = H.run
    H.run = lambda *a, **k: {"gate": {"stop_positive_skill": False}, "x": float("nan")}
    with open(out, "w") as f:
        f.write("previous report")
    raised = None
    try:
        H.main(["--data", d, "--asof", "2026-04-01", "--out-json", out, "--out-md", out + ".md"])
    except ValueError as e:
        raised = e
    finally:
        H.run = saved_run
    txt = open(out).read() if os.path.exists(out) else ""
    check("H main: a NaN reaching JSON serialization is refused and the previous report survives",
          raised is not None and txt == "previous report", repr(raised))


def test_990u_atomic_report_writes():
    # Main's serialization failure must not truncate a pre-existing JSON report.
    d = tmpdir()
    out = os.path.join(d, "existing.json")
    with open(out, "w") as f:
        f.write("previous report")
    saved_run = H.run
    H.run = lambda *a, **k: {"gate": {"stop_positive_skill": False}, "x": float("nan")}
    try:
        try:
            H.main(["--data", d, "--asof", "2026-04-01", "--out-json", out, "--out-md", out + ".md"])
            error = None
        except ValueError as e:
            error = e
    finally:
        H.run = saved_run
    check("990u F4: main's JSON failure preserves the pre-existing report",
          error is not None and open(out).read() == "previous report", repr(error))
    # Every atomic writer retains its destination when serialization/rendering fails.
    for label, writer in (("json", lambda path: H._atomic_write(path, lambda f: json.dump({"x": float("nan")}, f, allow_nan=False))),
                          ("markdown", lambda path: H._atomic_write(path, lambda f: (_ for _ in ()).throw(ValueError("render failed")))),
                          ("cutoffs", lambda path: H._atomic_write(path, lambda f: json.dump({"x": float("inf")}, f, allow_nan=False)))):
        d = tmpdir()
        out = os.path.join(d, label)
        with open(out, "w") as f:
            f.write("previous report")
        try:
            writer(out)
            error = None
        except ValueError as e:
            error = e
        check("990u F4: %s writer failure preserves the existing report" % label,
              error is not None and open(out).read() == "previous report", repr(error))


def test_990e_e1():
    res, d = run_dir()
    co = [(n, k, v) for n, c in res["cells"].items() for k, v in c["horizons"].items() if v.get("counts_only")]
    check("990e e-1: fixture has counts-only groups", len(co) > 0)
    check("990e e-1: counts-only groups carry no first/last cutoff in the report", all("first_cutoff" not in v and "last_cutoff" not in v for _, _, v in co), str(co[:1]))
    ids = {(i["cell"], i["horizon"] + "/" + i["variant"]): i for i in res["cutoff_identities"]}
    check("990e e-1: every counts-only group (scored, non-empty) has its variant-specific identity in the separate section",
          all((n, k) in ids and ids[(n, k)]["first_cutoff"] <= ids[(n, k)]["last_cutoff"] for n, k, _ in co) and len(ids) == len(co), str((len(ids), len(co))))
    check("990e e-1: a group with several intended rows has first < last cutoff in its identity",
          all(ids[(n, k)]["first_cutoff"] < ids[(n, k)]["last_cutoff"] for n, k, v in co if v["rows_intended"] > 1) and any(v["rows_intended"] > 1 for _, _, v in co))
    check("990e e-1: the counts-only rows still carry no cutoff or scores",
          all("cutoff" not in r and "real" not in r and "is_v2" not in r for r in res["rows"]) and len(res["rows"]) > 0, "")
    # an eligible group (>= 10 clusters) keeps its first/last cutoff in the report and is not listed in the identities
    res2, d2 = run_dir(end="2026-11-27", asof="2026-11-28")
    el = [(n, k, v) for n, c in res2["cells"].items() for k, v in c["horizons"].items() if v.get("counts_only") is False]
    check("990e e-1: eligible groups keep first/last cutoff in the report and are not in the identities",
          len(el) > 0 and all("first_cutoff" in v and "last_cutoff" in v and (n, k) not in {(i["cell"], i["horizon"] + "/" + i["variant"]) for i in res2["cutoff_identities"]} for n, k, v in el))
    # main: the counts-only JSON never holds the identities; the separate file does, only when asked
    out = tmpdir()
    argv = ["--data", d, "--asof", "2026-04-01", "--out-json", os.path.join(out, "a.json"), "--out-md", os.path.join(out, "a.md")]
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()):
        rc = H.main(argv)
    gp = lambda n: os.path.join(H.PC.resolve_dir(os.path.join(out, "published")), n)
    j = json.load(open(gp("a.json")))
    check("990e e-1: main without --out-cutoffs-json writes no identities anywhere and none in the report", rc == 0 and "cutoff_identities" not in j and not os.path.exists(gp("c.json")), str(rc))
    with contextlib.redirect_stdout(io.StringIO()):
        rc = H.main(argv + ["--out-cutoffs-json", os.path.join(out, "c.json")])
    c = json.load(open(gp("c.json")))
    j = json.load(open(gp("a.json")))
    check("990e e-1: with --out-cutoffs-json the identities are in the separate file only", rc == 0 and len(c["cutoff_identities"]) == len(ids) and "cutoff_identities" not in j
          and "first_cutoff" not in json.dumps([v for cc in j["cells"].values() for k, v in cc["horizons"].items() if v.get("counts_only")]))


def test_990w_f3_f4():
    res, d = run_dir(end="2026-11-27", asof="2026-11-28")
    el = [(n, k, v) for n, c in res["cells"].items() for k, v in c["horizons"].items() if v.get("counts_only") is False]
    bad, pend_seen = [], 0
    for n, k, v in el:
        h, var = k.split("/")
        rs = [r for r in res["rows"] if r["cell"] == n and r["horizon"] == h and r["variant"] == var]
        sc = [r["cutoff"] for r in rs if r["in_mature_cluster"]]
        pend = [r["cutoff"] for r in rs if not r["matured"]]
        if pend and max(pend) > max(sc):
            pend_seen += 1
        if v["first_cutoff"] != min(sc) or v["last_cutoff"] != max(sc):
            bad.append((n, k, v["last_cutoff"], max(sc)))
    check("990w F3: first/last cutoff come from the scored rows, not from pending rows", el and not bad, str(bad[:2]))
    check("990w F3: the fixture has a pending cutoff later than the last scored one", pend_seen > 0, str(pend_seen))
    bad4 = []
    for n, c in res["cells"].items():
        for k, v in c["horizons"].items():
            h, var = k.split("/")
            nrows = sum(1 for r in res["rows"] if r["cell"] == n and r["horizon"] == h and r["variant"] == var)
            if v["rows_intended"] != nrows + v["rows_dropped_for_jump_days"] + len(v["cutoffs_dropped_no_warmup"]):
                bad4.append((n, k, v["rows_intended"]))
    check("990w F4: rows_intended counts every intended cutoff in every group, jump-excluded groups included", not bad4, str(bad4[:2]))
    # the stored report must agree with the same identities
    here = os.path.dirname(os.path.abspath(__file__))
    st = json.load(open(os.path.join(here, "..", "evaluation", "fx_holdout_run.json")))
    badst = []
    for n, c in st["cells"].items():
        for k, v in c["horizons"].items():
            h, var = k.split("/")
            rs = [r for r in st["rows"] if r["cell"] == n and r["horizon"] == h and r["variant"] == var]
            if v["rows_intended"] != len(rs) + v["rows_dropped_for_jump_days"] + len(v["cutoffs_dropped_no_warmup"]):
                badst.append((n, k, "intended", v["rows_intended"]))
            if v.get("counts_only") is False and v["last_cutoff"] != max(r["cutoff"] for r in rs if r["in_mature_cluster"]):
                badst.append((n, k, "last", v["last_cutoff"]))
    check("990w F3/F4: the stored evaluation/fx_holdout_run.json has scored-only cutoffs and full rows_intended", not badst, str(badst[:3]))
    eu = st["cells"]["EURUSD"]["horizons"]["day/all_rows"]
    uj = st["cells"]["USDEGP"]["horizons"]["day/jump_days_excluded"]
    uw = st["cells"]["USDEGP"]["horizons"]["week/jump_days_excluded"]
    check("990w F3/F4: stored values 2026-10-30 / 206 / 42", eu["last_cutoff"] == "2026-10-30" and uj["rows_intended"] == 206 and uw["rows_intended"] == 42,
          str((eu["last_cutoff"], uj["rows_intended"], uw["rows_intended"])))


def test_arch3_report_generation():
    """ARCH-3 (publish_core): the JSON / MD / hold-out-cutoff files are ONE directory generation behind the
    <out>/published symlink. Everything is serialised before any destination is touched; a failure anywhere
    leaves the previous generation intact. The old .generation marker is gone (the symlink is the commit)."""
    fails0 = FAIL
    res, d = run_dir()
    out = tmpdir()
    oj, om, oc = (os.path.join(out, n) for n in ("r.json", "r.md", "c.json"))
    link = os.path.join(out, "published")
    argv = ["--data", d, "--asof", "2026-04-01", "--out-json", oj, "--out-md", om, "--out-cutoffs-json", oc]
    with contextlib.redirect_stdout(__import__("io").StringIO()):
        rc = H.main(argv)
    gen = H.PC.resolve_dir(link)
    names = ("r.json", "r.md", "c.json")
    check("ARCH-3: the run publishes the three reports as one generation, exit 0, no marker file",
          rc == 0 and all(os.path.exists(os.path.join(gen, n)) for n in names)
          and not any(os.path.lexists(p + ".generation") for p in (oj, om, oc)), str(rc))
    check("ARCH-3: nothing is written at the old per-file paths", not any(os.path.lexists(p) for p in (oj, om, oc)))
    snap = lambda: {n: open(os.path.join(H.PC.resolve_dir(link), n), "rb").read() for n in names}
    before = snap()
    saved = H.run
    H.run = lambda *a, **k: {"gate": {"stop_positive_skill": False}, "x": float("nan")}
    try:
        try:
            H.main(argv)
            err = None
        except ValueError as e:
            err = e
    finally:
        H.run = saved
    check("ARCH-3: a NaN anywhere fails before any write; the previous generation survives",
          err is not None and snap() == before and H.PC.resolve_dir(link) == gen, repr(err))
    saved_render = H.render
    H.render = lambda res_: (_ for _ in ()).throw(ValueError("render failed"))
    try:
        try:
            H.main(argv)
            err2 = None
        except ValueError as e:
            err2 = e
    finally:
        H.render = saved_render
    check("ARCH-3: a render failure fails before any write; the previous generation survives",
          err2 is not None and snap() == before and H.PC.resolve_dir(link) == gen, repr(err2))
    shared = os.path.join(out, "shared.out")
    rc2 = H.main(["--data", d, "--asof", "2026-04-01", "--out-json", shared, "--out-md", shared])
    check("ARCH-3: a shared report destination is refused and nothing is written", rc2 == 2 and not os.path.lexists(shared), str(rc2))
    assert FAIL == fails0, "test_arch3_report_generation: %d check(s) failed (see FAIL lines above)" % (FAIL - fails0)


def test_990s_pin():
    """990s finding 3: the whole store read happens under the store's publish lock, so a publish between the
    derived-series load and cross_counts cannot leave the cross-rate diagnostics on another generation."""
    d = tmpdir()
    base = series("2026-03-31")
    for n in ("EURUSD", "USDJPY", "USDEGP", "USDSAR", "USDAED", "SAREGP_DERIVED", "AEDEGP_DERIVED"):
        write(os.path.join(d, n + ".csv"), base)
    seen = []
    orig = H.F.pinned_store

    @contextlib.contextmanager
    def rec(path):
        seen.append(os.path.realpath(path))
        with orig(path) as p:
            yield p

    H.F.pinned_store = rec
    try:
        res = H.run(d, "2026-04-01", reps=50)
    finally:
        H.F.pinned_store = orig
    check("990s: the hold-out scorer reads the store under its publish lock (pinned_store is what run() uses)",
          seen == [os.path.realpath(d)] and isinstance(res, dict), str(seen))


def test_f4_published_link_guard():
    """The .generation commit marker is gone (the symlink is the commit point), so the guard that mattered - a
    report destination colliding with the commit point - now applies to the published link itself, and the pair
    must still live in one directory."""
    fails0 = FAIL
    res, d = run_dir()
    out = tmpdir()
    oj = os.path.join(out, "r.json")
    link = os.path.join(out, "published")
    for label, extra in (("out-md is the published link", ["--out-md", link]),
                         ("out-cutoffs-json is the published link",
                          ["--out-md", os.path.join(out, "r.md"), "--out-cutoffs-json", link])):
        with contextlib.redirect_stdout(__import__("io").StringIO()):
            rc = H.main(["--data", d, "--asof", "2026-04-01", "--out-json", oj] + extra)
        check("%s: refused, nothing written" % label,
              rc == 2 and os.listdir(out) == [], str((rc, os.listdir(out))))
    # a destination equal to the JSON is a shared destination: refused
    with contextlib.redirect_stdout(__import__("io").StringIO()):
        rc2 = H.main(["--data", d, "--asof", "2026-04-01", "--out-json", oj, "--out-md", oj])
    check("a shared report destination is refused, nothing written", rc2 == 2 and os.listdir(out) == [], str(rc2))
    # a set spanning two directories cannot be one generation
    other = tmpdir()
    with contextlib.redirect_stdout(__import__("io").StringIO()):
        rc3 = H.main(["--data", d, "--asof", "2026-04-01", "--out-json", oj,
                      "--out-md", os.path.join(other, "r.md")])
    check("a report set spanning two directories is refused, nothing written",
          rc3 == 2 and os.listdir(out) == [] and os.listdir(other) == [], str((rc3, os.listdir(out))))
    # and the marker is no longer written by a successful run
    with contextlib.redirect_stdout(__import__("io").StringIO()):
        rc4 = H.main(["--data", d, "--asof", "2026-04-01", "--out-json", oj,
                      "--out-md", os.path.join(out, "r.md")])
    live = H.PC.resolve_dir(link) if rc4 == 0 else ""
    check("a successful run publishes the set as one generation, with no .generation marker",
          rc4 == 0 and sorted(os.listdir(live)) == ["r.json", "r.md"], str((rc4, live and os.listdir(live))))
    assert FAIL == fails0, "test_f4_published_link_guard: %d check(s) failed" % (FAIL - fails0)


if __name__ == "__main__":
    try:
        test_f4_published_link_guard()
        test_all()
        test_review_990a()
        test_990b()
        test_990d()
        test_990e_e1()
        test_990w_f3_f4()
        test_990u_atomic_report_writes()
        test_arch3_report_generation()
        test_990s_pin()
    finally:
        cleanup_tmpdirs()
    print("test_score_fx_holdout: %d passed, %d failed" % (PASS, FAIL))
    sys.exit(1 if FAIL else 0)
