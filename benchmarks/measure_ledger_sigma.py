#!/usr/bin/env python3
"""INS-IMPROVE-168c: measure the loader's recomputed v2 sigma against the
sigma implied by the published band, per ledger row. DESCRIPTIVE, no
scoring, no verdict, stdlib only.

implied sigma = published half-width / (k_day x RISK_MULT x 100), with
half-width = (range_high_pct - range_low_pct) / 2 from the ledger row and
RISK_MULT from the row's sweep. recomputed = the loader's v2_sigma
(sigma60_daily else sigma_daily of the row's sweep ensemble.json).
Rows: those the 168 loader scores (matured day, usable v2 and ewma94
sigma). Also splits rows by published centre (zero or non-zero). The split is
only a split: a zero centre does NOT show that calibration was not applied
(scripts/ensemble.py can widen the half-width with b=0 and leave the centre
at zero). Calibration status, if needed, is the publication's
band_calibration.applied metadata (991b).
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


def _json_safe(value):
    """991s F3: an exclusion identity value that is not representable in strict JSON (a NaN or infinite float
    ticker or as_of, which the loader reports verbatim) becomes None, so the export never carries NaN/Infinity.
    991u B11: containers are sanitised recursively, not only at the top level."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def measure(rows, excluded=None):
    """List of per-row dicts for rows with both sigmas usable. A row whose
    implied sigma cannot be formed (zero-width or non-finite published band,
    non-finite recomputed sigma) is left out and, when `excluded` is a list,
    appended to it as (ticker, as_of, reason)."""
    out = []
    for r in rows:
        rec = r.get("v2_sigma")
        if not rec or not (r.get("sig") or {}).get("ewma94"):
            continue
        half = r["pub_hi"] / 2.0 - r["pub_lo"] / 2.0   # 991j F1: halve first, so 1.5e308 - (-1.5e308) cannot overflow
        # 991u B8: the published half was built with the sweep's own level multiplier, so the implied sigma is
        # divided by it; r["mult"] is the loader's band input (1.0 on late-cutoff rows) and would overstate it.
        mult = r.get("sweep_mult", r.get("mult"))
        imp = half / (K * mult * 100.0)
        why = None
        if not (math.isfinite(imp) and math.isfinite(rec)):
            why = "non-finite published band or recomputed sigma"
        elif imp <= 0:
            why = "zero-width or inverted published band (implied sigma %g)" % imp
        elif not (math.isfinite(imp / rec) and math.isfinite(abs(rec - imp) / imp)):
            why = "non-finite derived metric (ratio or relative difference)"
        if why:
            if excluded is not None:
                excluded.append((_json_safe(r["ticker"]), _json_safe(r["as_of"]), why))
            continue
        centre = r["pub_hi"] / 2.0 + r["pub_lo"] / 2.0   # 991j F1: halve first, no overflow at 1e308
        # (finite by construction here: each half is at most 0.9e308 in magnitude, and a non-finite band
        # was excluded above through its non-finite half-width)
        out.append({"ticker": r["ticker"], "as_of": r["as_of"],
                    "sweep": r["sweep"], "mult": r["mult"], "sweep_mult": mult,
                    "recomputed": rec, "implied": imp,
                    "centre": centre,
                    "ratio": imp / rec, "rel": abs(rec - imp) / imp})
    return out


def _mean(xs):
    """991i i-1: overflow-safe mean (each term divided first, so a sum of huge finite values cannot reach inf)."""
    n = len(xs)
    t = sum(x / n for x in xs)
    if math.isfinite(t):
        return t       # unchanged result for every input the plain form handles
    # 991k F2: rounding in the plain form can still reach inf near DBL_MAX (18 rows at DBL_MAX). Exact rational
    # arithmetic has no intermediate overflow, and the mean of finite floats is at most the largest of them,
    # so the final conversion is finite.
    from fractions import Fraction
    return float(sum(Fraction(x) for x in xs) / n)


def _median(xs):
    """991i i-1: median of a sorted list with the middle pair averaged as a/2 + b/2 (statistics.median adds first)."""
    n = len(xs)
    if n % 2:
        return xs[n // 2]
    return xs[n // 2 - 1] / 2.0 + xs[n // 2] / 2.0


def stats(ms):
    if not ms:
        return {"rows": 0}
    ab = [abs(m["recomputed"] - m["implied"]) for m in ms]
    rel = sorted(m["rel"] for m in ms)
    return {"rows": len(ms), "abs_mean": _mean(ab), "abs_max": max(ab),
            "rel_mean": _mean(rel), "rel_median": _median(rel),
            "rel_max": max(rel), "rel_gt_10pct": sum(1 for x in rel if x > 0.10),
            "ratio_min": min(m["ratio"] for m in ms),
            "ratio_max": max(m["ratio"] for m in ms)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--archive", required=True)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    rows, loader_ex, _gaps, _other = E.load_ledger_rows(a.ledger, a.archive)
    # 991c c-3 (port of 994c item 1): keep the loader's own exclusions (for example a sweep without a
    # positive finite sigma) in this report, in the report's (ticker, as_of, reason) format, ahead of the
    # measurement-stage exclusions, so "excluded" never reads 0 while ledger rows were rejected.
    exc = [(_json_safe(e.get("ticker")), _json_safe(e.get("as_of")), "loader: %s" % e.get("reason"))
           for e in loader_ex]
    ms = measure(rows, exc)
    zero = [m for m in ms if abs(m["centre"]) < 1e-9]
    nonzero = [m for m in ms if abs(m["centre"]) >= 1e-9]
    res = {"all": stats(ms), "centre_zero": stats(zero), "centre_nonzero": stats(nonzero),
           "mult_counts": {str(k): sum(1 for m in ms if m["mult"] == k)
                           for k in sorted({m["mult"] for m in ms})}}
    f = lambda s: ("rows %d" % s["rows"] if s["rows"] == 0 else
                   "rows %d abs diff mean %.6f max %.6f; rel diff mean %.4f median %.4f max %.4f; "
                   "rows rel>10%% %d; implied/recomputed min %.4f max %.4f" % (
                       s["rows"], s["abs_mean"], s["abs_max"], s["rel_mean"], s["rel_median"],
                       s["rel_max"], s["rel_gt_10pct"], s["ratio_min"], s["ratio_max"]))
    print("COUNTS\n  rows compared %d (centre 0: %d, centre non-zero: %d), excluded %d"
          % (len(ms), len(zero), len(nonzero), len(exc)))
    for t, d, why in exc:
        print("  excluded row: %s %s: %s" % (t, d, why))
    print("ALL: " + f(res["all"]))
    print("CENTRE 0: " + f(res["centre_zero"]))
    print("CENTRE NON-ZERO: " + f(res["centre_nonzero"]))
    print("RISK_MULT counts: %s" % res["mult_counts"])
    if a.json:
        # 991s F3: strict JSON, serialised before the file is opened: a non-finite value raises instead of writing
        # NaN/Infinity, and no half-written file is left behind.
        payload = json.dumps({"summary": res, "rows": ms, "excluded": exc}, indent=1, allow_nan=False)
        with open(a.json, "w", encoding="utf-8") as fh:
            fh.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
