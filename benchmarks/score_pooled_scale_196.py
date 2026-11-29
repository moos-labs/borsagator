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
