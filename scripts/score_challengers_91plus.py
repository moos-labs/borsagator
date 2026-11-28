#!/usr/bin/env python3
"""Merged challengers scored ONCE on cells 91-102 (INS-IMPROVE-180).
Stdlib only. Descriptive: counts first, no verdict word, no keep rule applied.

No scorer is rebuilt. Each challenger's own merged build_rows / score_rows (the
code its `score` mode runs, with its frozen file where it has one) produces the
per-row pairs on cells >= 91 from the full capture set (history from earlier
cells where the scorer needs it). This driver only (1) keeps the rows that are
in docs/challengers_91plus/rows_179.json, the 30 (ticker, cutoff, horizon) rows
the 179 scoring used (NVDA dropped, 179's exclusions), so every challenger and
frozen v2 are compared on the same rows, and (2) computes RangeSkill vs v2 with
a cutoff-clustered bootstrap, the same draws logic as scripts/
score_qrf_centre_91plus.py (179). RangeSkill is 1 - mean Winkler IS / mean naive IS.
Rows a challenger cannot score are listed per challenger. Refuses a seed other
than 20261125 or reps other than 5000. Cells below 91 are never scored.

Usage: score_challengers_91plus.py --captures DIR --only NAME --json OUT
NAME in vol_adaptive, centre_drift, parkinson_width, log_har, aci_conformal, garch_fhs
"""
import argparse
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
sys.path.insert(0, HERE)
import replay_band_candidates as R  # noqa: E402
import score_adoption_594 as A  # noqa: E402

MIN_CELL = 91
SEED = 20261125
REPS = 5000
HORIZONS = ("day", "week", "month")
ROWS_FILE = os.path.join(ROOT, "docs", "challengers_91plus", "rows_179.json")


def load_pairs(name, allc, caps):
    if name == "vol_adaptive":
        import replay_vol_adaptive as M
        with open(os.path.join(ROOT, "benchmarks", "frozen_vol_adaptive_r3.json")) as f:
            fz = json.load(f)["frozen"]
        rows, gaps = M.build_rows(caps, allc)
        return M.score_rows(rows, fz), gaps
    if name == "centre_drift":
        import replay_centre_drift as M
        rows, gaps = M.build_rows(caps, allc)
        return M.score_rows(rows), gaps
    if name == "parkinson_width":
        import replay_parkinson_width as M
        rows, gaps = R.build_rows(caps, allc)
        return M.score_rows(rows), gaps
    if name == "log_har":
        import replay_log_har as M
        with open(os.path.join(ROOT, "benchmarks", "frozen_log_har_r6.json")) as f:
            fz = json.load(f)["frozen"]
        M.RV["mode"] = fz["spec"].get("rv", "park")
        rows, gaps = M.build_rows(caps, allc)
        return M.score_rows(rows, fz), gaps
    if name == "aci_conformal":
        import replay_aci_conformal as M
        rows, gaps = R.build_rows(allc, allc)
        return M.score_rows(rows, lambda r: r["cell"] is not None
                            and r["cell"] >= MIN_CELL), gaps
    if name == "garch_fhs":
        import replay_garch_fhs as M
        rows, gaps = M.build_rows(caps, allc)
        return M.score_rows(rows), gaps
    raise SystemExit("unknown challenger " + name)


def keep_rows(pairs, want):
    """Pairs whose (ticker, as_of, horizon) is in the 179 row set."""
    return [p for p in pairs if (p["ticker"], p["as_of"], p["horizon"]) in want]


def boot(pairs, reps, seed):
    groups = {}
    for p in pairs:
        groups.setdefault(p["as_of"], []).append(p)
    keys = sorted(groups)
    rng = random.Random(seed)
    sk, cov, dl = [], [], []
    for _ in range(reps if keys else 0):
        draw = []
        for _ in keys:
            draw.extend(groups[rng.choice(keys)])
        cov.append(sum(p["in_ch"] for p in draw) / len(draw))
        a, b = A.range_skill(draw, "ch"), A.range_skill(draw, "v2")
        if a is None or b is None:
            continue
        sk.append(a)
        dl.append(a - b)
    return sk, cov, dl


def evaluate(pairs, reps, seed):
    res = {}
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        n = len(hp)
        sk, cov, dl = boot(hp, reps, seed)
        a, b = A.range_skill(hp, "ch"), A.range_skill(hp, "v2")
        res[h] = {
            "n": n, "cutoffs": len({p["as_of"] for p in hp}),
            "tickers": len({p["ticker"] for p in hp}),
            "cov_ch": sum(p["in_ch"] for p in hp) / n if n else None,
            "cov_v2": sum(p["in_v2"] for p in hp) / n if n else None,
            "cov_ch_ci_cutoff": list(A.percentile_ci(cov)),
            "rs_ch": a, "rs_v2": b,
            "rs_ch_ci_cutoff": list(A.percentile_ci(sk)),
            "delta": (a - b) if a is not None and b is not None else None,
            "delta_ci_cutoff": list(A.percentile_ci(dl)),
            "boot_draws_with_skill": len(sk)}
    return res


def f3(v):
    return "n/a" if v is None else "%.4f" % v


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--only", required=True)
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    if a.reps != REPS or a.seed != SEED:
        print("refusing: reps must be %d and seed %d" % (REPS, SEED))
        return 2
    with open(ROWS_FILE) as f:
        want = {tuple(r) for r in json.load(f)["rows"]}
    allc = [c for c in A.find_captures(a.captures, None)
            if A.cell_number(c) is not None]
    caps = [c for c in A.find_captures(a.captures, MIN_CELL)
            if A.cell_number(c) is not None]
    pairs, gaps = load_pairs(a.only, allc, caps)
    got = {(p["ticker"], p["as_of"], p["horizon"]) for p in pairs}
    # the scorer's own rows that are not in the 179 set are dropped, listed by count
    kept = keep_rows(pairs, want)
    extra = sorted({p["ticker"] for p in pairs} - {p["ticker"] for p in kept})
    unscored = sorted(want - got)
    res = evaluate(kept, a.reps, a.seed)
    print("%s: scorer produced %d rows on cells >= %d; %d in the 179 set (tickers wholly outside it: %s); %d of the 179 rows not scored by it"
          % (a.only, len(pairs), MIN_CELL, len(kept), ",".join(extra) or "none", len(unscored)))
    for h in HORIZONS:
        c = res[h]
        print("  %s: n=%d, %d cutoffs, %d tickers | RangeSkill ch %s v2 %s delta %s CI cutoff [%s, %s] | coverage ch %s CI [%s, %s] v2 %s"
              % (h, c["n"], c["cutoffs"], c["tickers"], f3(c["rs_ch"]), f3(c["rs_v2"]),
                 f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1]),
                 f3(c["cov_ch"]), f3(c["cov_ch_ci_cutoff"][0]), f3(c["cov_ch_ci_cutoff"][1]),
                 f3(c["cov_v2"])))
    for u in unscored:
        print("  not scored: %s %s %s" % u)
    out = {"challenger": a.only, "descriptive": True, "reps": a.reps, "seed": a.seed,
           "scorer_rows_total": len(pairs), "rows_in_179_set": len(kept),
           "tickers_outside_179_set": extra, "not_scored": [list(u) for u in unscored], "scorer_gaps": [str(g) for g in gaps],
           "results": res}
    with open(a.json, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
