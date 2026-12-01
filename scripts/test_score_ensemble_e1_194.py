#!/usr/bin/env python3
"""Tests for scripts/score_ensemble_e1_194.py on fixed synthetic inputs (no real cell is read)."""
import contextlib
import hashlib
import io
import json
import os
import random
import stat
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_ensemble_e1_194 as E  # noqa: E402

PASSED = FAILED = 0


def _setfacl(argv, **kw):
    """1053 m3: setfacl is optional. Where it is not installed the probe counts as 'cannot set an ACL here'
    (non-zero return code, so the ACL-dependent checks are skipped) instead of raising FileNotFoundError."""
    import subprocess
    try:
        return subprocess.run(argv, **kw)
    except FileNotFoundError:
        return subprocess.CompletedProcess(argv, 127, b"", b"setfacl not installed")


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL", name, detail)


TICKERS = ("T1", "T2", "T3")
CUTOFFS = ("2025-08-15", "2025-11-14")
HOR = ("day", "week", "month")


def make_files(seed=7, identical=False, cutoffs=CUTOFFS, tickers=TICKERS, d=None):
    """Three component files (A, H/P, S) with fixed pseudo-random rows. Stored is_ch matches the edges."""
    rng = random.Random(seed)
    a_rows, h_rows, s_rows = [], [], []
    for c in cutoffs:
        for t in tickers:
            for h in HOR:
                scale = {"day": 1.5, "week": 3.0, "month": 6.0}[h]
                real = round(rng.uniform(-1.6, 1.6) * scale, 3)
                v2h = scale * 1.1
                base = {"ticker": t, "as_of": c, "horizon": h, "real": real,
                        "is_naive": E.bs.winkler_is(real, -scale * 1.3, scale * 1.3),
                        "is_v2": E.bs.winkler_is(real, -v2h, v2h), "in_v2": abs(real) <= v2h, "half_v2": v2h}
                if identical:
                    up = dn = hp = scale
                    cen = 0.0
                    cs = 0.0
                else:
                    up, dn = scale * rng.uniform(0.6, 1.4), scale * rng.uniform(0.6, 1.4)
                    hp = scale * rng.uniform(0.7, 1.3)
                    cen = rng.uniform(-0.3, 0.3) * scale
                    cs = cen + rng.uniform(-0.2, 0.2) * scale
                a = dict(base, half_up=up, half_down=dn, is_ch=E.bs.winkler_is(real, -dn, up))
                hh = dict(base, centre=cen, half_park=hp, is_ch=E.bs.winkler_is(real, cen - hp, cen + hp))
                s = dict(base, centre=cs, half_up=up, half_down=dn, is_ch=E.bs.winkler_is(real, cs - dn, cs + up))
                a_rows.append(a); h_rows.append(hh); s_rows.append(s)
    out = {}
    if d:
        for n, rows in (("a", a_rows), ("h", h_rows), ("s", s_rows)):
            p = os.path.join(d, n + ".json")
            json.dump({"rows": rows}, open(p, "w"))
            out[n] = p
    return a_rows, h_rows, s_rows, out


def rows_by_key(rows):
    return {E.key(r): r for r in rows}


def scored(seed=7, **kw):
    a, h, s, _ = make_files(seed, **kw)
    rows, notes = E.build_score_rows(rows_by_key(a), rows_by_key(h), rows_by_key(s))
    return rows, notes


def test_edges_and_arms():
    e = {"P": (-2.0, 2.0), "A": (-1.0, 3.0), "H": (0.0, 4.0), "S": (-3.0, 1.0)}
    lo, hi = E.mean_edges(e, E.COMPONENTS)
    check("E1 edges are the equal-weight means of lo and hi", lo == -1.5 and hi == 2.5, str((lo, hi)))
    lo, hi = E.mean_edges(e, ["A", "H", "S"])
    check("leave-one-out mean over the other three", abs(lo - (-4.0 / 3)) < 1e-12 and abs(hi - 8.0 / 3) < 1e-12, str((lo, hi)))
    rows, notes = scored()
    check("fixture: 18 rows, none listed as not scored", len(rows) == 18 and not notes, str(notes))
    arms = E.arms_from_rows(rows)
    check("arms: E1, four LOO arms and four components", sorted(arms) == sorted(["E1", "E1-P", "E1-A", "E1-H", "E1-S", "P", "A", "H", "S"]), str(sorted(arms)))
    r0 = rows[0]["edges"]
    p0 = {n: arms[n][0] for n in arms}
    check("E1 pair edges equal the mean of the four component edges",
          abs(p0["E1"]["lo"] - sum(r0[c][0] for c in E.COMPONENTS) / 4) < 1e-12
          and abs(p0["E1"]["hi"] - sum(r0[c][1] for c in E.COMPONENTS) / 4) < 1e-12)
    for c in E.COMPONENTS:
        others = [x for x in E.COMPONENTS if x != c]
        check("E1-%s leaves out exactly %s" % (c, c),
              abs(p0["E1-" + c]["lo"] - sum(r0[x][0] for x in others) / 3) < 1e-12
              and abs(p0["E1-" + c]["hi"] - sum(r0[x][1] for x in others) / 3) < 1e-12)
        check("component %s pair edges are its own" % c, (p0[c]["lo"], p0[c]["hi"]) == tuple(r0[c]))
    a_raw, h_raw, s_raw, _ = make_files(7)
    ka = E.key(rows[0]["base"])
    ar, hr, sr = rows_by_key(a_raw)[ka], rows_by_key(h_raw)[ka], rows_by_key(s_raw)[ka]
    check("component edges come from the right committed fields (independent of component_edges)",
          (p0["P"]["lo"], p0["P"]["hi"]) == (-hr["half_park"], hr["half_park"])
          and (p0["A"]["lo"], p0["A"]["hi"]) == (-ar["half_down"], ar["half_up"])
          and (p0["H"]["lo"], p0["H"]["hi"]) == (hr["centre"] - hr["half_park"], hr["centre"] + hr["half_park"])
          and (p0["S"]["lo"], p0["S"]["hi"]) == (sr["centre"] - sr["half_down"], sr["centre"] + sr["half_up"]))
    check("Winkler score and coverage of an arm are computed from its own edges",
          abs(p0["E1"]["is_ch"] - E.bs.winkler_is(p0["E1"]["real"], p0["E1"]["lo"], p0["E1"]["hi"])) < 1e-12
          and p0["E1"]["in_ch"] == (p0["E1"]["lo"] <= p0["E1"]["real"] <= p0["E1"]["hi"]))
    check("every arm carries the same frozen v2 and naive scores on the same row",
          all(p0[n]["is_v2"] == p0["E1"]["is_v2"] and p0[n]["is_naive"] == p0["E1"]["is_naive"] for n in arms))


def test_convexity():
    worst = None
    for seed in (1, 2, 3, 4, 5, 6, 7, 8):
        rows, _ = scored(seed)
        arms = E.arms_from_rows(rows)
        for h in HOR:
            e = E.A.range_skill([p for p in arms["E1"] if p["horizon"] == h], "ch")
            m = E.component_mean_rs(arms, h)
            g = e - m
            worst = g if worst is None or g < worst else worst
    check("convexity: E1 RangeSkill >= mean component RangeSkill on every fixed fixture and horizon (min gap %.6f)" % worst,
          worst >= -1e-12, str(worst))
    rows, _ = scored(7)
    arms = E.arms_from_rows(rows)
    gaps = [E.A.range_skill([p for p in arms["E1"] if p["horizon"] == h], "ch") - E.component_mean_rs(arms, h) for h in HOR]
    check("convexity gap is never negative on the random fixture and positive on at least one horizon",
          all(g >= -1e-12 for g in gaps) and max(gaps) > 1e-6, str(gaps))
    # exact hand fixture: realised 2.0 against P/A (-1, 1) and H/S (-3, 3). Winkler (alpha 0.2): 2 + 10 x 1 = 12 and 6;
    # mean 9. E1 edges (-2, 2): width 4, inside, so 4. RangeSkill gap = (9 - 4) / is_naive.
    base = {"ticker": "T1", "as_of": "2025-08-15", "horizon": "day", "real": 2.0, "is_naive": 10.0, "is_v2": 8.0, "in_v2": False}
    hand = [{"base": base, "edges": {"P": (-1.0, 1.0), "A": (-1.0, 1.0), "H": (-3.0, 3.0), "S": (-3.0, 3.0)}}]
    harms = E.arms_from_rows(hand)
    ge = E.A.range_skill(harms["E1"], "ch") - E.component_mean_rs(harms, "day")
    check("exact convexity gap on the hand fixture is (9 - 4) / 10 = 0.5", abs(ge - 0.5) < 1e-12, str(ge))
    rows, _ = scored(7, identical=True)
    arms = E.arms_from_rows(rows)
    gaps = [E.A.range_skill([p for p in arms["E1"] if p["horizon"] == h], "ch") - E.component_mean_rs(arms, h) for h in HOR]
    check("convexity gap is zero when the four components are identical", all(abs(g) < 1e-12 for g in gaps), str(gaps))


def fake_res(clusters, rs_lo=0.05, cov=(0.70, 0.80)):
    return {h: {"cutoffs": clusters, "rs_qrf_ci_cutoff": [rs_lo, 0.2], "cov_qrf_ci_cutoff": list(cov)} for h in E.HORIZONS}


def test_keep_rule():
    v, why = E.keep_rule(fake_res(2))
    check("2 clusters: COUNTS ONLY with a reason per horizon", v == "COUNTS ONLY" and len(why) == 3, str((v, why)))
    check("9 clusters is still COUNTS ONLY", E.keep_rule(fake_res(9))[0] == "COUNTS ONLY")
    check("10 clusters with RangeSkill CI lower > 0 and coverage CI overlapping the band: KEEP", E.keep_rule(fake_res(10))[0] == "KEEP")
    check("RangeSkill CI lower bound exactly 0 is not > 0: REJECT", E.keep_rule(fake_res(10, rs_lo=0.0))[0] == "REJECT")
    check("coverage CI below the band: REJECT", E.keep_rule(fake_res(10, cov=(0.55, 0.70)))[0] == "REJECT")
    check("coverage CI wider than 0.15 cannot overlap: REJECT", E.keep_rule(fake_res(10, cov=(0.60, 0.80)))[0] == "REJECT")
    r = fake_res(10); r["day"]["rs_qrf_ci_cutoff"] = [-0.01, 0.1]
    check("one failing horizon fails the bar", E.keep_rule(r)[0] == "REJECT")


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = E.main(argv)
    return rc, buf.getvalue()


def register(p):
    """1009c: score mode refuses unregistered inputs, so a fixture run registers its files' hashes."""
    saved = dict(E.SCORE_INPUT_REGISTRY)
    for role, k in (("asym", "a"), ("hybrid", "h"), ("shift", "s")):
        E.SCORE_INPUT_REGISTRY[role] = hashlib.sha256(open(p[k], "rb").read()).hexdigest()
    return saved


def restore(saved):
    E.SCORE_INPUT_REGISTRY.clear()
    E.SCORE_INPUT_REGISTRY.update(saved)


def test_main_score_counts_only_and_determinism():
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        jf = os.path.join(d, "o.json")
        argv = ["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"], "--json", jf]
        saved_reg = register(p)
        rc, out = run_main(argv)
        check("score on 2 cutoff clusters returns 0 and prints COUNTS ONLY", rc == 0 and "LOOP BAR: COUNTS ONLY" in out, out[-400:])
        check("no verdict word appears at 2 clusters", "KEEP" not in out and "REJECT" not in out and "ADOPT" not in out)
        check("counts are printed before any statistic", out.index("COUNTS (printed") < out.index("RangeSkill"))
        check("all arms reported: E1, four LOO, four components",
              all(("ARM %s\n" % n) in out for n in ("E1", "E1-P", "E1-A", "E1-H", "E1-S", "P", "A", "H", "S")))
        check("frozen v2 reported on the same rows", out.count("frozen v2:") == 27)
        check("convexity gap printed for every horizon", out.count("gap ") >= 3 and "CONVEXITY GAP" in out)
        js = json.load(open(jf))
        check("JSON carries results for every arm, the gap and COUNTS ONLY",
              set(js["results"]) == {"E1", "E1-P", "E1-A", "E1-H", "E1-S", "P", "A", "H", "S"}
              and js["loop_bar"][0] == "COUNTS ONLY" and js["partial"] is False and js["results"]["E1"]["day"]["cutoffs"] == 2)
        rc2, out2 = run_main(argv)
        g = js["convexity_gap"]
        arms_ = E.arms_from_rows(scored(7)[0])
        want = {h: E.A.range_skill([q for q in arms_["E1"] if q["horizon"] == h], "ch") - E.component_mean_rs(arms_, h) for h in HOR}
        check("JSON convexity gap is E1 minus the component mean (sign and size)",
              all(abs(g[h] - want[h]) < 1e-12 for h in HOR) and all(g[h] >= -1e-12 for h in HOR), str((g, want)))
        check("a second run gives identical output (fixed seed, 5000 reps)", out == out2)
        restore(saved_reg)


def test_refusals():
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        base = ["--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"]]
        for argv, name in ((["score", "--reps", "100"], "reps"), (["score", "--seed", "1"], "seed"),
                           (["score", "--min-cell", "90"], "score from cell 90"), (["score", "--max-cell", "103"], "score to cell 103"),
                           (["describe", "--captures", "x", "--min-cell", "47"], "describe from cell 47"),
                           (["describe", "--captures", "x", "--max-cell", "91"], "describe to cell 91"),
                           (["fit"], "fit with default cells"), (["fit", "--min-cell", "1", "--max-cell", "47"], "fit inside 1-47 (E2 held)"),
                           (["fit", "--min-cell", "48", "--max-cell", "90"], "fit outside 1-47")):
            rc, out = run_main(argv + base)
            check("refuses %s" % name, rc == 2 and "refusing" in out, out)
        rc, out = run_main(["fit", "--min-cell", "48", "--max-cell", "90"] + base)
        check("a fit outside 1-47 is refused for its range, not only for the hold", "covers cells 1-47 only" in out, out)
        rc, out = run_main(["fit", "--min-cell", "1", "--max-cell", "47"] + base)
        check("an in-range fit is still refused because E2 is held", rc == 2 and "E2 is held" in out, out)
        rc, out = run_main(["describe"] + base)
        check("describe without captures is refused", rc == 2 and "refusing" in out)


def test_row_handling():
    a, h, s, _ = make_files(7)
    ra, rh, rs = rows_by_key(a), rows_by_key(h), rows_by_key(s)
    k0 = sorted(ra)[0]
    del rh[k0]
    k1 = sorted(ra)[1]
    rs[k1] = dict(rs[k1], real=rs[k1]["real"] + 0.5)
    k2 = sorted(ra)[2]
    ra[k2] = dict(ra[k2], is_ch=ra[k2]["is_ch"] + 1.0)
    rows, notes = E.build_score_rows(ra, rh, rs)
    check("a row missing from one file is listed and not scored", any("missing from a component file" in n and "%s %s %s" % k0 in n for n in notes), str(notes))
    check("a row where the files disagree on the realised move is listed", any("disagree on real" in n and "%s %s %s" % k1 in n for n in notes), str(notes))
    check("a row whose stored score differs from its edges is listed", any("stored Winkler score" in n and "%s %s %s" % k2 in n for n in notes), str(notes))
    a2, h2, s2, _ = make_files(7)
    rs2 = rows_by_key(s2)
    rs2[k1] = dict(rs2[k1], is_v2=rs2[k1]["is_v2"] + 0.5)
    r2, n2 = E.build_score_rows(rows_by_key(a2), rows_by_key(h2), rs2)
    check("a row where the files disagree on is_v2 is listed", any("is_v2" in n and "%s %s %s" % k1 in n for n in n2), str(n2))
    check("only the three clean rows' complement is scored (18 - 3)", len(rows) == 15 and len(notes) == 3, str((len(rows), len(notes))))


def test_partial_describe():
    # P and A only, labelled partial; the full ensemble is never produced from it
    rows = []
    for c in CUTOFFS:
        for t in TICKERS:
            for h in HOR:
                base = {"ticker": t, "as_of": c, "horizon": h, "real": 0.5, "is_naive": 3.0, "is_v2": 2.0, "in_v2": True}
                rows.append({"base": base, "edges": {"P": (-2.0, 2.0), "A": (-1.0, 3.0)}})
    arms = E.arms_from_rows(rows, ("P", "A"))
    check("partial arms: E1 (P/A mean) and the two components only, no leave-one-out", sorted(arms) == ["A", "E1", "P"], str(sorted(arms)))
    check("partial E1 edges are the P/A means", (arms["E1"][0]["lo"], arms["E1"][0]["hi"]) == (-1.5, 2.5))
    src = open(E.__file__, encoding="utf-8").read()
    check("describe is labelled PARTIAL in the output source", "PARTIAL describe: P and A only" in src and "not the E1 ensemble" in src)


def test_partial_describe_main():
    rows = []
    for i in range(10):
        for t in TICKERS:
            for h in HOR:
                base = {"ticker": t, "as_of": "2025-%02d-15" % (i + 1), "horizon": h, "real": 0.5 + i * 0.1, "is_naive": 3.0,
                        "is_v2": 2.0, "in_v2": True}
                rows.append({"base": base, "edges": {"P": (-2.0, 2.0), "A": (-1.0, 3.0)}})
    saved = (E.build_partial_rows, E.A.find_captures)
    E.build_partial_rows = lambda caps: (rows, [], [])
    E.A.find_captures = lambda roots, lo=None, hi=None, rejects=None: ["/x/c/48"]
    try:
        rc, out = run_main(["describe", "--captures", "/x"])
    finally:
        E.build_partial_rows, E.A.find_captures = saved
    check("describe runs and is labelled PARTIAL in the counts and the arm header",
          rc == 0 and "PARTIAL describe: P and A only" in out and "PARTIAL: P and A only, not the E1 ensemble" in out, out[:300])
    check("a partial describe with 10 clusters is still COUNTS ONLY, never scored against the bar",
          "LOOP BAR: COUNTS ONLY; partial describe is not scored against the bar" in out and "KEEP" not in out and "REJECT" not in out, out[-300:])
    check("partial output has no leave-one-out arm", "ARM E1-P" not in out)


def _partial_fixture():
    """Rows and sig keyed like AS.build: sig by (cell, cutoff, TICKER). Two captures share cell 48."""
    rows, sig = [], {}
    for i, (cell, cut, t) in enumerate(((48, "2025-08-15", "T1"), (48, "2025-08-15", "T2"), (49, "2025-11-14", "T1"))):
        sig[(cell, cut, t)] = (0.01 * (i + 1), 0.011 * (i + 1), 0.012 * (i + 1), 40, 41, False)
        for h in HOR:
            rows.append({"ticker": t, "as_of": cut, "horizon": h, "real": 0.4, "cell": cell, "mult": 1.0,
                         "v2_sigma": 0.01, "naive_half": 2.0})
    return rows, sig


def test_partial_rows_real_function_f7():
    rows, sig = _partial_fixture()
    saved = E.AS.build
    E.AS.build = lambda caps: (rows, [], sig)
    try:
        out, notes, repairs = E.build_partial_rows(["c"])
    finally:
        E.AS.build = saved
    check("1009a F7: the real build_partial_rows works with sig keyed by (cell, cutoff, TICKER) (no KeyError)",
          len(out) == 9 and not notes and not repairs, str((len(out), notes)))
    o0 = out[0]
    k = E.ens_mod.V2_BAND_K[o0["base"]["horizon"]]
    want = E.R.half_pct(sig[(48, "2025-08-15", "T1")][0], o0["base"]["horizon"], k, 1.0)
    check("1009a F7: the P half uses the sigma of that capture, not another capture of the same cell",
          o0["base"]["ticker"] == "T1" and o0["edges"]["P"] == (-want, want), str((o0["edges"]["P"], want)))
    o1 = [o for o in out if o["base"]["ticker"] == "T2" and o["base"]["horizon"] == o0["base"]["horizon"]][0]
    w2 = E.R.half_pct(sig[(48, "2025-08-15", "T2")][0], o1["base"]["horizon"], k, 1.0)
    check("1009a F7: two captures of one cell keep their own sigmas", o1["edges"]["P"] == (-w2, w2) and w2 != want, str((o1["edges"]["P"], w2, want)))
    arms = E.arms_from_rows(out, ("P", "A"))
    check("1009a F7: the partial rows feed the arms", len(arms["E1"]) == 9)


def test_1009a_rest():
    # 1: component files' own 'excluded' records are carried, deduplicated, apart from scoring failures
    with tempfile.TemporaryDirectory() as d:
        a, h, s, p = make_files(7, d=d)
        for n, ex in (("a", ["outside the 179 row set: X 2025-08-15 day", "shared record"]),
                      ("h", ["shared record", "outside the 179 row set: Y 2025-08-15 week"]), ("s", ["shared record"])):
            js = json.load(open(p[n])); js["excluded"] = ex; json.dump(js, open(p[n], "w"))
        rows_a, ex_a = E.load_rows(p["a"])
        check("1009a 1: load_rows returns the file's excluded records", len(rows_a) == 18 and ex_a == ["outside the 179 row set: X 2025-08-15 day", "shared record"], str(ex_a))
        check("1009a 1: a file with no 'excluded' key gives an empty list", E.load_rows(make_files(7, d=tempfile.mkdtemp(dir=d))[3]["a"])[1] == [])
        check("1009a 1: merge_excluded deduplicates across files and keeps first-seen order",
              E.merge_excluded(ex_a, E.load_rows(p["h"])[1], E.load_rows(p["s"])[1])
              == ["outside the 179 row set: X 2025-08-15 day", "shared record", "outside the 179 row set: Y 2025-08-15 week"])
        jf = os.path.join(d, "o.json")
        saved_reg = register(p)
        rc, out = run_main(["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"], "--json", jf])
        js = json.load(open(jf))
        check("1009a 1: the report prints the three distinct upstream records before any statistic and counts them",
              rc == 0 and "excluded upstream (listed by the component files, not scoring failures)=3" in out
              and out.count("shared record") == 1 and out.index("EXCLUDED UPSTREAM") < out.index("RangeSkill"), out[:900])
        check("1009a 1: the JSON carries excluded_upstream, apart from not_scored (still 0 scoring failures)",
              js["excluded_upstream"][1] == "shared record" and len(js["excluded_upstream"]) == 3 and js["not_scored"] == [], str((js["excluded_upstream"], js["not_scored"])))
        restore(saved_reg)
    # 2: a missing or null stored is_ch no longer passes; a present score keeps its 1e-6 tolerance
    for who in ("A", "H", "S"):
        for how in ("missing", "null"):
            a, h, s, _ = make_files(7)
            tgt = {"A": a, "H": h, "S": s}[who]
            k0 = E.key(tgt[0])
            if how == "missing":
                del tgt[0]["is_ch"]
            else:
                tgt[0]["is_ch"] = None
            rows, notes = E.build_score_rows(rows_by_key(a), rows_by_key(h), rows_by_key(s))
            check("1009a 2: stored is_ch %s in %s excludes the row with a reason" % (how, who),
                  len(rows) == 17 and len(notes) == 1 and "stored Winkler score missing or null for %s" % who in notes[0] and "%s %s %s" % k0 in notes[0], str(notes))
    a, h, s, _ = make_files(7)
    a[0]["is_ch"] += 5e-7
    rows, notes = E.build_score_rows(rows_by_key(a), rows_by_key(h), rows_by_key(s))
    check("1009a 2: a stored score within 1e-6 is still scored", len(rows) == 18 and not notes, str(notes))
    a[0]["is_ch"] += 1e-3
    rows, notes = E.build_score_rows(rows_by_key(a), rows_by_key(h), rows_by_key(s))
    check("1009a 2: a stored score off by more than 1e-6 is still listed", len(rows) == 17 and any("differs from the edges" in n for n in notes), str(notes))
    # 3: score mode needs exactly 91-102
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        saved_reg = register(p)
        base = ["--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"]]
        for extra, name in ((["--min-cell", "92"], "min 92"), (["--max-cell", "101"], "max 101"), (["--min-cell", "95", "--max-cell", "99"], "95-99")):
            rc, out = run_main(["score"] + extra + base)
            check("1009a 3: score with %s is refused" % name, rc == 2 and "covers cells 91-102 exactly" in out, out)
        rc, out = run_main(["score", "--min-cell", "91", "--max-cell", "102"] + base)
        check("1009a 3: score with the explicit 91-102 runs", rc == 0 and "score cells 91-102" in out, out[:200])
        rc, out = run_main(["score"] + base)
        check("1009a 3: the default score run is unchanged", rc == 0, out[:200])
        restore(saved_reg)
    # 8: a missing H or S centre is an exclusion, never 0.0; an explicit 0.0 is valid
    for who in ("H", "S"):
        for how in ("missing", "null"):
            a, h, s, _ = make_files(7)
            tgt = {"H": h, "S": s}[who]
            if how == "missing":
                del tgt[0]["centre"]
            else:
                tgt[0]["centre"] = None
            rows, notes = E.build_score_rows(rows_by_key(a), rows_by_key(h), rows_by_key(s))
            check("1009a 8: %s centre %s excludes the row with a reason" % (who, how),
                  len(rows) == 17 and len(notes) == 1 and "%s centre missing or null" % who in notes[0], str(notes))
    a, h, s, _ = make_files(7)
    h[0]["centre"] = 0.0
    h[0]["is_ch"] = E.bs.winkler_is(h[0]["real"], -h[0]["half_park"], h[0]["half_park"])
    rows, notes = E.build_score_rows(rows_by_key(a), rows_by_key(h), rows_by_key(s))
    check("1009a 8: an explicit 0.0 centre stays valid and is scored with centre 0", len(rows) == 18 and not notes
          and rows[0]["edges"]["H"] == (-h[0]["half_park"], h[0]["half_park"]), str(notes))
    raised = False
    try:
        E.component_edges(a[0], {k: v for k, v in h[0].items() if k != "centre"}, s[0])
    except ValueError:
        raised = True
    check("1009a 8: component_edges never defaults a missing centre to zero", raised)
    # 6: realised-window repairs are reported apart and not counted as not scored
    rows_, sig_ = _partial_fixture()
    rn = E.R.RebuildNote("T1 2025-08-15: realised window rebuilt")
    saved = E.AS.build
    E.AS.build = lambda caps: (rows_, [rn, "T9 2025-08-15: capture rejected"], sig_)
    try:
        out, notes, repairs = E.build_partial_rows(["c"])
    finally:
        E.AS.build = saved
    check("1009a 6: a RebuildNote goes to repairs, not to the exclusions; the capture stays scored",
          repairs == [str(rn)] and notes == ["excluded: T9 2025-08-15: capture rejected"] and len(out) == 9, str((repairs, notes, len(out))))
    E.build_partial_rows, saved_b = (lambda caps: (out, notes, repairs)), E.build_partial_rows
    E.A.find_captures, saved_f = (lambda roots, lo=None, hi=None, rejects=None: ["/x/c/48"]), E.A.find_captures
    try:
        rc, o = run_main(["describe", "--captures", "/x"])
    finally:
        E.build_partial_rows, E.A.find_captures = saved_b, saved_f
    check("1009a 6: main counts only the genuine exclusion as not scored and prints the repair apart",
          rc == 0 and "rows scored=9, not scored=1" in o and "repaired and still scored=1" in o
          and o.index("REPAIRED AND STILL SCORED") < o.index("RangeSkill") and str(rn) in o.split("REPAIRED AND STILL SCORED")[1].split("\n")[1], o[:700])
    # 4a / 5b: describe passes max_cell to find_captures and lists its rejects
    seen = {}
    def fake_find(roots, lo=None, hi=None, rejects=None):
        seen.update(lo=lo, hi=hi, has_rejects=rejects is not None)
        rejects.append("incomplete capture /x/2025-08-15/T1-cell60: missing realised.json")
        return ["/x/2025-08-15/T1-cell60", "/x/2025-08-15/T2-cell95"]
    E.A.find_captures, saved_f = fake_find, E.A.find_captures
    got = []
    E.build_partial_rows, saved_b = (lambda caps: (got.append(list(caps)) or ([], [], []))), E.build_partial_rows
    try:
        rc, o = run_main(["describe", "--captures", "/x", "--max-cell", "80"])
    finally:
        E.build_partial_rows, E.A.find_captures = saved_b, saved_f
    check("1009a 5b: describe passes min and max cell to find_captures", seen.get("lo") == 48 and seen.get("hi") == 80, str(seen))
    check("1009a 4a: describe passes a rejects list and prints its records in the not-scored notes",
          seen.get("has_rejects") and "excluded: incomplete capture /x/2025-08-15/T1-cell60: missing realised.json" in o and "not scored=1" in o, o[:600])
    check("1009a 5b: the post-filter still drops a capture outside the cell range", got == [["/x/2025-08-15/T1-cell60"]], str(got))


def test_1009b():
    import hashlib
    # F1: a missing, null or non-finite edge field is listed and not scored, never a crash
    for fld, tgt, bad in (("half_down", "a", None), ("half_up", "a", float("nan")), ("half_park", "h", None),
                          ("half_down", "s", None), ("half_up", "s", float("inf"))):
        a, h, s_, _ = make_files(7)
        ra, rh, rs = rows_by_key(a), rows_by_key(h), rows_by_key(s_)
        k = sorted(ra)[3]
        tbl = {"a": ra, "h": rh, "s": rs}[tgt]
        if bad is None:
            tbl[k] = {kk: vv for kk, vv in tbl[k].items() if kk != fld}
        else:
            tbl[k] = dict(tbl[k], **{fld: bad})
        rows, notes = E.build_score_rows(ra, rh, rs)
        tag_ = "%s.%s" % ({"a": "A", "h": "H", "s": "S"}[tgt], fld)
        check("1009b F1: %s %s is listed with its field, 17 rows still scored" % (tgt, fld),
              len(rows) == 17 and len(notes) == 1 and tag_ in notes[0] and "%s %s %s" % k in notes[0], str(notes))
    a, h, s_, _ = make_files(7)
    ra, rh, rs = rows_by_key(a), rows_by_key(h), rows_by_key(s_)
    k = sorted(ra)[3]
    rh[k] = dict(rh[k], half_park=None)
    ra[k] = {kk: vv for kk, vv in ra[k].items() if kk != "half_down"}
    rows, notes = E.build_score_rows(ra, rh, rs)
    check("1009b F1: several bad fields on one row are all named in one note",
          len(notes) == 1 and "A.half_down" in notes[0] and "H.half_park" in notes[0], str(notes))
    # F2: a row dated before the freeze or without a valid date is not scored; input identities are reported
    a, h, s_, _ = make_files(7)
    ra, rh, rs = rows_by_key(a), rows_by_key(h), rows_by_key(s_)
    k = sorted(ra)[0]
    for tbl in (ra, rh, rs):
        r_ = tbl.pop(k)
        tbl[(k[0], "2025-08-14", k[2])] = dict(r_, as_of="2025-08-14")
    rows, notes = E.build_score_rows(ra, rh, rs)
    check("1009b F2: a row dated 2025-08-14 (before 2025-08-15) is listed and not scored; the boundary day is kept",
          len(rows) == 17 and len(notes) == 1 and "2025-08-14" in notes[0] and "outside the 91-102" in notes[0], str(notes))
    a, h, s_, _ = make_files(7)
    ra, rh, rs = rows_by_key(a), rows_by_key(h), rows_by_key(s_)
    k = sorted(ra)[0]
    for tbl in (ra, rh, rs):
        r_ = tbl.pop(k)
        tbl[(k[0], "garbage", k[2])] = dict(r_, as_of="garbage")
    rows, notes = E.build_score_rows(ra, rh, rs)
    check("1009b F2: a row without a valid as_of date is listed and not scored", len(rows) == 17 and len(notes) == 1, str(notes))
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        jf = os.path.join(d, "o.json")
        saved_reg = register(p)
        rc, out = run_main(["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"], "--json", jf])
        js = json.load(open(jf))
        want = [hashlib.sha256(open(p[x], "rb").read()).hexdigest() for x in ("a", "h", "s")]
        check("1009b F2: the text report prints each input file's size and sha256",
              rc == 0 and all(w in out for w in want) and "INPUT FILES" in out, out[:600])
        check("1009b F2: the JSON records the same identities, in order",
              [i["sha256"] for i in js["inputs"]] == want and [i["path"] for i in js["inputs"]] == [p["a"], p["h"], p["s"]]
              and all(i["bytes"] == os.path.getsize(i["path"]) for i in js["inputs"]), str(js["inputs"]))
        restore(saved_reg)


def test_1009c():
    # (b): score mode refuses an input whose sha256 is not registered; the registered files still score
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        argv = ["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"]]
        saved_reg = register(p)
        # 1009d F4: the registry must hold the FIXTURE hashes across both runs. Restoring it before the
        # tampered run made the refusal compare the tampered fixture against the production registry,
        # so the check passed without proving that a consistent replacement is refused.
        fixture = {k: hashlib.sha256(open(p[k], "rb").read()).hexdigest() for k in ("a", "h", "s")}
        try:
            rc, out = run_main(argv)
            check("1009c: the registered files still score", rc == 0 and "rows scored=18" in out, out[:300])
            make_files(8, d=d)   # a tampered-but-consistent replacement: internally consistent, never registered
            rc, out = run_main(argv)
            check("1009c: a tampered-but-consistent input is refused with exit 2 and a named reason",
                  rc == 2 and "refusing: asym input" in out and "sha256" in out and "registered" in out, out)
            check("1009c: the tampered input is refused against the registered fixture sha256, not the production registry",
                  rc == 2 and ("registered sha256=%s" % fixture["a"]) in out, out)
            rc, out = run_main(argv + ["--reps", "100"])
            check("1009c: the registered reps/seed refusal still takes precedence over the input check",
                  rc == 2 and "are registered" in out, out)
        finally:
            restore(saved_reg)
    # 1009d F1/F3: the committed default inputs are never scored by the suite. That call was a real
    # 5000-rep scoring pass on every test run (rc 0, "LOOP BAR: COUNTS ONLY"), not a test. The registry
    # condition it exercised is verified directly, and the full run is opt-in only.
    committed = {"asym": E.ASYM_JSON, "hybrid": E.HYBRID_JSON, "shift": E.SHIFT_JSON}
    mismatch = [r for r in ("asym", "hybrid", "shift")
                if E.SCORE_INPUT_REGISTRY.get(r) != hashlib.sha256(open(committed[r], "rb").read()).hexdigest()]
    check("1009d F1: the committed registry matches the three committed component files (checked, not scored)",
          mismatch == [], str(mismatch))
    lines = open(__file__, encoding="utf-8").read().splitlines()
    runs = [n for n, ln in enumerate(lines) if ln.strip() == 'rc, out = run_main(["score"])']
    check("1009d F1: the only committed-input score run in the suite sits under an explicit opt-in that is off by default",
          len(runs) == 1 and lines[runs[0] - 1].strip() == 'if os.environ.get("E1_SCORE_COMMITTED") == "1":',
          str(runs))
    if os.environ.get("E1_SCORE_COMMITTED") == "1":
        rc, out = run_main(["score"])
        check("1009c: the opt-in committed score run still scores (E1_SCORE_COMMITTED=1)",
              rc == 0 and "LOOP BAR" in out, out[:400])


def test_1009d_single_read():
    # 1009d F2: score mode reads each input exactly once, so the sha256 that is checked against the
    # registry and printed in the report is the sha256 of the bytes that were parsed (no TOCTOU window).
    import builtins
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        saved_reg = register(p)
        opens = []
        real_open = builtins.open

        def spy(file, *a, **k):
            if isinstance(file, str) and file in p.values():
                opens.append(file)
            return real_open(file, *a, **k)

        try:
            builtins.open = spy
            rc, out = run_main(["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"]])
        finally:
            builtins.open = real_open
            restore(saved_reg)
        check("1009d F2: each score-mode input is opened exactly once (hash, parse and report share one read)",
              rc == 0 and sorted(opens) == sorted(p[x] for x in ("a", "h", "s")), str(opens))


def test_1009e_json_guard():
    # 1009e: --json must not name an input or the registry (realpath, so a symlink does not slip by), and the
    # report is written through a temp file + os.replace so a failed write keeps the previous report.
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        saved_reg = register(p)
        reg = os.path.join(d, "registry.json")
        with open(reg, "w") as fh:
            fh.write('{"inputs": {}}')
        link = os.path.join(d, "link.json")
        os.symlink(reg, link)
        saved_paths = (E.REGISTRY_JSON, E.ASYM_JSON, E.HYBRID_JSON, E.SHIFT_JSON)
        E.REGISTRY_JSON = reg
        base = ["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"]]
        try:
            before = {k: open(v, "rb").read() for k, v in list(p.items()) + [("reg", reg)]}
            for label, target in (("registry", reg), ("registry via symlink", link), ("asym input", p["a"]),
                                  ("hybrid input", p["h"]), ("shift input", p["s"]),
                                  ("default asym", saved_paths[1]), ("default hybrid", saved_paths[2]),
                                  ("default shift", saved_paths[3])):
                dflt = os.path.exists(target) and target in saved_paths[1:]
                snap = open(target, "rb").read() if dflt else None
                rc, out = run_main(base + ["--json", target])
                check("1009e: --json = %s is refused (rc 2, refusing)" % label, rc == 2 and "refusing" in out, out[:80])
                if dflt:
                    check("1009e: default %s untouched" % label, open(target, "rb").read() == snap)
            after = {k: open(v, "rb").read() for k, v in list(p.items()) + [("reg", reg)]}
            check("1009e: refused runs leave inputs and registry byte-identical", before == after)
            # describe mode takes its --json guard too
            rc, out = run_main(["describe", "--captures", "/x", "--json", reg])
            check("1009e: describe --json = registry is refused", rc == 2 and "refusing" in out, out[:80])
            check("1009e: describe refusal leaves registry intact", open(reg, "rb").read() == before["reg"])
            # 1053 F1: --json beneath a capture root (and the root itself) is refused in describe mode
            croot = os.path.join(d, "caps")
            os.makedirs(os.path.join(croot, "2024-01-02", "AAA", "digest"))
            for label, target in (("capture ensemble.json", os.path.join(croot, "2024-01-02", "AAA", "digest", "ensemble.json")),
                                  ("capture root", croot), ("new file under capture root", os.path.join(croot, "out.json"))):
                rc, out = run_main(["describe", "--captures", croot, "--json", target])
                check("1053 F1: describe --json = %s is refused" % label, rc == 2 and "refusing" in out, out[:80])
            check("1053 F1: refusal wrote nothing under the capture root", not os.path.exists(os.path.join(croot, "out.json")))
            # 1053g F1: capture files that are symlinks to files outside the root are protected inputs too
            outside = os.path.join(d, "outside")
            os.makedirs(outside)
            sroot = os.path.join(d, "scaps")
            cdir = os.path.join(sroot, "2024-01-02", "AAA")
            os.makedirs(os.path.join(cdir, "digest"))
            for rel, nm in (("realised.json", "r.json"), ("manifest.json", "m.json"), (os.path.join("digest", "ensemble.json"), "e.json")):
                tgt = os.path.join(outside, nm)
                with open(tgt, "w") as fh:
                    fh.write('{"keep": 1}')
                os.symlink(tgt, os.path.join(cdir, rel))
                snap = open(tgt, "rb").read()
                rc, out = run_main(["describe", "--captures", sroot, "--json", tgt])
                check("1053g F1: describe --json = symlinked capture %s target is refused" % rel,
                      rc == 2 and "refusing" in out and "input" in out, out[:80])
                check("1053g F1: symlink target %s untouched" % rel, open(tgt, "rb").read() == snap)
            rc, out = run_main(["describe", "--captures", sroot, "--json", os.path.join(outside, "unrelated.json")])
            check("1053g F1: an unrelated outside path is not refused by the symlink check", "input or the registry" not in out, out[:80])
            # 1009h F1: describe reads every selected capture's price.csv, so a symlinked price.csv
            # target is a protected input too, exactly like the three JSON files above
            ptgt = os.path.join(outside, "history.csv")
            with open(ptgt, "w") as fh:
                fh.write("date,close\n2024-01-02,1.0\n")
            os.symlink(ptgt, os.path.join(cdir, "price.csv"))
            psnap = open(ptgt, "rb").read()
            rc, out = run_main(["describe", "--captures", sroot, "--json", ptgt])
            check("1009h F1: describe --json = symlinked capture price.csv target is refused",
                  rc == 2 and "refusing" in out, out[:80])
            check("1009h F1: symlinked price.csv target untouched", open(ptgt, "rb").read() == psnap)
            # 1053h F1: describe also reads collected/pandas-ta/indicators.csv, collected/talib/indicators.csv
            # and collected/kronos/forecast.csv through symlinks; each backing file is a protected input
            for rel, nm in (("collected/pandas-ta/indicators.csv", "ind.csv"), ("collected/talib/indicators.csv", "tal.csv"),
                            ("collected/kronos/forecast.csv", "fc.csv")):
                ctgt = os.path.join(outside, nm)
                with open(ctgt, "w") as fh:
                    fh.write("date,close\n2024-01-02,1.0\n")
                os.makedirs(os.path.dirname(os.path.join(cdir, rel)), exist_ok=True)
                os.symlink(ctgt, os.path.join(cdir, rel))
                csnap = open(ctgt, "rb").read()
                rc, out = run_main(["describe", "--captures", sroot, "--json", ctgt])
                check("1053h F1: describe --json = symlinked capture %s target is refused" % rel,
                      rc == 2 and "refusing" in out, out[:80])
                check("1053h F1: symlinked %s target untouched" % rel, open(ctgt, "rb").read() == csnap)
            # 1053 F2: the destination is resolved once, before refusal, and the same path is written
            rp = []
            real_rp = os.path.realpath
            def counting_rp(x, *a_, **k_):
                if x == jf_probe:
                    rp.append(x)
                return real_rp(x, *a_, **k_)
            jf_probe = os.path.join(d, "probe.json")
            os.path.realpath = counting_rp
            try:
                rc, out = run_main(base + ["--json", jf_probe])
            finally:
                os.path.realpath = real_rp
            # 1053 (TOCTOU): main resolves once; the publish step re-resolves once more, right before the rename
            check("1053 F2: --json resolved in main and re-resolved once before publish", rc == 0 and len(rp) == 2, str(len(rp)))
            os.unlink(jf_probe)
            # a normal report still writes, and leaves no temp file behind
            jf = os.path.join(d, "report.json")
            listing_before = sorted(os.listdir(d))
            rc, out = run_main(base + ["--json", jf])
            check("1009e: ordinary --json path still writes a valid report", rc == 0 and json.load(open(jf)).get("mode") == "score")
            listing_after = sorted(os.listdir(d))
            check("1009e: no temp file left after a good write",
                  listing_after == sorted(listing_before + ["report.json"])
                  and not [n for n in listing_after if n.endswith(".tmp")],
                  "before=%s after=%s" % (listing_before, listing_after))
            # a failed write keeps the previous report and cleans its temp file
            good = open(jf, "rb").read()
            real_replace = os.rename

            def boom(src, dst, **k):
                raise OSError("simulated interrupted write")
            os.rename = boom
            try:
                try:
                    run_main(base + ["--json", jf])
                    raised = False
                except OSError:
                    raised = True
            finally:
                os.rename = real_replace
            check("1009e: failed write surfaces the error", raised)
            check("1009e: failed write keeps the previous report intact", open(jf, "rb").read() == good)
            check("1009e: failed write leaves no temp file", not [n for n in os.listdir(d) if n.endswith(".tmp")], str(os.listdir(d)))
            # a report that cannot be serialised never replaces the previous one
            real_dump = json.dump

            def bad_dump(obj, fh, **k):
                fh.write("{partial")
                raise ValueError("simulated serialise failure")
            json.dump = bad_dump
            try:
                try:
                    run_main(base + ["--json", jf])
                except ValueError:
                    pass
            finally:
                json.dump = real_dump
            check("1009e: serialise failure keeps the previous report", open(jf, "rb").read() == good)
            check("1009e: serialise failure leaves no temp file", not [n for n in os.listdir(d) if n.endswith(".tmp")], str(os.listdir(d)))
            # 1009h F2: an atomic replace keeps the previous report's mode and ownership where feasible
            os.chmod(jf, 0o640)
            pre = os.stat(jf)   # 1009k F1: ownership is compared with the report before the rewrite
            rc, out = run_main(base + ["--json", jf])
            st = os.stat(jf)
            check("1009h F2: re-written report keeps the previous file's mode (not the mkstemp 0600)",
                  rc == 0 and (st.st_mode & 0o7777) == 0o640, oct(st.st_mode & 0o7777))
            check("1009h F2: re-written report keeps the previous file's ownership",
                  (st.st_uid, st.st_gid) == (pre.st_uid, pre.st_gid), "%s:%s" % (st.st_uid, st.st_gid))
        finally:
            E.REGISTRY_JSON, E.ASYM_JSON, E.HYBRID_JSON, E.SHIFT_JSON = saved_paths
            restore(saved_reg)


def test_1053_toctou():
    with tempfile.TemporaryDirectory() as d:
        a = os.path.join(d, "a"); b = os.path.join(d, "b"); os.makedirs(a)
        tgt = os.path.join(a, "r.json")
        E.write_json_atomic(tgt, {"x": 1})
        check("1053: plain write works", json.load(open(tgt)) == {"x": 1})
        # ancestor renamed between check and publish: recheck sees it, nothing is published anywhere
        def swap(dfd):
            os.rename(a, b); os.makedirs(a)
            return E._publish_recheck(type("A", (), {"json": tgt})())(dfd)
        try:
            E.write_json_atomic(tgt, {"x": 2}, recheck=swap)
            ok = False
        except OSError:
            ok = True
        check("1053 F1: renamed ancestor aborts the publish", ok)
        check("1053 F1: nothing lands in the new directory", os.listdir(a) == [], str(os.listdir(a)))
        check("1053 F1: moved report untouched, no temp left",
              json.load(open(os.path.join(b, "r.json"))) == {"x": 1} and not [n for n in os.listdir(b) if n.endswith(".tmp")])
        # refusal recheck failure aborts and leaves the old report
        try:
            E.write_json_atomic(os.path.join(b, "r.json"), {"x": 3}, recheck=lambda dfd: "refusing: test")
            ok = False
        except OSError:
            ok = True
        check("1053 F2: recheck refusal aborts publish", ok and json.load(open(os.path.join(b, "r.json"))) == {"x": 1})
        # F4: ownership/mode copy failure fails the publish
        real = os.fchown
        os.fchown = lambda *x: (_ for _ in ()).throw(PermissionError("sim"))
        try:
            st = os.stat(os.path.join(b, "r.json"))
            real_fstat = os.fstat
            class S:  # make the staged file look differently owned so fchown is attempted
                pass
            os.fstat = lambda fd: (lambda r: type("R", (), {"st_uid": r.st_uid + 1, "st_gid": r.st_gid,
                                   "st_mode": r.st_mode, "st_dev": r.st_dev, "st_ino": r.st_ino})())(real_fstat(fd))
            try:
                E.write_json_atomic(os.path.join(b, "r.json"), {"x": 4}); ok = False
            except (OSError, AttributeError):
                ok = True
        finally:
            os.fchown = real; os.fstat = real_fstat
        check("1053 F4: failed ownership copy fails the publish, old report kept",
              ok and json.load(open(os.path.join(b, "r.json"))) == {"x": 1}
              and not [n for n in os.listdir(b) if n.endswith(".tmp")])


def test_1053_i_json_destinations():
    with tempfile.TemporaryDirectory() as d:
        rep = os.path.join(d, "report.json")
        open(rep, "w").write('{"keep": 1}')
        # F1: trailing separator / invalid components do not alias the regular file
        for label, raw in (("trailing slash", rep + "/"), ("trailing /.", rep + "/."), ("file as directory", rep + "/x.json"),
                           ("missing intermediate", os.path.join(d, "nope", "r.json")), ("leaf ..", d + "/..")):
            p, msg = E.canonical_json_path(raw)
            check("1053i F1: %s rejected" % label, p is None and "refusing" in msg, str(msg))
        p, msg = E.canonical_json_path(os.path.join(d, "new.json"))
        check("1053i F1: absent leaf allowed", msg is None and p == os.path.realpath(os.path.join(d, "new.json")), str(msg))
        p, msg = E.canonical_json_path(rep)
        check("1053i F1: existing regular file allowed", msg is None and p == os.path.realpath(rep), str(msg))
        rc, out = run_main(["describe", "--captures", "/x", "--json", rep + "/"])
        check("1053i F1: main rejects `report.json/`, report untouched",
              rc == 2 and "refusing" in out and open(rep).read() == '{"keep": 1}', out[:80])
        # F2: read-only existing report is not replaced
        os.chmod(rep, 0o444)
        if os.geteuid() != 0:
            try:
                E.write_json_atomic(rep, {"x": 2}); ok = False
            except OSError:
                ok = True
            check("1053i F2: read-only report not replaced, contents kept",
                  ok and open(rep).read() == '{"keep": 1}' and not [n for n in os.listdir(d) if n.endswith(".tmp")],
                  str(os.listdir(d)))
        os.chmod(rep, 0o644)
        E.write_json_atomic(rep, {"x": 3})
        check("1053i F2: writable report still replaced, no truncation artefact", json.load(open(rep)) == {"x": 3})
        # F3: named pipe is refused and left in place
        fifo = os.path.join(d, "pipe.json")
        os.mkfifo(fifo)
        try:
            E.write_json_atomic(fifo, {"x": 4}); ok = False
        except OSError as e:
            ok = "non-regular" in str(e)
        check("1053i F3: named pipe refused explicitly", ok)
        check("1053i F3: pipe still a pipe, no temp left",
              stat.S_ISFIFO(os.lstat(fifo).st_mode) and not [n for n in os.listdir(d) if n.endswith(".tmp")])
        rc, out = run_main(["describe", "--captures", "/x", "--json", fifo])
        check("1053i F3: main with a pipe never replaces it", stat.S_ISFIFO(os.lstat(fifo).st_mode))


def test_1009k_acl():
    """1009k ARCH: the report's access ACL is copied when it has one, and inherited entries are stripped when not."""
    if not hasattr(os, "getxattr"):
        return
    with tempfile.TemporaryDirectory() as d:
        tgt = os.path.join(d, "r.json")
        E.write_json_atomic(tgt, {"x": 1})
        real_get, real_rm, real_set = os.getxattr, os.removexattr, os.setxattr
        calls = {"rm": [], "set": []}
        os.removexattr = lambda p, n, *x, **k: calls["rm"].append(n)
        os.setxattr = lambda p, n, v, *x, **k: calls["set"].append((n, v))
        def no_acl(p, *x, **k):
            raise OSError(61, "no data")
        os.getxattr = no_acl
        try:
            E.write_json_atomic(tgt, {"x": 2})
            check("1009k ARCH: inherited ACL stripped when the report has none",
                  calls["rm"] == [E._ACL_XATTR] and calls["set"] == [], str(calls))
            calls["rm"].clear()
            os.getxattr = lambda p, *x, **k: b"acl-bytes"
            E.write_json_atomic(tgt, {"x": 3})
            check("1009k ARCH: report ACL copied when present",
                  calls["set"] == [(E._ACL_XATTR, b"acl-bytes")] and calls["rm"] == [], str(calls))
            def fail_set(*x, **k):
                raise PermissionError("sim")
            os.setxattr = fail_set
            try:
                E.write_json_atomic(tgt, {"x": 4}); ok = False
            except OSError:
                ok = True
        finally:
            os.getxattr, os.removexattr, os.setxattr = real_get, real_rm, real_set
        check("1009k ARCH: ACL copy failure fails the publish, old report kept",
              ok and json.load(open(tgt)) == {"x": 3} and not [n for n in os.listdir(d) if n.endswith(".tmp")])


def test_1053m_acl_unreadable():
    """1053m F1: an existing report whose ACL cannot be inspected aborts the publish; nothing is stripped or applied."""
    if not hasattr(os, "getxattr"):
        return
    with tempfile.TemporaryDirectory() as d:
        tgt = os.path.join(d, "r.json")
        E.write_json_atomic(tgt, {"x": 1})
        real_open, real_rm = os.open, os.removexattr
        calls = []
        def deny_read(path, flags, *a, **k):
            if path == "r.json" and (flags & 3) == os.O_RDONLY:
                raise PermissionError(13, "denied")
            return real_open(path, flags, *a, **k)
        os.open = deny_read
        os.removexattr = lambda p, n, *x, **k: calls.append(n)
        try:
            try:
                E.write_json_atomic(tgt, {"x": 2}); ok = False
            except OSError:
                ok = True
        finally:
            os.open, os.removexattr = real_open, real_rm
        check("1053m F1: unreadable ACL on an existing report raises, no ACL strip",
              ok and not calls and json.load(open(tgt)) == {"x": 1} and not [n for n in os.listdir(d) if n.endswith(".tmp")],
              str((ok, calls, os.listdir(d))))
        # real ACL (user::-w-,user:trusted:r--) when setfacl and an unprivileged owner are available
        import subprocess
        if os.geteuid() != 0:
            try:
                r = _setfacl(["setfacl", "-m", "u::-w-,u:nobody:r--", tgt], capture_output=True)
            except OSError:
                r = None
            if r is not None and r.returncode == 0:
                try:
                    E.write_json_atomic(tgt, {"x": 3}); ok = False
                except OSError:
                    ok = True
                os.chmod(tgt, 0o600)
                check("1053m F1: real write-only owner ACL aborts, report unchanged", ok and json.load(open(tgt)) == {"x": 1})


def test_1053n_acl_errors_and_mode_race():
    """1053n G1: only ENODATA/ENOTSUP from removexattr are ignored; other errors abort. G2: a mode change on the
    report during staging aborts the publish instead of being reverted."""
    import errno as _errno
    import subprocess
    with tempfile.TemporaryDirectory() as d:
        tgt = os.path.join(d, "r.json")
        E.write_json_atomic(tgt, {"x": 1})
        os.chmod(tgt, 0o640)
        def tmps():
            return [n for n in os.listdir(d) if n.endswith(".tmp")]
        if hasattr(os, "getxattr"):
            real_rm = os.removexattr
            try:
                for code in (_errno.ENODATA, _errno.ENOTSUP):
                    def rm_absent(*a, _c=code, **k):
                        raise OSError(_c, "absent")
                    os.removexattr = rm_absent
                    E.write_json_atomic(tgt, {"x": code})
                    check("1053n G1: errno %d from removexattr is ignored" % code, json.load(open(tgt)) == {"x": code})
                for code in (_errno.EIO, _errno.EPERM, _errno.EACCES):
                    def rm_fail(*a, _c=code, **k):
                        raise OSError(_c, "boom")
                    os.removexattr = rm_fail
                    before = json.load(open(tgt))
                    try:
                        E.write_json_atomic(tgt, {"x": "new"}); ok = False
                    except OSError:
                        ok = True
                    check("1053n G1: errno %d from removexattr aborts, report kept" % code,
                          ok and json.load(open(tgt)) == before and not tmps())
            finally:
                os.removexattr = real_rm
            # real directory default ACL that the staged 0600 file would otherwise inherit and unmask
            if os.geteuid() != 0:
                r = _setfacl(["setfacl", "-d", "-m", "u:nobody:r--", d], capture_output=True)
                if r.returncode == 0:
                    os.chmod(tgt, 0o640)
                    E.write_json_atomic(tgt, {"x": "acl"})
                    g = subprocess.run(["getfacl", "-c", tgt], capture_output=True, text=True).stdout
                    check("1053n G1: real inherited default ACL not granted on the replacement",
                          "nobody" not in g and stat.S_IMODE(os.stat(tgt).st_mode) == 0o640, g)
                    _setfacl(["setfacl", "-k", d], capture_output=True)
        # G2: owner tightens 0640 -> 0600 while staging (the recheck hook runs after staging, before publication)
        os.chmod(tgt, 0o640)
        before = json.load(open(tgt))
        def tighten(dfd):
            os.chmod(tgt, 0o600)
            return None
        try:
            E.write_json_atomic(tgt, {"x": "race"}, recheck=tighten); ok = False
        except OSError:
            ok = True
        check("1053n G2: mode tightened during staging aborts, no 0640 restored",
              ok and json.load(open(tgt)) == before and stat.S_IMODE(os.stat(tgt).st_mode) == 0o600 and not tmps())
        # unchanged destination still publishes
        os.chmod(tgt, 0o640)
        E.write_json_atomic(tgt, {"x": "fine"}, recheck=lambda dfd: None)
        check("1053n G2: unchanged mode publishes", json.load(open(tgt)) == {"x": "fine"})
        # ACL change during staging aborts
        if hasattr(os, "getxattr") and os.geteuid() != 0:
            def add_acl(dfd):
                _setfacl(["setfacl", "-m", "u:nobody:r--", tgt], capture_output=True)
                return None
            probe = _setfacl(["setfacl", "-m", "u:nobody:r--", tgt], capture_output=True)
            if probe.returncode == 0:
                _setfacl(["setfacl", "-b", tgt], capture_output=True)
                os.chmod(tgt, 0o640)
                try:
                    E.write_json_atomic(tgt, {"x": "acl2"}, recheck=add_acl); ok = False
                except OSError:
                    ok = True
                check("1053n G2: ACL changed during staging aborts", ok and json.load(open(tgt)) == {"x": "fine"})


def test_1053m_json_empty():
    """1053m F2: --json "" is validated and refused (2); an omitted --json still disables JSON output."""
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        base = ["--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"]]
        rc, out = run_main(["describe", "--captures", "x", "--json", ""] + base)
        check("1053m F2: --json '' returns status 2 with a message", rc == 2 and out.strip() != "", out)
        src = open(E.__file__).read()
        check("1053m F2: no truthiness gate on a.json remains", "if a.json:" not in src and src.count("if a.json is not None:") == 2)
        rc, out = run_main(["describe", "--captures", "x"] + base)
        check("1053m F2: omitted --json is not refused for its path", "--json" not in out, out)


def test_1053_fix_round():
    # M1: a NEW report is 0644 whatever the umask; an existing report keeps its own mode.
    old_umask = os.umask(0o077)
    try:
        with tempfile.TemporaryDirectory() as d:
            fresh = os.path.join(d, "fresh.json")
            E.write_json_atomic(fresh, {"x": 1})
            check("1053 M1: fresh path publishes at 0644 (umask 077)",
                  stat.S_IMODE(os.stat(fresh).st_mode) == 0o644, oct(os.stat(fresh).st_mode))
            os.chmod(fresh, 0o640)
            E.write_json_atomic(fresh, {"x": 2})
            check("1053 M1: an existing report keeps its mode (0640)",
                  stat.S_IMODE(os.stat(fresh).st_mode) == 0o640)
            check("1053 M1: no staging file left", not [n for n in os.listdir(d) if n.endswith(".tmp")])
    finally:
        os.umask(old_umask)
    # m1: a leaf symlink whose target's parent is missing is refused (it would only fail later, unvalidated).
    with tempfile.TemporaryDirectory() as d:
        link = os.path.join(d, "r.json")
        os.symlink(os.path.join(d, "nope", "x.json"), link)
        p, msg = E.canonical_json_path(link)
        check("1053 m1: symlink resolving into a missing parent refused", p is None and "refusing" in msg, str(msg))
        rc, out = run_main(["describe", "--captures", "/x", "--json", link])
        check("1053 m1: main refuses it with exit 2, nothing created",
              rc == 2 and not os.path.exists(os.path.join(d, "nope")), out[:100])
        os.mkdir(os.path.join(d, "real"))
        os.symlink(os.path.join(d, "real", "x.json"), os.path.join(d, "ok.json"))
        p, msg = E.canonical_json_path(os.path.join(d, "ok.json"))
        check("1053 m1: symlink into an existing directory still allowed",
              msg is None and p == os.path.realpath(os.path.join(d, "real", "x.json")), str(msg))
        os.symlink(os.path.join(d, "afile"), os.path.join(d, "dirfile.json"))
        open(os.path.join(d, "afile"), "w").write("x")
        os.symlink(os.path.join(d, "afile", "y.json"), os.path.join(d, "notdir.json"))
        p, msg = E.canonical_json_path(os.path.join(d, "notdir.json"))
        check("1053 m1: symlink whose parent is a file refused", p is None and "refusing" in msg, str(msg))
    # m2: destination identical (device+inode) to an input read earlier is refused before publication.
    with tempfile.TemporaryDirectory() as d:
        _, _, _, p = make_files(7, d=d)
        saved_reg = register(p)
        try:
            hl = os.path.join(d, "alias.json")
            os.link(p["a"], hl)              # a hard link: a different path, the same inode, same realpath-free
            before = open(p["a"], "rb").read()
            try:
                run_main(["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"],
                          "--json", hl])
                err = None
            except OSError as e:     # a recheck refusal surfaces as OSError, as the other publish refusals do
                err = str(e)
            check("1053 m2: hard link to an input refused, nothing published",
                  err is not None and "same file as an input" in err and open(p["a"], "rb").read() == before
                  and not [n for n in os.listdir(d) if n.endswith(".tmp")], str(err))
            ok_target = os.path.join(d, "o.json")
            rc, out = run_main(["score", "--asym-json", p["a"], "--hybrid-json", p["h"], "--shift-json", p["s"],
                                "--json", ok_target])
            check("1053 m2: an unrelated destination still publishes", rc == 0 and os.path.exists(ok_target), out[-200:])
        finally:
            restore(saved_reg)
        # unit: the recheck compares the identity snapshot taken at read time
        t = os.path.join(d, "t.json")
        open(t, "w").write("{}")
        st = os.stat(t)
        dfd = os.open(d, os.O_RDONLY)
        try:
            chk = E._publish_recheck(type("A", (), {"json": t, "captures": None, "asym_json": "", "hybrid_json": "",
                                                    "shift_json": ""})(), {(st.st_dev, st.st_ino)})
            msg = chk(dfd)
            check("1053 m2: recheck refuses a snapshotted identity", msg and "same file" in msg, str(msg))
        finally:
            os.close(dfd)
    # m3: the setfacl probe cannot raise where setfacl is missing.
    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = ""
    try:
        r = _setfacl(["setfacl", "-m", "u:nobody:r--", "/nonexistent"], capture_output=True)
        check("1053 m3: missing setfacl returns non-zero, no FileNotFoundError", r.returncode != 0)
    finally:
        os.environ["PATH"] = old_path
    # m4 (#1101): where os.getxattr is absent, publishing over an existing report works and acl is bound.
    with tempfile.TemporaryDirectory() as d:
        tgt = os.path.join(d, "r.json")
        E.write_json_atomic(tgt, {"x": 1})
        os.chmod(tgt, 0o640)
        saved = getattr(os, "getxattr", None)
        had = hasattr(os, "getxattr")
        if had:
            del os.getxattr
        try:
            try:
                E.write_json_atomic(tgt, {"x": 2}); ok = True
            except UnboundLocalError:
                ok = False
            check("1053 m4: overwrite works with os.getxattr absent (no UnboundLocalError)",
                  ok and json.load(open(tgt)) == {"x": 2} and stat.S_IMODE(os.stat(tgt).st_mode) == 0o640)
            fd = os.open(os.path.join(d, "stage"), os.O_WRONLY | os.O_CREAT, 0o600)
            dfd = os.open(d, os.O_RDONLY)
            try:
                check("1053 m4: _preserve_access returns None when xattrs are unsupported",
                      E._preserve_access(fd, dfd, "r.json", os.stat(tgt)) is None)
            finally:
                os.close(fd); os.close(dfd)
        finally:
            if had:
                os.getxattr = saved


def main():
    test_1053_fix_round()
    test_1053m_acl_unreadable()
    test_1053n_acl_errors_and_mode_race()
    test_1053m_json_empty()
    test_1053_i_json_destinations()
    test_1009k_acl()
    test_1053_toctou()
    test_1009e_json_guard()
    test_1009b()
    test_1009d_single_read()
    test_1009c()
    test_edges_and_arms()
    test_convexity()
    test_keep_rule()
    test_main_score_counts_only_and_determinism()
    test_refusals()
    test_row_handling()
    test_partial_describe()
    test_partial_describe_main()
    test_partial_rows_real_function_f7()
    test_1009a_rest()
    print("test_score_ensemble_e1_194: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
