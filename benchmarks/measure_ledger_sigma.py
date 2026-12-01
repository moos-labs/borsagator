#!/usr/bin/env python3
"""INS-IMPROVE-168c: measure the loader's recomputed v2 sigma against the
sigma implied by the published band, per ledger row. DESCRIPTIVE, no
scoring, no verdict, stdlib only.

implied sigma = published half-width / (k_day x RISK_MULT x 100), with
half-width = (range_high_pct - range_low_pct) / 2 from the ledger row and
RISK_MULT from the row's sweep. recomputed = the loader's v2_sigma
(sigma60_daily else sigma_daily of the row's sweep ensemble.json).
Rows: the matured day rows the 168 loader returns when called as main() calls it, in
DESCRIPTIVE mode (after=None: no SCREEN_END bound, which a scoring run passes), that have a usable
v2 and ewma94 sigma and a positive-width published band. measure() drops zero-width bands (implied
sigma <= 0), which the loader keeps and score_rows scores, so the measured population is NOT the
scored population. Also splits rows by published centre (a centre-only split: a zero centre is NOT
an uncalibrated band; a calibration entry with b' = 0 keeps the centre at 0 and still widens the band
(scripts/ensemble.py). 994k k-1. For calibration status, split on band_calibration.applied instead).
Usage: measure_ledger_sigma.py --ledger ledger/ledger.json --archive DIR
       [--json OUT]
"""
import argparse
import json
import math
import os
import statistics
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import replay_ewma94_day as E  # noqa: E402

K = E.ens_mod.V2_BAND_K[E.HORIZON]


def measure(rows, excluded=None):
    """List of per-row dicts for rows with both sigmas usable.
    994a: a row whose implied sigma (from the published band) is zero, negative or not finite
    (zero-width or inverted band, non-finite input), or whose recomputed sigma is not finite, is
    left out BEFORE any statistic, and appended to `excluded` as (ticker, as_of, reason, sweep) when a
    list is given. Rule shared with the 991 branch of this file (same rows, same reason text)."""
    out = []
    for r in rows:
        rec = r.get("v2_sigma")
        if not rec or not (r.get("sig") or {}).get("ewma94"):
            # 994k k-2: a row without a usable sigma stays out of the statistics, and the reason is
            # recorded (a sweep with ensemble.json but no readable indicator CSV gives ewma94 None)
            if excluded is not None:
                excluded.append((r.get("ticker"), r.get("as_of"),
                                 "no usable v2 sigma" if not rec else
                                 "no usable ewma94 sigma (missing or zero: no readable indicator history)",
                                 r.get("sweep")))
            continue
        hi_, lo_ = r.get("pub_hi"), r.get("pub_lo")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (hi_, lo_)):
            # 994u F01: checked BEFORE the subtraction; an inverted-band row (loader sets None) or a
            # non-numeric bound is excluded with a reason, never a TypeError that aborts the run
            if excluded is not None:
                excluded.append((r.get("ticker"), r.get("as_of"), "published band missing or not numeric (inverted rows carry no band)", r.get("sweep")))
            continue
        half = (hi_ - lo_) / 2.0
        imp = half / (K * r["mult"] * 100.0)
        why = None
        if not (isinstance(rec, (int, float)) and math.isfinite(rec)):
            why = "recomputed sigma not finite"
        elif not math.isfinite(imp):
            why = "implied sigma not finite"
        elif imp <= 0:
            why = "implied sigma not positive (zero-width or inverted published band)"
        if why:
            if excluded is not None:
                excluded.append((r["ticker"], r["as_of"], why, r.get("sweep")))
            continue
        out.append({"ticker": r["ticker"], "as_of": r["as_of"],
                    "sweep": r["sweep"], "mult": r["mult"],
                    "recomputed": rec, "implied": imp,
                    "centre": r["pub_hi"] / 2.0 + r["pub_lo"] / 2.0,   # 994x F2: halve first, no overflow
                    "ratio": imp / rec, "rel": abs(rec - imp) / imp if imp else None})
    return out


def stats(ms):
    if not ms:
        return {"rows": 0}
    ab = [abs(m["recomputed"] - m["implied"]) for m in ms]
    rel = sorted(m["rel"] for m in ms)
    return {"rows": len(ms), "abs_mean": sum(ab) / len(ab), "abs_max": max(ab),
            "rel_mean": sum(rel) / len(rel), "rel_median": statistics.median(rel),   # 994b: both middle values for an even count
            
            "rel_max": max(rel), "rel_gt_10pct": sum(1 for x in rel if x > 0.10),
            "ratio_min": min(m["ratio"] for m in ms),
            "ratio_max": max(m["ratio"] for m in ms)}


def finite_or_none(x):
    """Copy of a JSON-able value with every non-finite float replaced by None."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: finite_or_none(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [finite_or_none(v) for v in x]
    return x


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--archive", required=True)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    rows, loader_ex, _gaps, _other = E.load_ledger_rows(a.ledger, a.archive)
    # 994c item 1: the loader's own exclusions (e.g. a missing or non-finite band) are part of the
    # report, listed before the measurement's, so the report cannot claim zero exclusions
    excluded = [(e["ticker"], e["as_of"], e["reason"], e.get("sweep")) for e in loader_ex]
    ms = measure(rows, excluded)
    zero = [m for m in ms if abs(m["centre"]) < 1e-9]
    nonzero = [m for m in ms if abs(m["centre"]) >= 1e-9]
    res = {"all": stats(ms), "centre_zero": stats(zero), "centre_nonzero": stats(nonzero),
           "mult_counts": {str(k): sum(1 for m in ms if m["mult"] == k)
                           for k in sorted({m["mult"] for m in ms})}}
    for line in text_lines(ms, zero, nonzero, res, excluded):
        print(line)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            # allow_nan=False: no NaN/Infinity token can reach the file; a non-finite statistic
            # (e.g. an overflowing sum) is written as null.
            json.dump(finite_or_none({"summary": res, "rows": ms,
                                      "excluded": [list(e) for e in excluded]}),
                      fh, indent=1, allow_nan=False)
    return 0


def text_lines(ms, zero, nonzero, res, excluded):
    out = []
    print_ = out.append
    f = lambda s: ("rows %d" % s["rows"] if s["rows"] == 0 else
                   "rows %d abs diff mean %.6f max %.6f; rel diff mean %.4f median %.4f max %.4f; "
                   "rows rel>10%% %d; implied/recomputed min %.4f max %.4f" % (
                       s["rows"], s["abs_mean"], s["abs_max"], s["rel_mean"], s["rel_median"],
                       s["rel_max"], s["rel_gt_10pct"], s["ratio_min"], s["ratio_max"]))
    print_("COUNTS\n  rows compared %d (centre-only split: centre 0: %d, centre non-zero: %d)"
          % (len(ms), len(zero), len(nonzero)))
    print_("ALL: " + f(res["all"]))
    print_("CENTRE 0 (centre-only split, calibrated and uncalibrated rows both possible): " + f(res["centre_zero"]))
    print_("CENTRE NON-ZERO: " + f(res["centre_nonzero"]))
    print_("RISK_MULT counts: %s" % res["mult_counts"])
    print_("EXCLUDED rows (%d), left out before any statistic:" % len(excluded))
    for t, d, why, sw in excluded:
        # 994x F3: the sweep is part of the identity; two rows of one ticker and as_of differ by it
        print_("  %s %s: %s%s" % (t, d, why, " [sweep %s]" % sw if sw else ""))
    return out


if __name__ == "__main__":
    sys.exit(main())
