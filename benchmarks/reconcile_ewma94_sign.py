#!/usr/bin/env python3
"""Reconcile the ewma94 day RangeSkill sign difference (INS-IMPROVE-170):
168 descriptive on cells 48-90 vs the 167 sensitivity (screen, post regime).
DESCRIPTIVE ONLY, no verdict. Stdlib only. Prints counts first.

Part A (cells 48-90, seen cells only): rebuild the 168 rows and score the
challenger and frozen v2 under four band constructions: naive from the
capture row or from the screen formula (1.2816 x s60 x sqrt(sess)), and
RISK_MULT applied or not. Also lists the RISK_MULT values present, the
mean ratio of the capture's v2 sigma to the OHLC s60, and per-ticker RS.
Part B (screen, --history DIR): the 167 pairs from screen_band_models
unchanged (post regime), full and restricted to the tickers of part A.
Usage: reconcile_ewma94_sign.py --captures DIR... --history DIR [--json OUT]
"""
import argparse
import collections
import json
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import replay_ewma94_day as E  # noqa: E402
import screen_band_models as S  # noqa: E402

R, A, ens_mod = E.R, E.A, E.ens_mod
K = ens_mod.V2_BAND_K["day"]


def variant_pairs(rows, naive, mult_on):
    """Day pairs from build_rows-shaped rows. naive: 'row' | 's60'."""
    out = []
    for r in rows:
        se, s60 = (r.get("sig") or {}).get("ewma94"), (r.get("sig") or {}).get("s60")
        v2s = r.get("v2_sigma")
        if r["horizon"] != "day" or not se or not v2s:
            continue
        if R.bs.fnum(r.get("real")) is None:    # 995f: the canonical E.score_rows population (no missing or non-finite realised move)
            continue
        if naive == "s60" and not s60:    # 995d d-1: only the s60 naive reads s60; the row baseline does not
            continue
        m = r["mult"] if mult_on else 1.0
        ch, v2 = R.half_pct(se, "day", K, m), R.half_pct(v2s, "day", K, m)
        nh = r["naive_half"] if naive == "row" else R.half_pct(s60, "day", 1.2816)
        out.append({"ticker": r["ticker"], "as_of": r["as_of"],
                    "is_naive": R.row_is(r, nh), "is_v2": R.row_is(r, v2),
                    "is_ch": R.row_is(r, ch), "in_ch": abs(r["real"]) <= ch})
    return out


def finite_skill(pairs, name):
    """995e e-1: A.range_skill with every SUMMED interval score checked for finiteness BEFORE the
    skill is formed (an overflowed denominator can give a finite but misleading 1.0, so checking
    the final skill alone is not enough). A non-finite sum gives None, the value of an undefined
    skill. Finite results are those of A.range_skill, unchanged."""
    if not pairs:
        return None
    try:
        n = math.fsum(p["is_naive"] for p in pairs)
        m = math.fsum(p["is_" + name] for p in pairs)
    except (OverflowError, ValueError):
        return None
    if not (math.isfinite(n) and math.isfinite(m)):
        return None
    return A.range_skill(pairs, name)


def summary(pairs):
    return {"rows": len(pairs), "clusters": len({p["as_of"] for p in pairs}),
            "tickers": len({p["ticker"] for p in pairs}),
            "rs_ch": finite_skill(pairs, "ch"), "rs_v2": finite_skill(pairs, "v2"),
            "cov_ch": sum(p["in_ch"] for p in pairs) / len(pairs) if pairs else None}


def ratio_stats(rows):
    """(mean of v2 sigma / OHLC s60 over the rows that have both, number of rows whose ratio is not
    finite, reason or None). 995d d-2: a ratio that overflows (1e308 / 0.01) is excluded and counted,
    and a mean that overflows is None with a reason; a non-finite value never reaches the JSON.
    None for the mean when there are no usable rows (995c)."""
    rs, bad = [], 0
    for r in rows:
        if r.get("v2_sigma") and (r.get("sig") or {}).get("s60"):
            try:
                x = r["v2_sigma"] / r["sig"]["s60"]
            except (OverflowError, ZeroDivisionError):
                x = float("inf")
            if math.isfinite(x):
                rs.append(x)
            else:
                bad += 1
    if not rs:
        return None, bad, ("no finite ratio" if bad else None)
    try:
        m = sum(rs) / len(rs)
    except OverflowError:
        m = float("inf")
    if not math.isfinite(m):
        return None, bad, "mean of the finite ratios overflows"
    return m, bad, None


def ratio_mean(rows):
    """Mean of v2 sigma / OHLC s60 over the rows that have both; None when there are none (995c)."""
    return ratio_stats(rows)[0]


def part_a(rows):
    out = {"mult_counts": dict(collections.Counter(round(r["mult"], 4) for r in rows)),
           "v2sigma_over_s60_mean": ratio_stats(rows)[0],
           "v2sigma_over_s60_nonfinite_excluded": ratio_stats(rows)[1],
           "v2sigma_over_s60_note": ratio_stats(rows)[2],
           "variants": {}}
    for naive in ("row", "s60"):
        for m in (True, False):
            out["variants"]["naive=%s,mult=%s" % (naive, m)] = summary(
                variant_pairs(rows, naive, m))
    p = variant_pairs(rows, "row", True)
    out["per_ticker"] = {t: summary([x for x in p if x["ticker"] == t])
                         for t in sorted({x["ticker"] for x in p})}
    return out


def tkey(t):
    return t.upper().replace(".", "_")


def part_b(history, tickers):
    pairs = [p for p in S.screen_pairs(S.load(history, []), regime="post")["ewma94"]
             if p["horizon"] == "day"]
    keys = {tkey(t) for t in tickers}
    sub = [p for p in pairs if tkey(p["ticker"]) in keys]
    return {"all": summary(pairs), "cell_tickers_only": summary(sub),
            # 995a: no post-regime pairs (history ends before BREAK_DATE, or no pair for the
            # cell tickers) gives None, which the output shows as "none", never min() of nothing
            "as_of_range": ([min(p["as_of"] for p in pairs), max(p["as_of"] for p in pairs)]
                            if pairs else None)}


def fmt(s):
    f = lambda v: "n/a" if v is None else "%.4f" % v
    return "rows %d clusters %d tickers %d RS_ch %s RS_v2 %s cov_ch %s" % (
        s["rows"], s["clusters"], s["tickers"], f(s["rs_ch"]), f(s["rs_v2"]), f(s["cov_ch"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--history", required=True)
    ap.add_argument("--min-cell", type=int, default=48)
    ap.add_argument("--max-cell", type=int, default=E.SEEN_MAX_CELL)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if a.max_cell > E.SEEN_MAX_CELL:
        print("refusing: reads cells up to %d only" % E.SEEN_MAX_CELL)
        return 2
    kept, _ = E.select_captures(a.captures, a.min_cell, a.max_cell)
    rows, _gaps = R.build_rows(kept, kept)
    rows = [r for r in rows if r["horizon"] == "day"]
    pa = part_a(rows)
    pb = part_b(a.history, sorted({r["ticker"] for r in rows}))
    L = ["COUNTS", "  cells %d-%d: %s" % (a.min_cell, a.max_cell, fmt(summary(variant_pairs(rows, "row", True)))),
         "  screen post day: %s (as_of %s)" % (fmt(pb["all"]), "none: no post-regime pairs" if pb["as_of_range"] is None
                                              else "%s to %s" % tuple(pb["as_of_range"])),
         "  screen post day, cell tickers only: %s" % fmt(pb["cell_tickers_only"]),
         "PART A variants (cells)"]
    L += ["  %s: %s" % (k, fmt(v)) for k, v in pa["variants"].items()]
    L.append("  RISK_MULT values in rows: %s" % pa["mult_counts"])
    m = pa["v2sigma_over_s60_mean"]
    L.append("  mean v2 sigma / OHLC s60: %s" % ("MISSING (%s)" % (pa["v2sigma_over_s60_note"] or "no rows with both a v2 sigma and an s60") if m is None else "%.6f" % m))
    L.append("  rows with a non-finite v2 sigma / s60 ratio, excluded from the mean: %d" % pa["v2sigma_over_s60_nonfinite_excluded"])
    L += ["  ticker %s: %s" % (t, fmt(v)) for t, v in pa["per_ticker"].items()]
    print("\n".join(L))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"part_a": pa, "part_b": pb}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
