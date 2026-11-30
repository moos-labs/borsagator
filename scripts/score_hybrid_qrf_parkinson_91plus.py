#!/usr/bin/env python3
"""Hybrid QRF-centre + Parkinson width on cells 91-102 (INS-IMPROVE-185). Stdlib only.
Descriptive: counts first, no verdict word, no keep rule (2 cutoff clusters are
under the 10-cluster bar).

Band: centre = the QRF median (q50) of the 181 arm (a); half-width = k x
sigma_park60 x sqrt(sessions) x RISK_MULT, the #767 Parkinson sigma (last 60 valid
pre-cutoff bars, R.sigmas "park60"), k = frozen v2 V2_BAND_K per horizon. Nothing
is fitted or refitted here.
Design choice (mine): the q50 centres are READ from docs/qrf_width_91plus/
score_width_91_102.json arm (a) (the 181 output, per row, "centre"), not re-fitted.
They are the walk-forward QRF predictions of 179/181 (fit on rows with maturity on
or before each cutoff, seed 20261125, 100 trees), so the centre is identical to the
181 arm (a). A row without a stored centre, or with no park60 sigma or v2_sigma,
is listed and not scored.
Scored against frozen v2 (stored v2_sigma, centre 0) on the 179 row set. Refuses
reps other than 5000, a seed other than 20261125, any cell outside 91-102.
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import score_qrf_centre_91plus as S  # noqa: E402

R, A, bs, ens_mod = S.R, S.A, S.bs, S.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
ROWS_JSON = os.path.join(ROOT, "docs", "qrf_score_91plus", "score_cells_91_102.json")
CENTRES_JSON = os.path.join(ROOT, "docs", "qrf_width_91plus", "score_width_91_102.json")


CENTRES_README = os.path.join(ROOT, "docs", "qrf_width_91plus", "README.md")
STALE_CENTRES_NOTE = ("the stored centres (docs/qrf_width_91plus/score_width_91_102.json) are marked STALE in "
                      "docs/qrf_width_91plus/README.md (r21 denominator, not regenerated)")


def centres_stale(readme=CENTRES_README):
    """1006s F6: True when the centres artifact's README carries a STALE heading. An unreadable
    README is reported stale too (provenance unknown), never silently clean."""
    try:
        with open(readme, encoding="utf-8") as f:
            return any(l.startswith("#") and "STALE" in l for l in f)
    except OSError:
        return True


def load_centres(path=CENTRES_JSON):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return {(r["ticker"], r["as_of"], r["horizon"]): r["centre"] for r in d["arms"]["a"]["rows"]}


def hybrid_pairs(rows, want, centres):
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
        sp = (r.get("sig") or {}).get("park60")
        if sp is None:
            dropped.append("excluded row %s: no park60 sigma (under 60 valid bars)" % tag)
            continue
        if not sp:     # 1006d d-4: 60 valid bars whose high-low ranges are all zero: its own reason
            dropped.append("excluded row %s: zero park60 sigma (60 valid bars, every high-low range zero)" % tag)
            continue
        if centres.get(key) is None:
            dropped.append("excluded row %s: no stored QRF centre" % tag)
            continue
        c = centres[key]
        k = ens_mod.V2_BAND_K[h]
        half = R.half_pct(sp, h, k, r["mult"])
        v2h = R.half_pct(r["v2_sigma"], h, k, r["mult"])
        real = r["real"]
        pairs.append({"ticker": r["ticker"], "as_of": a, "horizon": h, "real": real,
                      "centre": c, "half_park": half, "half_v2": v2h,
                      "is_naive": R.row_is(r, r["naive_half"]),
                      "is_v2": R.row_is(r, v2h), "in_v2": abs(real) <= v2h,
                      "is_ch": bs.winkler_is(real, c - half, c + half),
                      "in_ch": abs(real - c) <= half})
    return pairs, dropped


def mean_ratio(pairs, h):
    hp = [p for p in pairs if p["horizon"] == h]
    return sum(p["half_park"] for p in hp) / sum(p["half_v2"] for p in hp) if hp else None


def f3(v):
    return "n/a" if v is None else "%.3f" % v


def split_gaps(gaps):
    """1006c c-3: a \"realised window rebuilt\" gap is a repair (the row is still scored); every other gap is an exclusion (same split as score_asymmetric_band_91plus.split_gaps)."""
    rep = [g for g in gaps if "realised window rebuilt" in g]
    return rep, [g for g in gaps if "realised window rebuilt" not in g]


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
    # min-cell-only dedup let a later cell's rerun win and then be filtered away (6 live failures).
    # 1006o caps_in (2): max_cell is passed, so the dedup runs inside the range; filtering after a
    # min-cell-only dedup let a later cell's rerun win and then be filtered away (6 live failures).
    # 1006o follow-up (Moos): the 1004e pattern - a rejects list collects the incomplete captures
    # find_captures refuses, and the exclusion report lists them.
    rejects = []
    caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell, rejects=rejects)
            if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
    rows, gaps = R.build_rows(caps, caps)
    pairs, dropped = hybrid_pairs(rows, want, centres)
    repairs, excl = split_gaps(gaps)   # 1006c c-3: a rebuilt window is a repair the row survives
    ex = ["excluded: %s" % g for g in rejects] + ["excluded: %s" % g for g in excl] + dropped
    unscored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pairs})
    stale = centres_stale()
    if stale:
        print("STALE INPUT: " + STALE_CENTRES_NOTE)
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; stored centres=%d; exclusions=%d"
          % (len(caps), len(rows), len(pairs), len(want), len(centres), len(ex)))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("REPAIRS (rows still scored, listed separately from exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    res = S.evaluate(pairs, a.reps, a.seed)
    ratio = {h: mean_ratio(pairs, h) for h in HORIZONS}
    print("HYBRID QRF q50 centre + Parkinson-60 width, k = frozen v2 k %s, %d reps seed %d, "
          "cutoff-clustered bootstrap, DESCRIPTIVE ONLY" % (json.dumps(ens_mod.V2_BAND_K), a.reps, a.seed))
    for h in HORIZONS:
        c = res[h]
        print("%s: n=%d, %d cutoffs, %d tickers; mean Parkinson half / mean v2 half %s"
              % (h, c["n"], c["cutoffs"], c["tickers"], f3(ratio[h])))
        print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
            f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
            f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  frozen v2: coverage %s RangeSkill %s" % (f3(c["cov_v2"]), f3(c["rs_v2"])))
        print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
            f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "stale_centres": stale, "k": ens_mod.V2_BAND_K, "excluded": ex, "repaired": [str(g) for g in repairs],
                       "not_scored": [list(u) for u in unscored], "results": res,
                       "mean_half_ratio": ratio, "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
