#!/usr/bin/env python3
"""Range-location shift, variant B (lambda 0.5, cap 0.5) on cells 91-102 (INS-IMPROVE-189).
Stdlib only. Descriptive: counts first, no verdict word, no keep rule applied (2 cutoff
clusters per horizon, under the 10-cluster bar of benchmarks/loop_bar.py).

Same construction as 187/188: centre = stored QRF q50 (181 arm (a), read per row, no
re-run) + shift, shift = lam x M x sigma_P x sqrt(sessions) x 100 pp capped at
cap x sigma_P x sqrt(sessions) x 100; M = mean location over the last 20 valid bars;
width = the 186 asymmetric Parkinson halves, k = frozen v2 V2_BAND_K. Two arms on the
same 30 rows, each scored once: B (lam 0.5, cap 0.5, this round's arm) and the 188
arm (lam 0.25, cap 0.25), which is also pinned to 188's committed numbers by the test.
Both arms and frozen v2 are in the JSON with every CI. Upper-edge coverage = share of
realised moves not above the upper edge, lower-edge = not below the lower edge.
5000 reps, seed 20261125.
"""
import json
import math
import sys

sys.dont_write_bytecode = True
import os  # noqa: E402
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_range_location_shift_91plus as SH  # noqa: E402
import score_shift_plus_asymmetric_91plus as P8  # noqa: E402

HA, S, ens_mod = SH.HA, SH.S, SH.ens_mod
HORIZONS, f3, share = SH.HORIZONS, SH.f3, SH.share
ARMS = (("lambda_0.25_cap_0.25", 0.25, 0.25), ("lambda_0.5_cap_0.5", 0.5, 0.5))   # 188 arm, B
LOOKBACK = SH.LOOKBACK


def arm_centres(rows, centres, sig, mom, lam, cap):
    out = dict(centres)
    for r in rows:
        key = (r["ticker"], str(r["as_of"])[:10], r["horizon"])
        s, c = sig.get(r["cell"]), centres.get(key)
        if s is None or c is None:
            continue
        out[key] = c + SH.shift_pp(mom.get(r["cell"]), s[0], SH.SESSIONS[r["horizon"]], lam, cap)
    return out


def summarise(res, pairs):
    out = {}
    for h in HORIZONS:
        c, hp = res[h], [p for p in pairs if p["horizon"] == h]
        out[h] = {"n": c["n"], "cutoffs": c["cutoffs"], "tickers": c["tickers"],
                  "rs": c["rs_qrf"], "rs_ci": c["rs_qrf_ci_cutoff"],
                  "cov": c["cov_qrf"], "cov_ci": c["cov_qrf_ci_cutoff"],
                  "upper_cov": P8.side_coverage(hp, "above"), "lower_cov": P8.side_coverage(hp, "below"),
                  "rs_v2": c["rs_v2"], "cov_v2": c["cov_v2"],
                  "upper_cov_v2": P8.side_coverage(hp, "above_v2"),
                  "lower_cov_v2": P8.side_coverage(hp, "below_v2"),
                  "delta": c["delta"], "delta_ci": c["delta_ci_cutoff"]}
    return out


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
    caps = [c for c in SH.A.find_captures(o.captures, o.min_cell)
            if SH.A.cell_number(c) is not None and o.min_cell <= SH.A.cell_number(c) <= o.max_cell]
    rows, gaps, sig = SH.AS.build(caps)
    mom = SH.build_mom(caps)
    ex = ["excluded: %s" % g for g in gaps]
    arms, results = {}, {}
    for name, lam, cap in ARMS:
        pairs, dropped = HA.hybrid_pairs(rows, want, arm_centres(rows, centres, sig, mom, lam, cap), sig)
        arms[name] = pairs
        results[name] = summarise(S.evaluate(pairs, o.reps, o.seed), pairs)
        if name == ARMS[0][0]:
            ex += dropped
    pairs = arms[ARMS[1][0]]
    print("COUNTS (printed before any statistic), cells %d-%d" % (o.min_cell, o.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; exclusions=%d"
          % (len(caps), len(rows), len(pairs), len(want), len(ex)))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the loop bar needs 10 clusters per horizon: not met)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    print("Shift per row (pp), arm B: row, shift, centre (QRF q50 -> B centre)")
    for p in pairs:
        key = (p["ticker"], p["as_of"], p["horizon"])
        print("  %s %s %s: q50 %+.4f B centre %+.4f shift %+.4f" % (*key, centres[key], p["centre"], p["centre"] - centres[key]))
    print("SHIFT + ASYMMETRIC width, k = frozen v2 k %s, lookback %d, %d reps seed %d, "
          "cutoff-clustered bootstrap, DESCRIPTIVE ONLY" % (json.dumps(ens_mod.V2_BAND_K), LOOKBACK, o.reps, o.seed))
    for name, lam, cap in ARMS:
        print("ARM %s%s" % (name, " (variant B)" if lam == 0.5 else " (the 188 arm)"))
        for h in HORIZONS:
            c = results[name][h]
            print("  %s n=%d %d cutoffs %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
            print("    RangeSkill %s CI cutoff [%s, %s]; coverage %s CI cutoff [%s, %s]" % (
                f3(c["rs"]), f3(c["rs_ci"][0]), f3(c["rs_ci"][1]), f3(c["cov"]), f3(c["cov_ci"][0]), f3(c["cov_ci"][1])))
            print("    upper-edge coverage %s, lower-edge coverage %s" % (f3(c["upper_cov"]), f3(c["lower_cov"])))
            print("    frozen v2: RangeSkill %s coverage %s upper %s lower %s; arm minus v2 %s CI cutoff [%s, %s]" % (
                f3(c["rs_v2"]), f3(c["cov_v2"]), f3(c["upper_cov_v2"]), f3(c["lower_cov_v2"]),
                f3(c["delta"]), f3(c["delta_ci"][0]), f3(c["delta_ci"][1])))
    if o.json:
        with open(o.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "lookback": LOOKBACK, "k": ens_mod.V2_BAND_K, "excluded": ex,
                       "arms": {n: {"lambda": l, "cap": c, "results": results[n]} for n, l, c in ARMS},
                       "rows_B": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
