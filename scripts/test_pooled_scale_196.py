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


def main():
    for t in (test_constants, test_fit_range_refusal, test_fit_edge_and_gate, test_objective_and_tie_rule, test_gate_boundary_and_flat_ties,
              test_per_horizon_scores_and_degradation, test_exclusions_listed, test_freeze_artifact, test_score_pairs_and_describe):
        t()
    print("test_pooled_scale_196: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
