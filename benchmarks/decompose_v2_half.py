#!/usr/bin/env python3
"""INS-IMPROVE-172: decompose published minus recomputed day half per ledger
row. DESCRIPTIVE, no scoring, no verdict, stdlib only.

For each matured, non-dividend-gap day row with a usable sigma:
  published half   = (range_high_pct - range_low_pct) / 2   (ledger row)
  recomputed half  = V2_BAND_K[day] x sigma x RISK_MULT[level] x 100, sigma =
                     sigma60_daily else sigma_daily of the row's sweep
                     ensemble.json (the loader's v2 sigma), level from the
                     sweep's risk.level
  era              = the sweep's own `formula` tag ("v2-594" or none)
  band_calibration = the sweep's horizons.day.band_calibration record
                     (applied / unapplied / absent)
  centre           = (hi + lo) / 2 against the sweep's expected_move_pct
Usage: decompose_v2_half.py --ledger ledger/ledger.json --archive DIR [--json OUT]
"""
import argparse
import datetime
import json
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import ensemble as ens_mod  # noqa: E402

K = ens_mod.V2_BAND_K["day"]


def _is_finite_number(value):
    """True for finite JSON numbers; oversized integers cannot convert to float."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _iso_date(value):
    """Canonical YYYY-MM-DD parsed from the first 10 chars of text, or None (the same parse as
    backtest_score.ensemble_base_date; 991u B6)."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.date.fromisoformat(value.strip()[:10]).isoformat()
    except ValueError:
        return None


def classify(row, ens, late=False):
    """Per-row dict, or (None, reason). 991u B6: `late` marks a sweep whose cutoff is later than the
    row's as_of (its sigma60 and risk level are post-cutoff data); as the replay loader does (991t F4),
    such a row takes the neutral level (multiplier 1.0) because the level cannot be rebuilt at as_of."""
    # 991u B5: the fallback to sigma_daily applies only when sigma60_daily is missing or null; a present zero
    # or false sigma60_daily used to silently select sigma_daily and now excludes the row on the checks below.
    sig = ens.get("sigma60_daily")
    if sig is None:
        sig = ens.get("sigma_daily")
    if not sig:
        return None, "no sigma in sweep ensemble.json"
    if not _is_finite_number(sig):
        return None, "non-finite sigma in sweep ensemble.json"
    if sig <= 0:
        # 991d d-1: a negative sigma would give a negative recomputed half and ratio
        return None, "non-positive sigma in sweep ensemble.json"
    # 991o F1: nested sweep metadata is validated before field access. A risk, horizons, horizons.day or
    # band_calibration that is not an object (a string, list or number) has no fields: risk then gives no level
    # (multiplier 1.0, as load_ledger_rows does), the others give an empty horizon and "absent" calibration. A
    # level that is not text cannot index RISK_MULT (a list is unhashable) and counts as no level.
    risk = ens.get("risk")
    lvl = risk.get("level") if isinstance(risk, dict) else None
    if not isinstance(lvl, str):
        lvl = None
    # 991u B6: a late-cutoff sweep's risk level cannot be rebuilt at as_of; the neutral level is used
    mult = 1.0 if late else ens_mod.RISK_MULT.get(lvl, 1.0)
    hzs = ens.get("horizons")
    hz = hzs.get("day") if isinstance(hzs, dict) else None
    if not isinstance(hz, dict):
        hz = {}
    bc = hz.get("band_calibration")
    if not isinstance(bc, dict):
        bc = None
    bcs = ("applied" if bc and bc.get("applied") else
           "unapplied" if bc else "absent")
    lo, hi = row.get("range_low_pct"), row.get("range_high_pct")
    # 991d d-2: a null, missing or non-numeric endpoint is a row exclusion, not a TypeError or KeyError
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (lo, hi)):
        return None, "missing or non-numeric published band endpoint"
    if not (_is_finite_number(lo) and _is_finite_number(hi)):
        return None, "non-finite published band"
    if hi < lo:
        # 991c F1: an inverted band has no valid half-width (a negative published half and ratio would enter the
        # statistics); ordered asymmetric and zero-width bands stay valid
        return None, "published band inverted (range_high_pct below range_low_pct)"
    try:
        pub, centre = (hi - lo) / 2.0, (hi + lo) / 2.0
    except OverflowError:
        # 991m F1: two endpoints that are each finite (huge ints such as +/-2**1023) can still overflow the
        # half-width or centre arithmetic; the row is excluded with a reason and nothing escapes main()
        return None, "non-finite derived measurement (published half, centre, recomputed half or their ratio)"
    rec = K * sig * mult * 100.0
    # rec cannot be 0 here (sig is finite and non-zero, K and mult are positive, and the smallest product is
    # about 5.7e-322), so no ZeroDivisionError path exists. A non-finite pub makes ratio non-finite as well
    # (rec is finite or inf, never 0), so pub needs no separate term; centre and rec do.
    ratio = pub / rec
    if not all(_is_finite_number(x) for x in (centre, rec, ratio)):
        # 991c c-4: a finite-looking input can still give an infinite derived measurement (sigma_daily 1e-320
        # makes pub / rec overflow); it would reach the JSON as Infinity. The row is excluded with a reason.
        return None, "non-finite derived measurement (published half, centre, recomputed half or their ratio)"
    ex = hz.get("expected_move_pct")
    if not _is_finite_number(ex):
        ex = None       # 991b: a non-finite or non-numeric expected move never reaches the JSON
    out = {"ticker": row["ticker"], "as_of": row["as_of"],
           "era": ens.get("formula") if isinstance(ens.get("formula"), str) and ens.get("formula") else "none",
           # 991u B5: the key that actually fed the recomputation (sigma60_daily whenever it is present)
           "sigma_key": "sigma60_daily" if ens.get("sigma60_daily") is not None
           else "sigma_daily",
           "level": lvl, "mult": mult, "band_cal": bcs,
           "published_half": pub, "recomputed_half": rec,
           "ratio": ratio, "centre": centre, "expected_move_pct": ex,
           "centre_is_expected_move": ex is not None
           and abs(centre - ex) <= 0.011}
    if late:
        out["late_cutoff"] = True   # 991u B6: recorded so a neutral-level row is visible as one
    return out, None


def _median(q):
    """Median that cannot overflow (991g g-1): statistics.median adds the middle pair before halving, so two
    finite ratios near DBL_MAX give inf. The middle pair is averaged as a/2 + b/2 instead. Input is finite
    (classify excludes non-finite rows), so the result is finite."""
    v = sorted(q)
    n = len(v)
    if n % 2:
        return v[n // 2]
    return v[n // 2 - 1] / 2.0 + v[n // 2] / 2.0


def summarise(rs):
    out = {}
    for key in sorted({(r["era"], r["sigma_key"], r["band_cal"]) for r in rs}):
        g = [r for r in rs if (r["era"], r["sigma_key"], r["band_cal"]) == key]
        q = [r["ratio"] for r in g]
        out["|".join(key)] = {
            "rows": len(g), "ratio_min": min(q),
            "ratio_median": _median(q), "ratio_max": max(q),
            "centre_zero": sum(1 for r in g if abs(r["centre"]) < 1e-9),
            "centre_is_expected_move": sum(1 for r in g
                                           if r["centre_is_expected_move"]),
            "levels": {l: sum(1 for r in g if str(r["level"]) == l)
                       for l in sorted({str(r["level"]) for r in g})}}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--archive", required=True)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    # 991u B10: validate --archive as an existing directory before any input is read; a missing archive used
    # to exclude every sweep and still exit 0 with an empty report
    if not os.path.isdir(a.archive):
        raise SystemExit("--archive is not an existing directory: %s" % a.archive)
    _doc = json.load(open(a.ledger, encoding="utf-8"))
    if not isinstance(_doc, dict):
        raise SystemExit("ledger document is not a JSON object: %s" % a.ledger)
    det = _doc.get("forecasts_detail", [])
    if not isinstance(det, list):
        raise SystemExit("ledger forecasts_detail is not a list: %s" % a.ledger)
    rs, excl = [], []
    for r in det:
        if not isinstance(r, dict):   # INS-FIX-991r F4: a null or other non-object entry is skipped, as the replay loader does
            continue
        if r.get("horizon") != "day" or r.get("status") != "matured" \
                or r.get("dividend_gap"):
            continue
        # 991s F1: the row identity is validated before anything else is read or recorded. A row missing ticker or
        # as_of used to raise KeyError on the exclusion path itself, which stopped every later row; the pair used in
        # an exclusion is now always this validated one (None for a value that is not usable text).
        _tk, _as = r.get("ticker"), r.get("as_of")
        ident = (_tk if isinstance(_tk, str) and _tk else None,
                 _as if isinstance(_as, str) and _as else None)
        if ident[0] is None or ident[1] is None:
            excl.append(ident + ("ledger row identity invalid: ticker and as_of must be non-empty text",))
            continue
        # 991u B4: the replay loader's sessions check (load_ledger_rows): a day row whose sessions is not 1 is
        # not comparable with the fixed one-session recomputed half and is excluded (missing counts as not 1)
        _sess = r.get("sessions")
        if isinstance(_sess, bool) or _sess != 1:
            excl.append(ident + ("sessions is %r, not 1" % (_sess,),))
            continue
        sw = r.get("sweep")
        # 991c F2: a row with no sweep identity is excluded before any ensemble path is built, so a stray
        # <archive>/ensemble.json can never be attributed to it
        if sw is None or sw == "":
            excl.append(ident + ("ledger row has no sweep",))
            continue
        # 991k F5: the sweep must be a text path strictly inside the resolved archive root
        if not isinstance(sw, str) or "\x00" in sw:
            excl.append(ident + ("ledger sweep %r is not inside the archive" % (sw,),))
            continue
        _ab = os.path.realpath(a.archive)
        _sd = os.path.realpath(os.path.join(a.archive, sw))
        if os.path.commonpath([_ab, _sd]) != _ab or _sd == _ab:
            excl.append(ident + ("ledger sweep %r is not inside the archive" % sw,))
            continue
        p = os.path.join(a.archive, sw, "ensemble.json")
        if not os.path.lexists(p):
            excl.append(ident + ("sweep ensemble.json missing",))
            continue
        # 991c F4: resolve the file actually opened, not only its directory; a symlink out of the root is excluded
        _pr = os.path.realpath(p)
        if os.path.commonpath([_ab, _pr]) != _ab:
            excl.append(ident + ("sweep ensemble.json for %r is not inside the archive" % sw,))
            continue
        if not os.path.exists(p):       # a dangling symlink that stays inside the root
            excl.append(ident + ("sweep ensemble.json missing",))
            continue
        # 991t F1: a truncated or unreadable ensemble.json excludes this row only; the CLI keeps going
        try:
            with open(p, encoding="utf-8") as _fh:
                _ens = json.load(_fh)
        except (OSError, ValueError) as _e:
            excl.append(ident + ("sweep ensemble.json unreadable or not valid JSON (%s): %s" % (type(_e).__name__, sw),))
            continue
        if not isinstance(_ens, dict):
            # 991 (F3 reason, same text as replay_ewma94_day): a parsed ensemble.json that is not an object has no fields
            excl.append(ident + ("sweep ensemble.json is not an object: %s" % sw,))
            continue
        # 991s F2: the ensemble's declared ticker must be the row's ticker, the check load_ledger_rows applies
        # before it uses a sweep. Without it a sweep of one ticker was classified under another's sigma and
        # reported as the ledger row's. An ensemble that declares no ticker is not a mismatch.
        if "ticker" in _ens:
            _et = _ens.get("ticker")
            if not isinstance(_et, str) or _et.strip().upper() != ident[0].strip().upper():
                excl.append(ident + ("sweep ensemble ticker %r != ledger row ticker %r: %s"
                                     % (_et, ident[0], sw),))
                continue
        # 991u B6: the replay loader's late-cutoff rule (991t F4): a sweep whose cutoff is later than the
        # row's as_of carries post-cutoff data (sigma60, risk level); the row takes the neutral level in classify
        _cut = _iso_date(_ens.get("base_date") or _ens.get("date"))
        _asof = _iso_date(ident[1])
        _late = bool(_cut and _asof and _asof < _cut)
        c, why = classify(r, _ens, late=_late)
        if c is None:
            excl.append(ident + (why,))
        else:
            rs.append(c)
    print("COUNTS\n  matured day rows with a usable sigma %d, excluded %d"
          % (len(rs), len(excl)))
    for t, d, why in excl:
        print("  excluded row: %s %s: %s" % (t, d, why))
    summ = summarise(rs)
    for k, v in summ.items():
        print("GROUP era|sigma|band_calibration = %s: rows %d; published/"
              "recomputed min %.4f median %.4f max %.4f; centre 0: %d; "
              "centre equals sweep expected_move_pct: %d; levels %s"
              % (k, v["rows"], v["ratio_min"], v["ratio_median"],
                 v["ratio_max"], v["centre_zero"], v["centre_is_expected_move"],
                 v["levels"]))
    if a.json:
        # 991g g-1: strict JSON. A non-finite value reaching the writer raises instead of emitting Infinity/NaN,
        # and the file is written only after the whole payload serialised (no half-written file).
        payload = json.dumps({"groups": summ, "rows": rs, "excluded": excl}, indent=1, allow_nan=False)
        with open(a.json, "w", encoding="utf-8") as fh:
            fh.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
