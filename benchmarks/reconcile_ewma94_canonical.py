#!/usr/bin/env python3
"""INS-IMPROVE-170 part 2 (descriptive, no verdict, stdlib only).
(1) Re-score the screen's post-regime day pairs through the canonical
168 scorer (replay_ewma94_day.score_rows): the screen loop of
screen_band_models.screen_pairs is replayed here only to keep `real` and
the sigmas, then rows go to score_rows with mult 1.0 and naive_half =
screen formula, so the same pairs are scored by the 168 code path.
(2) Small-sample spread: random draws of N cutoff clusters from those
rows, RangeSkill per draw (fixed seed), to show how often an 8-cluster
sample has the opposite sign. Counts first. Seen data only (screen ends
2023-12-28).
Usage: reconcile_ewma94_canonical.py --history DIR [--draws 2000]
       [--clusters 8] [--seed 20261125] [--json OUT]
"""
import argparse
import json
import math
import os
import random
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import replay_ewma94_day as E  # noqa: E402
import screen_band_models as S  # noqa: E402

R, A = E.R, E.A


def screen_rows(history):
    """Day rows in the build_rows shape from the screen's post regime."""
    rows = []
    by_t = S.load(history, [])
    n = R.SESSIONS["day"]
    for t, bars in sorted(by_t.items()):
        bars = [b for b in bars if b[0] <= S.SCREEN_END]
        closes = [b[4] for b in bars]
        i = S.MIN_HIST
        while i + n <= len(bars):
            sig = R.sigmas([b[1:] for b in bars[:i]])
            if S.regime_of(bars, i, n) == "post" and sig.get("s60"):
                real = (closes[i + n - 1] / closes[i - 1] - 1) * 100
                rows.append({"cell": None, "ticker": t, "as_of": bars[i - 1][0],
                             "horizon": "day", "real": real,
                             "naive_half": R.half_pct(sig["s60"], "day", 1.2816),
                             "mult": 1.0, "v2_sigma": sig["s60"], "sig": sig})
            i += S.STEP
    return rows


def skill(pairs):
    return A.range_skill(pairs, "ch")


def draws(pairs, n_clusters, n_draws, seed):
    by = {}
    for p in pairs:
        by.setdefault(p["as_of"], []).append(p)
    keys = sorted(by)
    rng = random.Random(seed)
    out = []
    for _ in range(n_draws):
        pick = rng.sample(keys, n_clusters)
        s = skill([p for k in pick for p in by[k]])
        if s is not None:
            out.append(s)
    return out


def non_finite_fields(res, prefix=""):
    """Names of the numeric fields of a result dict that are NaN or infinite (995c)."""
    bad = []
    for k, v in sorted(res.items()):
        if isinstance(v, dict):
            bad += non_finite_fields(v, prefix + k + ".")
        elif isinstance(v, float) and not math.isfinite(v):
            bad.append(prefix + k)
    return bad


def non_finite_draws(ds):
    return any(not math.isfinite(x) for x in ds)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--history", required=True)
    ap.add_argument("--draws", type=int, default=2000)
    ap.add_argument("--clusters", type=int, default=8)
    ap.add_argument("--seed", type=int, default=A.DEFAULT_SEED)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    # 995a: sampling preconditions, checked before any sampling
    if a.draws < 1 or a.clusters < 1:
        print("refusing: --draws and --clusters must each be at least 1 (got draws %d, clusters %d)"
              % (a.draws, a.clusters))
        return 2
    rows = screen_rows(a.history)
    pairs, excluded, other = E.score_rows(rows)
    c = E.counts(pairs)
    fx = lambda v: "n/a" if v is None else "%.4f" % v
    print("COUNTS\n  canonical-scored screen post day rows %d, clusters %d, "
          "tickers %d, excluded %d" % (c["rows"], c["clusters"], c["tickers"], len(excluded)))
    if c["clusters"] < a.clusters:
        print("insufficient data: %d cutoff clusters available, %d requested per draw; "
              "no draws taken" % (c["clusters"], a.clusters))
        return 3
    ds = draws(pairs, a.clusters, a.draws, a.seed)
    neg = sum(1 for x in ds if x < 0)
    res = {"counts": c, "excluded": len(excluded), "rs_ch": skill(pairs),
           "rs_v2": A.range_skill(pairs, "v2"), "draw_clusters": a.clusters,
           "draws": len(ds), "draws_negative": neg,
           "draw_min": min(ds) if ds else None, "draw_max": max(ds) if ds else None,
           "seed": a.seed}
    # 995c: a non-finite statistic (e.g. an overflowed ratio) is refused with the field names,
    # never printed as measured and never written to the JSON report
    bad = non_finite_fields(res) + (["draws"] if non_finite_draws(ds) else [])
    if bad:
        print("refusing: non-finite statistic(s) %s; no report written" % ", ".join(bad))
        return 4
    print("  RS_ch %s  RS_v2 %s" % (fx(res["rs_ch"]), fx(res["rs_v2"])))
    print("SMALL-SAMPLE SPREAD (%d clusters per draw, %d draws, seed %d)"
          % (a.clusters, len(ds), a.seed))
    if not ds:
        print("  no draw had a defined RangeSkill (%d draws requested)" % a.draws)
    else:
        print("  draws with RS_ch < 0: %d of %d  min %.4f  max %.4f"
              % (neg, len(ds), res["draw_min"], res["draw_max"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
