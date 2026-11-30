#!/usr/bin/env python3
"""Shift + asymmetric width on cells 91-102 (INS-IMPROVE-188). Stdlib only.
Descriptive: counts first, no verdict word, no keep rule applied (2 cutoff clusters
per horizon, under the 10-cluster bar of benchmarks/loop_bar.py).

Band = the 187 variant A construction: centre = stored QRF q50 (181 arm (a), read per
row, no re-run) + range-location shift (lambda 0.25, cap 0.25, lookback 20), width =
the 186 asymmetric Parkinson halves (60-bar window, k = frozen v2 V2_BAND_K, symmetric
fallback under 10 days per side). This IS the 187 variant A band; this script reuses
that code and only reports more: per horizon RangeSkill and coverage each with the
cutoff-clustered 95% CI, plus upper-edge coverage (share of realised moves NOT above the
upper edge) and lower-edge coverage (share NOT below the lower edge) for the arm and
for frozen v2. Scored once on the 30 rows vs frozen v2. 5000 reps, seed 20261125.
"""
import json
import sys

sys.dont_write_bytecode = True
import os  # noqa: E402
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_range_location_shift_91plus as SH  # noqa: E402

HA, S, ens_mod = SH.HA, SH.S, SH.ens_mod
HORIZONS, f3, share = SH.HORIZONS, SH.f3, SH.share


def side_coverage(hp, key):
    """Share of rows NOT beyond that edge: 1 - share(key), None without rows."""
    return None if not hp else 1.0 - share(hp, key)


def main(argv=None):
    a = SH.argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--captures", nargs="+", required=True)
    a.add_argument("--min-cell", type=int, default=S.MIN_CELL)
    a.add_argument("--max-cell", type=int, default=S.MAX_CELL)
    a.add_argument("--reps", type=int, default=SH.REPS)
    a.add_argument("--seed", type=int, default=SH.SEED)
    a.add_argument("--json", default=None)
    o = a.parse_args(argv)
    if not (S.MIN_CELL <= o.min_cell <= o.max_cell <= S.MAX_CELL):
        print("refusing: scoring covers cells %d-%d only" % (S.MIN_CELL, S.MAX_CELL))
        return 2
    if o.reps != SH.REPS or o.seed != SH.SEED:
        print("refusing: --reps %d and --seed %d are registered" % (SH.REPS, SH.SEED))
        return 2
    with open(HA.ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    centres = HA.load_centres()
    stale = HA.HQ.centres_stale_note()   # 1005x F1: computed once after the centres load, as the hybrid scorers do
    caps = [c for c in SH.A.find_captures(o.captures, o.min_cell, o.max_cell)
            if SH.A.cell_number(c) is not None and o.min_cell <= SH.A.cell_number(c) <= o.max_cell]
    rows, gaps, sig = SH.AS.build(caps)
    _nb = []
    mom = SH.build_mom(caps, _nb, rows=rows)   # 1004m: read OHLC only for captures that produced a row
    rows, gaps = SH.drop_no_base(rows, gaps, _nb)
    c1, _ = SH.shifted_centres(rows, centres, sig, mom, SH.LAMBDA)
    pairs, dropped = HA.hybrid_pairs(rows, want, c1, sig)
    repairs, ex = S.gap_report(gaps, dropped)   # 1005i i-3/i-4: a rebuilt window is a repair, not an exclusion
    print("COUNTS (printed before any statistic), cells %d-%d" % (o.min_cell, o.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; exclusions=%d"
          % (len(caps), len(rows), len(pairs), len(want), len(ex)))
    if stale:
        print("STALE INPUT: " + stale)
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the loop bar needs 10 clusters per horizon: not met)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    unscored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pairs})
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    print("REPAIRS (rows kept and scored; not exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    res = S.evaluate(pairs, o.reps, o.seed)
    out = {}
    print("SHIFT (lambda %s cap %s lookback %d) + ASYMMETRIC width, k = frozen v2 k %s, %d reps seed %d, "
          "cutoff-clustered bootstrap, DESCRIPTIVE ONLY" % (SH.LAMBDA, SH.CAP, SH.LOOKBACK,
          json.dumps(ens_mod.V2_BAND_K), o.reps, o.seed))
    for h in HORIZONS:
        c, hp = res[h], [p for p in pairs if p["horizon"] == h]
        up, lo = side_coverage(hp, "above"), side_coverage(hp, "below")
        upv, lov = side_coverage(hp, "above_v2"), side_coverage(hp, "below_v2")
        out[h] = {"n": c["n"], "cutoffs": c["cutoffs"], "tickers": c["tickers"],
                  "rs": c["rs_qrf"], "rs_ci": c["rs_qrf_ci_cutoff"], "cov": c["cov_qrf"],
                  "cov_ci": c["cov_qrf_ci_cutoff"], "upper_cov": up, "lower_cov": lo,
                  "rs_v2": c["rs_v2"], "cov_v2": c["cov_v2"], "upper_cov_v2": upv,
                  "lower_cov_v2": lov, "delta": c["delta"], "delta_ci": c["delta_ci_cutoff"]}
        print("%s: n=%d, %d cutoffs, %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
        print("  arm: RangeSkill %s CI cutoff [%s, %s]" % (f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  arm: coverage %s CI cutoff [%s, %s]" % (f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1])))
        # 1005a-13: an empty horizon has no side shares (None); the complement
        # is computed only when its source exists, so the line prints n/a.
        print("  arm: upper-edge coverage %s (share above the upper edge %s), lower-edge coverage %s (share below %s)"
              % (f3(up), f3(None if up is None else 1 - up), f3(lo), f3(None if lo is None else 1 - lo)))
        print("  frozen v2: RangeSkill %s coverage %s, upper-edge coverage %s, lower-edge coverage %s"
              % (f3(c["rs_v2"]), f3(c["cov_v2"]), f3(upv), f3(lov)))
        print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
    if o.json:
        with open(o.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "stale_centres": stale, "lambda": SH.LAMBDA, "cap": SH.CAP, "lookback": SH.LOOKBACK,
                       "k": ens_mod.V2_BAND_K, "excluded": ex, "repairs": repairs, "not_scored": [list(u) for u in unscored], "results": out, "rows": pairs},
                      fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
