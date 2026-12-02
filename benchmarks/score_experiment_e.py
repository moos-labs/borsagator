#!/usr/bin/env python3
"""Descriptive scorer for experiment E (round 94), control arms.

Follows docs/round94_experiment_e_prereg.md. Reads the quantile files
written by benchmarks/run_experiment_e_quantiles.py
(<q-root>/<cutoff>/<TICKER>/<model>.json) and compares each model band
(range_low_pct, range_high_pct, not centred, not rescaled) with frozen v2
(centre 0, half = k x sigma60 x sqrt(sessions) x RISK_MULT) on the SAME
rows: a row dropped for any model, or for v2, is dropped for all.

Scope: cells 48-90, base date before 2025-10-20. Anything else is refused
and listed. Counts print first. No verdict is produced and no loop-bar
test is applied.

Outputs per model and horizon: mean band width (pp) for the model and v2
and the mean paired difference (model minus v2); coverage counts (rows
inside the band over rows); mean Winkler score (bs.winkler_is, the default
alpha that R.row_is uses for v2) for the model and v2 and the mean paired
difference. Intervals: 95% percentile bootstrap resampling cutoff dates
(every row of a drawn date carried with it), seed 20261125, 5000 reps, for
the width and the Winkler paired differences. With fewer than 2 cutoff
dates the draws are identical, so no interval is computed.

Usage:
  python3 benchmarks/score_experiment_e.py --captures DIR ... --quantiles DIR
      [--models chronos-2 timesfm-2.5] [--reps 5000] [--json OUT]
"""
import argparse
import json
import math
import os
import random
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import replay_band_candidates as R  # noqa: E402
import score_adoption_594 as A  # noqa: E402
import ensemble as ens_mod  # noqa: E402
import backtest_score as bs  # noqa: E402

HORIZONS = A.HORIZONS
MODELS = ("chronos-2", "timesfm-2.5")
MAX_ORIGIN = "2025-10-20"
MIN_CELL, MAX_CELL = 48, 90
CONTEXT = 512


def guard_reason(capture):
    n = A.cell_number(capture)
    if n is None:
        return "no cell number"
    if n < MIN_CELL or n > MAX_CELL:
        return "cell %d outside %d-%d" % (n, MIN_CELL, MAX_CELL)
    b = os.path.basename(os.path.dirname(os.path.normpath(capture)))
    if not b < MAX_ORIGIN:
        return "base date %s is not before %s" % (b, MAX_ORIGIN)
    return None


def scoped_captures(roots):
    """997b b-1: (eligible, refused[(path, reason)], superseded[(path, winner)]). Scope (guard_reason)
    is applied to EVERY candidate capture BEFORE the one-observation-per-(cutoff, ticker) choice, so
    an out-of-scope rerun (e.g. cell 91) that sorts later cannot displace the eligible capture
    (cell 48) of the same cutoff and ticker. A candidate is a directory that A.find_captures accepts
    on its own. Among eligible candidates the rule is A.find_captures' (the lexically latest path
    wins); the losers are listed, not dropped silently. Every refused candidate is listed."""
    cands = set()
    for root in roots:
        for dp, _dn, fn in os.walk(root):
            if ".tmp-" in dp or ".old-" in dp or "manifest.json" not in fn:
                continue
            if A.find_captures([dp], None) == [dp]:
                cands.add(dp)
    refused, best, superseded = [], {}, []
    for dp in sorted(cands):
        why = guard_reason(dp)
        if why:
            refused.append((dp, why))
            continue
        key = (os.path.basename(os.path.dirname(dp)), os.path.basename(dp).upper())
        if key in best:
            superseded.append((best[key], dp))
        best[key] = dp
    return [best[k] for k in sorted(best)], refused, superseded


def row_id(r):
    return "%s %s %s" % (r["ticker"], str(r["as_of"])[:10], r["horizon"])


def load_model(qroot, cutoff, ticker, model):
    path = os.path.join(qroot, cutoff, ticker, model + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def band_reason(qd, horizon):
    """(low, high, None) or (None, None, reason)."""
    if qd is None:
        return None, None, "no quantile file"
    if not isinstance(qd, dict):
        # 997b b-3: a decoded record that is not an object (e.g. []) is an explicit excluded row
        return None, None, "quantile file is not a JSON object"
    cs = qd.get("context_sessions")
    if not isinstance(cs, int) or cs < CONTEXT:
        return None, None, "context under %d" % CONTEXT
    try:
        h = qd["horizons"][horizon]
        lo, hi = h["range_low_pct"], h["range_high_pct"]
    except (KeyError, TypeError):
        return None, None, "no %s band in file" % horizon
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and math.isfinite(v) for v in (lo, hi)):
        return None, None, "non-finite"
    if lo > hi:
        return None, None, "crossed"
    if round(lo, 6) == 0 and round(hi, 6) == 0:
        return None, None, "collapsed"
    return float(lo), float(hi), None


def build(captures, qroot, models):
    """Returns (rows, report) where rows carry v2 and per-model bands for
    the rows that survive every exclusion."""
    allc = A.find_captures(captures, None)
    report = {"refused": [], "gaps": [], "excluded_rows": [],
              "captures_found": len(allc)}
    eligible, refused, superseded = scoped_captures(captures)    # 997b b-1: scope before dedup
    for c, why in refused:
        report["refused"].append("refused: capture %s: %s" % (c, why))
    for loser, winner in superseded:
        report["refused"].append("superseded: capture %s: same cutoff and ticker as the later in-scope %s"
                                 % (loser, winner))
    report["captures_eligible"] = len(eligible)
    base_rows, gaps = R.build_rows(eligible, allc) if eligible else ([], [])
    report["gaps"] = ["note: %s" % g for g in gaps]
    rows = []
    for r in base_rows:
        h = r["horizon"]
        cutoff = str(r["as_of"])[:10]
        reasons = []
        if not r.get("v2_sigma"):
            reasons.append("v2: no sigma")
        bands = {}
        for m in models:
            qd = load_model(qroot, cutoff, r["ticker"].upper(), m)
            lo, hi, why = band_reason(qd, h)
            if why:
                reasons.append("%s: %s" % (m, why))
            else:
                bands[m] = (lo, hi)
        if reasons:
            report["excluded_rows"].append(
                "excluded: row %s: %s (dropped for v2 and every model)"
                % (row_id(r), "; ".join(reasons)))
            continue
        half = R.half_pct(r["v2_sigma"], h, ens_mod.V2_BAND_K[h], r["mult"])
        rows.append({"ticker": r["ticker"], "as_of": r["as_of"],
                     "horizon": h, "real": r["real"],
                     "v2": (-half, half), "bands": bands})
    return rows, report


def _stats(rows, model):
    n = len(rows)
    if not n:
        return None
    w_m = [r["bands"][model][1] - r["bands"][model][0] for r in rows]
    w_v = [r["v2"][1] - r["v2"][0] for r in rows]
    i_m = [bs.winkler_is(r["real"], *r["bands"][model]) for r in rows]
    i_v = [bs.winkler_is(r["real"], *r["v2"]) for r in rows]
    cov_m = sum(1 for r in rows
                if r["bands"][model][0] <= r["real"] <= r["bands"][model][1])
    cov_v = sum(1 for r in rows if r["v2"][0] <= r["real"] <= r["v2"][1])
    mean = lambda x: sum(x) / len(x)
    return {"n": n,
            "width_model": mean(w_m), "width_v2": mean(w_v),
            "width_diff": mean([a - b for a, b in zip(w_m, w_v)]),
            "cov_model": cov_m, "cov_v2": cov_v,
            "winkler_model": mean(i_m), "winkler_v2": mean(i_v),
            "winkler_diff": mean([a - b for a, b in zip(i_m, i_v)]),
            "_w": [a - b for a, b in zip(w_m, w_v)],
            "_i": [a - b for a, b in zip(i_m, i_v)]}


def boot_ci(rows, diffs, reps, seed):
    """95% percentile CI of the mean of `diffs` (aligned with rows),
    resampling cutoff dates. None with fewer than 2 cutoff dates."""
    groups = {}
    for r, d in zip(rows, diffs):
        groups.setdefault(r["as_of"], []).append(d)
    keys = sorted(groups)
    if len(keys) < 2:
        return None
    rng = random.Random(seed)
    draws = []
    for _ in range(reps):
        flat = []
        for _k in keys:
            flat.extend(groups[rng.choice(keys)])
        draws.append(sum(flat) / len(flat))
    lo, hi = A.percentile_ci(draws)
    return [lo, hi]


def evaluate(rows, models, reps, seed):
    res = {}
    for m in models:
        res[m] = {}
        for h in HORIZONS:
            hr = [r for r in rows if r["horizon"] == h]
            s = _stats(hr, m)
            if s is None:
                res[m][h] = None
                continue
            s["width_diff_ci"] = boot_ci(hr, s["_w"], reps, seed)
            s["winkler_diff_ci"] = boot_ci(hr, s["_i"], reps, seed)
            del s["_w"], s["_i"]
            res[m][h] = s
    return res


def count_lines(rows, report):
    L = ["COUNTS (printed before any statistic)",
         "captures found: %d, in scope (cells %d-%d, base before %s): %d, "
         "refused: %d" % (report["captures_found"], MIN_CELL, MAX_CELL,
                          MAX_ORIGIN, report["captures_eligible"],
                          len(report["refused"]))]
    for h in HORIZONS:
        hr = [r for r in rows if r["horizon"] == h]
        L.append("%s: rows=%d cutoff clusters=%d tickers=%d" % (
            h, len(hr), len({r["as_of"] for r in hr}),
            len({r["ticker"] for r in hr})))
    L.append("rows excluded: %d" % len(report["excluded_rows"]))
    return L


def _f(x, nd=3):
    return "n/a" if x is None else ("%.*f" % (nd, x))


def render(res, models):
    L = ["DESCRIPTIVE ONLY. Model band = its own 0.1/0.9 quantiles; v2 = "
         "frozen band; same rows. Differences are model minus v2."]
    for m in models:
        L.append("model %s" % m)
        for h in HORIZONS:
            c = res[m][h]
            if c is None:
                L.append("  %s: no rows" % h)
                continue
            ci_w = c["width_diff_ci"]
            ci_i = c["winkler_diff_ci"]
            L.append("  %s: n=%d" % (h, c["n"]))
            L.append("    mean width pp: model %s, v2 %s, paired diff %s, "
                     "95%% CI %s" % (
                         _f(c["width_model"]), _f(c["width_v2"]),
                         _f(c["width_diff"]),
                         "[%s, %s]" % (_f(ci_w[0]), _f(ci_w[1])) if ci_w
                         else "not computed (under 2 cutoff dates)"))
            L.append("    coverage counts: model %d/%d, v2 %d/%d" % (
                c["cov_model"], c["n"], c["cov_v2"], c["n"]))
            L.append("    mean Winkler: model %s, v2 %s, paired diff %s, "
                     "95%% CI %s" % (
                         _f(c["winkler_model"]), _f(c["winkler_v2"]),
                         _f(c["winkler_diff"]),
                         "[%s, %s]" % (_f(ci_i[0]), _f(ci_i[1])) if ci_i
                         else "not computed (under 2 cutoff dates)"))
    return L


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.
                                 RawDescriptionHelpFormatter)
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--quantiles", required=True)
    ap.add_argument("--models", nargs="+", default=list(MODELS),
                    choices=MODELS)
    ap.add_argument("--reps", type=int, default=A.DEFAULT_REPS)
    ap.add_argument("--seed", type=int, default=A.DEFAULT_SEED)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    rows, report = build(a.captures, a.quantiles, a.models)
    counts = count_lines(rows, report)
    print("\n".join(counts))
    print("\n".join(report["refused"] + report["excluded_rows"]
                    + report["gaps"]))
    res = evaluate(rows, a.models, a.reps, a.seed)
    out = render(res, a.models)
    print("\n".join(out))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "reps": a.reps, "seed": a.seed,
                       "counts": counts, "refused": report["refused"],
                       "excluded_rows": report["excluded_rows"],
                       "results": res}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
