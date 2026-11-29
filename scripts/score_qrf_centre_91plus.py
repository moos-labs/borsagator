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
import hashlib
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
import ensemble as ens_mod  # noqa: E402
import backtest as BT  # noqa: E402   (986k k-3: the one EGX_CLOSE_REPAIRS table)

MIN_CELL, MAX_CELL = 91, 102
HORIZONS = A.HORIZONS
SESSIONS = Q.HORIZONS            # day 1, week 5, month 21
SEED = A.DEFAULT_SEED
REPS = A.DEFAULT_REPS
BAR_START = "2021-12-01"


class MissingSession(ValueError):
    """986k k-3: a session the repair table KNOWS the price feed lost is absent."""


def load_bars(store, ticker):
    """[(date, adjclose)] from STORE/<SYM>_CA.csv (NVDA.csv), from BAR_START;
    bars with a missing or non-positive adjclose are skipped.
    986k k-3: a skipped bar must not silently shift the session count (forward
    returns use bar offsets). A date in scripts/backtest.py EGX_CLOSE_REPAIRS
    for this ticker (2024-05-01, 2024-07-01), inside the file's date range but
    without a usable bar, is refused loudly (MissingSession). Design choice
    (mine): refuse, do not repair, because the repair table holds RAW closes and
    this series is adjclose, so inserting one would mix price bases. No other
    date is treated as missing."""
    stem = ticker.replace(".", "_")
    path = os.path.join(store, stem + ".csv")
    if not os.path.exists(path):
        return None
    out = []
    seen = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            seen.append(r.get("date"))
            try:
                v = float(r["adjclose"])
            except (ValueError, KeyError, TypeError):
                continue
            if r["date"] >= BAR_START and math.isfinite(v) and v > 0:
                out.append((r["date"], v))
    have = {d for d, _ in out}
    seen = [d for d in seen if d]
    key = ticker.upper()
    for d in sorted(BT.EGX_CLOSE_REPAIRS):
        if (key in BT.EGX_CLOSE_REPAIRS[d] and d >= BAR_START and d not in have
                and seen and min(seen) < d < max(seen)):
            raise MissingSession(
                "%s has no usable bar for %s, a session the price feed is known to have lost "
                "(scripts/backtest.py EGX_CLOSE_REPAIRS); refusing: offsets over the gap would "
                "shift every forward return" % (ticker, d))
    return out


def counts_by_bar(counts, dates):
    """Move session-date counts onto bar dates (first bar on or after)."""
    out = DC.TickerCounts()
    out.start = getattr(counts, "start", None)   # 986i: keep the harvest start
    for d, n in counts.items():
        j = bisect.bisect_left(dates, d)
        if j < len(dates):
            out[dates[j]] = out.get(dates[j], 0) + n
    return out


def dense_features(cb, dates, decisions, cpi):
    """Per bar index, the same feature dict qrf_centre.build_features gives
    for that index, computed from one prefix sum per ticker."""
    n = len(dates)
    pre = [0]
    for s in dates:
        pre.append(pre[-1] + cb.get(s, 0))
    # 986c P2: prefix of the prefix sums, so the mean trailing-21 count over
    # [i-HIST, i) is O(1) per bar (integer sums, exact).
    pp = [0]
    for v in pre:
        pp.append(pp[-1] + v)
    ok = [d for d in decisions if RM.usable_decision(d)]
    start = Q.effective_start(cb)   # 986i: measured history, not the constant alone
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
        reg = RM.regime_from_decisions(decisions, as_of)
        prior = [d for d in ok if d["published_date"] < as_of]
        since = None
        if prior:
            last = max(d["published_date"] for d in prior)
            since = i - bisect.bisect_right(dates, last) + 1   # 986e B: as qrf_centre.build_features
        cv, cc = Q.cpi_at(cpi, as_of)
        out.append({"d5": d5, "d21": d21, "r21": r21,
                    "regime": None if reg is None else Q.REGIMES[reg],
                    "since_dec": since, "cpi": cv, "cpi_chg": cc})
    return out


def training_pool(store, counts, decisions, cpi):
    """({horizon: [(maturity_date, vector, target_pct)]}, per-ticker info)."""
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
                continue
            n_used += 1
            for h, k in SESSIONS.items():
                if i + k < len(bars):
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
    v = Q.to_vector(f)
    if v is None:
        return None, "feature undefined: " + ",".join(
            k for k in ("d5", "d21", "r21", "regime", "since_dec") if f[k] is None)
    return v, None


def _fp(obj):
    return hashlib.sha256(json.dumps(
        obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _model_code_id():
    """Hash of the model source (scripts/qrf_centre.py): a model change must
    not reuse predictions cached under the old code."""
    with open(Q.__file__, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def train_identity(tr, n_trees, extra=None):
    """959x/986a G7: identity of one cached fit. Covers the model settings
    (n_trees, seed, extra such as quantile levels, the model source) and the
    EFFECTIVE training inputs (every (vector, target) row)."""
    return _fp({"n_trees": n_trees, "seed": SEED, "extra": extra,
                "model": _model_code_id(),
                "tr": [[list(v), y] for v, y in tr]})


def vector_identity(x):
    """Identity of one scored feature vector."""
    return _fp(list(x))


def stale_tickers(ent, tid, need, field):
    """Tickers of `need` ({ticker: vector}) whose cached value is not valid
    for this fit identity: no entry, or the entry or the scored vector was
    built from other inputs (missing fingerprints count as mismatched)."""
    if not isinstance(ent, dict) or ent.get("id") != tid:
        return sorted(need)
    vals, xs = ent.get(field) or {}, ent.get("xs") or {}
    return sorted(t for t, x in need.items()
                  if t not in vals or xs.get(t) != vector_identity(x))


def usable_rows(rows, store, counts, decisions, cpi):
    """([(row, as_of, horizon, vector)], dropped lines). A row is scorable
    when it has a v2 sigma and a usable feature vector."""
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
    return usable, dropped


def needs_fit(a, h, need, pool, cache, n_trees=100, field="c", extra=None):
    """986a G5: True when scoring (a, h) would still have to fit. No scorable
    ticker, or no training rows (nothing can be fitted), means complete."""
    if not need:
        return False
    tr = [(v, y) for (m, v, y) in pool[h] if m <= a]
    if not tr:
        return False
    return bool(stale_tickers(cache.get("%s %s" % (a, h)),
                              train_identity(tr, n_trees, extra), need, field))


def centres(rows, pool, store, counts, decisions, cpi, n_trees=100,
            cache=None, save=None):
    """(pairs, dropped lines, fit info). One fit per (as_of, horizon).
    cache {"a h": {"n": training rows, "id": fit identity, "c": {ticker:
    centre}, "xs": {ticker: vector identity}}} lets a run that hit a time
    limit resume. 986a G7: an entry is reused only when its identity (model
    settings, training inputs) and the ticker's scored vector match; anything
    else, including an entry with no fingerprints, is refitted. The cached
    value is the same deterministic prediction a fresh fit gives (fixed
    seed); save(cache) persists it."""
    cache = {} if cache is None else cache
    usable, dropped = usable_rows(rows, store, counts, decisions, cpi)
    keys = sorted({(a, h) for _, a, h, _ in usable})
    for a, h in keys:
        key = "%s %s" % (a, h)
        need = {r["ticker"]: x for r, aa, hh, x in usable if (aa, hh) == (a, h)}
        tr = [(v, y) for (m, v, y) in pool[h] if m <= a]
        tid = train_identity(tr, n_trees)
        ent = cache.get(key)
        if not isinstance(ent, dict) or ent.get("id") != tid:
            ent = cache[key] = {"n": None, "id": tid, "c": {}, "xs": {}}
        ent.setdefault("c", {})
        ent.setdefault("xs", {})
        stale = stale_tickers(ent, tid, need, "c")
        if not stale and ent["n"] is not None:
            continue
        ent["n"] = len(tr)
        if tr:
            model = Q.QRF(n_trees=n_trees, seed=SEED).fit(
                [v for v, _ in tr], [y for _, y in tr])
            for t in stale:
                ent["c"][t] = model.quantile(need[t], 0.5)
                ent["xs"][t] = vector_identity(need[t])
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
    # 986-3: only the fits of THIS run's keys; inactive cache entries stay in
    # `cache` for resume but are not reported as contributing.
    fit_info = {("%s %s" % (a, h)): cache["%s %s" % (a, h)]["n"]
                for a, h in keys if ("%s %s" % (a, h)) in cache}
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


def split_gaps(gaps):
    """986c P3: (rebuild notes, removed gap notes). A rebuilt capture stays in
    scoring, so it is not an exclusion. Told apart by record type
    (R.RebuildNote), as the width scorer does."""
    return ([g for g in gaps if isinstance(g, R.RebuildNote)],
            [g for g in gaps if not isinstance(g, R.RebuildNote)])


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
    cpi = Q.load_cpi(a.cpi)
    counts = DC.load_counts(a.harvest)
    caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell)
            if A.cell_number(c) is not None
            and a.min_cell <= A.cell_number(c) <= a.max_cell]
    rows, gaps = R.build_rows(caps, caps)
    pool, tinfo = training_pool(a.store, counts, decisions, cpi)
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
    rebuilt, removed = split_gaps(gaps)
    ex = ["excluded: %s" % g for g in removed] + dropped
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d exclusions=%d decisions_usable=%d rejected=%d"
          % (len(caps), len(rows), len(pairs), len(ex), len(decisions), rej))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    print("TRAINING (rows per scored cutoff and horizon, walk-forward)")
    for k in sorted(fit_info):
        print("  %s: %d" % (k, fit_info[k]))
    print("TRAINING TICKERS (usable feature rows)")
    for t in sorted(tinfo):
        print("  %s: %s" % (t, tinfo[t]))
    print("REBUILT WINDOWS (realised window rebuilt to 21 sessions; scored, not exclusions): %d" % len(rebuilt))
    print("\n".join("rebuilt: %s" % g for g in rebuilt))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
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
            json.dump({"descriptive": True, "results": res, "rebuilt_captures": [str(g) for g in rebuilt], "excluded": ex,
                       "training_rows": fit_info, "training_tickers": tinfo,
                       "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
