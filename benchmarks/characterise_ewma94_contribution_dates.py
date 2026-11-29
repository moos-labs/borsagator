#!/usr/bin/env python3
"""Characterise the high-contribution cutoff dates of the ewma94 day
reading (INS-IMPROVE-169). DESCRIPTIVE ONLY: no scoring, no verdict word,
nothing fitted. Rebuilds the same pairs as benchmarks/sensitivity_ewma94_day.py
(screen_band_models unchanged, staged history Open = previous close), takes
each cutoff date's contribution (IS(naive) - IS(ewma94) summed over the
date's rows, positive helps the model; its share of the regime total), and
joins market-wide statistics for the date:
  xs_mean_abs   cross-sectional mean |next-session close-to-close return|
                over every .CA series in the history dir with a bar on the
                cutoff date and a next bar (the realised day of the pair);
  egx30_move    EGX30 close-to-close move over the same cutoff -> next
                EGX30 session (evaluation/index_regime/EGX30_mubasher_close.csv);
  egx30_vol20   population stdev of the last 20 EGX30 daily log returns up
                to the cutoff;
  top_row_share the largest single (ticker) row's share of the date's
                contribution; n_rows, n_tickers.
Disclosure counts are NOT joined: no per-ticker disclosure history for
these dates exists in the repository (see the output footer).
The comparison column is the medians over the OTHER dates of the same regime, that is every date
of the regime outside the top N (1025f: not all dates; the top dates are not in their own baseline).
Usage: python3 benchmarks/characterise_ewma94_contribution_dates.py
         --history DIR [--regime post] [--top 20] [--json OUT]
"""
import argparse
import csv
import json
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import screen_band_models as S  # noqa: E402

MODEL, HORIZON = "ewma94", "day"
EGX30 = os.path.join(ROOT, "evaluation", "index_regime",
                     "EGX30_mubasher_close.csv")


def load_index(path=EGX30):
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.append((r["date"], float(r["close"])))
    return out


def index_stats(series, d):
    """(move %, vol20) at cutoff d, None when d is not an index session or
    has no next session / fewer than 21 prior closes."""
    dates = [x[0] for x in series]
    if d not in dates:
        return None, None
    i = dates.index(d)
    mv = (100.0 * (series[i + 1][1] / series[i][1] - 1.0)
          if i + 1 < len(series) else None)
    vol = None
    if i >= 20:
        r = [math.log(series[j][1] / series[j - 1][1]) for j in range(i - 19, i + 1)]
        mu = sum(r) / len(r)
        vol = math.sqrt(sum((x - mu) ** 2 for x in r) / len(r))
    return mv, vol


def xs_mean_abs(by_t, d):
    vals = []
    for t, bars in by_t.items():
        if not t.endswith(("_CA", ".CA")):    # 1025b b-1: the loader keeps the ticker as written (COMI.CA or COMI_CA)
            continue
        for i, b in enumerate(bars):
            if b[0] == d:
                if i + 1 < len(bars) and bars[i][4] > 0:
                    vals.append(abs(100.0 * (bars[i + 1][4] / bars[i][4] - 1.0)))
                break
    if not vals:
        return None, 0
    # 1025c c-1: a finite but extreme next close (0.5 to 1e308) overflows a ratio to inf, so the mean
    # is not finite; json.dump would write a bare Infinity. A non-finite mean is unavailable (None,
    # n/a in text), like the no-series case; xs_n keeps the number of series that were tried.
    m = sum(vals) / len(vals)
    return (m if math.isfinite(m) else None), len(vals)


def median(v):
    v = sorted(x for x in v if x is not None)
    if not v:
        return None
    m = len(v) // 2
    if len(v) % 2:
        return v[m]
    # 1025d d-1: halve each endpoint first. Two finite endpoints near 1.5e308 sum to inf; a/2 + b/2
    # cannot overflow. A result that is still not finite (cannot happen for finite inputs, but a
    # non-finite input could be passed) is unavailable (None), per the 1025c rule.
    r = 0.5 * v[m - 1] + 0.5 * v[m]
    return r if math.isfinite(r) else None


def pct_rank(v, allv):
    a = [x for x in allv if x is not None]
    return (sum(1 for x in a if x <= v) / len(a)) if (a and v is not None) else None


def date_table(pairs, by_t, series, excluded=None):
    """Per-date contribution table. 1025g g-1: a row whose score difference is not finite (an overflowing
    realised return makes both interval scores inf, and inf - inf is NaN) is NOT summed: it is appended to
    `excluded` as (ticker, as_of, reason) and the dates and total are built from the finite rows only.
    Finite rows are unchanged."""
    d = {}
    for p in pairs:
        diff = p["is_naive"] - p["is_ch"]
        if not math.isfinite(diff):
            if excluded is not None:
                excluded.append((p["ticker"], p["as_of"],
                                 "non-finite score difference (naive %r, challenger %r)" % (p["is_naive"], p["is_ch"])))
            continue
        e = d.setdefault(p["as_of"], {"rows": []})
        e["rows"].append((p["ticker"], diff))
    total = sum(c for e in d.values() for _, c in e["rows"])
    out = []
    for date, e in d.items():
        contrib = sum(c for _, c in e["rows"])
        pos = sorted((c for _, c in e["rows"]), reverse=True)
        mv, vol = index_stats(series, date)
        xs, nxs = xs_mean_abs(by_t, date)
        out.append({"date": date, "contribution": contrib,
                    "share": contrib / total if total else None,
                    "n_rows": len(e["rows"]),
                    "n_tickers": len({t for t, _ in e["rows"]}),
                    "top_row_share": (pos[0] / contrib) if contrib > 0 and pos else None,
                    "top_ticker": max(e["rows"], key=lambda r: r[1])[0],
                    "xs_mean_abs": xs, "xs_n": nxs,
                    "egx30_move": mv, "egx30_vol20": vol})
    out.sort(key=lambda r: -r["contribution"])
    return out, total


def _f(v, nd=3):
    return "n/a" if v is None else "%.*f" % (nd, v)


def summary(rows, base):
    keys = ("n_rows", "xs_mean_abs", "egx30_vol20")
    s = {k: median([r[k] for r in rows]) for k in keys}
    s["egx30_abs_move"] = median([abs(r["egx30_move"]) if r["egx30_move"] is not None else None for r in rows])
    # 1025a d-1: no observed index move means the share is unavailable (None, printed n/a, null in
    # JSON), not 0.0
    _obs = sum(1 for r in rows if r["egx30_move"] is not None)
    s["egx30_up_share"] = (sum(1 for r in rows if r["egx30_move"] is not None and r["egx30_move"] > 0)
                           / _obs) if _obs else None
    s["top_row_share"] = median([r["top_row_share"] for r in rows])
    s["with_index"] = sum(1 for r in rows if r["egx30_move"] is not None)
    s["n_dates"] = len(rows)
    return s


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", required=True)
    ap.add_argument("--regime", default="post", choices=("post", "pre"))
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    by_t = S.load(a.history, [])
    allp = S.screen_pairs(by_t)[MODEL]
    pairs = [p for p in allp if p["horizon"] == HORIZON and p["regime"] == a.regime]
    series = load_index()
    excluded = []
    table, total = date_table(pairs, by_t, series, excluded)
    top, rest = table[:a.top], table[a.top:]
    print("COUNTS regime %s: rows %d, date clusters %d, tickers %d, total contribution %s"
          % (a.regime, len(pairs), len(table), len({p["ticker"] for p in pairs}), _f(total, 4)))
    print("EXCLUDED rows (score difference not finite, not summed): %d" % len(excluded))
    for t, dte, why in excluded:
        print("  excluded row: %s %s: %s" % (t, dte, why))
    print("top %d dates by contribution (share of total %s); EGX30 series %s..%s"
          % (a.top, _f(sum(r["contribution"] for r in top) / total if total else None),
             series[0][0], series[-1][0]))
    print("date        contrib  share  rows tick top_row_sh top_ticker  xs_mean|r|%% (n)  egx30_move%%  egx30_vol20")
    for r in top:
        print("%s %8s %6s %4d %4d %9s  %-9s  %8s (%2d)  %9s  %9s" % (
            r["date"], _f(r["contribution"], 3), _f(r["share"]), r["n_rows"], r["n_tickers"],
            _f(r["top_row_share"], 2), r["top_ticker"], _f(r["xs_mean_abs"], 2), r["xs_n"],
            _f(r["egx30_move"], 2), _f(r["egx30_vol20"], 4)))
    st, sr = summary(top, table), summary(rest, table)
    print("MEDIANS (top %d dates vs the other %d dates of the regime)" % (len(top), len(rest)))
    for k in ("n_rows", "xs_mean_abs", "egx30_abs_move", "egx30_vol20", "top_row_share"):
        print("  %-15s top %s  other %s" % (k, _f(st[k], 4), _f(sr[k], 4)))
    print("  egx30 up-share  top %s (%d with index)  other %s (%d with index)"
          % (_f(st["egx30_up_share"], 2), st["with_index"], _f(sr["egx30_up_share"], 2), sr["with_index"]))
    pr = lambda rows: median([r["contribution"] / r["n_rows"] for r in rows])
    print("  contribution per row  top %s  other %s" % (_f(pr(top), 3), _f(pr(rest), 3)))
    print("  dates with >= 5 rows: top %d of %d, other %d of %d; positive-contribution dates: top %d of %d, other %d of %d"
          % (sum(1 for r in top if r["n_rows"] >= 5), len(top), sum(1 for r in rest if r["n_rows"] >= 5), len(rest),
             sum(1 for r in top if r["contribution"] > 0), len(top), sum(1 for r in rest if r["contribution"] > 0), len(rest)))
    allxs = [r["xs_mean_abs"] for r in table]
    allvol = [r["egx30_vol20"] for r in table]
    print("percentile rank of each top date within all %d dates (xs_mean|r|, egx30_vol20):" % len(table))
    print("  " + "; ".join("%s %s/%s" % (r["date"], _f(pct_rank(r["xs_mean_abs"], allxs), 2),
                                        _f(pct_rank(r["egx30_vol20"], allvol), 2)) for r in top))
    months = {}
    for r in top:
        months[r["date"][:7]] = months.get(r["date"][:7], 0) + 1
    print("top dates by month: " + ", ".join("%s x%d" % kv for kv in sorted(months.items())))
    tk = {}
    for r in top:
        tk[r["top_ticker"]] = tk.get(r["top_ticker"], 0) + 1
    print("largest-contributing ticker on each top date: " + ", ".join("%s x%d" % kv for kv in sorted(tk.items(), key=lambda x: -x[1])))
    print("Not joined: disclosure counts (no per-ticker disclosure history for these dates in the repository).")
    if a.json:
        # 1025g g-1: the whole payload is serialised strictly BEFORE the file is opened, so a NaN/Infinity
        # (for example a finite-row sum that overflows) raises instead of reaching the file as a literal
        payload = json.dumps({"descriptive": True, "regime": a.regime, "total_contribution": total,
                              "excluded_rows": [list(x) for x in excluded],
                              "top_summary": st, "rest_summary": sr, "table": table}, indent=1, allow_nan=False)
        with open(a.json, "w", encoding="utf-8") as fh:
            fh.write(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
