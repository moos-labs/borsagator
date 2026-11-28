#!/usr/bin/env python3
"""Price-pack coverage for the 91-102 cutoffs (INS-IMPROVE-178). Stdlib only,
descriptive: presence and counts, no scoring, no verdict.

  python3 scripts/price_pack_coverage.py STORE_DIR [--out FILE]

STORE_DIR holds <SYM>_CA.csv (NVDA.csv for NVDA) with columns
date,high,low,close,volume,adjclose (scripts/fetch_ohlcv_store.py layout).
For each of the six backtest tickers and each cutoff it prints: the bar on
the cutoff date (yes/no), the last bar on or before it, sessions on or
before it, sessions after it, the date of the 21st bar after it, the
largest calendar gap between bars in [cutoff-120d, cutoff+45d], and the
bars and zero/blank-volume bars in that window. Also per file: rows, first
and last date, null high/low/close rows, sha256.
"""
import csv
import datetime as dt
import hashlib
import os
import sys

sys.dont_write_bytecode = True
FILES = {"COMI": "COMI_CA", "ETEL": "ETEL_CA", "HRHO": "HRHO_CA",
         "NVDA": "NVDA", "SWDY": "SWDY_CA", "TMGH": "TMGH_CA"}
CUTOFFS = ["2025-08-15", "2025-11-14"]
BEFORE, AFTER = 120, 45


def load(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def window_stats(rows, cutoff):
    ds = [r["date"] for r in rows]
    c = dt.date.fromisoformat(cutoff)
    before = [d for d in ds if d <= cutoff]
    after = [d for d in ds if d > cutoff]
    win = [r for r in rows if c - dt.timedelta(days=BEFORE)
           <= dt.date.fromisoformat(r["date"]) <= c + dt.timedelta(days=AFTER)]
    wd = [dt.date.fromisoformat(r["date"]) for r in win]
    return {
        "bar_on_cutoff": cutoff in ds,
        "last_on_or_before": before[-1] if before else None,
        "sessions_on_or_before": len(before),
        "sessions_after": len(after),
        "bar_21_after": after[20] if len(after) > 20 else None,
        "max_gap_days": max((b - a).days for a, b in zip(wd, wd[1:]))
        if len(wd) > 1 else None,
        "window_bars": len(win),
        "window_zero_volume": sum(1 for r in win
                                  if r["volume"] in ("", "0")),
    }


def file_stats(path):
    rows = load(path)
    ds = [r["date"] for r in rows]
    with open(path, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    return rows, {
        "rows": len(rows), "first": ds[0] if ds else None,
        "last": ds[-1] if ds else None,
        "sorted_unique": ds == sorted(set(ds)),
        "null_hlc": sum(1 for r in rows if any(
            r[k] in ("", "nan", "NaN") for k in ("high", "low", "close"))),
        "sha256": sha}


def report(store):
    out = ["PRICE PACK COVERAGE (descriptive)", "store %s" % store]
    for sym, stem in FILES.items():
        p = os.path.join(store, stem + ".csv")
        if not os.path.exists(p):
            out.append("%s: file missing (%s)" % (sym, p))
            continue
        rows, fs = file_stats(p)
        out.append("%s: rows %d first %s last %s sorted_unique %s null_hlc %d "
                   "sha256 %s" % (sym, fs["rows"], fs["first"], fs["last"],
                                  fs["sorted_unique"], fs["null_hlc"],
                                  fs["sha256"]))
        for c in CUTOFFS:
            s = window_stats(rows, c)
            out.append("  cutoff %s: bar_on_cutoff %s last_on_or_before %s "
                       "sessions_on_or_before %d sessions_after %d "
                       "bar_21_after %s max_gap_days %s window_bars %d "
                       "window_zero_volume %d" % (
                           c, "yes" if s["bar_on_cutoff"] else "no",
                           s["last_on_or_before"], s["sessions_on_or_before"],
                           s["sessions_after"], s["bar_21_after"],
                           s["max_gap_days"], s["window_bars"],
                           s["window_zero_volume"]))
    return "\n".join(out) + "\n"


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in a:
        i = a.index("--out")
        out = a[i + 1]
        del a[i:i + 2]
    if len(a) != 1:
        print(__doc__)
        return 2
    txt = report(a[0])
    if out:
        with open(out, "w") as f:
            f.write(txt)
    sys.stdout.write(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
