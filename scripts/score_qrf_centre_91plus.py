#!/usr/bin/env python3
"""QRF centre scoring on cells 91-102 (INS-IMPROVE-179). The one scoring
registered in docs/round175_qrf_design_prereg.md. Stdlib only. Descriptive:
counts first, no verdict word, no keep rule applied (2 cutoff clusters are
under the 10-cluster bar, so nothing here is a keep decision).

Candidate: the band CENTRE is the QRF predicted median (percent), the
half-width stays frozen v2's (k x v2 sigma x sqrt(sessions) x risk mult, as
replay_band_candidates.half_pct). Frozen v2 is the same band with centre 0,
scored on the same rows. RangeSkill is 1 - mean Winkler IS / mean naive IS.

Fit: expanding walk-forward. For a scored cutoff date c and horizon h the
training rows are dense ticker-session rows (every price bar of every ticker
with a disclosure file) whose window (s, s+h] ends on or before c. Seed
20261125, 100 trees (scripts/qrf_centre.py defaults). One fit per
(cutoff, horizon), reused for every ticker of that cutoff.

Design choices made here (not specified by the dispatch):
  * sessions are each ticker's own price bars from 2021-12-01; an item whose
    Sun-Thu session date has no bar rolls to the next bar (holiday tolerance,
    design 175 section 2);
  * the training target is the move in adjusted close over h bars, so a
    split does not enter as a return; the scored real move is the capture's
    realised_move_pct as everywhere else;
  * a scored row needs a usable feature vector (qrf_centre.to_vector);
    NVDA has no disclosure file and rows without a usable vector are dropped
    and listed one by one.

Refuses any cell outside 91-102, any reps other than 5000, any seed other
than 20261125. Cells 1-90 are never scored.
"""
import argparse
import bisect
import csv
import datetime as dt
import json
import math
import os
import random
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import qrf_centre as Q  # noqa: E402
import disclosure_counts as DC  # noqa: E402
import regime_macro_tilt_shadow as RM  # noqa: E402
import replay_band_candidates as R  # noqa: E402
import score_adoption_594 as A  # noqa: E402
import backtest_score as bs  # noqa: E402
import backtest as BT  # noqa: E402
import ensemble as ens_mod  # noqa: E402

MIN_CELL, MAX_CELL = 91, 102
HORIZONS = A.HORIZONS
SESSIONS = Q.HORIZONS            # day 1, week 5, month 21
SEED = A.DEFAULT_SEED
REPS = A.DEFAULT_REPS
BAR_START = "2021-12-01"


class MissingSession(ValueError):
    """A known EGX price-feed repair date is absent from the store."""


def load_bars(store, ticker):
    """[(date, adjclose or None)] from STORE/<SYM>_CA.csv (NVDA.csv), from BAR_START.
    1006p #5: a bar with a missing, invalid, non-finite or non-positive adjclose is KEPT with adjclose
    None (the base behaviour), never dropped: dropping it compressed the list, and training_pool indexes
    bars[i + k] by position, so a dropped Monday made a day target starting Sunday span two sessions.
    Windows touching a None endpoint are skipped by training_pool."""
    stem = ticker.replace(".", "_")
    path = os.path.join(store, stem + ".csv")
    if not os.path.exists(path):
        return None
    out = []
    seen = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if r.get("date"):
                seen.append(r["date"])
            d = r.get("date")
            if not d or d < BAR_START:
                continue
            try:
                v = float(r["adjclose"])
            except (ValueError, KeyError, TypeError):
                v = None
            if v is not None and not (math.isfinite(v) and v > 0):
                v = None
            out.append((d, v))
    have = {d for d, _ in out}
    key = ticker.upper()
    for d in sorted(BT.EGX_CLOSE_REPAIRS):
        if (key in BT.EGX_CLOSE_REPAIRS[d] and d >= BAR_START and d not in have
                and seen and min(seen) < d < max(seen)):
            raise MissingSession("%s has no row for %s, a known price repair session; refusing positional labels"
                                 % (ticker, d))
    return out


def counts_by_bar(counts, dates):
    """Move session-date counts onto bar dates (first bar on or after).
    1006j j-4: a bar that absorbs a session the harvest only PARTLY covered is itself partial. The
    result carries `first_full_bar`, the first bar whose bucket (previous bar, bar] holds no count key
    and no trading weekday before the first fully covered session of the harvest start, and which is
    not itself before it; Q.effective_start honours it. None when no start is known (a plain dict)."""
    out = DC.TickerCounts()
    out.start = getattr(counts, "start", None)   # 1006f f-1: keep the harvest start
    out.end = getattr(counts, "end", None)       # 1006i i-1: and its coverage end
    out.end_unknown = bool(getattr(counts, "end_unknown", False))   # 1006u F9: and an unknown coverage end
    first_key = {}
    for d, n in counts.items():
        j = bisect.bisect_left(dates, d)
        if j < len(dates):
            out[dates[j]] = out.get(dates[j], 0) + n
            if dates[j] not in first_key or d < first_key[dates[j]]:
                first_key[dates[j]] = d
    full = DC.first_full_session(out.start) if out.start else None
    out.first_full_bar = None
    if full is not None:
        for j, b in enumerate(dates):
            partial = first_key.get(b, b) < full      # a key is <= its bar, so this also covers b < full
            if j == 0:
                # 1006k k-2: the first bar's bucket has no known lower boundary (the previous bar is not in
                # the series), so a partially covered session before it cannot be ruled out. Never full.
                partial = True
            if not partial and j > 0:
                d = dt.date.fromisoformat(dates[j - 1]) + dt.timedelta(days=1)
                last = dt.date.fromisoformat(b)
                while d < last and not partial:     # an absent bar date's own session, even with no count
                    partial = d.weekday() in DC.TRADING_DAYS and d.isoformat() < full
                    d += dt.timedelta(days=1)
            if not partial:
                out.first_full_bar = b
                break
    return out


def dense_features(cb, dates, decisions, cpi):
    """Per bar index, the same feature dict qrf_centre.build_features gives
    for that index, computed from one prefix sum per ticker."""
    n = len(dates)
    pre = [0]
    for s in dates:
        pre.append(pre[-1] + cb.get(s, 0))
    # 1006a F3: prefix of the prefix sums, so the mean trailing-21 count over
    # [i-HIST, i) is O(1) per bar (integer sums, exact).
    pp = [0]
    for v in pre:
        pp.append(pp[-1] + v)
    ok = [d for d in decisions if RM.usable_decision(d)]
    start = Q.effective_start(cb)   # 1006f f-1: measured history, not the constant alone
    e_end = Q.effective_end(cb)     # 1006i i-1: sessions after the coverage end are unmeasured
    end_unknown = bool(getattr(cb, "end_unknown", False))   # 1006u F9
    out = []
    for i in range(n):
        d5 = pre[i + 1] - pre[max(0, i + 1 - 5)] if i + 1 >= 5 else None
        d21 = pre[i + 1] - pre[max(0, i + 1 - 21)] if i + 1 >= 21 else None
        r21 = None
        if i >= Q.HIST + 20 and dates[i - Q.HIST - 20] >= start:
            a_, b_ = i - Q.HIST, i
            tot = (pp[b_ + 1] - pp[a_ + 1]) - (pp[b_ - 20] - pp[a_ - 20])   # sum of pre[j+1] - pre[j-20], j in [a_, b_)
            m = tot / float(Q.HIST)
            if m > 0 and d21 is not None:
                r21 = d21 / m
        as_of = dates[i]
        if end_unknown or (e_end is not None and as_of > e_end):
            d5 = d21 = r21 = None    # 1006u F9: unknown coverage end: nothing is measured
        reg = RM.regime_from_decisions(decisions, as_of)
        prior = [d for d in ok if d["published_date"] < as_of]
        since = None
        if prior:
            last = max(d["published_date"] for d in prior)
            since = i + 1 - bisect.bisect_right(dates, last)   # 1006g g-5, as qrf_centre.build_features
        cv, cc = Q.cpi_at(cpi, as_of)
        out.append({"d5": d5, "d21": d21, "r21": r21,
                    "regime": None if reg is None else Q.REGIMES[reg],
                    "since_dec": since, "cpi": cv, "cpi_chg": cc})
    return out


def training_pool(store, counts, decisions, cpi, undefined=None):
    """({horizon: [(maturity_date, vector, target_pct)]}, per-ticker info). 1006 round 2 (P2): `undefined`
    (optional dict) receives {ticker: n} for the bar rows whose feature vector is undefined (to_vector None);
    those rows stay out of the pool, as before, but are now counted instead of vanishing."""
    pool = {h: [] for h in SESSIONS}
    info = {}
    for t in sorted(counts):
        bars = load_bars(store, t)
        if not bars:
            info[t] = "no price file"
            continue
        dates = [b[0] for b in bars]
        feats = dense_features(counts_by_bar(counts[t], dates), dates,
                               decisions, cpi)
        n_used = 0
        for i, f in enumerate(feats):
            v = Q.to_vector(f)
            if v is None:
                if undefined is not None:
                    undefined[t] = undefined.get(t, 0) + 1
                continue
            n_used += 1
            for h, k in SESSIONS.items():
                # 1006p #5: skip a window with a None endpoint (the base unmeasurable_adjustment rule)
                if i + k < len(bars) and bars[i][1] is not None and bars[i + k][1] is not None:
                    y = (bars[i + k][1] / bars[i][1] - 1.0) * 100.0
                    pool[h].append((dates[i + k], v, y))
        info[t] = n_used
    return pool, info


def scored_vector(store, t, as_of, counts, decisions, cpi):
    """(vector or None, reason or None) at the last bar on or before as_of."""
    if t not in counts:
        return None, "no disclosure file"
    bars = load_bars(store, t)
    if not bars:
        return None, "no price file"
    dates = [b[0] for b in bars]
    i = bisect.bisect_right(dates, as_of) - 1
    if i < 0:
        return None, "no bar on or before as_of"
    f = dense_features(counts_by_bar(counts[t], dates), dates, decisions, cpi)[i]
    # 1006c c-4: disclosure windows stay aligned to the last bar, but the CPI release and its change
    # are those published by the scored cutoff (as_of), not by the last bar: a release on a day with
    # no bar (as_of Friday, last bar Thursday) is included. as_of equal to the bar date changes nothing.
    f["cpi"], f["cpi_chg"] = Q.cpi_at(cpi, as_of)
    v = Q.to_vector(f)
    if v is None:
        return None, "feature undefined: " + ",".join(
            k for k in ("d5", "d21", "r21", "regime", "since_dec") if f[k] is None)
    return v, None


def caps_in(roots, lo, hi, rejects=None):
    """1006g g-1/g-2, 1006p #6/B15: captures of cells lo..hi, found RECURSIVELY under every root
    (A.find_captures walks each root with os.walk, so a worker-runs/<date>/run-cell91/backtest/<cutoff>/<T>
    layout is found, not only root/<d1>/<d2>). Both cell bounds are applied inside find_captures BEFORE it
    keeps one path per (cutoff, ticker), so a lexically later cell (say cell 103) cannot win the dedup and
    hide the eligible cell 102 capture. A rejects list collects incomplete in-range captures with a reason."""
    return [c for c in A.find_captures(list(roots), lo, hi, rejects)
            if A.cell_number(c) is not None and lo <= A.cell_number(c) <= hi]


def _model_code_id():
    """Stable digest of the code that controls cached predictions."""
    import hashlib
    with open(Q.__file__, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def fingerprint(tr, n_trees, need):
    """Digest of model inputs, including registered seed and source code."""
    import hashlib
    h = hashlib.sha256()
    h.update(json.dumps([tr, n_trees, SEED, _model_code_id(), sorted(need.items()), Q.LEAF_RULE],
                        sort_keys=True, allow_nan=False, default=repr).encode("utf-8"))
    return h.hexdigest()


def centres(rows, pool, store, counts, decisions, cpi, n_trees=100,
            cache=None, save=None):
    """(pairs, dropped lines, fit info). One fit per (as_of, horizon).
    cache {"a h": {"n": training rows, "c": {ticker: centre}}} lets a run
    that hit a time limit resume: a (cutoff, horizon) whose tickers are all
    cached is not refitted. The cached value is the same deterministic
    prediction a fresh fit gives (fixed seed); save(cache) persists it."""
    cache = {} if cache is None else cache
    usable, dropped = [], []
    for r in rows:
        a, h = str(r["as_of"])[:10], r["horizon"]
        tag = "%s %s %s" % (r["ticker"], a, h)
        if not r.get("v2_sigma"):
            dropped.append("excluded row %s: missing or zero v2_sigma" % tag)
            continue
        x, why = scored_vector(store, r["ticker"], a, counts, decisions, cpi)
        if x is None:
            dropped.append("excluded row %s: %s" % (tag, why))
            continue
        usable.append((r, a, h, x))
    keys = sorted({(a, h) for _, a, h, _ in usable})
    for a, h in keys:
        key = "%s %s" % (a, h)
        need = {r["ticker"]: x for r, aa, hh, x in usable if (aa, hh) == (a, h)}
        ent = cache.setdefault(key, {"n": None, "c": {}})
        tr = [(v, y) for (m, v, y) in pool[h] if m <= a]
        fp = fingerprint(tr, n_trees, need)
        if ent["n"] is not None and ent.get("fp") == fp and all(t in ent["c"] for t in need):
            continue
        if ent.get("fp") != fp:
            ent["c"] = {}      # inputs changed (or an old cache without a fingerprint): refit
        ent["fp"] = fp
        ent["n"] = len(tr)
        if tr:
            model = Q.QRF(n_trees=n_trees, seed=SEED).fit(
                [v for v, _ in tr], [y for _, y in tr])
            for t, x in need.items():
                ent["c"][t] = model.quantile(x, 0.5)
        if save:
            save(cache)
    pairs = []
    for r, a, h, x in usable:
        ent = cache["%s %s" % (a, h)]
        if r["ticker"] not in ent["c"]:
            dropped.append("excluded row %s %s %s: no training rows" % (r["ticker"], a, h))
            continue
        c = ent["c"][r["ticker"]]
        v2h = R.half_pct(r["v2_sigma"], h, ens_mod.V2_BAND_K[h], r["mult"])
        pairs.append({
            "ticker": r["ticker"], "as_of": a, "horizon": h, "centre": c,
            "half": v2h, "real": r["real"],
            "is_naive": R.row_is(r, r["naive_half"]),
            "is_v2": R.row_is(r, v2h),
            "is_ch": bs.winkler_is(r["real"], c - v2h, c + v2h),
            "in_v2": abs(r["real"]) <= v2h,
            "in_ch": abs(r["real"] - c) <= v2h})
    # 1006n G4: only the (as_of, horizon) fits this run actually used; inactive cache entries stay in the
    # cache (and the saved file) but are not reported as this run's training rows.
    fit_info = {"%s %s" % (a, h): cache["%s %s" % (a, h)]["n"] for a, h in keys}
    return pairs, dropped, fit_info


def boot(pairs, reps, seed):
    groups = {}
    for p in pairs:
        groups.setdefault(p["as_of"], []).append(p)
    keys = sorted(groups)
    rng = random.Random(seed)
    sk, cov, dl = [], [], []
    for _ in range(reps if keys else 0):
        draw = []
        for _ in keys:
            draw.extend(groups[rng.choice(keys)])
        cov.append(sum(p["in_ch"] for p in draw) / len(draw))
        a, b = A.range_skill(draw, "ch"), A.range_skill(draw, "v2")
        if a is None or b is None:
            continue
        sk.append(a)
        dl.append(a - b)
    return sk, cov, dl


def evaluate(pairs, reps, seed):
    res = {}
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        n = len(hp)
        sk, cov, dl = boot(hp, reps, seed)
        a, b = A.range_skill(hp, "ch"), A.range_skill(hp, "v2")
        res[h] = {
            "n": n, "cutoffs": len({p["as_of"] for p in hp}),
            "tickers": len({p["ticker"] for p in hp}),
            "cov_qrf": sum(p["in_ch"] for p in hp) / n if n else None,
            "cov_v2": sum(p["in_v2"] for p in hp) / n if n else None,
            "rs_qrf": a, "rs_v2": b,
            "rs_qrf_ci_cutoff": list(A.percentile_ci(sk)),
            "cov_qrf_ci_cutoff": list(A.percentile_ci(cov)),
            "delta": (a - b) if a is not None and b is not None else None,
            "delta_ci_cutoff": list(A.percentile_ci(dl)),
            "boot_draws_with_skill": len(sk)}
    return res


def f3(v):
    return "n/a" if v is None else "%.3f" % v


def split_repairs(repairs, pairs):
    """1006y F7: (repairs of captures with a scored pair, the rest). A capture dir is .../<as_of>/<TICKER>;
    a rebuilt-window notice is "<capture dir>: realised window rebuilt ...". The REPAIRS heading claims
    "rows still scored", so only the first list goes under it."""
    keys = {(str(p["ticker"]).upper(), str(p["as_of"])[:10]) for p in pairs}
    def scored(g):
        cap = os.path.normpath(str(g).split(": realised window rebuilt", 1)[0])
        return (os.path.basename(cap).upper(), os.path.basename(os.path.dirname(cap))) in keys
    return [g for g in repairs if scored(g)], [g for g in repairs if not scored(g)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--store", required=True, help="OHLCV store dir")
    ap.add_argument("--harvest", required=True)
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--cpi", required=True)
    ap.add_argument("--min-cell", type=int, default=MIN_CELL)
    ap.add_argument("--max-cell", type=int, default=MAX_CELL)
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", default=None)
    ap.add_argument("--cache", default=None,
                    help="resume file for the per-(cutoff, horizon) predictions")
    a = ap.parse_args(argv)
    if not (MIN_CELL <= a.min_cell <= a.max_cell <= MAX_CELL):
        print("refusing: scoring covers cells %d-%d only" % (MIN_CELL, MAX_CELL))
        return 2
    if a.reps != REPS or a.seed != SEED:
        print("refusing: --reps %d and --seed %d are registered" % (REPS, SEED))
        return 2
    decisions, rej = RM.load_decisions(a.decisions)
    cpi_skipped = []
    cpi = Q.load_cpi(a.cpi, cpi_skipped)
    counts = DC.load_counts(a.harvest)
    # 1006p B7: a rejects list collects an incomplete in-range capture (find_captures records one only
    # when it is given a list) so the EXCLUSIONS report names it instead of dropping it silently.
    # 1006p B6: a repairs list keeps a retained capture's rebuilt-window notice out of the exclusions.
    rejects, repairs = [], []
    caps = caps_in(a.captures, a.min_cell, a.max_cell, rejects)   # 1006o caps_in: the 05:11 decision
    rows, gaps = R.build_rows(caps, caps, repairs)
    undefined = {}
    pool, tinfo = training_pool(a.store, counts, decisions, cpi, undefined)
    cache = {}
    if a.cache and os.path.exists(a.cache):
        with open(a.cache, encoding="utf-8") as f:
            cache = json.load(f)

    def save(c):
        if a.cache:
            with open(a.cache + ".tmp", "w", encoding="utf-8") as f:
                json.dump(c, f, allow_nan=False)
            os.replace(a.cache + ".tmp", a.cache)
    pairs, dropped, fit_info = centres(rows, pool, a.store, counts, decisions,
                                       cpi, cache=cache, save=save)
    ex = ["excluded: %s" % r_ for r_ in rejects] + ["excluded: %s" % g for g in gaps] + dropped
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d exclusions=%d decisions_usable=%d rejected=%d"
          % (len(caps), len(rows), len(pairs), len(ex), len(decisions), rej))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    Q.print_cpi_skipped(cpi_skipped)
    print("TRAINING (rows per scored cutoff and horizon, walk-forward)")
    for k in sorted(fit_info):
        print("  %s: %d" % (k, fit_info[k]))
    print("TRAINING TICKERS (usable feature rows)")
    for t in sorted(tinfo):
        print("  %s: %s" % (t, tinfo[t]))
    print("TRAINING BAR ROWS WITH AN UNDEFINED FEATURE VECTOR (left out of the pool): %d" % sum(undefined.values()))
    for t in sorted(undefined):
        print("  %s: %d" % (t, undefined[t]))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    # 1006y F7: the heading claims "rows still scored", so it lists only the repairs of captures that
    # produced a scored pair (capture dir = .../<as_of>/<TICKER>). A rebuilt-window notice for a capture
    # whose rows were all excluded above is printed apart, under its own heading.
    repairs_scored, repairs_unscored = split_repairs(repairs, pairs)
    print("REPAIRS (rows still scored, listed separately from exclusions): %d" % len(repairs_scored))
    print("\n".join("repaired: %s" % g for g in repairs_scored))
    if repairs_unscored:
        print("REPAIR NOTICES FOR CAPTURES WITH NO SCORED ROW (the capture is excluded above): %d" % len(repairs_unscored))
        print("\n".join("not scored: %s" % g for g in repairs_unscored))
    res = evaluate(pairs, a.reps, a.seed)
    print("DESCRIPTIVE ONLY cells %d-%d, QRF centre with frozen v2 width, %d reps seed %d, "
          "cutoff-clustered bootstrap" % (a.min_cell, a.max_cell, a.reps, a.seed))
    for h in HORIZONS:
        c = res[h]
        print("%s: n=%d, %d cutoffs, %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
        print("  QRF centre: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
            f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
            f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  frozen v2: coverage %s RangeSkill %s" % (f3(c["cov_v2"]), f3(c["rs_v2"])))
        print("  QRF minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
            f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "results": res, "excluded": ex, "repairs": [str(g) for g in repairs_scored],
                       "repairs_unscored": [str(g) for g in repairs_unscored],
                       "training_rows": fit_info, "training_tickers": tinfo, "training_undefined_rows": undefined,
                       "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
