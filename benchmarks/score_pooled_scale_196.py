#!/usr/bin/env python3
"""INS-IMPROVE-196 (pooled horizon-bucket scale): fit step. stdlib only.

Design: docs/pooled_horizon_scale_196_design.md. One scalar s replaces the three v2 per-horizon k:
half_h = s x sigma60 x sqrt(sessions_h) x RISK_MULT (centre 0). Fit by minimising the POOLED mean
Winkler interval score (bs.winkler_is, alpha 0.2, via replay_band_candidates.half_pct) over the
fit rows of cells 1-47 on the grid 0.50..2.50 step 0.01; ties go to the smaller s (strict improvement
by more than 1e-12 replaces the incumbent); a fit at the grid edge is reported, not extended; fewer
than 100 pooled rows gives counts only. Per-horizon interval scores of the fitted s and of frozen v2
(V2_BAND_K) on the same rows are reported beside the pooled objective, with P minus v2 and a
worse/equal/better statement. This module never loads a capture or a hold-out cell: callers pass rows.
"""
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import replay_band_candidates as R  # noqa: E402

GRID = [round(0.5 + 0.01 * i, 2) for i in range(201)]
MIN_FIT_ROWS = 100
REPS = 5000
SEED = 20261125
FIT_CELLS = (1, 47)
HORIZONS = ("day", "week", "month")


def check_fit_cells(cells):
    """Refuse any cell outside the fit range 1-47."""
    bad = sorted(c for c in cells if c is None or c < FIT_CELLS[0] or c > FIT_CELLS[1])
    if bad:
        raise ValueError("fit cells must be %d-%d, refused: %s" % (FIT_CELLS[0], FIT_CELLS[1], bad))


def _is(row, k):
    half = R.half_pct(row["v2_sigma"], row["horizon"], k, row["mult"])
    return R.bs.winkler_is(row["real"], -half, half)


def pooled_objective(rows, s):
    """Mean Winkler interval score over all pooled rows at scale s."""
    return sum(_is(r, s) for r in rows) / len(rows)


def _usable(r):
    sg, real = r.get("v2_sigma"), r.get("real")
    if not (isinstance(sg, (int, float)) and math.isfinite(sg) and sg > 0):
        return "no positive v2_sigma"
    if not (isinstance(real, (int, float)) and math.isfinite(real)):
        return "no finite realised move"
    return None


def fit_pooled(rows, grid=None):
    grid = GRID if grid is None else grid
    use, excluded = [], []
    for r in rows:
        why = _usable(r)
        if why:
            excluded.append("excluded: %s %s %s: %s" % (r.get("ticker"), r.get("as_of"), r.get("horizon"), why))
        else:
            use.append(r)
    out = {"rows": len(use), "excluded": excluded, "s": None, "edge": None,
           "objective": None, "per_horizon": None, "grid": [grid[0], grid[-1], len(grid)]}
    if len(use) < MIN_FIT_ROWS:
        out["reason"] = "fewer than %d pooled fit rows (%d): counts only" % (MIN_FIT_ROWS, len(use))
        return out
    best, best_s = None, None
    for s in grid:
        o = pooled_objective(use, s)
        if best is None or o < best - 1e-12:
            best, best_s = o, s
    out["s"], out["objective"] = best_s, best
    out["edge"] = best_s == min(grid) or best_s == max(grid)
    ph = {}
    for h in HORIZONS:
        g = [r for r in use if r["horizon"] == h]
        if not g:
            continue
        p = sum(_is(r, best_s) for r in g) / len(g)
        v = sum(_is(r, R.ens_mod.V2_BAND_K[h]) for r in g) / len(g)
        d = p - v
        ph[h] = {"rows": len(g), "p_is": p, "v2_is": v, "diff": d,
                 "status": "worse" if d > 0 else "better" if d < 0 else "equal"}
    out["per_horizon"] = ph
    return out


def freeze_artifact(fit, cells, source_commit):
    """The frozen-s artefact (design section 2): s, the per-horizon fit row counts, the grid, the
    objective, the cells used, the seed and the commit of the fit-rows source."""
    counts = {h: sum(1 for r in fit.get("_rows", []) if r["horizon"] == h) for h in HORIZONS}
    return {"s": fit["s"], "edge": fit["edge"], "objective": fit["objective"], "rows": fit["rows"],
            "rows_per_horizon": counts, "grid": fit["grid"], "gate_min_rows": MIN_FIT_ROWS,
            "cells_used": cells, "seed": SEED, "reps": REPS, "fit_cells": list(FIT_CELLS),
            "per_horizon": fit["per_horizon"], "excluded_rows": fit["excluded"],
            "source_commit": source_commit, "reason": fit.get("reason")}


def main_fit(argv=None):
    import argparse, json, subprocess
    import score_adoption_594 as A
    ap = argparse.ArgumentParser(description="196 fit: cells 1-47 only")
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--source-commit", required=True)
    a = ap.parse_args(argv)
    if not a.source_commit.strip():        # 1032a a-1: provenance is refused before any row is loaded or artifact written
        raise SystemExit("refused: --source-commit must be a non-empty commit of the fit-rows source")
    rejects = []
    caps = A.find_captures(a.captures, min_cell=FIT_CELLS[0], max_cell=FIT_CELLS[1], rejects=rejects)
    unnumbered = [c for c in caps if A.cell_number(c) is None]     # unnumbered captures never enter the fit; listed
    caps = [c for c in caps if A.cell_number(c) is not None]
    rows, gaps = R.build_rows(caps, caps)
    gaps = list(gaps) + ["unnumbered capture not used: %s" % c for c in unnumbered] + list(rejects)   # 1032a a-2
    check_fit_cells({r.get("cell") for r in rows})
    fit = fit_pooled(rows)
    fit["_rows"] = [r for r in rows if _usable(r) is None]
    art = freeze_artifact(fit, sorted({r["cell"] for r in fit["_rows"]}), a.source_commit)
    art["capture_gaps"] = list(gaps)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(art, fh, indent=1, allow_nan=False)
    print("fit rows %d (per horizon %s), s=%s edge=%s objective=%s, cells %d, excluded %d, gaps %d" % (
        art["rows"], art["rows_per_horizon"], art["s"], art["edge"], art["objective"], len(art["cells_used"]), len(art["excluded_rows"]), len(gaps)))
    return 0



SCORE_CELLS = (48, 90)   # descriptive window; cells 91+ are never loaded here


def score_pairs(rows, s):
    """Pairs for P at frozen s, P at s=1.00 and frozen v2, on identical rows (rows failing _usable or
    without a naive half are returned separately with the reason, dropped from every arm)."""
    import replay_band_candidates as RB
    pairs, dropped = [], []
    for r in rows:
        why = _usable(r)
        if why is None and not (isinstance(r.get("naive_half"), (int, float)) and r["naive_half"] > 0):
            why = "no positive naive half"
        if why:
            dropped.append((r.get("ticker"), r.get("as_of"), r.get("horizon"), why))
            continue
        h = r["horizon"]
        # 1032a a-3/b-3: every arm is scored at the published two-decimal endpoint (centre 0, so the half-width is rounded)
        v2 = round(R.half_pct(r["v2_sigma"], h, R.ens_mod.V2_BAND_K[h], r["mult"]), 2)
        p = round(R.half_pct(r["v2_sigma"], h, s, r["mult"]), 2)
        p1 = round(R.half_pct(r["v2_sigma"], h, 1.0, r["mult"]), 2)
        pairs.append({"ticker": r["ticker"], "as_of": r["as_of"], "horizon": h, "cell": r["cell"],
                      "is_naive": RB.row_is(r, r["naive_half"]), "is_v2": RB.row_is(r, v2),
                      "is_p": RB.row_is(r, p), "is_p1": RB.row_is(r, p1),
                      "in_v2": abs(r["real"]) <= v2, "in_p": abs(r["real"]) <= p, "in_p1": abs(r["real"]) <= p1})
    return pairs, dropped


def _mean(pairs, k):
    return sum(p[k] for p in pairs) / len(pairs) if pairs else None


def describe(pairs, reps=REPS, seed=SEED):
    import random
    import score_adoption_594 as A
    if reps != REPS or seed != SEED:
        raise ValueError("reps and seed are frozen at %d / %d" % (REPS, SEED))
    out = {}
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        groups = {}
        for p in hp:
            groups.setdefault(p["as_of"], []).append(p)
        keys = sorted(groups)
        rng = random.Random(seed)
        d_is, d_sk, sk_p, cov_p = [], [], [], []
        for _ in range(reps if keys else 0):
            draw = []
            for _ in keys:
                draw.extend(groups[rng.choice(keys)])
            a, b = A.range_skill(draw, "p"), A.range_skill(draw, "v2")
            if a is None or b is None:
                continue
            sk_p.append(a)
            d_sk.append(a - b)
            cov_p.append(sum(p["in_p"] for p in draw) / len(draw))
            d_is.append(_mean(draw, "is_p") - _mean(draw, "is_v2"))
        ci = lambda d: list(A.percentile_ci(d))
        out[h] = {"rows": len(hp), "cutoff_clusters": len(keys),
                  "is_p": _mean(hp, "is_p"), "is_p1": _mean(hp, "is_p1"), "is_v2": _mean(hp, "is_v2"),
                  "is_p_minus_v2": (_mean(hp, "is_p") - _mean(hp, "is_v2")) if hp else None,
                  "is_p_minus_v2_ci": ci(d_is),
                  "skill_p": A.range_skill(hp, "p"), "skill_p1": A.range_skill(hp, "p1"), "skill_v2": A.range_skill(hp, "v2"),
                  "skill_p_ci": ci(sk_p), "skill_p_minus_v2_ci": ci(d_sk),
                  "skill_p_minus_v2": (None if A.range_skill(hp, "p") is None or A.range_skill(hp, "v2") is None
                                       else A.range_skill(hp, "p") - A.range_skill(hp, "v2")),
                  "coverage_p": _mean([dict(x=1.0 * p["in_p"]) for p in hp], "x"), "coverage_p_ci": ci(cov_p),
                  "coverage_v2": _mean([dict(x=1.0 * p["in_v2"]) for p in hp], "x"),
                  "coverage_p1": _mean([dict(x=1.0 * p["in_p1"]) for p in hp], "x"), "boot_draws": len(sk_p)}
    return out


def main_score(argv=None):
    import argparse, json
    import score_adoption_594 as A
    ap = argparse.ArgumentParser(description="196 descriptive score, cells 48-90 only")
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--frozen", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    fz = json.load(open(a.frozen, encoding="utf-8"))
    if fz.get("s") is None or fz.get("fit_cells") != list(FIT_CELLS):
        raise SystemExit("refused: no frozen s on cells 1-47")
    if fz.get("edge") is not False:      # 1032a a-4: an edge fit (or an artifact without the flag) is counts-only, never described
        raise SystemExit("refused: frozen fit is an edge fit (edge=%r); counts only, no descriptive scoring" % (fz.get("edge"),))
    rejects = []
    caps = [c for c in A.find_captures(a.captures, min_cell=SCORE_CELLS[0], max_cell=SCORE_CELLS[1], rejects=rejects) if A.cell_number(c) is not None]
    rows, gaps = R.build_rows(caps, caps)
    gaps = list(gaps) + list(rejects)      # 1032a a-2
    cells = sorted({r["cell"] for r in rows})
    if cells and (cells[0] < SCORE_CELLS[0] or cells[-1] > SCORE_CELLS[1]):
        raise SystemExit("refused: score cells outside 48-90: %s" % cells)
    pairs, dropped = score_pairs(rows, fz["s"])
    res = describe(pairs)
    res["_meta"] = {"s": fz["s"], "cells": cells, "n_cells": len(cells), "pairs": len(pairs),
                    "dropped": [list(d) for d in dropped], "gaps": list(gaps), "frozen_source_commit": fz.get("source_commit")}
    json.dump(res, open(a.out, "w"), indent=1, allow_nan=False)
    print(json.dumps({h: {k: v for k, v in res[h].items()} for h in HORIZONS}, indent=1))
    print("cells", len(cells), min(cells or [0]), max(cells or [0]), "pairs", len(pairs), "dropped", len(dropped), "gaps", len(gaps))
    return 0


def is_score_mode(argv):
    """1032a b-1: score mode when --frozen is given in either form, '--frozen PATH' or '--frozen=PATH'."""
    return any(x == "--frozen" or x.startswith("--frozen=") for x in argv)


if __name__ == "__main__":
    sys.exit(main_score() if is_score_mode(sys.argv[1:]) else main_fit())
