#!/usr/bin/env python3
"""D1 day-k calibration (INS-IMPROVE-190). Stdlib only. Descriptive: counts first,
no verdict word, no keep rule applied (2 cutoff clusters, under the 10-cluster bar).

Arm D1: centre 0, day band = m_day x (frozen v2 day k) x asymmetric Parkinson halves
(the 184/186 construction in score_asymmetric_band_91plus: 60-bar window, up/down side
sigmas, symmetric fallback under 10 days per side). One free parameter m_day.
Fit (mode fit): cells 1-47 ONLY, pooled over day rows, objective = mean Winkler interval
score, grid 0.80-1.60 step 0.05, ties go to the m_day closest to 1 (then the smaller).
Score (mode score): cells 91-102 ONLY, once, needs --m-file written by a fit run, vs
frozen v2 on the same day rows; the 179-row set of the 188 scorer is the row filter.
Week and month are not part of D1 (only day moves): they are not scored here.
Refuses reps other than 5000, a seed other than 20261125, a fit outside cells 1-47 and a
score outside cells 91-102. Cells 48-90 are never loaded.
"""
import argparse
import json
import math
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import score_asymmetric_band_91plus as AS  # noqa: E402

S, R, A, bs, ens_mod = AS.S, AS.R, AS.A, AS.bs, AS.ens_mod
FIT_CELLS = (1, 47)
SCORE_CELLS = (S.MIN_CELL, S.MAX_CELL)
GRID = [round(0.80 + 0.05 * i, 2) for i in range(17)]     # 0.80 .. 1.60
SEED, REPS = S.SEED, S.REPS
DAY = "day"


def day_halves(s, k, mult, m):
    """(half_up, half_down) in pp for one capture's side sigmas s (side_sigmas tuple)."""
    return (R.half_pct(s[1], DAY, k * m, mult), R.half_pct(s[2], DAY, k * m, mult))


NONFINITE = "missing or non-finite realised move"


def finite_real(r):
    """1006m m-4: the realised move is a finite number (float() accepts "Infinity" and "NaN", and json
    accepts bare Infinity/NaN, so an inf or nan move could reach the rows). Not a bool or a string."""
    v = r.get("real")
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def fit_rows(rows, sig):
    """Day rows usable for the fit: (real, sigma tuple, mult, k) plus the excluded lines."""
    out, ex = [], []
    k = ens_mod.V2_BAND_K[DAY]
    for r in rows:
        if r["horizon"] != DAY:
            continue
        tag = "%s %s day" % (r["ticker"], str(r["as_of"])[:10])
        if not finite_real(r):      # 1006m m-4: before any use of the move
            ex.append("excluded row %s: %s" % (tag, NONFINITE))
            continue
        s = sig.get(AS.row_key(r))     # 1006d d-1: per capture identity, not the cell number
        if s is None:
            ex.append("excluded row %s: under %d valid bars" % (tag, AS.WINDOW))
            continue
        out.append({"real": r["real"], "s": s, "mult": r["mult"], "k": k, "tag": tag})
    return out, ex


def mean_is(rows, m):
    tot = 0.0
    for r in rows:
        up, dn = day_halves(r["s"], r["k"], r["mult"], m)
        tot += bs.winkler_is(r["real"], -dn, up)
    return tot / len(rows)


def fit_m(rows):
    """-> (m_day, {m: mean IS}). Ties (1e-12) go to the m closest to 1, then the smaller m.
    None when there are no rows."""
    if not rows:
        return None, {}
    table = {m: mean_is(rows, m) for m in GRID}
    best = min(table.values())
    tied = [m for m in GRID if table[m] <= best + 1e-12]
    return min(tied, key=lambda m: (round(abs(m - 1.0), 9), m)), table


OUTSIDE = "outside the 179 row set: "


def score_pairs(rows, want, sig, m):
    pairs, dropped = [], []
    k = ens_mod.V2_BAND_K[DAY]
    for r in rows:
        if r["horizon"] != DAY:
            continue
        a = str(r["as_of"])[:10]
        tag = "%s %s day" % (r["ticker"], a)
        if (r["ticker"], a, DAY) not in want:
            dropped.append(OUTSIDE + tag)
            continue
        if not finite_real(r):      # 1006m m-4: the same check as the fit rows
            dropped.append("excluded row %s: %s" % (tag, NONFINITE))
            continue
        if not r.get("v2_sigma"):
            dropped.append("excluded row %s: missing or zero v2_sigma" % tag)
            continue
        s = sig.get(AS.row_key(r))     # 1006d d-1: per capture identity, not the cell number
        if s is None:
            dropped.append("excluded row %s: under %d valid bars" % (tag, AS.WINDOW))
            continue
        up, dn = day_halves(s, k, r["mult"], m)
        v2h = R.half_pct(r["v2_sigma"], DAY, k, r["mult"])
        real = r["real"]
        pairs.append({"ticker": r["ticker"], "as_of": a, "horizon": DAY, "real": real,
                      "half_up": up, "half_down": dn, "half_v2": v2h,
                      "is_naive": R.row_is(r, r["naive_half"]),
                      "is_v2": R.row_is(r, v2h), "in_v2": abs(real) <= v2h,
                      "is_ch": bs.winkler_is(real, -dn, up), "in_ch": -dn <= real <= up,
                      "above": real > up, "below": real < -dn,
                      "above_v2": real > v2h, "below_v2": real < -v2h})
    return pairs, dropped


def caps_in(roots, lo, hi, rejects=None):
    """1006g g-1/g-2, 1006p #6/B15: captures of cells lo..hi, found RECURSIVELY under every root
    (A.find_captures walks each root with os.walk, so a worker-runs/<date>/run-cell91/backtest/<cutoff>/<T>
    layout is found, not only root/<d1>/<d2>). Both cell bounds are applied inside find_captures BEFORE it
    keeps one path per (cutoff, ticker), so a lexically later cell (say cell 103) cannot win the dedup and
    hide the eligible cell 102 capture. A rejects list collects incomplete in-range captures with a reason."""
    return [c for c in A.find_captures(list(roots), lo, hi, rejects)
            if A.cell_number(c) is not None and lo <= A.cell_number(c) <= hi]


_HORIZON_GAP = re.compile(r"^\S+ \S+ (\S+): no matured row")


def _non_day_gap(gap):
    """1006u F8: True for a build_rows gap that belongs to a horizon other than day."""
    m = _HORIZON_GAP.match(gap)
    return m is not None and m.group(1) != DAY


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=("fit", "score"))
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--m-file", default=None, help="fit: written here; score: read from here")
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", default=None)
    o = ap.parse_args(argv)
    if o.reps != REPS or o.seed != SEED:
        print("refusing: --reps %d and --seed %d are registered" % (REPS, SEED))
        return 2
    lo, hi = FIT_CELLS if o.mode == "fit" else SCORE_CELLS
    if not o.m_file:
        print("refusing: --m-file is required (written by fit, read by score)")
        return 2
    if o.mode == "score":
        with open(o.m_file, encoding="utf-8") as fh:
            m = json.load(fh)["m_day"]
        if m is None:
            print("refusing: the fit produced no m_day (counts only)")
            return 2
    rejects = []     # 1006p B16: an in-range capture missing a scoring input is listed with its reason
    caps = caps_in(o.captures, lo, hi, rejects)
    rows, gaps = R.build_rows(caps, caps)
    # 1006u F8: build_rows reports a gap for EVERY non-matured horizon ("<T> <as_of> <horizon>: no matured row
    # (...)"), week and month included. This is a D1 (day) study: only day-horizon gaps are D1 exclusions.
    gaps = [g for g in gaps if not _non_day_gap(g)]
    sig = {}
    for cap in caps:
        ens = bs.load_json(os.path.join(cap, "digest", "ensemble.json"))
        if not isinstance(ens, dict):     # 1006d d-2: a non-object ensemble counts as missing
            ens = None
        base_date = bs.ensemble_base_date(ens)
        if base_date is None:
            gaps.append("%s: invalid ensemble base_date, capture excluded" % cap)
            continue
        sig[AS.cap_key(cap)] = AS.side_sigmas(     # 1006d d-1: keyed by capture identity
            R.read_ohlc(cap, base_date))
    if o.mode == "fit":
        fr, ex = fit_rows(rows, sig)
        m, table = fit_m(fr)
        rebuilt = [g for g in gaps if "realised window rebuilt" in g]
        ex = ["excluded: %s" % r_ for r_ in rejects] + ["excluded: %s" % g for g in gaps if g not in rebuilt] + ex
        print("COUNTS cells %d-%d: captures=%d day rows fit=%d, cutoffs=%d, tickers=%d; exclusions=%d"
              % (lo, hi, len(caps), len(fr), len({t["tag"].split()[1] for t in fr}),
                 len({t["tag"].split()[0] for t in fr}), len(ex)))
        print("REBUILT WINDOWS (scored, not exclusions): %d" % len(rebuilt))
        print("EXCLUSIONS (every one listed)")
        print("\n".join(ex))
        print("MEAN WINKLER by m_day (day rows, cells %d-%d):" % (lo, hi))
        for g in GRID:    # 1006a F8: an empty fit has no table; the artifact is still written below
            print("  m_day %.2f: %s" % (g, "%.6f" % table[g] if g in table else "n/a (no rows)"))
        print("FROZEN m_day (tie to closest to 1): %s" % json.dumps(m))
        # 1006m m-4: allow_nan=False, serialised BEFORE the file is opened, so a non-finite value fails
        # loudly and never leaves a partial artifact with an Infinity token
        _doc = json.dumps({"m_day": m, "rows": len(fr), "grid": GRID, "table": table}, allow_nan=False)
        with open(o.m_file, "w", encoding="utf-8") as fh:
            fh.write(_doc)
        return 0
    with open(AS.ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    pairs, dropped = score_pairs(rows, want, sig, m)
    rebuilt = [g for g in gaps if "realised window rebuilt" in g]
    ex = (["excluded: %s" % r_ for r_ in rejects] + ["excluded: %s" % g for g in gaps if g not in rebuilt]
          + [d for d in dropped if not d.startswith(OUTSIDE)])
    outside = [d for d in dropped if d.startswith(OUTSIDE)]   # 1006f f-6: listed, not counted as exclusions (design choice, mine)
    day_want = sorted(w for w in want if w[2] == DAY)
    unscored = sorted(set(day_want) - {(p["ticker"], p["as_of"], DAY) for p in pairs})
    print("COUNTS (printed before any statistic), cells %d-%d, frozen m_day=%s" % (lo, hi, m))
    print("captures=%d day rows scored=%d of %d day rows in the 179 set; cutoff clusters=%d (bar 10); exclusions=%d"
          % (len(caps), len(pairs), len(day_want), len({p["as_of"] for p in pairs}), len(ex)))
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("REBUILT WINDOWS (scored, not exclusions): %d" % len(rebuilt))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    print("OUTSIDE THE 179 ROW SET (day rows of the captures that are not scored; listed, not exclusions): %d" % len(outside))
    print("\n".join(outside))
    res = S.evaluate(pairs, o.reps, o.seed)[DAY]
    res["above"] = AS.share(pairs, "above"); res["below"] = AS.share(pairs, "below")
    res["above_v2"] = AS.share(pairs, "above_v2"); res["below_v2"] = AS.share(pairs, "below_v2")
    f3 = AS.f3
    print("D1 day band, m_day=%s x frozen v2 day k %s, asymmetric Parkinson halves, centre 0, %d reps seed %d, "
          "cutoff-clustered bootstrap, DESCRIPTIVE ONLY" % (m, ens_mod.V2_BAND_K[DAY], o.reps, o.seed))
    print("day: n=%d, %d cutoffs, %d tickers" % (res["n"], res["cutoffs"], res["tickers"]))
    print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
        f3(res["cov_qrf"]), f3(res["cov_qrf_ci_cutoff"][0]), f3(res["cov_qrf_ci_cutoff"][1]),
        f3(res["rs_qrf"]), f3(res["rs_qrf_ci_cutoff"][0]), f3(res["rs_qrf_ci_cutoff"][1])))
    print("  arm: above upper band %s, below lower band %s" % (f3(res["above"]), f3(res["below"])))
    print("  frozen v2: coverage %s RangeSkill %s, above %s below %s" % (
        f3(res["cov_v2"]), f3(res["rs_v2"]), f3(res["above_v2"]), f3(res["below_v2"])))
    print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
        f3(res["delta"]), f3(res["delta_ci_cutoff"][0]), f3(res["delta_ci_cutoff"][1])))
    if o.json:
        with open(o.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "m_day": m, "excluded": ex,
                       "not_scored": [list(u) for u in unscored], "outside_179_set": outside, "result": res, "rows": pairs},
                      fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
