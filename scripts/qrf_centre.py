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
            self.trees.append(_build(X, self.y, boot, rng, mtry, self.min_leaf,
                                     self.max_depth, 0, self.nthr))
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


def load_cpi(path):
    rows = []
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            try:
                v = float(r["value"])
            except (TypeError, ValueError, KeyError):
                continue
            if not math.isfinite(v) or not RM.valid_date(r.get("published_date")):
                continue
            rows.append({"value": v, "observed": r["observed_date"],
                         "published": r["published_date"]})
    rows.sort(key=lambda r: (r["observed"], r["published"]))
    return rows


def _month_shift(ym, k):
    """'YYYY-MM' shifted back by k calendar months, or None when ym is not one."""
    try:
        y, m = int(ym[:4]), int(ym[5:7])
        if len(ym) < 7 or ym[4] != "-" or not 1 <= m <= 12:
            return None
    except (TypeError, ValueError):
        return None
    n = y * 12 + (m - 1) - k
    return "%04d-%02d" % (n // 12, n % 12 + 1)


def cpi_at(cpi, as_of):
    """(latest CPI YoY published <= as_of, change vs the observation month 3
    CALENDAR months earlier) or (None, None) when absent. 986k k-1: the
    reference is looked up by observation month among the rows published
    <= as_of, never by position, so a missing month leaves the change missing
    (None) and does not substitute another release. The level is unchanged."""
    ok = [r for r in cpi if r["published"] <= as_of]
    if not ok:
        return None, None
    last = ok[-1]
    ref_m = _month_shift(str(last["observed"])[:7], 3)
    ref = [r for r in ok if str(r["observed"])[:7] == ref_m] if ref_m else []
    chg = last["value"] - ref[-1]["value"] if ref else None
    return last["value"], chg


def effective_start(per):
    """986i: first date with measured counts for this ticker: the later of
    DATA_START and the harvest's stored --since (carried as per.start). With no
    stored start (a plain dict, or no readable state) DATA_START applies."""
    s = getattr(per, "start", None)
    return max(DATA_START, s) if s else DATA_START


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
    # 986c P2: m is the mean TRAILING 21-session count over the HIST sessions
    # before i (sessions j in [i-HIST, i), window ending at j), so r21 compares
    # d21 with a like-for-like 21-session count. The earliest window starts at
    # i-HIST-20, so that session must be on or after DATA_START.
    if i >= HIST + 20 and sessions[i - HIST - 20] >= effective_start(counts_by_session):
        m = sum(pre[j + 1] - pre[j + 1 - 21] for j in range(i - HIST, i)) / float(HIST)
        if m > 0 and d21 is not None:
            r21 = d21 / m
    as_of = sessions[i]
    reg = RM.regime_from_decisions(decisions, as_of)
    since = None
    ok = [d for d in decisions if RM.usable_decision(d)
          and d["published_date"] < as_of]
    if ok:
        last = max(d["published_date"] for d in ok)
        # 986e B: bisect_right + 1, so a decision published on a NON-session day
        # (a Friday) counts 1 on its first counted session, as the regime feature
        # does; a session-day decision gives the same value as before.
        since = i - bisect.bisect_right(sessions, last) + 1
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
            row["feature_defined"] = {k: f[k] is not None for k in FEATURES}
            row["usable_vector"] = to_vector(f) is not None
            row["train_rows"] = {
                h: sum(len(eligible_training(usable_by_ticker[t2], i, n))
                       for t2 in usable_by_ticker)
                for h, n in HORIZONS.items()}
        rows.append(row)
    return rows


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
    rows = coverage(a.cells, DC.load_counts(a.harvest), decisions, load_cpi(a.cpi))
    print_counts(rows)
    print("decisions_usable=%d rejected=%d" % (len(decisions), rej))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"rows": rows}, f, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
