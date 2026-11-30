#!/usr/bin/env python3
"""Range-location shift on cells 91-102 (INS-IMPROVE-187, variant A). Stdlib only.
Descriptive: counts first, no verdict word, no keep rule (2 cutoff clusters are
under the 10-cluster bar). No pre-91 cell is read.

Arm A = the 186 hybrid (centre = stored QRF q50 of the 181 arm (a); asymmetric
Parkinson width, k = frozen v2 V2_BAND_K) with the centre moved by a range-location
shift: c = c_qrf + shift, shift = lam x M x sigma_P x sqrt(sessions) x 100 (pp),
M = mean over the last LOOKBACK=20 valid bars of m_t = (2C - H - L)/(H - L)
(1 = close at the high, -1 = at the low), sigma_P = the 60-bar Parkinson sigma of the
184 code (side_sigmas sigma_all). A valid bar has min(O,H,L,C) > 0 and H > L. Fewer
than 20 valid bars: shift 0. Cap |shift| <= CAP x sigma_P x sqrt(sessions) x 100.
LAMBDA = 0.25 and CAP = 0.25 are fixed a priori (Moos decision, relayed), nothing
fitted. The edges are c + up, c - down, widths unchanged from 186.
Comparators on the same rows: frozen v2, the 186 hybrid, and A with lam = 0, which
must reproduce 186 row for row (checked at run time, the run stops if it does not).
Refuses reps other than 5000, a seed other than 20261125, any cell outside 91-102.
"""
import argparse
import json
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_hybrid_qrf_asymmetric_91plus as HA  # noqa: E402

AS, S, R, A, bs, ens_mod = HA.AS, HA.S, HA.R, HA.A, HA.bs, HA.ens_mod
HORIZONS, SEED, REPS = HA.HORIZONS, HA.SEED, HA.REPS
f3, share = HA.f3, HA.share
LAMBDA, CAP, LOOKBACK = 0.25, 0.25, 20
SESSIONS = R.SESSIONS


def location_mean(ohlc, lookback=LOOKBACK):
    """Mean of (2C-H-L)/(H-L) over the last `lookback` valid bars, or None."""
    ok = [b for b in ohlc if min(b) > 0 and b[1] > b[2]]
    if len(ok) < lookback:
        return None
    win = ok[-lookback:]
    return sum((2 * c - h - l) / (h - l) for _o, h, l, c in win) / len(win)


def shift_pp(m, sigma_p, sessions, lam=LAMBDA, cap=CAP):
    """Centre shift in pp; 0 without M. |shift| <= cap x sigma_p x sqrt(sessions) x 100."""
    if m is None:
        return 0.0
    unit = sigma_p * math.sqrt(sessions) * 100
    return max(-cap * unit, min(cap * unit, lam * m * unit))


def shifted_centres(rows, centres, sig, mom, lam):
    """Per-row centres c_qrf + shift; also {key: (M, shift)} for printing."""
    out, info = dict(centres), {}
    for r in rows:
        key = (r["ticker"], str(r["as_of"])[:10], r["horizon"])
        s, c = sig.get(AS.row_key(r)), centres.get(key)
        if s is None or c is None:
            continue
        m = mom.get(AS.row_key(r))   # 1004b b-1: per capture, not per cell
        sh = shift_pp(m, s[0], SESSIONS[r["horizon"]], lam)
        out[key] = c + sh
        info[key] = (m, sh)
    return out, info


def build_mom(caps, no_base=None, rows=None):
    """{capture key: location mean}. 1004f f-4: never read without a cutoff. `no_base` (optional, the main-branch
    1005k k-4 interface used by score_shift_plus_asymmetric_91plus) collects (key, cap) of captures with no usable
    cutoff; main() passes it and drops those rows with drop_no_base, so a failed re-read is a named exclusion.
    1004l R244-1: `rows` (optional, the R.build_rows rows from AS.build) limits the read to captures that produced
    a row; a capture build_rows rejected has no row that looks up its location mean, so its indicators.csv is not
    parsed. None keeps the old behaviour (every capture with a usable cutoff is read)."""
    mom = {}
    produced = None if rows is None else {AS.row_key(r) for r in rows}
    for cap in caps:
        if produced is not None and AS.cap_key(cap) not in produced:
            continue     # 1004l F1: checked first; a no-row capture is already excluded upstream, never listed in no_base
        ens = bs.load_json(os.path.join(cap, "digest", "ensemble.json"))
        if not isinstance(ens, dict):
            # 1004b b-2: a non-object ensemble.json (a list, null, a string) has no base_date to
            # read. AS.build skipped this capture and R.build_rows recorded the rejection in gaps,
            # so no row of it exists; it gets no location mean and must not abort the other captures.
            if no_base is not None:      # main-branch interface (1005k k-4): an explicit None entry plus the list
                mom[AS.cap_key(cap)] = None
                no_base.append((AS.cap_key(cap), cap))
            continue
        cut = R.cutoff_date(ens)
        if cut is None:
            # 1004f f-4: no usable cutoff, no momentum: the capture is rejected upstream (R.build_rows, AS.build
            # list it) and read_ohlc never gets an empty cutoff, so no post-cutoff bar can enter the location mean
            if no_base is not None:      # main-branch interface (1005k k-4): an explicit None entry plus the list
                mom[AS.cap_key(cap)] = None
                no_base.append((AS.cap_key(cap), cap))
            continue
        mom[AS.cap_key(cap)] = location_mean(R.read_ohlc(cap, cut))
    return mom


def drop_no_base(rows, gaps, no_base):
    """1005k k-4: the rows of captures without a base_date leave every arm, and each capture is
    listed once in the gap lines (counted as an exclusion by S.gap_report)."""
    gone = {k for k, _c in no_base}
    kept = [r for r in rows if AS.row_key(r) not in gone]
    # 1005p p-3: a capture an earlier stage already rejected for its base_date (AS.build or
    # R.build_rows left a line naming it) keeps that single record; no second message is added.
    gaps = list(gaps)
    out = list(gaps)
    for _k, c in no_base:
        if any(str(g).startswith(str(c) + ":") and "base_date" in str(g) for g in gaps):
            continue
        out.append("%s: ensemble has no base_date, capture excluded (an uncut location "
                   "mean would use bars after the as-of date)" % c)
    return kept, out


def same_rows(p, q):
    keys = ("ticker", "as_of", "horizon", "centre", "half_up", "half_down", "is_ch", "in_ch",
            "above", "below")
    return len(p) == len(q) and all(all(a[k] == b[k] for k in keys) for a, b in zip(p, q))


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
    with open(HA.ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    centres = HA.load_centres()
    stale = HA.HQ.centres_stale_note()   # 1005x F1: computed once after the centres load, as the hybrid scorers do
    rejects = []   # 1004e: incomplete captures (no manifest.json, ...) are listed, never silently skipped
    caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell, rejects)
            if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
    rows, gaps, sig = AS.build(caps)
    _nb = []
    mom = build_mom(caps, _nb, rows=rows)   # a failed metadata/cutoff re-read is collected, never shifted by 0.0
    rows, gaps = drop_no_base(rows, gaps, _nb)
    base, dropped = HA.hybrid_pairs(rows, want, centres, sig)          # 186
    c0, _ = shifted_centres(rows, centres, sig, mom, 0.0)
    zero, _ = HA.hybrid_pairs(rows, want, c0, sig)                     # A, lam 0
    c1, info = shifted_centres(rows, centres, sig, mom, LAMBDA)
    pairs, _ = HA.hybrid_pairs(rows, want, c1, sig)                    # A, lam 0.25
    repairs, excl_gaps = S.split_gaps(gaps)   # 1004a: a rebuilt window is a repair, its rows are scored
    ex = ["excluded: %s" % g for g in excl_gaps] + ["excluded: %s" % g for g in rejects] + dropped
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; exclusions=%d"
          % (len(caps), len(rows), len(pairs), len(want), len(ex)))
    if stale:
        print("STALE INPUT: " + stale)
    if not same_rows(base, zero):
        print("STOP: A with lambda 0 does not reproduce the 186 rows")
        return 3
    print("A with lambda 0 reproduces the 186 rows: identical centre, edges, Winkler and "
          "coverage flags on %d rows" % len(base))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    unscored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pairs})
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    print("REPAIRS (rows still scored, listed separately from exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    print("SHIFT per row (pp): M, shift, 186 centre, A centre")
    for p in pairs:
        key = (p["ticker"], p["as_of"], p["horizon"])
        m, sh = info.get(key, (None, 0.0))
        print("  %s %s %s: M %s shift %+.4f c186 %+.4f cA %+.4f" % (
            p["ticker"], p["as_of"], p["horizon"], "none" if m is None else "%+.3f" % m,
            sh, centres[key], p["centre"]))
    res, res0 = S.evaluate(pairs, a.reps, a.seed), S.evaluate(base, a.reps, a.seed)
    print("RANGE-LOCATION SHIFT (variant A), lambda %s cap %s lookback %d, k = frozen v2 k %s, "
          "%d reps seed %d, cutoff-clustered bootstrap, DESCRIPTIVE ONLY"
          % (LAMBDA, CAP, LOOKBACK, json.dumps(ens_mod.V2_BAND_K), a.reps, a.seed))
    for h in HORIZONS:
        c, c0r, hp = res[h], res0[h], [p for p in pairs if p["horizon"] == h]
        c["above"], c["below"] = share(hp, "above"), share(hp, "below")
        c["above_v2"], c["below_v2"] = share(hp, "above_v2"), share(hp, "below_v2")
        print("%s: n=%d, %d cutoffs, %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
        print("  A: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
            f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
            f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  A: above upper edge %s, below lower edge %s" % (f3(c["above"]), f3(c["below"])))
        print("  186 hybrid: coverage %s RangeSkill %s" % (f3(c0r["cov_qrf"]), f3(c0r["rs_qrf"])))
        print("  frozen v2: coverage %s RangeSkill %s, above %s below %s" % (
            f3(c["cov_v2"]), f3(c["rs_v2"]), f3(c["above_v2"]), f3(c["below_v2"])))
        print("  A minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
            f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
        print("  A minus 186 RangeSkill: %s (point difference, no CI)" % f3(None if c["rs_qrf"] is None or c0r["rs_qrf"] is None else c["rs_qrf"] - c0r["rs_qrf"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "stale_centres": stale, "lambda": LAMBDA, "cap": CAP, "lookback": LOOKBACK,
                       "k": ens_mod.V2_BAND_K, "excluded": ex, "repairs": [str(g) for g in repairs], "not_scored": [list(u) for u in unscored], "results": res,
                       "results_186": res0, "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
