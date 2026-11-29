#!/usr/bin/env python3
"""Hybrid Parkinson-log-HAR width on cells 91-102 (INS-IMPROVE-183). Stdlib only.
Descriptive: counts first, no verdict word, no keep rule (2 cutoff clusters are
under the 10-cluster bar).

Reading of the dispatch (mine, stated for review): the log-HAR of #769
(benchmarks/replay_log_har.py) already fits on Parkinson range variance, so it
is reused unchanged (Parkinson rv, lags 1/5/22, floor 5%, 120-obs minimum, Duan
smearing, refit per capture on that capture's own pre-cutoff bars only). The
one change is the k table: frozen v2's ensemble.V2_BAND_K per horizon, not the
k fitted on cells 1-47 in frozen_log_har_r6.json. No k is fitted or refitted
here and nothing is fitted on cells 91-102.
  half = V2_BAND_K[h] x sigma_har_h x sqrt(sessions_h) x RISK_MULT (R.half_pct),
centre 0, scored with the same Winkler scoring against frozen v2 (v2_sigma of the
capture, as in 179-182) on the 179 row set (docs/qrf_score_91plus). A row with no
sigma_har (under 120 obs) is listed. Refuses reps other than 5000, a seed other
than 20261125, any cell outside 91-102.
"""
import argparse
import importlib.util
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
_spec = importlib.util.spec_from_file_location(
    "lhar", os.path.join(ROOT, "benchmarks", "replay_log_har.py"))
L = importlib.util.module_from_spec(_spec)
sys.modules["lhar"] = L
_spec.loader.exec_module(L)


def hybrid_pairs(rows, want):
    """(pairs, dropped lines). k is frozen v2's, per horizon."""
    pairs, dropped = [], []
    for r in rows:
        a, h = str(r["as_of"])[:10], r["horizon"]
        tag = "%s %s %s" % (r["ticker"], a, h)
        if (r["ticker"], a, h) not in want:
            dropped.append("outside the 179 row set: %s" % tag)
            continue
        if not r.get("v2_sigma"):
            dropped.append("excluded row %s: missing or zero v2_sigma" % tag)
            continue
        s = r.get(L.KEY)
        if not s:
            dropped.append("excluded row %s: log-HAR under %d obs" % (tag, L.MIN_OBS))
            continue
        half = R.half_pct(s, h, ens_mod.V2_BAND_K[h], r["mult"])
        v2h = R.half_pct(r["v2_sigma"], h, ens_mod.V2_BAND_K[h], r["mult"])
        pairs.append({"ticker": r["ticker"], "as_of": a, "horizon": h, "real": r["real"],
                      "half_har": half, "half_v2": v2h, "centre": 0.0,
                      "is_naive": R.row_is(r, r["naive_half"]),
                      "is_v2": R.row_is(r, v2h), "in_v2": abs(r["real"]) <= v2h,
                      "is_ch": R.row_is(r, half), "in_ch": abs(r["real"]) <= half})
    return pairs, dropped


def drop_har_duplicates(gaps):
    """1005k k-2: build_rows keeps a row without sigma_har and reports it ("log-HAR under N
    obs"); hybrid_pairs then lists the same row again. The hybrid's per-row line is the one
    kept, so the build's HAR lines are removed before the lists are combined. Every other
    build message (failures, repairs) is kept."""
    return [g for g in gaps if "log-HAR under" not in g]


def mean_ratio(pairs, h):
    hp = [p for p in pairs if p["horizon"] == h]
    if not hp:
        return None
    return sum(p["half_har"] for p in hp) / sum(p["half_v2"] for p in hp)


def f3(v):
    return "n/a" if v is None else "%.3f" % v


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
    rejects = []   # 1005v v-1: incomplete in-range captures, listed with their reason
    caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell, rejects)
            if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
    rows, gaps = L.build_rows(caps, caps)
    pairs, dropped = hybrid_pairs(rows, want)
    repairs, ex = S.gap_report(drop_har_duplicates(gaps), dropped)   # 1005i i-3/i-4: a rebuilt window is a repair, not an exclusion
    ex = ["excluded: %s" % r for r in rejects] + ex   # 1005v v-1: counted and listed with the other exclusions
    unscored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pairs})
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; exclusions=%d"
          % (len(caps), len(rows), len(pairs), len(want), len(ex)))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    print("REPAIRS (rows kept and scored; not exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    res = S.evaluate(pairs, a.reps, a.seed)
    ratio = {h: mean_ratio(pairs, h) for h in HORIZONS}
    print("HYBRID Parkinson-log-HAR width, k = frozen v2 k %s, %d reps seed %d, "
          "cutoff-clustered bootstrap, DESCRIPTIVE ONLY"
          % (json.dumps(ens_mod.V2_BAND_K), a.reps, a.seed))
    for h in HORIZONS:
        c = res[h]
        print("%s: n=%d, %d cutoffs, %d tickers; mean HAR half / mean v2 half %s"
              % (h, c["n"], c["cutoffs"], c["tickers"], f3(ratio[h])))
        print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
            f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
            f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  frozen v2: coverage %s RangeSkill %s" % (f3(c["cov_v2"]), f3(c["rs_v2"])))
        print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
            f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "k": ens_mod.V2_BAND_K, "excluded": ex, "repairs": repairs,
                       "not_scored": [list(u) for u in unscored], "results": res,
                       "mean_half_ratio": ratio, "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
