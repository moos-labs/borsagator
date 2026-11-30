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
import ensemble as ens_mod  # noqa: E402
import backtest as BT  # noqa: E402   (986k k-3: the one EGX_CLOSE_REPAIRS table)

MIN_CELL, MAX_CELL = 91, 102
HORIZONS = A.HORIZONS
SESSIONS = Q.HORIZONS            # day 1, week 5, month 21
SEED = A.DEFAULT_SEED
REPS = A.DEFAULT_REPS
BAR_START = "2021-12-01"


class MissingSession(ValueError):
    """986k k-3 (restored, 1005v v-2): a session the repair table KNOWS the price feed lost is absent."""


def load_bars(store, ticker):
    """[(date, adjclose, close)] from STORE/<SYM>_CA.csv (NVDA.csv), from BAR_START.
    1005r-review r-1: a session whose adjclose is missing, non-finite or non-positive STAYS in the
    sequence with adjclose None (its date is a session); it is never dropped, since dropping it would
    compress the session positions (a one-session target would span two sessions, week and month
    targets too many). Windows touching it are unusable: see unmeasurable_adjustment.
    1005v v-2: a session with NO row at all is a different case (nothing marks it, and the next
    bar would stand in for it). A date in scripts/backtest.py EGX_CLOSE_REPAIRS for this ticker
    (2024-05-01, 2024-07-01), on or after BAR_START and strictly inside the file's date range,
    with no row, is refused loudly (MissingSession) before any label is built. Design choice
    (mine, as on main): refuse, do not repair, since the repair table holds RAW closes and this
    series is adjclose. No other absent date is treated as missing (there is no session calendar
    here to tell a holiday from a lost session)."""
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
            try:
                v = float(r["adjclose"])
            except (ValueError, KeyError, TypeError):
                v = None
            try:
                c = float(r["close"])
            except (ValueError, KeyError, TypeError):
                c = None
            if c is not None and not (math.isfinite(c) and c > 0):
                c = None
            if v is not None and not (math.isfinite(v) and v > 0):
                v = None
            if r["date"] >= BAR_START:
                out.append((r["date"], v, c))   # 1005a-9: close kept to detect adjustment events
    have = {b[0] for b in out}
    key = ticker.upper()
    for d in sorted(BT.EGX_CLOSE_REPAIRS):
        if (key in BT.EGX_CLOSE_REPAIRS[d] and d >= BAR_START and d not in have
                and seen and min(seen) < d < max(seen)):
            raise MissingSession(
                "%s has no row for %s, a session the price feed is known to have lost "
                "(scripts/backtest.py EGX_CLOSE_REPAIRS); refusing: the next bar would stand in "
                "for it and shift every label over the gap" % (ticker, d))
    return out


def has_dividend_gap(b0, b1):
    """1005a-9: True when the adjusted-close factor (adjclose / close) differs
    between two bars, i.e. a dividend or split adjustment falls inside the
    window. The scored target is the ledger's realised move, which dividend-gap
    rows are excluded from (prereg section 4), so the training label must not
    be an adjusted-close move for such a window. A bar with no usable close
    cannot be tested: see unmeasurable_adjustment (1005q q-1)."""
    if b0[2] is None or b1[2] is None:
        return False
    return abs((b1[1] / b1[2]) / (b0[1] / b0[2]) - 1.0) > 1e-6


def unmeasurable_adjustment(b0, b1):
    """1005q q-1 (and 1005r-review r-1: also an endpoint without a usable adjclose): True when either endpoint lacks a usable close, so whether a
    dividend or split adjustment falls inside the window cannot be measured.
    Such a window is no training label: the adjusted-close move may differ from
    the ledger's realised move, and treating it as free of adjustments would be
    a guess."""
    return b0[1] is None or b1[1] is None or b0[2] is None or b1[2] is None


FEATURES = ("d5", "d21", "r21", "regime", "since_dec")   # the features to_vector requires


def counts_by_bar(counts, dates):
    """Move session-date counts onto bar dates (first bar on or after)."""
    out = DC.TickerCounts()
    out.start = getattr(counts, "start", None)   # 986i / 1005v v-3: keep the harvest start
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
    ok = [d for d in decisions if RM.usable_decision(d)]
    start = Q.effective_start(cb)   # 1005v v-3: measured history (DATA_START or the harvest start)
    out = []
    for i in range(n):
        d5 = pre[i + 1] - pre[max(0, i + 1 - 5)] if i + 1 >= 5 else None
        d21 = pre[i + 1] - pre[max(0, i + 1 - 21)] if i + 1 >= 21 else None
        r21 = None
        # 1005n n-3: the same guard as qrf_centre.build_features (1005k k-1): every denominator
        # window needs measured history, so the earliest window's 20 extra look-back sessions must
        # also be on or after the ticker's effective start (v-3).
        if i >= Q.HIST + 20 and dates[i - Q.HIST - 20] >= start:
            m = Q.mean_21_session_count(pre, i)   # 1005i i-2: same registered denominator as build_features
            if m > 0 and d21 is not None:
                r21 = d21 / m
        as_of = dates[i]
        reg = RM.regime_from_decisions(decisions, as_of)
        prior = [d for d in ok if d["published_date"] < as_of]
        since = None
        if prior:
            last = max(d["published_date"] for d in prior)
            since = i + 1 - bisect.bisect_right(dates, last)
        cv, cc = Q.cpi_at(cpi, as_of)
        out.append({"d5": d5, "d21": d21, "r21": r21,
                    "regime": None if reg is None else Q.REGIMES[reg],
                    "since_dec": since, "cpi": cv, "cpi_chg": cc})
    return out


def training_pool(store, counts, decisions, cpi, rejected=None):
    """({horizon: [(maturity_date, vector, target_pct)]}, per-ticker info).
    1005q q-2: when `rejected` is a list, one (ticker, date, missing features)
    tuple is appended for every bar whose feature vector is undefined (and so
    gives no training row), in ticker and bar order."""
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
        n_div = 0
        n_unm = 0
        for i, f in enumerate(feats):
            v = Q.to_vector(f)
            if v is None:
                if rejected is not None:
                    rejected.append((t, dates[i], tuple(x for x in FEATURES if f[x] is None)))
                continue
            n_used += 1
            for h, k in SESSIONS.items():
                if i + k < len(bars):
                    if unmeasurable_adjustment(bars[i], bars[i + k]):
                        n_unm += 1   # 1005q q-1: excluded and counted, never labelled
                        continue
                    if has_dividend_gap(bars[i], bars[i + k]):
                        n_div += 1   # excluded and counted, never labelled
                        continue
                    y = (bars[i + k][1] / bars[i][1] - 1.0) * 100.0
                    pool[h].append((dates[i + k], v, y))
        info[t] = n_used
        if n_div:
            info["%s dividend-gap windows excluded from the labels" % t] = n_div
        if n_unm:
            info["%s windows with an unmeasurable close excluded from the labels" % t] = n_unm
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
    f = dict(dense_features(counts_by_bar(counts[t], dates), dates, decisions, cpi)[i])
    # 1005t t-1: price-session and disclosure features stay at the last bar, but the CPI is the
    # latest one published on or before the cutoff itself (a Friday cutoff sees a Friday release).
    f["cpi"], f["cpi_chg"] = Q.cpi_at(cpi, as_of)
    v = Q.to_vector(f)
    if v is None:
        return None, "feature undefined: " + ",".join(
            k for k in ("d5", "d21", "r21", "regime", "since_dec") if f[k] is None)
    return v, None


def _model_code_id():
    """1005x F2: sha256 of the model source (scripts/qrf_centre.py, the module Q is loaded from). A
    change to the model code changes the fingerprint even when the training rows, config and
    predicted vectors are unchanged, so cached predictions of the previous model are not reused."""
    import hashlib
    with open(Q.__file__, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def fingerprint(tr, n_trees, need):
    """1005a-10/12: digest of everything a cached prediction depends on: the
    training rows (vector and target), the model config (trees, seed), the model
    source (1005x F2) and the predicted vectors per ticker. A cache entry is reused only when it matches."""
    import hashlib
    body = json.dumps({"tr": [[list(v), y] for v, y in tr], "n_trees": n_trees,
                       "seed": SEED, "model": _model_code_id(), "need": {t: list(x) for t, x in sorted(need.items())}},
                      sort_keys=True, allow_nan=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def split_gaps(gaps):
    """1005f f-3: a "realised window rebuilt" gap is a repair the row survives
    (the row is kept and scored); every other gap is an exclusion. Same rule
    as the conformal scorer's split_gaps. 1004k F1: classified by the
    R.RebuildNote type, never by message text (gap lines embed the raw capture
    path, so a path containing the marker words must not become a repair)."""
    rep = [g for g in gaps if isinstance(g, R.RebuildNote)]
    return rep, [g for g in gaps if not isinstance(g, R.RebuildNote)]


def gap_report(gaps, dropped):
    """(repairs, exclusion lines): only true exclusions are listed and counted."""
    repairs, excl = split_gaps(gaps)
    return repairs, ["excluded: %s" % g for g in excl] + list(dropped)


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
        if ent.get("fp") != fp:
            # 1005a-10: inputs or model config changed (or an old entry with
            # no fingerprint): the stored centres are stale, rebuild them.
            ent.clear()
            ent.update({"n": None, "c": {}, "fp": fp})
        if ent["n"] is not None and all(t in ent["c"] for t in need):
            continue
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
    # 1005e e-4 (986j J2 rule): only the current run's (as_of, horizon) keys are
    # reported; other cache entries stay in the cache.
    _run_keys = {"%s %s" % (a, h) for _r, a, h, _x in usable}
    fit_info = {k: v["n"] for k, v in cache.items() if k in _run_keys}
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
    caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell)
            if A.cell_number(c) is not None
            and a.min_cell <= A.cell_number(c) <= a.max_cell]
    rows, gaps = R.build_rows(caps, caps)
    rejected = []
    pool, tinfo = training_pool(a.store, counts, decisions, cpi, rejected)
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
    repairs, ex = gap_report(gaps, dropped)
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d exclusions=%d decisions_usable=%d rejected=%d"
          % (len(caps), len(rows), len(pairs), len(ex), len(decisions), rej))
    Q.print_cpi_skipped(cpi_skipped)
    print("REPAIRS (rows kept and scored; not exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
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
    print("TRAINING ROWS REJECTED FOR UNDEFINED FEATURES (every one listed: ticker, date, missing): %d" % len(rejected))
    print("\n".join("  %s %s: undefined %s" % (t, d, ",".join(m)) for t, d, m in rejected))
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
            json.dump({"descriptive": True, "results": res, "excluded": ex, "repairs": repairs,
                       "training_rows": fit_info, "training_tickers": tinfo, "cpi_skipped": cpi_skipped,
                       "training_rejected": [[t, d, list(m)] for t, d, m in rejected],
                       "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
