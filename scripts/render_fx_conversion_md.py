"""Renders evaluation/fx_conversion_run.md from evaluation/fx_conversion_run.json (INS-IMPROVE-158,
990l l-2). Numbers only. Stdlib only. Usage: render_fx_conversion_md.py RUN.json OUT.md
Counts are derived from the JSON, so the .md cannot drift from the scorer output."""
import json
import os
import sys

CAVEATS = (
    "Caveats: Friday sessions are thin in the hold-out data (Yahoo dates many Friday bars as Sunday; the "
    "registered session rule merges Sunday into Monday), so Friday cells are mostly abstentions that carry counts (train_n_under_30 or training_mean_not_above_cost). Month-start "
    "and month-of-year buckets are counts only or abstain (training rows under 30). The triangular residual "
    "is a close-timing difference between separately quoted series, not a tradable gain. Per-cell numbers: "
    "evaluation/fx_conversion_run.json.")


def render(j):
    cells = j["cells"]
    scored = {k: v for k, v in cells.items() if "conservative_edge_pct" in v}
    counts_only = [k for k, v in cells.items() if v.get("counts_only")]
    reasons = {}
    for v in cells.values():
        if "abstain" in v and not v.get("counts_only"):      # A5: a cell with counts is counted once, as counts only
            reasons[v["abstain"]] = reasons.get(v["abstain"], 0) + 1
    n_abs = sum(reasons.values())
    cost = j["cost_rt_pct"]
    grid = ["%g" % g for g in j["grid_pct"]]
    # 990n n-1: per-grid totals come from per-grid eligibility (cells carrying a grid result), not from `scored`;
    # a cell that abstains at the default cost can still pass a lower grid value. A cell is counted once per
    # grid value, either as passing or as abstaining, never both.
    gridded = {k: v for k, v in cells.items() if "lower_gt_grid" in v}
    by_grid = ", ".join("%s: %d" % (g, sum(1 for v in gridded.values() if v["lower_gt_grid"][g])) for g in grid)
    grid_abs = ", ".join("%s: %d" % (g, sum(1 for v in gridded.values() if g in v["grid_abstentions"])) for g in grid)
    L = ["# Conversion-profit scoring on the FX hold-out (INS-IMPROVE-158)", "",
         "Numbers only. Rule: evaluation/pre_registration_fx_metals.md section 12 (written before scoring). "
         "Hold-out %s to last matured session (asof %s). %d reps, seed %d. Costs are unverified working "
         "assumptions: majors %g%% and EGP %g%% round trip; section 6 grid %s also shown. Section 6 gate: a "
         "cell or grid value acts only when |training mean| exceeds the cost, otherwise it abstains (counted)."
         % (j["holdout_start"], j["asof"], j["reps"], j["seed"], cost["major"], cost["egp"], "/".join(grid)), ""]
    why = ", ".join("%s %d" % (r, c) for r, c in sorted(reasons.items()))
    if j.get("stale"):
        L.append("> STALE (INS-FIX-990ad): %s" % j["stale"]["reason"])
        L.append("")
    L.append("Cells: %d total, %d scored (n>=30 and >=10 clusters), %d counts only, %d abstain (%s)."
             % (len(cells), len(scored), len(counts_only), n_abs, why))
    L.append("Scored cells with conservative edge > registered cost: %d. By grid value: %s."
             % (sum(1 for v in scored.values() if v["lower_gt_cost"]), by_grid))
    L.append("Grid-eligible cells where the grid value abstains (|training mean| not above it): %s." % grid_abs)
    L += ["", "## Highest conservative edges (%, gain after direction fitted on training; cost in last column)", "",
          "| cell | n | clusters | training mean | mean gain | conservative edge | cost |", "|---|---|---|---|---|---|---|"]
    top = sorted(scored.items(), key=lambda kv: (-kv[1]["conservative_edge_pct"], kv[0]))[:8]
    for k, v in top:
        L.append("| %s | %d | %d | %.3f | %.3f | %.3f | %.2f |" % (
            k.replace("|", "\\|"), v["n"], v["clusters"], v["train_mean_pct"], v["mean_gain_pct"],
            v["conservative_edge_pct"], v["cost_rt_pct"]))
    L += ["", "## Triangular cycles (identity residual, hold-out, direction fitted on training)", "",
          "| direct leg | n | clusters | training mean % | mean residual gain % | conservative edge % | cycle cost % |",
          "|---|---|---|---|---|---|---|"]
    for k, v in sorted(j["triangles"].items()):
        if "conservative_edge_pct" in v:
            L.append("| %s | %d | %d | %.4f | %.4f | %.4f | %.3f |" % (
                k, v["n"], v["clusters"], v["train_mean_pct"], v["mean_residual_gain_pct"],
                v["conservative_edge_pct"], v["cycle_cost_pct"]))
        else:
            L.append("| %s | %d | %d | %s | abstain: %s | | %s |" % (
                k, v["n"], v["clusters"], "%.4f" % v["train_mean_pct"] if "train_mean_pct" in v else "",
                v.get("abstain", "counts only"), "%.3f" % v["cycle_cost_pct"] if "cycle_cost_pct" in v else ""))
    return "\n".join(L + ["", CAVEATS, ""])


def main(argv):
    with open(argv[1]) as f:
        j = json.load(f)
    text = render(j)                                   # F7: render fully, then replace atomically
    tmp = "%s.tmp-%d" % (argv[2], os.getpid())
    try:
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, argv[2])
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
