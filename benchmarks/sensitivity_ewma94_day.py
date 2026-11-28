#!/usr/bin/env python3
"""Leave-one-out sensitivity of the ewma94 day reading on the long-history
screen pairs (INS-IMPROVE-167 a). DESCRIPTIVE ONLY, no verdict.

Uses benchmarks/screen_band_models.py unchanged (same pairs, same
exclusion rule, regimes scored separately). For each regime, horizon day,
model ewma94:
  full       RangeSkill (1 - mean IS(model) / mean IS(naive)), v2's value on
             the same pairs, coverage, and the cutoff-clustered bootstrap
             CI and one-sided p (H0 RangeSkill <= 0) as in the screen;
  leave-one-ticker-out   one row per ticker: n removed, RangeSkill, v2
             RangeSkill, coverage, and the bootstrap CI lower bound and p;
  leave-one-cutoff-out   RangeSkill with each single cutoff date removed
             (all its rows): min, max, the dates with the largest changes,
             and the number of removals with RangeSkill <= 0;
  top-k cutoffs removed  RangeSkill after removing the k cutoff dates with
             the largest positive contribution (k = 5, 10, 20 and 5% of
             dates), a stress read, not a recommended filter.
Contribution of a cutoff date = its share of the IS(naive) - IS(model)
sum (positive helps the model).
Bootstrap: seed A.DEFAULT_SEED, --reps (default 1000) cutoff-clustered.
Usage: python3 benchmarks/sensitivity_ewma94_day.py --history DIR --json OUT
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import screen_band_models as S  # noqa: E402
import replay_band_candidates as R  # noqa: E402
import score_adoption_594 as A  # noqa: E402

MODEL, HORIZON = "ewma94", "day"


def rs(pairs, name="ch"):
    return A.range_skill(pairs, name)


def cov(pairs):
    return sum(p["in_ch"] for p in pairs) / len(pairs) if pairs else None


def boot(pairs, reps, seed):
    skill, _ = R._boot(pairs, "as_of", reps, seed)
    if not skill:
        return None, None
    lo, hi = A.percentile_ci(skill)
    p = (sum(1 for x in skill if x <= 0) + 1.0) / (len(skill) + 1.0)
    return [lo, hi], p


def dates_effect(pairs):
    """{date: (is_naive_sum, is_ch_sum, n)}."""
    d = {}
    for p in pairs:
        a = d.setdefault(p["as_of"], [0.0, 0.0, 0])
        a[0] += p["is_naive"]; a[1] += p["is_ch"]; a[2] += 1
    return d


def loo_cutoff(pairs):
    d = dates_effect(pairs)
    tn = sum(v[0] for v in d.values())
    tc = sum(v[1] for v in d.values())
    out = {}
    for k, v in d.items():
        n, c = tn - v[0], tc - v[1]
        out[k] = (1.0 - c / n) if n > 0 else None
    contrib = {k: v[0] - v[1] for k, v in d.items()}
    return out, contrib, d


def analyse(pairs, reps, seed):
    res = {"n": len(pairs), "cutoffs": len({p["as_of"] for p in pairs}),
           "tickers": len({p["ticker"] for p in pairs})}
    ci, p = boot(pairs, reps, seed)
    res["full"] = {"range_skill": rs(pairs), "v2_range_skill": rs(pairs, "v2"),
                   "coverage": cov(pairs), "ci": ci, "p": p}
    rows = []
    for t in sorted({q["ticker"] for q in pairs}):
        rest = [q for q in pairs if q["ticker"] != t]
        ci_t, p_t = boot(rest, reps, seed)
        rows.append({"ticker": t, "n_removed": len(pairs) - len(rest),
                     "range_skill": rs(rest), "v2_range_skill": rs(rest, "v2"),
                     "coverage": cov(rest),
                     "ci_lower": ci_t[0] if ci_t else None, "p": p_t})
    res["leave_one_ticker_out"] = rows
    loo, contrib, d = loo_cutoff(pairs)
    vals = [v for v in loo.values() if v is not None]
    ordered = sorted(loo.items(), key=lambda kv: kv[1])
    res["leave_one_cutoff_out"] = {
        "min": min(vals), "max": max(vals),
        "removals_with_range_skill_le_0": sum(1 for v in vals if v <= 0),
        "lowest5": [{"date": k, "range_skill": v, "n_rows": d[k][2]}
                    for k, v in ordered[:5]],
        "highest5": [{"date": k, "range_skill": v, "n_rows": d[k][2]}
                     for k, v in ordered[-5:]]}
    by_c = sorted(contrib, key=lambda k: -contrib[k])
    total = sum(contrib.values())
    topk = {}
    for label, k in (("5", 5), ("10", 10), ("20", 20),
                     ("5pct", max(1, int(round(0.05 * len(by_c)))))):
        drop = set(by_c[:k])
        rest = [q for q in pairs if q["as_of"] not in drop]
        topk[label] = {"k": k, "range_skill": rs(rest), "n": len(rest),
                       "share_of_total_contribution": (
                           sum(contrib[x] for x in drop) / total
                           if total else None)}
    res["top_k_cutoffs_removed"] = topk
    return res


def render(out):
    L = []
    for rg in ("post", "pre"):
        r = out[rg]
        f = r["full"]
        L.append("regime %s, %s %s: raw n=%d, %d cutoff clusters, %d tickers"
                 % (rg, MODEL, HORIZON, r["n"], r["cutoffs"], r["tickers"]))
        L.append("  full: RangeSkill %s (v2 %s), coverage %s, CI %s, p %s"
                 % (S._f(f["range_skill"]), S._f(f["v2_range_skill"]),
                    S._f(f["coverage"]),
                    "[%s, %s]" % (S._f(f["ci"][0]), S._f(f["ci"][1])),
                    S._f(f["p"])))
        rows = r["leave_one_ticker_out"]
        lo = min(rows, key=lambda x: x["range_skill"])
        hi = max(rows, key=lambda x: x["range_skill"])
        L.append("  leave-one-ticker-out (%d removals): RangeSkill min %s "
                 "(without %s), max %s (without %s); CI lower bound min %s; "
                 "removals with CI lower bound <= 0: %d" % (
                     len(rows), S._f(lo["range_skill"]), lo["ticker"],
                     S._f(hi["range_skill"]), hi["ticker"],
                     S._f(min(x["ci_lower"] for x in rows)),
                     sum(1 for x in rows if x["ci_lower"] <= 0)))
        c = r["leave_one_cutoff_out"]
        L.append("  leave-one-cutoff-out: RangeSkill min %s, max %s; "
                 "removals with RangeSkill <= 0: %d" % (
                     S._f(c["min"]), S._f(c["max"]),
                     c["removals_with_range_skill_le_0"]))
        for k, v in r["top_k_cutoffs_removed"].items():
            L.append("  top-%s cutoffs removed (k=%d): RangeSkill %s, "
                     "share of total contribution %s" % (
                         k, v["k"], S._f(v["range_skill"]),
                         S._f(v["share_of_total_contribution"])))
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.
                                 RawDescriptionHelpFormatter)
    ap.add_argument("--history", required=True)
    ap.add_argument("--reps", type=int, default=1000)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    by_t = S.load(a.history, [])
    allp = S.screen_pairs(by_t)[MODEL]
    out = {}
    for rg in ("post", "pre"):
        pairs = [p for p in allp if p["horizon"] == HORIZON
                 and p["regime"] == rg]
        out[rg] = analyse(pairs, a.reps, A.DEFAULT_SEED)
        print("COUNTS %s: raw n=%d, cutoff clusters=%d, tickers=%d"
              % (rg, out[rg]["n"], out[rg]["cutoffs"], out[rg]["tickers"]))
    print(render(out))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "model": MODEL,
                       "horizon": HORIZON, "reps": a.reps, "results": out},
                      fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
