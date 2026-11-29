#!/usr/bin/env python3
"""QRF adaptive width on cells 91-102 (INS-IMPROVE-181). Stdlib only.
Descriptive: counts first, no verdict word, no keep rule (2 cutoff clusters are
under the 10-cluster bar).

The model, features, training pool, seed (20261125), 100 trees and the
expanding walk-forward fit are those of scripts/score_qrf_centre_91plus.py
(179): for a scored cutoff c and horizon h the fit uses only dense ticker-
session rows whose window ends on or before c. Nothing is fitted on cells
91-102 and nothing is re-fitted on scored rows. One fit per (cutoff, horizon).

Width: the QRF predicted quantiles q10 and q90 of the h-session move (percent)
at the row's feature vector (Meinshausen weights, scripts/qrf_centre.QRF).
  half_qrf = (q90 - q10) / 2.
Design choices made here (not in the dispatch, stated for review):
  * the pair q10/q90, i.e. a nominal 0.80 interval, the same nominal level as
    frozen v2's k-table target and the GARCH-FHS challenger; no other pair was
    tried and nothing is tuned;
  * the half-width is symmetric: (q90 - q10) / 2, so both arms are scored with
    the same centre +- half Winkler scoring as every other candidate.
Arms, each against frozen v2 (centre 0, v2 half from the stored v2_sigma) on the
same rows:
  (a) centre = QRF median (q50, as in 179), half = half_qrf;
  (b) centre = 0 (frozen v2 centre), half = half_qrf.
Rows: those of docs/qrf_score_91plus/score_cells_91_102.json (179's 30 rows,
NVDA dropped). A row the QRF cannot score is listed. Refuses reps other than
5000, a seed other than 20261125, any cell outside 91-102.
"""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import score_qrf_centre_91plus as S  # noqa: E402

Q, R, A, bs, ens_mod = S.Q, S.R, S.A, S.bs, S.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
QLO, QMID, QHI = 0.10, 0.50, 0.90
ROWS_JSON = os.path.join(ROOT, "docs", "qrf_score_91plus", "score_cells_91_102.json")


def quantiles(model, x, qs):
    """Same weighted empirical quantile as qrf_centre.QRF.quantile, for several
    q from one weight computation."""
    w = model.weights(x)
    order = sorted(w, key=lambda j: (model.y[j], j))
    out = []
    for q in qs:
        acc, val = 0.0, None
        for i in order:
            acc += w[i]
            if acc >= q - 1e-12:
                val = model.y[i]
                break
        out.append(val if val is not None else model.y[max(w, key=lambda j: model.y[j])])
    return out


def band_pairs(rows, want, pool, store, counts, decisions, cpi, n_trees=100,
               cache=None, save=None):
    """(pairs for arm a, pairs for arm b, dropped lines, fit info)."""
    cache = {} if cache is None else cache
    usable, dropped = [], []
    for r in rows:
        a, h = str(r["as_of"])[:10], r["horizon"]
        tag = "%s %s %s" % (r["ticker"], a, h)
        if (r["ticker"], a, h) not in want:
            dropped.append("outside the 179 row set: %s" % tag)
            continue
        if not r.get("v2_sigma"):
            dropped.append("excluded row %s: missing or zero v2_sigma" % tag)
            continue
        x, why = S.scored_vector(store, r["ticker"], a, counts, decisions, cpi)
        if x is None:
            dropped.append("excluded row %s: %s" % (tag, why))
            continue
        usable.append((r, a, h, x))
    keys = sorted({(a, h) for _, a, h, _ in usable})
    for a, h in keys:
        key = "%s %s" % (a, h)
        need = {r["ticker"]: x for r, aa, hh, x in usable if (aa, hh) == (a, h)}
        ent = cache.setdefault(key, {"n": None, "q": {}})
        tr = [(v, y) for (m, v, y) in pool[h] if m <= a]
        # 1005a-12: reuse only when the training rows, prediction vectors and
        # model config match; otherwise the old quantiles are discarded.
        fp = S.fingerprint(tr, n_trees, need)
        if ent.get("fp") != fp:
            ent.clear()
            ent.update({"n": None, "q": {}, "fp": fp})
        if ent["n"] is not None and all(t in ent["q"] for t in need):
            continue
        ent["n"] = len(tr)
        if tr:
            model = Q.QRF(n_trees=n_trees, seed=S.SEED).fit(
                [v for v, _ in tr], [y for _, y in tr])
            for t, x in need.items():
                ent["q"][t] = quantiles(model, x, (QLO, QMID, QHI))
        if save:
            save(cache)
    pa, pb = [], []
    for r, a, h, x in usable:
        ent = cache["%s %s" % (a, h)]
        if r["ticker"] not in ent["q"]:
            dropped.append("excluded row %s %s %s: no training rows" % (r["ticker"], a, h))
            continue
        qlo, qmid, qhi = ent["q"][r["ticker"]]
        half = (qhi - qlo) / 2.0
        v2h = R.half_pct(r["v2_sigma"], h, ens_mod.V2_BAND_K[h], r["mult"])
        base = {"ticker": r["ticker"], "as_of": a, "horizon": h, "real": r["real"],
                "half_qrf": half, "half_v2": v2h,
                "is_naive": R.row_is(r, r["naive_half"]),
                "is_v2": R.row_is(r, v2h), "in_v2": abs(r["real"]) <= v2h}
        pa.append(dict(base, centre=qmid,
                       is_ch=bs.winkler_is(r["real"], qmid - half, qmid + half),
                       in_ch=abs(r["real"] - qmid) <= half))
        pb.append(dict(base, centre=0.0,
                       is_ch=bs.winkler_is(r["real"], -half, half),
                       in_ch=abs(r["real"]) <= half))
    # 1005b-7: this run's (cutoff, horizon) keys only, not other runs' cache entries
    return pa, pb, dropped, {"%s %s" % k: cache["%s %s" % k]["n"] for k in keys}


def scored_repairs(repairs, pairs):
    """1005v v-4: a repair notice stands only for a capture whose rows reach scoring. A notice names
    its capture as .../<cutoff>/<TICKER>: it is kept when a scored pair has that (ticker, as_of), so a
    repaired capture later dropped in band_pairs (no v2_sigma, no vector, no training quantiles)
    leaves no notice (it is listed as an exclusion instead). A notice that does not name a capture
    path is kept, never silently lost."""
    keys = {(str(p["ticker"]).upper(), str(p["as_of"])[:10]) for p in pairs}
    out = []
    for g in repairs:
        m = re.search(r"/(\d{4}-\d{2}-\d{2})/([^/:]+): realised window rebuilt", g)
        if m is None or (m.group(2).upper(), m.group(1)) in keys:
            out.append(g)
    return out


def mean_ratio(pairs, h):
    hp = [p for p in pairs if p["horizon"] == h]
    if not hp:
        return None
    return sum(p["half_qrf"] for p in hp) / sum(p["half_v2"] for p in hp)


def f3(v):
    return "n/a" if v is None else "%.3f" % v


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--store", required=True)
    ap.add_argument("--harvest", required=True)
    ap.add_argument("--decisions", required=True)
    ap.add_argument("--cpi", required=True)
    ap.add_argument("--min-cell", type=int, default=S.MIN_CELL)
    ap.add_argument("--max-cell", type=int, default=S.MAX_CELL)
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", default=None)
    ap.add_argument("--cache", default=None)
    a = ap.parse_args(argv)
    if not (S.MIN_CELL <= a.min_cell <= a.max_cell <= S.MAX_CELL):
        print("refusing: scoring covers cells %d-%d only" % (S.MIN_CELL, S.MAX_CELL))
        return 2
    if a.reps != REPS or a.seed != SEED:
        print("refusing: --reps %d and --seed %d are registered" % (REPS, SEED))
        return 2
    with open(ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    decisions, rej = S.RM.load_decisions(a.decisions)
    cpi_skipped = []
    cpi = Q.load_cpi(a.cpi, cpi_skipped)
    counts = S.DC.load_counts(a.harvest)
    caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell)
            if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
    rows, gaps = R.build_rows(caps, caps)
    rejected = []
    pool, tinfo = S.training_pool(a.store, counts, decisions, cpi, rejected)
    cache = {}
    if a.cache and os.path.exists(a.cache):
        with open(a.cache, encoding="utf-8") as f:
            cache = json.load(f)

    def save(c):
        if a.cache:
            with open(a.cache + ".tmp", "w", encoding="utf-8") as f:
                json.dump(c, f, allow_nan=False)
            os.replace(a.cache + ".tmp", a.cache)
    pa, pb, dropped, fit_info = band_pairs(rows, want, pool, a.store, counts, decisions,
                                           cpi, cache=cache, save=save)
    repairs, ex = S.gap_report(gaps, dropped)
    repairs = scored_repairs(repairs, pa)   # 1005v v-4: only for rows that reach scoring
    unscored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pa})
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; exclusions=%d"
          % (len(caps), len(rows), len(pa), len(want), len(ex)))
    for h in HORIZONS:
        hp = [p for p in pa if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("TRAINING (rows per scored cutoff and horizon, walk-forward)")
    for k in sorted(fit_info):
        print("  %s: %d" % (k, fit_info[k]))
    Q.print_cpi_skipped(cpi_skipped)
    print("TRAINING ROWS REJECTED FOR UNDEFINED FEATURES (every one listed: ticker, date, missing): %d" % len(rejected))
    print("\n".join("  %s %s: undefined %s" % (t, d, ",".join(m)) for t, d, m in rejected))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    print("REPAIRS (rows kept and scored; not exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    out = {"descriptive": True, "quantile_pair": [QLO, QHI], "excluded": ex, "repairs": repairs,
           "training_rows": fit_info, "cpi_skipped": cpi_skipped,
           "training_rejected": [[t, d, list(m)] for t, d, m in rejected], "not_scored": [list(u) for u in unscored], "arms": {}}
    for name, pairs, label in (("a", pa, "QRF centre (q50) + QRF width"),
                               ("b", pb, "frozen v2 centre (0) + QRF width")):
        res = S.evaluate(pairs, a.reps, a.seed)
        ratio = {h: mean_ratio(pairs, h) for h in HORIZONS}
        print("ARM (%s) %s, q%d/q%d, %d reps seed %d, cutoff-clustered bootstrap, DESCRIPTIVE ONLY"
              % (name, label, QLO * 100, QHI * 100, a.reps, a.seed))
        for h in HORIZONS:
            c = res[h]
            print("%s: n=%d, %d cutoffs, %d tickers; mean QRF half / mean v2 half %s"
                  % (h, c["n"], c["cutoffs"], c["tickers"], f3(ratio[h])))
            print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
                f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
                f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
            print("  frozen v2: coverage %s RangeSkill %s" % (f3(c["cov_v2"]), f3(c["rs_v2"])))
            print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
                f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
        out["arms"][name] = {"label": label, "results": res, "mean_half_ratio": ratio, "rows": pairs}
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
