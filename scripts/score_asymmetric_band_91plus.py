#!/usr/bin/env python3
"""Asymmetric Parkinson band on cells 91-102 (INS-IMPROVE-184). Stdlib only.
Descriptive: counts first, no verdict word, no keep rule (2 cutoff clusters are
under the 10-cluster bar).

Band: centre 0, upper = k x sigma_up x sqrt(sessions) x RISK_MULT, lower =
k x sigma_down x sqrt(sessions) x RISK_MULT, k = frozen v2 V2_BAND_K for both
legs (no refit). Nothing is fitted; windows use bars on or before the base date.
Definitions (mine, stated for review):
  * window = the last 60 valid bars (as #767, replay_band_candidates._bars);
  * a bar is an up-day when its close is above the previous valid bar's close
    (the bar before the window supplies the first comparison when it exists,
    otherwise the first window bar has no direction), a down-day when below;
    unchanged-close days belong to neither side;
  * sigma_side = sqrt(mean over that side's days of ln(H/L)^2 / (4 ln 2));
  * fewer than MIN_SIDE = 10 days on a side -> that leg uses the symmetric
    Parkinson sigma over all 60 bars (the #767 value); the row lists which legs fell back.
Scored against frozen v2 (stored v2_sigma) on the 179 row set. Also reported:
share of realised moves above the upper band and below the lower band, for the
arm and for frozen v2. Refuses reps other than 5000, a seed other than 20261125,
any cell outside 91-102.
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
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import score_qrf_centre_91plus as S  # noqa: E402

R, A, bs, ens_mod = S.R, S.A, S.bs, S.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
ROWS_JSON = os.path.join(ROOT, "docs", "qrf_score_91plus", "score_cells_91_102.json")
LN4 = 4.0 * math.log(2.0)
WINDOW = 60
MIN_SIDE = 10


def side_sigmas(ohlc):
    """-> (sigma_all, sigma_up, sigma_down, n_up, n_down, fell_back) or None.
    Legs with fewer than MIN_SIDE days take sigma_all."""
    ok = [b for b in ohlc if min(b) > 0 and b[1] >= b[2]]
    if len(ok) < WINDOW:
        return None
    win = ok[-WINDOW:]
    prev = ok[-WINDOW - 1][3] if len(ok) > WINDOW else None
    up, dn = [], []
    for i, (o, h, l, c) in enumerate(win):
        p = win[i - 1][3] if i > 0 else prev
        if p is None:
            continue
        v = math.log(h / l) ** 2 / LN4
        if c > p:
            up.append(v)
        elif c < p:
            dn.append(v)
    s_all = math.sqrt(sum(math.log(h / l) ** 2 for _, h, l, _c in win) / (LN4 * len(win)))
    fb = []
    s_up = math.sqrt(sum(up) / len(up)) if len(up) >= MIN_SIDE else s_all
    if len(up) < MIN_SIDE:
        fb.append("up")
    s_dn = math.sqrt(sum(dn) / len(dn)) if len(dn) >= MIN_SIDE else s_all
    if len(dn) < MIN_SIDE:
        fb.append("down")
    return s_all, s_up, s_dn, len(up), len(dn), fb


def cap_key(cap):
    """1006c c-5: capture identity (cell, cutoff, TICKER). Several captures can share a cell
    number, so per-capture values are keyed by this, never by the cell number alone."""
    return (A.cell_number(cap), os.path.basename(os.path.dirname(cap)),
            os.path.basename(cap).upper())


def row_key(r):
    """The cap_key of the capture a build_rows row came from."""
    return (r["cell"], str(r["as_of"])[:10], str(r["ticker"]).upper())


def build(caps):
    """Rows from R.build_rows plus the side sigmas of each capture (keyed by cap_key)."""
    rows, gaps = R.build_rows(caps, caps)
    sig = {}
    accepted = {row_key(r) for r in rows}   # only captures R.build_rows accepted are enriched
    gaps = list(gaps)
    for cap in caps:
        if cap_key(cap) not in accepted:
            continue
        ens = bs.load_json(os.path.join(cap, "digest", "ensemble.json"))
        base = str(ens.get("base_date") or "")[:10] if isinstance(ens, dict) else ""
        if not S.RM.valid_date(base):
            # 1006g g-3: R.read_ohlc applies its <= base_date bound only for a non-empty date, so a
            # capture without a valid base date is never read without a cutoff (side sigmas could use
            # post-cutoff bars). Not enriched; recorded as a gap (an exclusion). Design choice, mine.
            gaps.append("%s: ensemble.json has no valid base_date, side sigmas not read (no cutoff to bound the bars)" % cap)
            continue
        ohlc = R.read_ohlc(cap, base)
        sig[cap_key(cap)] = side_sigmas(ohlc)
    return rows, gaps, sig


def asym_pairs(rows, want, sig):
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
        _rl = r.get("real")      # 1006n G2: a non-finite realised move is dropped before any arithmetic
        if not (isinstance(_rl, (int, float)) and not isinstance(_rl, bool) and math.isfinite(_rl)):
            dropped.append("excluded row %s: missing or non-finite realised move" % tag)
            continue
        s = sig.get(row_key(r))
        if s is None:
            dropped.append("excluded row %s: under %d valid bars" % (tag, WINDOW))
            continue
        k = ens_mod.V2_BAND_K[h]
        up = R.half_pct(s[1], h, k, r["mult"])
        dn = R.half_pct(s[2], h, k, r["mult"])
        v2h = R.half_pct(r["v2_sigma"], h, k, r["mult"])
        real = r["real"]
        pairs.append({"ticker": r["ticker"], "as_of": a, "horizon": h, "real": real,
                      "half_up": up, "half_down": dn, "half_v2": v2h,
                      "n_up": s[3], "n_down": s[4], "fallback": s[5],
                      "is_naive": R.row_is(r, r["naive_half"]),
                      "is_v2": R.row_is(r, v2h), "in_v2": abs(real) <= v2h,
                      "is_ch": bs.winkler_is(real, -dn, up),
                      "in_ch": -dn <= real <= up,
                      "above": real > up, "below": real < -dn,
                      "above_v2": real > v2h, "below_v2": real < -v2h})
    return pairs, dropped


def split_gaps(gaps):
    """1006b-4: a "realised window rebuilt" gap is a repair the row survives (it is
    still scored); every other gap is an exclusion. Same split as the day-k script
    and the conformal scorer."""
    rep = [g for g in gaps if "realised window rebuilt" in g]
    return rep, [g for g in gaps if "realised window rebuilt" not in g]


def share(hp, key):
    return sum(1 for p in hp if p[key]) / len(hp) if hp else None


def f3(v):
    return "n/a" if v is None else "%.3f" % v


def caps_in(roots, lo, hi, rejects=None):
    """1006a F4: captures of cells lo..hi. find_captures dedups by (cutoff,
    ticker) with no upper cell bound, so a later cell's rerun (say cell 103)
    could win the dedup and then be filtered out, hiding the in-range capture.
    Only run directories whose own cell number is in range are searched, so
    the dedup runs inside the range (as score_day_k_calibration_190.caps_in).
    1006o caps_in: the in-range selection runs first and find_captures then
    dedups inside it. A rejects list (the 1005v v-1 contract main passes) is
    forwarded, so an incomplete in-range capture is named with its reason."""
    runs = []
    for root in roots:
        if A.cell_number(root) is not None:
            runs.append(root)
            continue
        for d1 in sorted(os.listdir(root)):
            p1 = os.path.join(root, d1)
            if not os.path.isdir(p1):
                continue
            for d2 in sorted(os.listdir(p1)):
                p2 = os.path.join(p1, d2)
                if os.path.isdir(p2):
                    runs.append(p2)
    sel = [r for r in runs if A.cell_number(r) is not None and lo <= A.cell_number(r) <= hi]
    return [c for c in A.find_captures(sel, None, None, rejects)
            if A.cell_number(c) is not None and lo <= A.cell_number(c) <= hi]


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
    # 1006o caps_in: the call site returns to caps_in (the 05:11 decision), and it carries the
    # rejects list main passes (1005v v-1), so an incomplete in-range capture is named.
    rejects = []
    caps = caps_in(a.captures, a.min_cell, a.max_cell, rejects)
    rows, gaps, sig = build(caps)
    pairs, dropped = asym_pairs(rows, want, sig)
    repairs, excl = split_gaps(gaps)   # 1006b-4: rebuilt-window notices are repairs, not exclusions
    ex = ["excluded: %s" % r for r in rejects] + ["excluded: %s" % g for g in excl] + dropped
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
    print("SIDE DAYS per row (day-horizon rows, one per capture): n_up n_down fallback legs")
    for p in pairs:
        if p["horizon"] == "day":
            print("  %s %s: up %d down %d fallback %s" % (p["ticker"], p["as_of"], p["n_up"],
                                                           p["n_down"], p["fallback"] or "none"))
    print("REPAIRS (rows still scored, listed separately from exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    res = S.evaluate(pairs, a.reps, a.seed)
    print("ASYMMETRIC Parkinson band, k = frozen v2 k %s, %d reps seed %d, cutoff-clustered "
          "bootstrap, DESCRIPTIVE ONLY" % (json.dumps(ens_mod.V2_BAND_K), a.reps, a.seed))
    for h in HORIZONS:
        c, hp = res[h], [p for p in pairs if p["horizon"] == h]
        c["above"], c["below"] = share(hp, "above"), share(hp, "below")
        c["above_v2"], c["below_v2"] = share(hp, "above_v2"), share(hp, "below_v2")
        print("%s: n=%d, %d cutoffs, %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
        print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
            f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
            f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  arm: above upper band %s, below lower band %s" % (f3(c["above"]), f3(c["below"])))
        print("  frozen v2: coverage %s RangeSkill %s, above %s below %s" % (
            f3(c["cov_v2"]), f3(c["rs_v2"]), f3(c["above_v2"]), f3(c["below_v2"])))
        print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
            f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "k": ens_mod.V2_BAND_K, "repairs": repairs, "excluded": ex,
                       "not_scored": [list(u) for u in unscored], "results": res,
                       "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
