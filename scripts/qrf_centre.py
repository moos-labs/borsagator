#!/usr/bin/env python3
"""QRF centre experiment, fit and feature build (INS-IMPROVE-176).
Implements docs/round175_qrf_design_prereg.md. DESCRIPTIVE BUILD ONLY: no
returns are read, nothing is scored, no verdict word. Stdlib only.

Package choice: none. A Meinshausen (2006) quantile regression forest is
written here in pure Python (random.Random seeded 20261125). Reasons:
the worker venv and CI runners install only what requirements.txt pins
(pypdf), the harness rule is stdlib only, and a pure-Python forest is
bit-for-bit repeatable across platforms (Mersenne Twister and IEEE float
arithmetic, no BLAS or thread order). scikit-learn (BSD-3) plus the
quantile-forest package (BSD-3) were the alternatives: both need numpy
wheels per runner and their tie-breaking and thread order change across
versions. Cost accepted: slower fits (the data is a few tens of
thousands of rows).

Walk-forward rule: for a scored cutoff session c and horizon h a training
row at session s (window (s, s+h]) is eligible only when s + h <= c, so
no training window overlaps the forecast window (c, c+h].

Coverage CLI (no prices, no returns; cells 1-90 only, cells >= 91 are
never opened):
  python3 scripts/qrf_centre.py --cells backtest/cells --harvest DIR \\
      --decisions evaluation/macro_series/cbe_decisions.json \\
      --cpi evaluation/macro_series/cpi_annual_urban_headline.csv [--json OUT]
"""
import argparse
import bisect
import csv
import datetime as dt
import json
import math
import os
import random
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "benchmarks"))
import disclosure_counts as DC  # noqa: E402
import regime_macro_tilt_shadow as RM  # noqa: E402

SEED = 20261125
DATA_START = "2022-01-01"      # first date of the Mubasher harvest window
HIST = 250                     # sessions of own history behind r21
HORIZONS = {"day": 1, "week": 5, "month": 21}
MISSING = -1.0e9               # CPI missing is its own (lowest) level
REGIMES = {"hold": 0, "easing": 1, "tightening": 2}
FEATURES = ["d5", "d21", "r21", "regime", "since_dec", "cpi", "cpi_chg"]


# ---------------------------------------------------------------- QRF
class _Node:
    __slots__ = ("f", "t", "l", "r", "rows")

    def __init__(self):
        self.f = self.t = self.l = self.r = self.rows = None


def _build(X, y, idx, rng, mtry, min_leaf, max_depth, depth, nthr):
    node = _Node()
    if len(idx) < 2 * min_leaf or depth >= max_depth:
        node.rows = idx
        return node
    ys = [y[i] for i in idx]
    n = len(idx)
    tot = sum(ys)
    base = tot * tot / n
    nf = len(X[0])
    feats = rng.sample(range(nf), min(mtry, nf))
    best = (0.0, None, None)
    for f in feats:
        vals = sorted(set(X[i][f] for i in idx))
        if len(vals) < 2:
            continue
        if len(vals) - 1 > nthr:
            cand = [(vals[int(k * (len(vals) - 1) / nthr)]
                     + vals[int(k * (len(vals) - 1) / nthr) + 1]) / 2.0
                    for k in range(nthr)]
        else:
            cand = [(vals[k] + vals[k + 1]) / 2.0 for k in range(len(vals) - 1)]
        order = sorted(idx, key=lambda i: X[i][f])
        xs = [X[i][f] for i in order]
        pre = [0.0]
        for i in order:
            pre.append(pre[-1] + y[i])
        for t in cand:
            k = bisect.bisect_right(xs, t)
            if k < min_leaf or n - k < min_leaf:
                continue
            sl, sr = pre[k], tot - pre[k]
            gain = sl * sl / k + sr * sr / (n - k) - base
            if gain > best[0] + 1e-12:
                best = (gain, f, t)
    if best[1] is None:
        node.rows = idx
        return node
    node.f, node.t = best[1], best[2]
    li = [i for i in idx if X[i][node.f] <= node.t]
    ri = [i for i in idx if X[i][node.f] > node.t]
    node.l = _build(X, y, li, rng, mtry, min_leaf, max_depth, depth + 1, nthr)
    node.r = _build(X, y, ri, rng, mtry, min_leaf, max_depth, depth + 1, nthr)
    return node


# 1006m m-3: version tag of the leaf rule. It is part of every cache fingerprint
# (score_qrf_centre_91plus.fingerprint), so a cache written under the old bootstrap-index rule is refitted.
LEAF_RULE = "original-rows-per-leaf-1006m"


def _leaves(node):
    if node.rows is not None:
        yield node
        return
    yield from _leaves(node.l)
    yield from _leaves(node.r)


def _populate(tree, X):
    """1006m m-3: prediction leaves hold each ORIGINAL training row once (Meinshausen 2006, eq. 4 gives
    equal weight to the original observations in the leaf). The bootstrap only decides how the tree is
    built: its indices are discarded here and every original row, out-of-bag rows included, is routed
    through the finished tree. A bootstrap draw landed in a leaf by the same split rule, so no leaf is empty."""
    for lf in _leaves(tree):
        lf.rows = []
    for i in range(len(X)):
        _leaf(tree, X[i]).append(i)
    return tree


def _leaf(node, x):
    while node.rows is None:
        node = node.l if x[node.f] <= node.t else node.r
    return node.rows


class QRF:
    """Quantile regression forest. fit(X, y) then quantile(x, q)."""

    def __init__(self, n_trees=100, min_leaf=5, max_depth=12, mtry=None,
                 seed=SEED, nthr=16):
        self.n_trees, self.min_leaf, self.max_depth = n_trees, min_leaf, max_depth
        self.mtry, self.seed, self.nthr = mtry, seed, nthr
        self.trees, self.y = [], []

    def fit(self, X, y):
        if not X or len(X) != len(y):
            raise ValueError("fit needs equal-length non-empty X and y")
        if any(not math.isfinite(v) for v in y):
            raise ValueError("non-finite target")
        self.y = list(y)
        n, nf = len(X), len(X[0])
        mtry = self.mtry or max(1, nf // 3)
        self.trees = []
        for t in range(self.n_trees):
            rng = random.Random(self.seed * 1000003 + t)
            boot = [rng.randrange(n) for _ in range(n)]
            self.trees.append(_populate(_build(X, self.y, boot, rng, mtry, self.min_leaf,
                                               self.max_depth, 0, self.nthr), X))
        return self

    def weights(self, x):
        w = {}
        for tr in self.trees:
            rows = _leaf(tr, x)
            share = 1.0 / (len(rows) * len(self.trees))
            for i in rows:
                w[i] = w.get(i, 0.0) + share
        return w

    def quantile(self, x, q):
        """Weighted empirical quantile (smallest y with cumulative weight
        >= q) of the forest weights at x."""
        w = self.weights(x)
        acc = 0.0
        for i in sorted(w, key=lambda j: (self.y[j], j)):
            acc += w[i]
            if acc >= q - 1e-12:
                return self.y[i]
        return self.y[max(w, key=lambda j: self.y[j])]


# ------------------------------------------------------- calendar, features
def make_sessions(first_iso, last_iso):
    """Sun-Thu calendar between two dates (no holiday list; design 175
    section 2, tolerance not list). The price pack is not in the repo, so
    this is a stand-in calendar for coverage counts only."""
    d = dt.date.fromisoformat(first_iso)
    end = dt.date.fromisoformat(last_iso)
    out = []
    while d <= end:
        if d.weekday() in DC.TRADING_DAYS:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def eligible_training(sessions_idx, cutoff_idx, h):
    """Training session positions s with s + h <= cutoff_idx (window
    (s, s+h] ends on or before the cutoff close)."""
    return [s for s in sessions_idx if s + h <= cutoff_idx]


def load_cpi(path, skipped=None):
    """1005r-review r-3: a row needs a finite value, a valid publication date AND a valid observation
    date (canonical YYYY-MM-DD, a real calendar date); otherwise it is skipped here, never accepted and
    left to raise in cpi_at. When `skipped` is a list, one reason string per skipped row is appended."""
    rows = []
    with open(path, encoding="utf-8", newline="") as f:
        for n, r in enumerate(csv.DictReader(f), 2):
            try:
                v = float(r["value"])
            except (TypeError, ValueError, KeyError):
                if skipped is not None:   # 1005s s-2: every rejected row is recorded
                    skipped.append("CPI csv line %d: value %r is not a number (published %s)"
                                   % (n, r.get("value"), r.get("published_date")))
                continue
            if not math.isfinite(v):
                if skipped is not None:
                    skipped.append("CPI csv line %d: value %r is not finite (published %s)"
                                   % (n, r.get("value"), r.get("published_date")))
                continue
            if not RM.valid_date(r.get("published_date")):
                if skipped is not None:
                    skipped.append("CPI csv line %d: published_date %r is not a valid YYYY-MM-DD date (value %s)"
                                   % (n, r.get("published_date"), r.get("value")))
                continue
            # 1005 merge-forward (design choice, mine): the committed CPI csv stores the reference
            # MONTH as YYYY-MM (the 986 data). A canonical YYYY-MM is a valid observation month;
            # cpi_at reads only the year and month. Other forms (2023-5, empty, 2023-13-01) stay rejected.
            if not (RM.valid_date(r.get("observed_date")) or re.match(r"^\d{4}-(0[1-9]|1[0-2])$", str(r.get("observed_date")))):
                if skipped is not None:
                    skipped.append("CPI csv line %d: observed_date %r is not a valid YYYY-MM-DD date (published %s)"
                                   % (n, r.get("observed_date"), r.get("published_date")))
                continue
            rows.append({"value": v, "observed": r["observed_date"],
                         "published": r["published_date"]})
    rows.sort(key=lambda r: (r["observed"], r["published"]))
    return rows


def print_cpi_skipped(skipped):
    print("CPI ROWS SKIPPED AT LOAD (every one listed with its reason): %d" % len(skipped))
    print("\n".join("  " + s for s in skipped))


def cpi_at(cpi, as_of):
    """(latest CPI YoY published <= as_of, change vs the value 3 releases
    earlier) or (None, None) when absent; the change needs 4 releases."""
    # 1006r 4735943572: "latest" and "3 releases earlier" are by PUBLICATION order (a revised row
    # published later is the latest release), not observation-date order.
    ok = sorted((r for r in cpi if r["published"] <= as_of),
                key=lambda r: (r["published"], r["observed"]))
    if not ok:
        return None, None
    chg = ok[-1]["value"] - ok[-4]["value"] if len(ok) >= 4 else None
    return ok[-1]["value"], chg


def effective_start(per):
    """1006f f-1, 1006h: first session with FULLY measured counts for this ticker: the later of
    DATA_START and the first fully covered session of the harvest's stored --since (per.start, read by
    disclosure_counts.load_counts). A harvest narrowed with --since holds no older
    items, so earlier sessions are unmeasured, not zero. With no stored start (a
    plain dict, or no readable state) DATA_START applies."""
    s = getattr(per, "start", None)
    # 1006h: the first FULLY covered session (disclosure_counts.first_full_session, the 1006g g-4
    # rule), not the raw start: the session of the start date holds stamps the harvest dropped.
    full = DC.first_full_session(s) if s else None
    base = max(DATA_START, full) if full else DATA_START
    ffb = getattr(per, "first_full_bar", None)    # 1006j j-4: set by counts_by_bar after remapping to bar dates
    return max(base, ffb) if ffb else base


def effective_end(per):
    """1006i i-1: last session whose counts are FULLY measured: the last fully covered session of
    the harvest's coverage end (per.end, read by disclosure_counts.load_counts), or None when no
    end is known (a plain dict, or no readable finished_at): then no upper bound applies."""
    return DC.last_full_session(getattr(per, "end", None))


def build_features(counts_by_session, sessions, i, decisions, cpi):
    """Feature dict for session position i, point in time. Each value is a
    number or None (listed, never filled). counts_by_session is
    {session_iso: n} for the ticker."""
    pre = [0]
    for s in sessions:
        pre.append(pre[-1] + counts_by_session.get(s, 0))

    def win(k):
        return pre[i + 1] - pre[max(0, i + 1 - k)] if i + 1 >= k else None
    d5, d21 = win(5), win(21)
    r21 = None
    # 1006a F3: m is the mean TRAILING 21-session count over the HIST sessions
    # before i (sessions j in [i-HIST, i), window ending at j), as the
    # pre-registration says ("mean 21-session count over the preceding 250
    # sessions"): 1/HIST of the sum of those windows, not 21 x the mean daily
    # count over a differently sized span. The earliest window starts at
    # i-HIST-20, so that session must be on or after DATA_START.
    if i >= HIST + 20 and sessions[i - HIST - 20] >= effective_start(counts_by_session):
        m = sum(pre[j + 1] - pre[j + 1 - 21] for j in range(i - HIST, i)) / float(HIST)
        if m > 0 and d21 is not None:
            r21 = d21 / m
    as_of = sessions[i]
    # 1006i i-1: a session after the harvest's coverage end is unmeasured, not zero; every count
    # window here ends at session i, so the count features are undefined from there on.
    e_end = effective_end(counts_by_session)
    if getattr(counts_by_session, "end_unknown", False) or (e_end is not None and as_of > e_end):
        # 1006u F3: an end_unknown harvest has no known coverage end, so no session is measured
        # (effective_end is None there and the bound alone would never fire).
        d5 = d21 = r21 = None
    reg = RM.regime_from_decisions(decisions, as_of)
    since = None
    ok = [d for d in decisions if RM.usable_decision(d)
          and d["published_date"] < as_of]
    if ok:
        last = max(d["published_date"] for d in ok)
        since = i + 1 - bisect.bisect_right(sessions, last)   # 1006g g-5: sessions completed since publication (a non-session decision day counts the next session)
    cv, cc = cpi_at(cpi, as_of)
    return {"d5": d5, "d21": d21, "r21": r21,
            "regime": None if reg is None else REGIMES[reg],
            "since_dec": since, "cpi": cv, "cpi_chg": cc}


def to_vector(feat):
    """Model vector: None CPI values become the MISSING level. A row whose
    d5, d21, r21, regime or since_dec is None is not usable (returns None)."""
    for k in ("d5", "d21", "r21", "regime", "since_dec"):
        if feat[k] is None:
            return None
    return [float(feat["d5"]), float(feat["d21"]), float(feat["r21"]),
            float(feat["regime"]), float(feat["since_dec"]),
            MISSING if feat["cpi"] is None else float(feat["cpi"]),
            MISSING if feat["cpi_chg"] is None else float(feat["cpi_chg"])]


def centre_prediction(train_X, train_y, x, seed=SEED, n_trees=100):
    """Predicted median (the centre) at x. Fit on the supplied training
    rows only; the caller applies eligible_training."""
    return QRF(n_trees=n_trees, seed=seed).fit(train_X, train_y).quantile(x, 0.5)


# ------------------------------------------------------------- coverage
def cell_keys(cells_dir, max_cell=90):
    """[(cell_no, ticker, as_of)] for cells 1..max_cell, reading ONLY the
    ticker and as_of of each forecast row (no return field is touched).
    Cells above max_cell are never opened."""
    out = []
    for fn in os.listdir(cells_dir):
        m = re.fullmatch(r"cell(\d+)_score_v2\.json", fn)
        if not m or int(m.group(1)) > max_cell:
            continue
        with open(os.path.join(cells_dir, fn), encoding="utf-8") as f:
            det = json.load(f).get("forecasts_detail") or []
        keys = sorted({(r["ticker"], str(r["as_of"])[:10]) for r in det})
        for t, a in keys:
            out.append((int(m.group(1)), t, a))
    return sorted(out)


def coverage(cells_dir, counts, decisions, cpi):
    keys = cell_keys(cells_dir)
    if not keys:
        return []   # 1006b-3: no capture keys, nothing to cover (max() of nothing raises)
    last = max(a for _, _, a in keys)
    sessions = make_sessions("2021-12-01", last)
    pos = {s: i for i, s in enumerate(sessions)}
    rows, usable_by_ticker = [], {}
    for t, per in counts.items():
        u = []
        for i in range(HIST, len(sessions)):
            v = to_vector(build_features(per, sessions, i, decisions, cpi))
            if v is not None:
                u.append(i)
        usable_by_ticker[t] = u
    for no, t, a in keys:
        # as_of on a non-session day (Fri/Sat) uses the last session on or
        # before it (point in time); the note records the shift.
        i = bisect.bisect_right(sessions, a) - 1
        if i < 0:
            rows.append({"cell": no, "ticker": t, "as_of": a, "note": "no session on or before as_of"})
            continue
        row = {"cell": no, "ticker": t, "as_of": a, "session_used": sessions[i],
               "has_harvest": t in counts}
        if t in counts:
            f = build_features(counts[t], sessions, i, decisions, cpi)
            # 1006p B5: CPI is evaluated at the cutoff date, the other features at the last session
            # (1005t t-1, as scored_vector): a release published on the Friday as_of was missed here.
            f["cpi"], f["cpi_chg"] = cpi_at(cpi, a)
            row["feature_defined"] = {k: f[k] is not None for k in FEATURES}
            row["usable_vector"] = to_vector(f) is not None
            row["train_rows"] = {
                h: sum(len(eligible_training(usable_by_ticker[t2], i, n))
                       for t2 in usable_by_ticker)
                for h, n in HORIZONS.items()}
        rows.append(row)
    return rows


def disclosure_proximity(counts, decisions, closures=()):
    """1006d d-6: the registered section-2 diagnostic (design 175). Items whose session lies within
    one session of a CBE decision date or a listed closure date, from the counts and decisions
    already loaded. Diagnostic only: nothing is dropped or reweighted.
    Rule (mine): the reference date has session position p = bisect_left(sessions, date); when the
    date is itself a session the window is positions p-1, p, p+1, else p-1 and p (the sessions
    either side of a non-session day). Each item is counted once. -> dict of counts."""
    dates = [d["published_date"] for d in decisions if RM.usable_decision(d)]
    cdates = [str(c)[:10] for c in closures]
    item_sessions = [s for per in counts.values() for s in per]
    allds = dates + cdates + item_sessions
    total = sum(n for per in counts.values() for n in per.values())
    out = {"items_total": total, "items_near_decision": 0, "items_near_closure": 0,
           "items_near_either": 0, "decisions_used": len(dates), "closures_listed": len(cdates)}
    if not allds or not total:
        return out
    sessions = make_sessions(min(allds), max(allds))
    def window(ds):
        w = set()
        for d in ds:
            p = bisect.bisect_left(sessions, d)
            is_s = p < len(sessions) and sessions[p] == d
            w.update(range(p - 1, p + 2) if is_s else range(p - 1, p + 1))
        return w
    wd, wc = window(dates), window(cdates)
    for per in counts.values():
        for sess, n in per.items():
            p = bisect.bisect_left(sessions, sess)
            nd, nc = p in wd, p in wc
            out["items_near_decision"] += n if nd else 0
            out["items_near_closure"] += n if nc else 0
            out["items_near_either"] += n if (nd or nc) else 0
    return out


def print_counts(rows):
    n = len(rows)
    harv = [r for r in rows if r.get("has_harvest")]
    usable = [r for r in harv if r.get("usable_vector")]
    print("cells_covered_rows=%d (cell,ticker,as_of) cells 1-90 only; cells >= 91 not opened" % n)
    print("rows_with_harvest_file=%d rows_without=%d" % (len(harv), n - len(harv)))
    print("rows_with_usable_feature_vector=%d rows_without=%d" % (len(usable), len(harv) - len(usable)))
    for k in FEATURES:
        print("defined[%s]=%d of %d" % (k, sum(1 for r in harv if r["feature_defined"][k]), len(harv)))
    print("cell\tticker\tas_of\tharvest\tusable\t" + "\t".join("train_" + h for h in HORIZONS))
    for r in rows:
        tr = r.get("train_rows") or {}
        print("%s\t%s\t%s\t%s\t%s\t%s" % (
            r["cell"], r["ticker"], r["as_of"], r.get("has_harvest"),
            r.get("usable_vector"), "\t".join(str(tr.get(h, "")) for h in HORIZONS)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cells", required=True)
    ap.add_argument("--harvest", required=True)
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--cpi", required=True)
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    decisions, rej = RM.load_decisions(a.decisions)
    cnt0 = DC.load_counts(a.harvest)
    cpi_skipped = []
    rows = coverage(a.cells, cnt0, decisions, load_cpi(a.cpi, cpi_skipped))
    print_counts(rows)
    print_cpi_skipped(cpi_skipped)
    print("decisions_usable=%d rejected=%d" % (len(decisions), rej))
    px = disclosure_proximity(cnt0, decisions)
    print("disclosure_proximity (registered section-2 diagnostic; items stay eligible, none dropped): "
          "items_total=%d near_cbe_decision=%d near_listed_closure=%d near_either=%d "
          "(decisions_used=%d, listed_closures=%d: no sourced closure list in the repo, design 175 option B)"
          % (px["items_total"], px["items_near_decision"], px["items_near_closure"],
             px["items_near_either"], px["decisions_used"], px["closures_listed"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "cpi_skipped": [str(c) for c in cpi_skipped]}, f, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
