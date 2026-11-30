"""Fixed synthetic checks for scripts/score_fx_metals_157.py. Mutation-checked."""
import contextlib
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_metals_157 as M  # noqa: E402
import score_fx_holdout as H  # noqa: E402
import score_fx_descriptive as D  # noqa: E402
import test_score_fx_holdout as T  # noqa: E402

PASS = FAIL = 0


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


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL", name, detail)


def sessions(n, flagged=()):
    out, c = [], 100.0
    for i, d in enumerate(T.weekdays("2025-09-01", "2026-12-31")):
        if i >= n:
            break
        c *= 1.0 + (0.01 if i % 2 == 0 else -0.007) * (1 + (i % 5) / 5.0)
        out.append((d, c, d in flagged))
    return out


def test_990e_e3_pending_survives_sigma_filter():
    import datetime as _dt
    sess, day = [], _dt.date(2025, 10, 1)
    for k in range(150):
        sess.append((day.isoformat(), 100.0 * (1 + 0.001 * (k % 7) + 0.0003 * (k % 3)), False))
        day += _dt.timedelta(days=1)
    last = len(sess) - 1
    for k in range(last - 21, last):         # 21 flagged sessions right before the final cutoff
        sess[k] = (sess[k][0], sess[k][1], True)
    rows, drop = M.metal_rows(sess, 1, "window60_strict")
    cut = [r["cutoff"] for r in rows]
    check("990e e-3: the final immature cutoff is dropped by the sigma filter (precondition)",
          sess[last][0] not in cut and drop["sigma_window_too_few_unflagged_returns"] >= 1 and any(c.startswith("2026-02") for c in cut), str((cut[-3:], drop)))
    check("990e e-3: its month is recorded as pending before the filter", "2026-02" in rows.pending and "2026-01" not in rows.pending, str(rows.pending))
    H.fill(rows, "day")
    mat = H.mature_clusters(rows)
    check("990e e-3: the partially realised month is not mature, the fully realised month is", "2026-02" not in mat and "2026-01" in mat, str(mat))
    rows2, _ = M.metal_rows([(a, b, False) for a, b, _ in sess], 1, "window60_strict")
    check("990e e-3: with no filter drop the pending state is the same month (the immature cutoff is kept)", rows2.pending == {"2026-02"} and rows2[-1]["matured"] is False)
    check("990e e-3: no cutoff in the holdout gives an empty pending set", M.metal_rows(sess[:50], 1)[0].pending == set())


def test_all():
    # fit_k: every |z| = 1.5 -> the grid minimiser is 1.5; fewer than 20 rows -> None
    rows = [{"real": (1 if i % 2 else -1) * 1.5 * 0.01 * 100, "sigma": 0.01} for i in range(30)]
    check("fit_k picks the grid value that just covers |z| = 1.5", M.fit_k(rows, 1) == 1.5, str(M.fit_k(rows, 1)))
    check("fit_k: 19 rows -> no fit, 20 rows -> fit", M.fit_k(rows[:19], 1) is None and M.fit_k(rows[:20], 1) == 1.5)
    rows2 = [{"real": (1 if i % 2 else -1) * 0.5 * 0.01 * 100, "sigma": 0.01} for i in range(30)]
    check("fit_k lower grid edge: |z| = 0.5 gives 0.5", M.fit_k(rows2, 1) == 0.5)
    rows3 = [{"real": 9.0, "sigma": 0.01} for i in range(30)]
    check("fit_k upper grid edge 3.0 when |z| is 9", M.fit_k(rows3, 1) == 3.0)
    check("week/month scale uses sqrt(h): |z| = 1.5 x sqrt(5) fits k = 1.5 at h = 5",
          M.fit_k([{"real": 1.5 * 0.01 * math.sqrt(5) * 100 * (1 if i % 2 else -1), "sigma": 0.01} for i in range(30)], 5) == 1.5)
    # train_rows exclude hold-out sessions
    sess = [(d, 1.0 + 0.001 * i) for i, d in enumerate(T.weekdays("2025-01-01", "2026-06-30"))]
    tr = M.train_rows(sess, 1, False)
    check("training rows never use a session dated on/after 2026-01-01", all(r["cutoff"] < "2025-12-31" for r in tr) and len(tr) > 100, str(tr[-1]["cutoff"] if tr else None))
    # FX run on a short synthetic series: gate passes, too few training rows -> no fit, counts only
    res, dd = T.run_dir()
    out = M.run_fx(dd, "2026-04-01", reps=200)
    check("fx run: gate passes and the day horizon (>= 20 training rows) gets a fitted k on the grid",
          not out["gate"]["stop_positive_skill"] and out["cells"]["EURUSD"]["horizons"]["day"]["k_fit"] in M.K_GRID)
    h = out["cells"]["EURUSD"]["horizons"]["month"]
    check("month: no fit under 20 training rows is reported as NO FIT, counts only", h["k_fit"] is None and h["counts_only"] is True and "NO FIT" in h["keep_rule"], str(h))
    # 990n n-2: cutoffs_dropped_no_warmup is in the summary on every path, including the early returns
    class _Rows(list):
        warmup_dropped = [{"cutoff": "2024-01-02", "reason": "warm-up"}]
    wrow = {"cluster": "c1", "matured": True}
    for label, kch, mat in (("NO FIT", None, {"c1"}), ("fewer than the minimum mature clusters", 1.5, set())):
        info = M.evaluate("EURUSD", "day", _Rows([wrow]), mat, kch, 5, 10, 1, False)
        check("990n n-2: cutoffs_dropped_no_warmup is reported on the %s path" % label,
              info.get("cutoffs_dropped_no_warmup") == [{"cutoff": "2024-01-02", "reason": "warm-up"}] and info["counts_only"] is True, str(info))
    check("990n n-2: a plain list of rows (no attribute) reports an empty list, not a KeyError",
          M.evaluate("EURUSD", "day", [wrow], {"c1"}, None, 5, 10, 1, False)["cutoffs_dropped_no_warmup"] == [])
    res3, dd3 = T.run_dir(flat_from="2026-01-01")
    out3 = M.run_fx(dd3, "2026-04-01", reps=200)
    check("fx run: gate stops a flat hold-out before any challenger number", out3["gate"]["stop_positive_skill"] and out3["rows"] == [])
    # metals rows
    sess = sessions(330)
    dates = [s[0] for s in sess]
    flagged = {dates[k] for k in range(len(dates)) if k % 10 in (0, 1, 2, 3)}      # 40% flagged
    sess = [(d_, c, d_ in flagged) for d_, c, _ in sess]
    rows, drop = M.metal_rows(sess, 1)
    check("metals day: a row whose realised return ends on a flagged date is dropped and counted",
          drop["roll_flag_in_realised_window"] > 0 and all(r["cutoff"] >= "2026-01-01" for r in rows), str(drop))
    idx = {s[0]: k for k, s in enumerate(sess)}
    check("no scored row has a flagged return ending in its realised window",
          all(not sess[idx[r["cutoff"]] + 1][2] for r in rows if r["matured"]))
    # sigma excludes flagged returns: recompute independently for the first row
    r0 = rows[0]
    i = idx[r0["cutoff"]]
    rets, j = [], i
    while j >= 1 and len(rets) < 60:
        if not sess[j][2]:
            rets.append(math.log(sess[j][1] / sess[j - 1][1]))
        j -= 1
    mu = sum(rets) / 60
    want = math.sqrt(sum((x - mu) ** 2 for x in rets) / 59)
    check("sigma = std of the 60 most recent UNFLAGGED returns", abs(r0["sigma"] - want) < 1e-12, str((r0["sigma"], want)))
    all_ret = [math.log(sess[k][1] / sess[k - 1][1]) for k in range(i - 59, i + 1)]
    mu2 = sum(all_ret) / 60
    check("flagged returns would change sigma (test is sensitive)", abs(math.sqrt(sum((x - mu2) ** 2 for x in all_ret) / 59) - want) > 1e-6)
    rows_s, drop_s = M.metal_rows(sess, 1, "window60_strict")
    check("strict window: 40% flagged leaves < 40 unflagged returns, every row dropped and counted",
          rows_s == [] and drop_s["sigma_window_too_few_unflagged_returns"] > 0, str(drop_s))
    # item 13: strict window never reads negative indices (future closes from the end of the series)
    short = [(d, c, False) for d, c, _ in sessions(120)][:]
    short = [x for x in sessions(200) if x[0] >= "2025-12-15"][:100]
    dts = [x[0] for x in short]
    j0 = dts.index("2026-01-01")
    rows_neg, drop_neg = M.metal_rows(short, 1, "window60_strict")
    first = rows_neg[0]["cutoff"] if rows_neg else None
    check("strict window: cutoffs before 40 returns exist are dropped, not filled from the end of the series (item 13)",
          j0 < 40 and first == dts[40] and drop_neg["sigma_window_too_few_unflagged_returns"] == 40 - j0, str((j0, first, drop_neg)))
    flagged_all = {s[0] for s in sess}
    rows_f, drop_f = M.metal_rows([(a, b, True) for a, b, _ in sess], 1)
    check("everything flagged: no rows", rows_f == [])
    # boundary: unflagged sessions -> nothing dropped for roll
    rows_n, drop_n = M.metal_rows([(a, b, False) for a, b, _ in sess], 1)
    check("no flags: nothing dropped for roll, the last cutoff has no realised close", drop_n["roll_flag_in_realised_window"] == 0 and rows_n[-1]["matured"] is False)
    # 5-session window boundary: a flag on session i+5 drops a week row, on i+6 does not
    base = [(a, b, False) for a, b, _ in sess]
    i0 = next(k for k, s in enumerate(base) if s[0] >= "2026-01-01")
    for off, row0_kept in ((5, False), (6, True)):
        b2 = list(base)
        b2[i0 + off] = (b2[i0 + off][0], b2[i0 + off][1], True)
        r2, dr = M.metal_rows(b2, 5)
        kept = any(r["cutoff"] == base[i0][0] for r in r2)
        check("weekly row at cutoff i: a flag at i+%d %s its realised window (i, i+5]" % (off, "is inside" if off == 5 else "is outside"),
              kept == row0_kept and dr["roll_flag_in_realised_window"] == 1, str((kept, dr)))
    # metals run end-to-end on files
    import tempfile
    dm = tmpdir()
    for sym, fn in M.METALS:
        with open(os.path.join(dm, fn + ".csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose,roll_window,proxy\n")
            for a, b, fl in sess:
                f.write("%s,,,%s,,,%d,x\n" % (a, b, 1 if fl else 0))
    om = M.run_metals(dm, "2026-12-31", reps=200)
    check("metals run: gate passes, label says futures proxy not spot", not om["gate"]["stop_positive_skill"] and "NOT tradeable spot" in om["label"])
    flat = [(a, (b if a < "2026-01-01" else 100.0), fl) for a, b, fl in sess]
    for sym, fn in M.METALS:
        with open(os.path.join(dm, fn + ".csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose,roll_window,proxy\n")
            for a, b, fl in flat:
                f.write("%s,,,%s,,,0,x\n" % (a, b))
    of = M.run_metals(dm, "2026-12-31", reps=200)
    check("metals run: the gate stops a flat hold-out before any v2 number", of["gate"]["stop_positive_skill"] is True and of["rows"] == [])
    check("metals run: counts for flagged sessions in the hold-out are reported", om["cells"]["GC=F"]["flagged_sessions_in_holdout"] > 0)


def test_990b():
    import random
    import tempfile
    # b-4: zero naive loss gives undefined skill, never an exception
    zero = [[2, 0.0, 0.0, 1, 1, 0.0, 0.0] for _ in range(10)]
    s = M.stat(zero)
    check("stat: zero naive loss -> rs None, coverage kept", s["rs_ch"] is None and s["rs_v2"] is None and s["cov_ch"] == 0.5 and s["n"] == 20, str(s))
    bz = M.boot(zero, 100, 3)
    check("boot: all replicates undefined -> null skill and delta intervals, coverage interval, count",
          bz["range_skill_ch_ci95"] is None and bz["delta_vs_v2_ci95"] is None and bz["skill_undefined_replicates"] == 100
          and bz["coverage_ch_ci95"] == [0.5, 0.5], str(bz))
    info = M.challenger_block({"n": 20}, zero, 100, 3, False)
    check("challenger_block: no raise, skill None, not keep-eligible, note says not a pass",
          info["range_skill_ch_vs_naive"] is None and info["delta_ch_minus_v2"] is None and info["keep_rule"] == "NOT KEEP-ELIGIBLE (RangeSkill undefined)"
          and info["keep_rule_all_met"] is False and "undefined" in info["range_skill_note"] and info["keep_rule_conditions"]["range_skill_ge_0.10"] is False
          and info["keep_rule_conditions"]["delta_vs_v2_ci_lower_gt_0"] is False, str(info))
    info2 = M.challenger_block({"n": 20}, zero, 100, 3, True)
    check("derived cross-rate keeps its descriptive label", info2["keep_rule"] == "DESCRIPTIVE ONLY (derived cross-rate)")
    # independent recomputation of the percentile indexes by the defined count
    cl = [[1, 0.1 * (i + 1), 0.0, 1, 1, 0.0, 0.05 * (i + 1)] for i in range(11)] + [[1, 0.37, 2.0, 1, 1, 0.0, 0.5]]
    reps, seed = 400, 5
    rng = random.Random(seed)
    a_vals = []
    for _ in range(reps):
        st = M.stat([cl[rng.randrange(12)] for _ in range(12)])
        if st["rs_ch"] is not None:
            a_vals.append(st["rs_ch"])
    a_vals.sort()
    m = len(a_vals)
    b = M.boot(cl, reps, seed)
    check("fixture: many undefined and many distinct defined replicates", 0 < b["skill_undefined_replicates"] and len(set(a_vals)) > 20
          and int(0.025 * m) != int(0.025 * reps), str((m, len(set(a_vals)))))
    check("boot percentiles index by the defined count", b["range_skill_ch_ci95"] == [a_vals[int(0.025 * m)], a_vals[min(m - 1, int(0.975 * m))]], str(b))
    # b-8: counts-only groups serialise flags only, in both modes
    rows = [{"cutoff": "2026-01-02", "cluster": "2026-01", "real": 1.0, "sigma": 0.1, "matured": True, "is_ch": 1.0, "in_ch": True}]
    co = M.serialise_rows(rows, "EURUSD", "day", None, {"2026-01"}, {"counts_only": True})
    # 990c changed this check: the cutoff is now carried (Moos's decision), and nothing else
    check("counts-only: flags plus the cutoff only, no score, no cluster, no sigma",
          co == [{"cell": "EURUSD", "horizon": "day", "matured": True, "in_mature_cluster": True, "cutoff": "2026-01-02"}], str(co))
    cov = M.serialise_rows(rows, "EURUSD", "day", "v", {"2026-01"}, {"counts_only": True})
    check("990c: with a variant the keys are exactly cell, horizon, matured, in_mature_cluster, cutoff, variant",
          set(cov[0]) == {"cell", "horizon", "matured", "in_mature_cluster", "cutoff", "variant"}, str(cov))
    full = M.serialise_rows(rows, "EURUSD", "day", None, {"2026-01"}, {"counts_only": False})
    check("eligible group keeps its full rows", full[0]["is_ch"] == 1.0 and full[0]["cutoff"] == "2026-01-02" and full[0]["in_mature_cluster"] is True)
    # fx run: every counts-only group in the output carries no scoring field; eligible ones keep theirs
    res, dd = T.run_dir(end="2026-11-27", asof="2026-11-28")
    out = M.run_fx(dd, "2026-11-28", reps=100)
    flagged = {(c, hk) for c, cell in out["cells"].items() for hk, i in cell["horizons"].items() if i.get("counts_only")}
    CO_FIELDS = {"cell", "horizon", "matured", "in_mature_cluster", "cutoff"}   # 990p F5: the counts-only field set (direct tests above)
    sc = {"real", "sigma", "is_ch", "is_v2", "is_naive", "in_ch", "in_v2", "half_ch"}   # 990c: the cutoff is carried, not a scoring field
    # 990g g-4: a row's summary key is the bare horizon for all_rows (or no variant) and "horizon/variant"
    # otherwise, the key `flagged` uses; resolve it before BOTH membership checks
    def skey(r):
        v = r.get("variant")
        return (r["cell"], r["horizon"] if v in (None, "all_rows") else "%s/%s" % (r["horizon"], v))
    n_flagged_rows = [r for r in out["rows"] if skey(r) in flagged]
    n_flagged_var = [r for r in n_flagged_rows if r.get("variant") not in (None, "all_rows")]
    check("fx run: counts-only groups have no scoring field and carry the cutoff; the fixture has both kinds",
          flagged and any(not i.get("counts_only") for cell in out["cells"].values() for i in cell["horizons"].values())
          and all(set(r) == CO_FIELDS | {"variant"} and r["cutoff"] for r in n_flagged_rows)   # 990p F5: the exact identity and maturity fields
          and not any(set(r) & {"half_v2", "half_naive", "is_zero"} for r in n_flagged_rows)
          and any("is_ch" in r for r in out["rows"] if skey(r) not in flagged))
    check("990g g-4: the check reaches counts-only VARIANT rows (jump_days_excluded), not only plain-horizon rows",
          len(n_flagged_var) > 0 and any("/" in k for _, k in flagged), str((len(n_flagged_rows), len(n_flagged_var), sorted(flagged)[:4])))
    # 990f f-2: EGP cells carry both row variants; non-EGP cells only all_rows; rows are tagged
    egp_cells = [n for n, e in M.H.CELLS if e]
    oth_cells = [n for n, e in M.H.CELLS if not e]
    hz = out["cells"][egp_cells[0]]["horizons"]
    check("990f f-2: EGP cell has 'day' (all_rows) and 'day/jump_days_excluded' summaries, others have no variant key",
          "day" in hz and "day/jump_days_excluded" in hz and hz["day"]["rows_variant"] == "all_rows"
          and hz["day/jump_days_excluded"]["rows_variant"] == "jump_days_excluded"
          and not any("/" in k_ for k_ in out["cells"][oth_cells[0]]["horizons"]), str(list(hz)))
    vs = {(r["cell"], r["horizon"], r["variant"]) for r in out["rows"]}
    check("990f f-2: every audit row carries its variant; both variants are present for the EGP cell",
          all("variant" in r for r in out["rows"]) and (egp_cells[0], "day", "all_rows") in vs
          and (egp_cells[0], "day", "jump_days_excluded") in vs
          and not any(v == "jump_days_excluded" for c, _, v in vs if c in oth_cells), str(sorted(vs)[:4]))
    check("990f f-2: the gate lists a zero-move check per variant",
          {z.get("rows") for z in out["gate"]["zero_move"] if z["cell"] == egp_cells[0]} >= {"all_rows", "jump_days_excluded"})
    # 990f f-2: the jump variant really drops rows near a jump (kills a variant that ignores its flag)
    base_j = T.series("2026-03-31")
    kj = next(i_ for i_, x in enumerate(base_j) if x[0] >= "2026-02-10")
    jser = base_j[:kj] + [(base_j[kj][0], base_j[kj][1] * 1.3)] + base_j[kj + 1:]      # one-session spike
    dj_dir = tmpdir()
    for n_, e_ in M.H.CELLS:
        T.write(os.path.join(dj_dir, n_ + ".csv"), jser if e_ else base_j)
    oj = M.run_fx(dj_dir, "2026-04-01", reps=100)
    cnt = lambda v: sum(1 for r_ in oj["rows"] if r_["cell"] == egp_cells[0] and r_["horizon"] == "day" and r_["variant"] == v)
    gz = {(z["cell"], z["horizon"], z["rows"]): z["positive_skill"] for z in oj["gate"]["zero_move"]}
    check("990f f-2: the gate is per variant: the spike trips week/all_rows but not week/jump_days_excluded",
          gz.get((egp_cells[0], "week", "all_rows")) is True and gz.get((egp_cells[0], "week", "jump_days_excluded")) is False, str(gz))
    # 990h h-2: the jump-exclusion count is kept per variant, 0 for the unfiltered one, and survives a
    # complete exclusion (every cutoff dropped) instead of reading as an empty hold-out
    hj = out["cells"][egp_cells[0]]["horizons"]
    sess_j = M.H.load_all(os.path.join(dd, egp_cells[0] + ".csv"), "2026-11-28")[0]
    exp_drop = M.H.build_rows(sess_j, D.HORIZONS["day"], True, True)[1]
    check("990h h-2: every EGP summary carries the jump count; the unfiltered variant is 0 and the filtered one matches build_rows (a real count)",
          hj["day"]["rows_dropped_for_jump_days"] == 0 and hj["day/jump_days_excluded"]["rows_dropped_for_jump_days"] == exp_drop 
          and all("rows_dropped_for_jump_days" in i for cell in out["cells"].values() for i in cell["horizons"].values()), str((exp_drop, hj["day/jump_days_excluded"].get("rows_dropped_for_jump_days"))))
    orig_br = M.H.build_rows
    def all_dropped(sessions, h, egp, dj):
        rows, d = orig_br(sessions, h, egp, dj)
        return (M.H.Rows() if dj else rows), (9 if dj else d)
    M.H.build_rows = all_dropped
    try:
        oz = M.run_fx(dd, "2026-11-28", reps=100)
    finally:
        M.H.build_rows = orig_br
    zi = oz["cells"][egp_cells[0]]["horizons"]["day/jump_days_excluded"]
    check("990h h-2: a variant whose jumps remove every cutoff keeps the count (9) with n = 0, distinguishable from an empty hold-out",
          zi["rows_dropped_for_jump_days"] == 9 and zi["n"] == 0 and zi["rows_intended"] == 9, str(zi))   # 990x F15: intended = retained 0 + jump-dropped 9
    # metals: counts-only groups too
    sess = sessions(260)
    dm = tmpdir()
    for sym, fn in M.METALS:
        with open(os.path.join(dm, fn + ".csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose,roll_window,proxy\n")
            for a_, b_, fl in sess:
                f.write("%s,,,%s,,,%d,x\n" % (a_, b_, 1 if fl else 0))
    om = M.run_metals(dm, "2026-12-31", reps=100)
    mflag = {(c, hk) for c, cell in om["cells"].items() for hk, i in cell["horizons"].items() if i.get("counts_only")}
    # 990p F6: each counts-only group is checked on its own records: their count equals rows_intended, and each
    # record carries exactly the identity and maturity fields plus the cutoff (F5 field set)
    _mrows_ok = bool(mflag)
    for (c_, hk_) in sorted(mflag):
        recs = [r for r in om["rows"] if r["cell"] == c_ and r["horizon"] == hk_]
        want = om["cells"][c_]["horizons"][hk_]["rows_intended"]
        _mrows_ok = _mrows_ok and len(recs) == want and want > 0 and all(set(r) == CO_FIELDS and r["cutoff"] for r in recs)
    # 990x F15: intended = retained + every dropped cutoff. Inject 3 drops per group and compare with the undropped run.
    real_mr = M.metal_rows
    M.metal_rows = lambda sess_, h_, mode_: (lambda r_d: (r_d[0], dict(r_d[1], roll_flag_in_realised_window=r_d[1].get("roll_flag_in_realised_window", 0) + 3)))(real_mr(sess_, h_, mode_))
    try:
        om3 = M.run_metals(dm, "2026-12-31", reps=100)
    finally:
        M.metal_rows = real_mr
    bumped = [(c, hk) for c, cell in om["cells"].items() for hk in cell["horizons"]
              if om3["cells"][c]["horizons"][hk]["rows_intended"] == cell["horizons"][hk]["rows_intended"] + 3]
    total = sum(len(cell["horizons"]) for cell in om["cells"].values())
    check("990x F15: metals rows_intended grows by exactly the injected drops in every group", len(bumped) == total and total > 0, str((len(bumped), total)))
    check("metals run: every counts-only group has rows_intended records with exactly the identity, maturity and cutoff fields",
          _mrows_ok, str(sorted(mflag)[:4]))
    # b-2 and asof: non-finite metal close and strict --asof
    with open(os.path.join(dm, "GC.csv"), "w") as f:
        f.write("date,high,low,close,volume,adjclose,roll_window,proxy\n2026-01-02,,,1e309,,,0,x\n")
    try:
        M.load_metal(os.path.join(dm, "GC.csv"), "2026-12-31")
        msg = None
    except D.DataError as e:
        msg = str(e)
    check("metal loader refuses a non-finite close with file and date", msg is not None and "GC.csv" in msg and "2026-01-02" in msg, str(msg))
    # 990l l-4: an empty close is still dropped; zero or negative is a data error with file and date
    for bad in ("0", "-1.5", "0.0"):
        with open(os.path.join(dm, "GC.csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose,roll_window,proxy\n2026-01-01,,,2.0,,,0,x\n2026-01-02,,,%s,,,0,x\n" % bad)
        try:
            M.load_metal(os.path.join(dm, "GC.csv"), "2026-12-31")
            msg = None
        except D.DataError as e:
            msg = str(e)
        check("990l l-4: a close of %s raises DataError with file and date" % bad,
              msg is not None and "GC.csv" in msg and "2026-01-02" in msg and "non-positive" in msg, str(msg))
    with open(os.path.join(dm, "GC.csv"), "w") as f:
        f.write("date,high,low,close,volume,adjclose,roll_window,proxy\n2026-01-01,,,2.0,,,0,x\n2026-01-02,,,,,,0,x\n2026-01-05,,,3.0,,,0,x\n")
    lm, lc = M.load_metal(os.path.join(dm, "GC.csv"), "2026-12-31")
    check("990l l-4: an empty close is still dropped and counted, positive closes kept",
          [r[0] for r in lm] == ["2026-01-01", "2026-01-05"] and lc == {"null_close_dropped": 1}, str((lm, lc)))
    # 990m m-2: a weekend-dated bar with a positive close is a data error with file and date; a
    # weekend bar on or after asof is still dropped first, an empty-close weekend bar is still counted
    hdr = "date,high,low,close,volume,adjclose,roll_window,proxy\n"
    for wd_, name_ in (("2026-01-03", "Saturday"), ("2026-01-04", "Sunday")):
        with open(os.path.join(dm, "GC.csv"), "w") as f:
            f.write(hdr + "2026-01-02,,,2.0,,,0,x\n%s,,,2.5,,,0,x\n2026-01-05,,,3.0,,,0,x\n" % wd_)
        try:
            M.load_metal(os.path.join(dm, "GC.csv"), "2026-12-31")
            msg = None
        except D.DataError as e:
            msg = str(e)
        check("990m m-2: a %s bar raises DataError with file and date" % name_,
              msg is not None and "GC.csv" in msg and wd_ in msg and "Mon-Fri" in msg, str(msg))
    with open(os.path.join(dm, "GC.csv"), "w") as f:
        f.write(hdr + "2026-01-02,,,2.0,,,0,x\n2026-01-03,,,,,,0,x\n2026-01-05,,,3.0,,,0,x\n2026-01-10,,,4.0,,,0,x\n")
    lm, lc = M.load_metal(os.path.join(dm, "GC.csv"), "2026-01-06")
    check("990m m-2: an empty-close weekend row is counted as null and a weekend row past asof is ignored",
          [r[0] for r in lm] == ["2026-01-02", "2026-01-05"] and lc == {"null_close_dropped": 1}, str((lm, lc)))
    with open(os.path.join(dm, "GC.csv"), "w") as f:
        f.write(hdr + "2026-01-02,,,2.0,,,0,x\n2026-13-45,,,2.5,,,0,x\n")
    try:
        M.load_metal(os.path.join(dm, "GC.csv"), "2027-01-01")
        msg = None
    except D.DataError as e:
        msg = str(e)
    check("990m m-2: an unreadable date is a DataError with file", msg is not None and "GC.csv" in msg and "unreadable date" in msg, str(msg))
    import io
    import contextlib
    dd2 = tmpdir()
    for n in [c[0] for c in H.CELLS]:
        with open(os.path.join(dd2, n + ".csv"), "w") as f:
            f.write("date,high,low,close,volume,adjclose\n2025-01-02,1,1,1.0,0,1\n2025-01-03,1,1,1e309,0,1\n")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = M.main(["fx", "--data", dd2, "--asof", "2026-04-01", "--out-json", os.path.join(dd2, "o.json")])
    check("fx mode: a non-finite close is refused (rc 2) with file and date, nothing written",
          rc == 2 and "2025-01-03" in buf.getvalue() and not os.path.exists(os.path.join(dd2, "o.json")), buf.getvalue())
    check("main refuses a loose --asof (rc 2) in both modes", M.main(["fx", "--data", dm, "--asof", "2026-4-1", "--out-json", os.path.join(dm, "o.json")]) == 2
          and M.main(["metals", "--data", dm, "--asof", "20260401", "--out-json", os.path.join(dm, "o.json")]) == 2 and not os.path.exists(os.path.join(dm, "o.json")))

    # allow_nan=False is the second guard: a NaN reaching the writer raises and no token is written
    d = tmpdir()
    out = os.path.join(d, "o.json")
    saved_run = M.run_fx
    M.run_fx = lambda *a, **k: {"gate": {"stop_positive_skill": False}, "x": float("nan")}
    raised = None
    try:
        M.main(["fx", "--data", d, "--asof", "2026-04-01", "--out-json", out])
    except ValueError as e:
        raised = e
    finally:
        M.run_fx = saved_run
    txt = open(out).read() if os.path.exists(out) else ""
    check("M main: a NaN reaching the JSON writer is refused and no NaN token is written", raised is not None and "NaN" not in txt, repr(raised))


def test_990p_f7_committed_snapshot_carries_warmup_field():
    """990p F7: every horizon summary in the committed FX challenger snapshot carries cutoffs_dropped_no_warmup
    (empty lists and counts-only groups included); EURUSD day and month both have it."""
    import json as _j
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "evaluation", "fx_challenger_holdout_run.json")) as f:
        snap = _j.load(f)
    infos = [(c, hk, i) for c, cell in snap["cells"].items() for hk, i in cell["horizons"].items()]
    check("990p F7: every horizon summary carries cutoffs_dropped_no_warmup as a list",
          infos and all(isinstance(i.get("cutoffs_dropped_no_warmup"), list) for _, _, i in infos),
          str([(c, hk) for c, hk, i in infos if "cutoffs_dropped_no_warmup" not in i][:4]))
    eu = snap["cells"]["EURUSD"]["horizons"]
    check("990p F7: EURUSD day and month both carry it", all(isinstance(eu[h].get("cutoffs_dropped_no_warmup"), list) for h in ("day", "month")))
    check("990p F7: counts-only groups carry it too",
          any(i.get("counts_only") for _, _, i in infos) and all("cutoffs_dropped_no_warmup" in i for _, _, i in infos if i.get("counts_only")))


def test_990x_f15_rows_intended():
    """990x F15: rows_intended = retained + jump-dropped + warm-up-dropped, as score_fx_holdout counts it."""
    class _R(list):
        warmup_dropped = [{"cutoff": "2024-01-02", "reason": "warm-up"}, {"cutoff": "2024-01-03", "reason": "warm-up"}]
    wrow = {"cluster": "c1", "matured": True}
    info = M.evaluate("USDEGP", "day", _R([wrow]), {"c1"}, None, 5, 10, 1, False, 205)
    check("990x F15: fx evaluate rows_intended = 1 retained + 205 jump-dropped + 2 warm-up-dropped", info["rows_intended"] == 208, str(info["rows_intended"]))
    check("990x F15: no drops -> rows_intended is just the retained count",
          M.evaluate("EURUSD", "day", [wrow], {"c1"}, None, 5, 10, 1, False)["rows_intended"] == 1)


if __name__ == "__main__":
    try:
        test_990x_f15_rows_intended()
        test_990p_f7_committed_snapshot_carries_warmup_field()
        test_990b()
        test_all()
        test_990e_e3_pending_survives_sigma_filter()
    finally:
        T.cleanup_tmpdirs()      # the dirs T.run_dir() made are owned by test_score_fx_holdout's stack
        cleanup_tmpdirs()
    print("test_score_fx_metals_157: %d passed, %d failed" % (PASS, FAIL))
    sys.exit(1 if FAIL else 0)
