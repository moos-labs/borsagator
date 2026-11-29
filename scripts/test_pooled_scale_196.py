#!/usr/bin/env python3
"""Tests for benchmarks/score_pooled_scale_196.py (INS-IMPROVE-196 implementation), written BEFORE the
scorer exists. Fixed synthetic rows only; no repo data, no hold-out cell is read. stdlib only."""
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
sys.path.insert(0, HERE)
import score_pooled_scale_196 as P  # noqa: E402
import replay_band_candidates as R  # noqa: E402

PASSED = FAILED = 0


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL: %s %s" % (name, detail))


def rows(n_each, real=0.0, sigma=0.01, mult=1.0, cell=5):
    out = []
    for h in ("day", "week", "month"):
        for i in range(n_each):
            out.append({"cell": cell, "ticker": "T%d" % i, "as_of": "2024-01-%02d" % (1 + i % 28),
                        "horizon": h, "real": real, "v2_sigma": sigma, "mult": mult})
    return out


def test_constants():
    check("grid is 0.50..2.50 step 0.01 (201 values)", len(P.GRID) == 201 and P.GRID[0] == 0.5 and abs(P.GRID[-1] - 2.5) < 1e-9)
    check("gate is 100 pooled rows", P.MIN_FIT_ROWS == 100)
    check("bootstrap reps and seed are frozen", P.REPS == 5000 and P.SEED == 20261125)
    check("fit cells are 1..47", P.FIT_CELLS == (1, 47))


def test_fit_range_refusal():
    for bad in ([48], [1, 48], [0], [91]):
        try:
            P.check_fit_cells(bad); ok = False
        except ValueError:
            ok = True
        check("fit refuses cells %s" % bad, ok)
    P.check_fit_cells([1, 20, 47])
    check("cells 1..47 are accepted", True)


def test_fit_edge_and_gate():
    small = P.fit_pooled(rows(10))                      # 30 rows
    check("under 100 rows: no fit, counts only", small["s"] is None and small["rows"] == 30 and "fewer than 100" in small["reason"], str(small))
    f = P.fit_pooled(rows(40))                          # 120 rows, real 0: the narrowest band always wins
    check("120 rows are fitted", f["rows"] == 120 and f["s"] is not None, str(f))
    check("a fit at the grid edge is reported as an edge, not extended", f["s"] == 0.5 and f["edge"] is True, str(f))


def test_objective_and_tie_rule():
    rs = rows(40)
    obj = P.pooled_objective(rs, 1.0)
    exp = sum(R.bs.winkler_is(r["real"], -R.half_pct(r["v2_sigma"], r["horizon"], 1.0, r["mult"]),
                              R.half_pct(r["v2_sigma"], r["horizon"], 1.0, r["mult"])) for r in rs) / len(rs)
    check("pooled objective is the mean Winkler score of all pooled rows", abs(obj - exp) < 1e-12, "%r %r" % (obj, exp))
    # ties go to the SMALLER s: sigma 0 is excluded, so build an objective that is flat via a tiny grid
    f = P.fit_pooled(rs, grid=[1.0, 1.0, 2.0])
    check("a repeated grid value cannot displace the incumbent (strict improvement needed)", f["s"] == 1.0 or f["s"] < 1.0 + 1e-12, str(f))


def test_gate_boundary_and_flat_ties():
    r99 = rows(33)[:99]
    r100 = rows(34)[:100]
    check("99 rows: counts only", P.fit_pooled(r99)["s"] is None)
    check("exactly 100 rows: fitted", P.fit_pooled(r100)["s"] is not None)
    # a flat objective: 80 rows with real 0 (cost 2h) and 20 rows with real 10 (cost 10*10-8h): 2*80 = 8*20
    flat = [dict(rows(1)[0], ticker="A%d" % i, real=0.0, horizon="day") for i in range(80)] + \
           [dict(rows(1)[0], ticker="B%d" % i, real=10.0, horizon="day") for i in range(20)]
    o = [P.pooled_objective(flat, s_) for s_ in (0.5, 1.0, 2.0)]
    check("the flat fixture really is flat", max(o) - min(o) < 1e-9, str(o))
    f = P.fit_pooled(flat, grid=[0.5, 1.0, 2.0])
    check("tie: the SMALLER s wins", f["s"] == 0.5, str(f["s"]))


def test_per_horizon_scores_and_degradation():
    rs = rows(40)
    f = P.fit_pooled(rs)
    ph = f["per_horizon"]
    check("per-horizon block has day, week, month with row counts", sorted(ph) == ["day", "month", "week"] and all(ph[h]["rows"] == 40 for h in ph), str(ph))
    ok = all(abs(ph[h]["diff"] - (ph[h]["p_is"] - ph[h]["v2_is"])) < 1e-12 for h in ph)
    check("diff is P minus frozen v2 for each horizon", ok)
    check("each horizon states worse / equal / better against v2",
          all(ph[h]["status"] == ("worse" if ph[h]["diff"] > 0 else "better" if ph[h]["diff"] < 0 else "equal") for h in ph))
    v2 = sum(R.bs.winkler_is(0.0, -R.half_pct(0.01, "day", R.ens_mod.V2_BAND_K["day"], 1.0),
                             R.half_pct(0.01, "day", R.ens_mod.V2_BAND_K["day"], 1.0)) for _ in range(40)) / 40
    check("the v2 reference per horizon uses V2_BAND_K", abs(ph["day"]["v2_is"] - v2) < 1e-12, "%r %r" % (ph["day"]["v2_is"], v2))


def test_exclusions_listed():
    rs = rows(40)
    rs.append(dict(rs[0], v2_sigma=None, ticker="NOSIG"))
    rs.append(dict(rs[0], v2_sigma=0.0, ticker="ZERO"))
    rs.append(dict(rs[0], real=float("nan"), ticker="NANREAL"))
    f = P.fit_pooled(rs)
    ex = f["excluded"]
    check("rows without a positive sigma or a finite realised move are excluded and listed individually",
          f["rows"] == 120 and len(ex) == 3 and all(("NOSIG" in e or "ZERO" in e or "NANREAL" in e) for e in ex), str(ex))


def test_freeze_artifact():
    fit = P.fit_pooled(rows(40, real=0.5))
    fit["_rows"] = rows(40, real=0.5)
    art = P.freeze_artifact(fit, [1, 2], "abc")
    check("frozen artefact carries s, per-horizon rows, grid, cells, seed, reps and the source commit",
          art["s"] == fit["s"] and art["rows_per_horizon"] == {"day": 40, "week": 40, "month": 40} and art["grid"] == [0.5, 2.5, 201]
          and art["cells_used"] == [1, 2] and art["seed"] == 20261125 and art["reps"] == 5000 and art["source_commit"] == "abc"
          and art["rows"] == 120 and art["gate_min_rows"] == 100, str(art))
    import json
    check("the artefact serialises as strict JSON", json.dumps(art, allow_nan=False) is not None)
    small = P.fit_pooled(rows(10))
    small["_rows"] = []
    check("a gated fit freezes no s", P.freeze_artifact(small, [], "abc")["s"] is None)


def test_score_pairs_and_describe():
    rs = rows(3, real=0.0, sigma=0.01)
    for r in rs:
        r["naive_half"] = 2.0
    rs[0]["v2_sigma"] = None
    pairs, dropped = P.score_pairs(rs, 1.0)
    check("a row without v2_sigma is dropped from every arm and listed", len(pairs) == 8 and len(dropped) == 1 and dropped[0][3] == "no positive v2_sigma", str(dropped))
    check("zero realised move is covered by all arms", all(p["in_p"] and p["in_v2"] and p["in_p1"] for p in pairs))
    d = P.describe(pairs)
    check("describe counts rows and clusters per horizon", d["day"]["rows"] == 2 and d["week"]["rows"] == 3 and d["day"]["cutoff_clusters"] == 2, str(d["day"]))
    nh = rows(1, real=0.0, sigma=0.01)
    nh[0]["naive_half"] = None
    nh[1]["naive_half"] = 2.0
    pp, dd = P.score_pairs(nh[:2], 1.0)
    check("a row without a naive half is dropped with its reason", len(pp) == 1 and len(dd) == 1 and dd[0][3] == "no positive naive half", str(dd))
    edge = rows(1, real=R.half_pct(0.01, "day", 1.0, 1.0), sigma=0.01)[:1]
    edge[0]["naive_half"] = 2.0
    pe, _ = P.score_pairs(edge, 1.0)
    check("a realised move exactly on the band edge is covered", pe[0]["in_p"] and pe[0]["in_p1"], str(pe))
    try:
        P.describe(pairs, reps=100)
        ok = False
    except ValueError:
        ok = True
    check("describe refuses other reps", ok)
    try:
        P.describe(pairs, seed=1)
        ok = False
    except ValueError:
        ok = True
    check("describe refuses another seed", ok)


def test_1032a():
    import tempfile, json
    # a-1: empty / blank source commit refused before anything is loaded or written
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "o.json")
        for sc in ("", "   "):
            try:
                P.main_fit(["--captures", d, "--out", out, "--source-commit", sc])
                msg = None
            except SystemExit as e:
                msg = str(e.code)
            check("1032a a-1: blank source commit %r refused, nothing written" % sc, msg and "source-commit" in msg and not os.path.exists(out), str(msg))
        try:
            P.main_fit(["--captures", d, "--out", out])
            msg = None
        except SystemExit as e:
            msg = e.code
        check("1032a a-1: omitting --source-commit is an argument error", msg == 2, str(msg))
        # a-2: an in-range capture with ensemble.json but no realised.json is recorded in capture_gaps (fit) and gaps (score)
        cap = os.path.join(d, "runs", "x-cell5", "2024-01-02", "AAA")
        os.makedirs(os.path.join(cap, "digest"))
        open(os.path.join(cap, "manifest.json"), "w").write("{}")
        open(os.path.join(cap, "digest", "ensemble.json"), "w").write("{}")
        try:
            P.main_fit(["--captures", os.path.join(d, "runs"), "--out", out, "--source-commit", "abc"])
        except BaseException:
            pass
        if os.path.exists(out):
            art = json.load(open(out))
            check("1032a a-2: fit records the incomplete capture", any("incomplete capture" in g and "realised.json" in g for g in art["capture_gaps"]), str(art["capture_gaps"]))
        else:
            check("1032a a-2: fit wrote an artefact for the incomplete-capture fixture", False)
        # a-4: edge fit refused before captures are touched
        fz = os.path.join(d, "fz.json")
        for edge in (True, None):
            json.dump({"s": 1.5, "edge": edge, "fit_cells": [1, 47]}, open(fz, "w"))
            try:
                P.main_score(["--captures", d, "--frozen", fz, "--out", os.path.join(d, "s.json")])
                msg = None
            except SystemExit as e:
                msg = str(e.code)
            check("1032a a-4: frozen edge=%r refused" % edge, msg and "edge" in msg, str(msg))
        # a-2 score: incomplete capture appears in _meta.gaps
        json.dump({"s": 1.01, "edge": False, "fit_cells": [1, 47], "source_commit": "abc"}, open(fz, "w"))
        cap2 = os.path.join(d, "runs2", "x-cell50", "2024-02-02", "BBB")
        os.makedirs(os.path.join(cap2, "digest"))
        open(os.path.join(cap2, "manifest.json"), "w").write("{}")
        open(os.path.join(cap2, "digest", "ensemble.json"), "w").write("{}")
        so = os.path.join(d, "s.json")
        try:
            P.main_score(["--captures", os.path.join(d, "runs2"), "--frozen", fz, "--out", so])
        except BaseException:
            pass
        if os.path.exists(so):
            check("1032a a-2: score records the incomplete capture in _meta.gaps", any("incomplete capture" in g for g in json.load(open(so))["_meta"]["gaps"]))
        else:
            check("1032a a-2: score wrote an output for the incomplete-capture fixture", False)
    # a-3 / b-3: all three arms rounded to two decimals before interval score and coverage
    r = {"cell": 5, "ticker": "A", "as_of": "2024-01-02", "horizon": "day", "mult": 1.0, "naive_half": 2.0,
         "v2_sigma": 0.01405, "real": 1.4195}
    pr, _ = P.score_pairs([r], 1.01)
    check("1032a b-3: P raw half 1.41905 is published as 1.42 so 1.4195 is covered", pr[0]["in_p"] is True, str(pr))
    hv = R.half_pct(0.01405, "day", R.ens_mod.V2_BAND_K["day"], 1.0)
    r2 = dict(r, v2_sigma=1.4191 / (R.ens_mod.V2_BAND_K["day"] * 100.0))
    r2["real"] = 1.4195
    pv, _ = P.score_pairs([r2], 1.01)
    check("1032a a-3: v2 raw half 1.4191 is published as 1.42 so 1.4195 is covered (unrounded: a miss)", pv[0]["in_v2"] is True, str(pv))
    r3 = dict(r, v2_sigma=1.4249 / 100.0, real=1.4245)
    p3, _ = P.score_pairs([r3], 1.0)
    check("1032a b-3: P1 raw half 1.4249 is published as 1.42 so 1.4245 is a miss (the band narrows)", p3[0]["in_p1"] is False, str(p3))
    check("1032a a-3/b-3: interval scores use the rounded half on all arms",
          abs(p3[0]["is_p1"] - R.row_is(r3, 1.42)) < 1e-12 and abs(pv[0]["is_v2"] - R.row_is(r2, 1.42)) < 1e-12 and abs(pr[0]["is_p"] - R.row_is(r, 1.42)) < 1e-12, str((p3, pv, pr)))
    # b-1
    check("1032a b-1: both --frozen forms select scoring; no option keeps fit mode",
          P.is_score_mode(["--frozen", "x.json"]) and P.is_score_mode(["--captures", "c", "--frozen=x.json"]) and not P.is_score_mode(["--captures", "c", "--out", "o"])
          and not P.is_score_mode(["--frozenx", "a"]))
    # b-2: point difference
    rs = []
    for i in range(12):
        for h in ("day",):
            rs.append({"cell": 50, "ticker": "T%d" % i, "as_of": "2024-02-%02d" % (1 + i), "horizon": h, "mult": 1.0, "naive_half": 2.0,
                       "v2_sigma": 0.01, "real": 0.4 * (i % 4)})
    pp, _ = P.score_pairs(rs, 1.2)
    import score_adoption_594 as A
    dsc = P.describe(pp)["day"]
    exp = A.range_skill(pp, "p") - A.range_skill(pp, "v2")
    check("1032a b-2: skill_p_minus_v2 is the point difference of the two skills", dsc["skill_p_minus_v2"] is not None and abs(dsc["skill_p_minus_v2"] - exp) < 1e-12, str(dsc["skill_p_minus_v2"]))
    check("1032a b-2: undefined skill gives None (no rows)", P.describe([])["day"]["skill_p_minus_v2"] is None)


def main():
    for t in (test_1032a, test_constants, test_fit_range_refusal, test_fit_edge_and_gate, test_objective_and_tie_rule, test_gate_boundary_and_flat_ties,
              test_per_horizon_scores_and_degradation, test_exclusions_listed, test_freeze_artifact, test_score_pairs_and_describe):
        t()
    print("test_pooled_scale_196: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
