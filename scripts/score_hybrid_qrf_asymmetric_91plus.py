#!/usr/bin/env python3
"""Hybrid QRF-centre + asymmetric Parkinson width on cells 91-102 (INS-IMPROVE-186).
Stdlib only. Descriptive: counts first, no verdict word, no keep rule (2 cutoff
clusters are under the 10-cluster bar).

Band: centre c = the QRF median (q50) of the 181 arm (a), READ per row from
docs/qrf_width_91plus/score_width_91_102.json (no QRF re-run, as in 185); upper edge
c + k x sigma_up x sqrt(sessions) x RISK_MULT, lower edge c - k x sigma_down x ...;
sigma_up / sigma_down and the fewer-than-10-days symmetric fallback are those of
scripts/score_asymmetric_band_91plus.py (184: 60-bar window, up-day = close above the
previous valid close, unchanged-close days on neither side). k = frozen v2 V2_BAND_K,
nothing fitted. Scored against frozen v2 (stored v2_sigma, centre 0) on the 179 row
set. Also reported: share of realised moves above the upper edge and below the lower
edge, for the arm and for frozen v2. Refuses reps other than 5000, a seed other than
20261125, any cell outside 91-102.
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_asymmetric_band_91plus as AS  # noqa: E402
import score_hybrid_qrf_parkinson_91plus as HQ  # noqa: E402

S, R, A, bs, ens_mod = AS.S, AS.R, AS.A, AS.bs, AS.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
ROWS_JSON, load_centres = HQ.ROWS_JSON, HQ.load_centres
f3, share = AS.f3, AS.share


def hybrid_pairs(rows, want, centres, sig):
    pairs, dropped = [], []
    for r in rows:
        a, h = str(r["as_of"])[:10], r["horizon"]
        key = (r["ticker"], a, h)
        tag = "%s %s %s" % key
        if key not in want:
            dropped.append("outside the 179 row set: %s" % tag)
            continue
        if not r.get("v2_sigma"):
            dropped.append("excluded row %s: missing or zero v2_sigma" % tag)
            continue
        s = sig.get(AS.row_key(r))
        if s is None:
            dropped.append("excluded row %s: under %d valid bars" % (tag, AS.WINDOW))
            continue
        if centres.get(key) is None:
            dropped.append("excluded row %s: no stored QRF centre" % tag)
            continue
        c, k = centres[key], ens_mod.V2_BAND_K[h]
        up = R.half_pct(s[1], h, k, r["mult"])
        dn = R.half_pct(s[2], h, k, r["mult"])
        v2h = R.half_pct(r["v2_sigma"], h, k, r["mult"])
        real = r["real"]
        pairs.append({"ticker": r["ticker"], "as_of": a, "horizon": h, "real": real,
                      "centre": c, "half_up": up, "half_down": dn, "half_v2": v2h,
                      "n_up": s[3], "n_down": s[4], "fallback": s[5],
                      "is_naive": R.row_is(r, r["naive_half"]),
                      "is_v2": R.row_is(r, v2h), "in_v2": abs(real) <= v2h,
                      "is_ch": bs.winkler_is(real, c - dn, c + up),
                      "in_ch": c - dn <= real <= c + up,
                      "above": real > c + up, "below": real < c - dn,
                      "above_v2": real > v2h, "below_v2": real < -v2h})
    return pairs, dropped


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--min-cell", type=int, default=S.MIN_CELL)
    ap.add_argument("--max-cell", type=int, default=S.MAX_CELL)
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if not (S.MIN_CELL <= a.min_cell <= a.max_cell <= S.MAX_CELL):
        print("refusing: scoring covers cells %d-%d only" % (S.MIN_CELL, S.MAX_CELL))
        return 2
    if a.reps != REPS or a.seed != SEED:
        print("refusing: --reps %d and --seed %d are registered" % (REPS, SEED))
        return 2
    with open(ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    centres = load_centres()
    # 1006o caps_in (2): max_cell is passed, so the dedup runs inside the range; filtering after a
    # min-cell-only dedup let a later cell's rerun win and then be filtered away.
    # 1006o caps_in (2): max_cell is passed, so the dedup runs inside the range; filtering after a
    # min-cell-only dedup let a later cell's rerun win and then be filtered away.
    # 1006o follow-up (Moos): the 1004e pattern - a rejects list collects the incomplete captures
    # find_captures refuses, and the exclusion report lists them.
    rejects = []
    caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell, rejects=rejects)
            if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
    rows, gaps, sig = AS.build(caps)
    pairs, dropped = hybrid_pairs(rows, want, centres, sig)
    repairs, excl = AS.split_gaps(gaps)   # 1006c c-2: a rebuilt window is a repair the row survives
    ex = ["excluded: %s" % g for g in rejects] + ["excluded: %s" % g for g in excl] + dropped
    unscored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pairs})
    stale = HQ.centres_stale()
    if stale:
        print("STALE INPUT: " + HQ.STALE_CENTRES_NOTE)
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; stored centres=%d; exclusions=%d"
          % (len(caps), len(rows), len(pairs), len(want), len(centres), len(ex)))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("SIDE DAYS per row (day-horizon rows): up down fallback legs")
    for p in pairs:
        if p["horizon"] == "day":
            print("  %s %s: up %d down %d fallback %s" % (p["ticker"], p["as_of"], p["n_up"],
                                                           p["n_down"], p["fallback"] or "none"))
    print("REPAIRS (rows still scored, listed separately from exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    res = S.evaluate(pairs, a.reps, a.seed)
    print("HYBRID QRF q50 centre + asymmetric Parkinson width, k = frozen v2 k %s, %d reps seed %d, "
          "cutoff-clustered bootstrap, DESCRIPTIVE ONLY" % (json.dumps(ens_mod.V2_BAND_K), a.reps, a.seed))
    for h in HORIZONS:
        c, hp = res[h], [p for p in pairs if p["horizon"] == h]
        c["above"], c["below"] = share(hp, "above"), share(hp, "below")
        c["above_v2"], c["below_v2"] = share(hp, "above_v2"), share(hp, "below_v2")
        print("%s: n=%d, %d cutoffs, %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
        print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
            f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
            f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  arm: above upper edge %s, below lower edge %s" % (f3(c["above"]), f3(c["below"])))
        print("  frozen v2: coverage %s RangeSkill %s, above %s below %s" % (
            f3(c["cov_v2"]), f3(c["rs_v2"]), f3(c["above_v2"]), f3(c["below_v2"])))
        print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
            f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "stale_centres": stale, "k": ens_mod.V2_BAND_K, "excluded": ex, "repaired": [str(g) for g in repairs],
                       "not_scored": [list(u) for u in unscored], "results": res,
                       "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
