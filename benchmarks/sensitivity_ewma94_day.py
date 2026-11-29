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
import math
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
MIN_TICKERS = 2


def rs(pairs, name="ch"):
    return A.range_skill(pairs, name)


def cov(pairs):
    return sum(p["in_ch"] for p in pairs) / len(pairs) if pairs else None


def boot(pairs, reps, seed, counts=None):
    skill, _ = R._boot(pairs, "as_of", reps, seed)
    # 1025e e-1: R._boot drops only None draws, so NaN or infinite draws (a RangeSkill from
    # overflowing sums) reach the CI and p. They are dropped here BEFORE inference and counted in
    # counts["dropped"] when a dict is given; if none remain the CI and p are unavailable.
    fin = [x for x in skill if math.isfinite(x)]
    if counts is not None:
        counts["dropped"] = counts.get("dropped", 0) + (len(skill) - len(fin))
    skill = fin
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


def _finite_or_none(x):
    return x if (x is not None and math.isfinite(x)) else None


def _scrub(o):
    """(copy of o with every non-finite float replaced by None, count of replacements)."""
    if isinstance(o, float):
        return (o, 0) if math.isfinite(o) else (None, 1)
    if isinstance(o, dict):
        out, n = {}, 0
        for k, v in o.items():
            out[k], m = _scrub(v)
            n += m
        return out, n
    if isinstance(o, (list, tuple)):
        out, n = [], 0
        for v in o:
            x, m = _scrub(v)
            out.append(x)
            n += m
        return out, n
    return o, 0


def split_finite(d):
    """1025d d-2: ({date: sums} usable, sorted list of dates excluded). A date is excluded when either
    of its sums, or their difference (the contribution), is not finite: an overflowing price ratio or
    score gives inf, and inf - inf is NaN, which json.dump would write as a bare NaN literal."""
    ok, bad = {}, []
    for k, v in d.items():
        if math.isfinite(v[0]) and math.isfinite(v[1]) and math.isfinite(v[0] - v[1]):
            ok[k] = v
        else:
            bad.append(k)
    return ok, sorted(bad)


def loo_cutoff(pairs):
    d, _bad = split_finite(dates_effect(pairs))
    out = {}
    for k in d:
        # 1025e e-2: each removal total is summed from the RETAINED dates (math.fsum), never as
        # total - this date: with totals of very different size the subtraction cancels the small
        # dates (1e20 + 2 rounds to 1e20). Cost is quadratic in the number of dates (mine, stated).
        try:
            n = math.fsum(v[0] for kk, v in d.items() if kk != k)
            c = math.fsum(v[1] for kk, v in d.items() if kk != k)
        except OverflowError:       # the retained sums themselves exceed the float range: unavailable
            out[k] = None
            continue
        # n and c are finite here: split_finite admits finite sums only and math.fsum raises
        # OverflowError (caught above) instead of returning inf, so no isfinite check is needed.
        out[k] = (1.0 - c / n) if n > 0 else None
    contrib = {k: v[0] - v[1] for k, v in d.items()}
    return out, contrib, d


def analyse(pairs, reps, seed):
    res = {"n": len(pairs), "cutoffs": len({p["as_of"] for p in pairs}),
           "tickers": len({p["ticker"] for p in pairs})}
    bcounts = {"dropped": 0}
    ci, p = boot(pairs, reps, seed, bcounts)
    res["full"] = {"range_skill": rs(pairs), "v2_range_skill": rs(pairs, "v2"),
                   "coverage": cov(pairs), "ci": ci, "p": p}
    rows = []
    # 1025a (my design choice): a leave-one-ticker-out removal needs at least MIN_TICKERS tickers
    # (one ticker leaves nothing after the removal) and a leave-one-cutoff-out removal needs at
    # least 2 cutoff dates; with one cutoff its removal leaves no rows, so loo_cutoff gives None and
    # the statistic is reported unavailable (None) while the other results are kept.
    tickers = sorted({q["ticker"] for q in pairs})
    for t in (tickers if len(tickers) >= MIN_TICKERS else []):
        rest = [q for q in pairs if q["ticker"] != t]
        ci_t, p_t = boot(rest, reps, seed, bcounts)
        rows.append({"ticker": t, "n_removed": len(pairs) - len(rest),
                     "range_skill": rs(rest), "v2_range_skill": rs(rest, "v2"),
                     "coverage": cov(rest),
                     "ci_lower": ci_t[0] if ci_t else None, "p": p_t})
    res["leave_one_ticker_out"] = rows
    loo, contrib, d = loo_cutoff(pairs)
    vals = [v for v in loo.values() if v is not None]
    ordered = sorted(((k, v) for k, v in loo.items() if v is not None),
                     key=lambda kv: kv[1])
    res["leave_one_cutoff_out"] = {
        "min": min(vals) if vals else None, "max": max(vals) if vals else None,
        "removals_with_range_skill_le_0": sum(1 for v in vals if v <= 0),
        "lowest5": [{"date": k, "range_skill": v, "n_rows": d[k][2]}
                    for k, v in ordered[:5]],
        "highest5": [{"date": k, "range_skill": v, "n_rows": d[k][2]}
                     for k, v in ordered[-5:]]}
    # 1025b b-2: only dates with a positive contribution can be removed (the documented stress analysis)
    by_c = sorted((k for k in contrib if contrib[k] > 0), key=lambda k: -contrib[k])
    total = sum(contrib.values())
    if not math.isfinite(total):
        total = None   # a sum of finite contributions can still overflow: unavailable, not NaN
    _ok, bad_dates = split_finite(dates_effect(pairs))
    res["non_finite_cutoffs_excluded"] = {"count": len(bad_dates), "dates": bad_dates}
    topk = {}
    for label, k in (("5", 5), ("10", 10), ("20", 20),
                     ("5pct", max(1, int(round(0.05 * len(contrib)))))):
        drop = set(by_c[:k])
        rest = [q for q in pairs if q["as_of"] not in drop]
        topk[label] = {"k": k, "range_skill": rs(rest), "n": len(rest),
                       "share_of_total_contribution": _finite_or_none(
                           sum(contrib[x] for x in drop) / total
                           if (total is not None and total != 0) else None)}
    res["top_k_cutoffs_removed"] = topk
    # 1025d d-2: nothing non-finite may reach the --json output. Any remaining NaN or infinite value
    # (for example a RangeSkill computed from overflowing sums) is unavailable (None), and the number
    # of values set to None is reported. Design choice mine: one final pass over the result.
    res["non_finite_bootstrap_draws_dropped"] = bcounts["dropped"]   # 1025e e-1 (key is my choice)
    res, n_bad = _scrub(res)
    res["non_finite_values_unavailable"] = n_bad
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
                    ("[%s, %s]" % (S._f(f["ci"][0]), S._f(f["ci"][1]))
                     if f["ci"] else "n/a"),
                    S._f(f["p"])))
        rows = r["leave_one_ticker_out"]
        rk = [x for x in rows if x["range_skill"] is not None]
        cl = [x["ci_lower"] for x in rows if x["ci_lower"] is not None]
        if not rk:
            L.append("  leave-one-ticker-out (%d removals): n/a (needs at least %d tickers "
                     "with a defined RangeSkill)" % (len(rows), MIN_TICKERS))
        else:
            lo = min(rk, key=lambda x: x["range_skill"])
            hi = max(rk, key=lambda x: x["range_skill"])
            L.append("  leave-one-ticker-out (%d removals): RangeSkill min %s "
                     "(without %s), max %s (without %s); CI lower bound min %s; "
                     "removals with CI lower bound <= 0: %d (CI unavailable: %d)" % (
                         len(rows), S._f(lo["range_skill"]), lo["ticker"],
                         S._f(hi["range_skill"]), hi["ticker"],
                         S._f(min(cl) if cl else None),
                         sum(1 for v in cl if v <= 0), len(rows) - len(cl)))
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
    def _pos(v):
        n = int(v)
        if n <= 0:
            raise argparse.ArgumentTypeError("--reps must be a positive integer (got %s)" % v)
        return n
    ap.add_argument("--reps", type=_pos, default=1000)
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
