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


def variant_pairs(rows, naive, mult_on, skipped=None):
    """Day pairs from build_rows-shaped rows. naive: 'row' | 's60'.
    995g (Moos's 995f decision): a day row that is dropped is LISTED, not silent. `skipped` is an
    optional out-list (backward compatible, my design choice) that receives one dict per dropped day
    row, {ticker, as_of, cell, reason}, with the SAME reasons and the same check order as the
    canonical path (replay_ewma94_day.score_rows); a row that is not a day row is out of scope, not
    a drop. The s60 naive adds one reason of its own."""
    out = []

    def drop(r, reason):
        if skipped is not None:
            skipped.append({"ticker": r["ticker"], "as_of": r["as_of"], "cell": r.get("cell"), "reason": reason})
    for r in rows:
        se, s60 = (r.get("sig") or {}).get("ewma94"), (r.get("sig") or {}).get("s60")
        v2s = r.get("v2_sigma")
        if r["horizon"] != "day":
            continue
        if R.bs.fnum(r.get("real")) is None:    # 995f: the canonical E.score_rows population (no missing or non-finite realised move)
            drop(r, "missing or non-finite realised move")
            continue
        if not v2s:
            drop(r, "no usable v2 sigma")
            continue
        if not se:
            drop(r, R.ewma94_reason(r.get("sig_n")))   # 991s F7: same wording as the canonical path
            continue
        if naive == "s60" and not s60:    # 995d d-1: only the s60 naive reads s60; the row baseline does not
            drop(r, "no usable s60 (the s60 naive reads it)")
            continue
        m = r["mult"] if mult_on else 1.0
        ch, v2 = R.half_pct(se, "day", K, m), R.half_pct(v2s, "day", K, m)
        nh = r["naive_half"] if naive == "row" else R.half_pct(s60, "day", 1.2816)
        try:
            sc = (R.row_is(r, nh), R.row_is(r, v2), R.row_is(r, ch))
        except (OverflowError, ValueError):
            sc = (float("nan"),)
        if len(sc) != 3 or not all(math.isfinite(x) for x in sc):
            drop(r, "non-finite interval score")     # as the canonical path (995f)
            continue
        out.append({"ticker": r["ticker"], "as_of": r["as_of"],
                    "is_naive": sc[0], "is_v2": sc[1],
                    "is_ch": sc[2], "in_ch": abs(r["real"]) <= ch})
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
    out["dropped"] = {}
    for naive in ("row", "s60"):
        for m in (True, False):
            sk = []
            k_ = "naive=%s,mult=%s" % (naive, m)
            out["variants"][k_] = summary(variant_pairs(rows, naive, m, sk))
            out["dropped"][k_] = sk
    p = variant_pairs(rows, "row", True)
    out["per_ticker"] = {t: summary([x for x in p if x["ticker"] == t])
                         for t in sorted({x["ticker"] for x in p})}
    return out


def tkey(t):
    return t.upper().replace(".", "_")


def part_b(history, tickers):
    raw = [p for p in S.screen_pairs(S.load(history, []), regime="post")["ewma94"]
           if p["horizon"] == "day"]
    # 995p F1: a pair whose realised return (or any interval score) is not finite is dropped BEFORE counting, so
    # the aggregate skill stays defined, and is listed with its reason (never silent). A non-finite realised
    # return shows up as a non-finite interval score on the pair, which is what is checked.
    pairs, dropped_pairs = [], []
    for p in raw:
        if all(math.isfinite(p[k]) for k in ("is_naive", "is_v2", "is_ch")):
            pairs.append(p)
        else:
            dropped_pairs.append({"ticker": p["ticker"], "as_of": p["as_of"],
                                  "reason": "non-finite realised return or interval score"})
    keys = {tkey(t) for t in tickers}
    sub = [p for p in pairs if tkey(p["ticker"]) in keys]
    return {"all": summary(pairs), "cell_tickers_only": summary(sub), "dropped_pairs": dropped_pairs,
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
    kept, excluded = E.select_captures(a.captures, a.min_cell, a.max_cell)
    # 995p F2: in-range exclusions (a capture inside the cell range that was not scored: missing realised.json,
    # or superseded by a later rerun) are kept and listed with their reason in both reports; out-of-range and
    # unnumbered captures are the range filter working as asked and stay out of the list.
    in_range_excl = [{"path": pth, "reason": why} for pth, why in excluded
                     if not (why.startswith("unnumbered") or why.startswith("cell ") or why.startswith("cutoff "))]
    rows, gaps = R.build_rows(kept, kept)
    rows = [r for r in rows if r["horizon"] == "day"]
    pa = part_a(rows)
    # 995n n-1: Part B's ticker set is the tickers of the SCORED Part A pairs (the row-naive, multiplier-on
    # population that per_ticker and the COUNTS line use), not every day row: a ticker whose rows variant_pairs
    # drops (e.g. an ewma94 sigma with fewer than 25 returns) has no Part A result.
    pb = part_b(a.history, sorted({p["ticker"] for p in variant_pairs(rows, "row", True)}))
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
    # 995g: every dropped day row is listed with its reason, per variant
    for k_, sk in pa["dropped"].items():
        L.append("  dropped day rows, %s: %d" % (k_, len(sk)))
        L += ["    %s %s cell %s: %s" % (x["ticker"], x["as_of"], x["cell"], x["reason"]) for x in sk]
    # 995h: the builder's gap messages (a capture it rejected carries its reason here and produces
    # no rows; others are notes such as a rebuilt realised window) are part of the report, in
    # builder order, so a smaller population is explained. Design choice mine: all messages are
    # listed, not only rejections, because the builder does not tag them.
    dp_ = pb.get("dropped_pairs", [])
    L.append("SCREEN PAIRS DROPPED (non-finite realised return or interval score): %d" % len(dp_))
    L += ["  %s %s: %s" % (x["ticker"], x["as_of"], x["reason"]) for x in dp_]
    L.append("IN-RANGE CAPTURES NOT SCORED (select_captures): %d" % len(in_range_excl))
    L += ["  %s: %s" % (x["path"], x["reason"]) for x in in_range_excl]
    L.append("BUILDER GAPS (build_rows, in-range captures): %d" % len(gaps))
    L += ["  %s" % g_ for g_ in gaps]
    print("\n".join(L))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"part_a": pa, "part_b": pb, "build_gaps": [str(g_) for g_ in gaps],
                       "in_range_captures_not_scored": in_range_excl}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
