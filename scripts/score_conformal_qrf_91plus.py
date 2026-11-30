#!/usr/bin/env python3
"""Conformal-QRF on cells 91-102 (INS-IMPROVE conformal-QRF, dispatch relayed,
not read). ACI layer on the QRF centre. Stdlib only. Descriptive: counts
first, no verdict word, no keep rule (2 cutoff clusters < 10).

Arm (a): band = QRF centre c +/- q x half_v2, where q comes from the ACI
layer of benchmarks/replay_aci_conformal.py (ALPHA 0.20, GAMMA 0.05, clip
0.02-0.50, 35-day maturity guard, MIN_HIST 12, pooled tickers, same code)
run on the QRF residual score  s = |real - c_P| / half_v2  of past rows.
Reference arm (r), mine: the unchanged ACI-over-v2 (centre 0, score
|real| / half_v2) on the same history and the same scored rows, to isolate
what the QRF centre adds under ACI.
Compared with frozen v2 on the same 30 rows (the 179 row set, NVDA dropped).

Design choices (mine, not specified by the dispatch):
  * history = rows of cells <= 90 only (never a cell 91-102 row, so nothing
    from the scored cells feeds q or alpha); eligible history for a target
    cutoff T is cutoff <= T - 35 days, as in the ACI code;
  * the centre c_P of a history row is the QRF median fitted with the 179
    rule at THAT cutoff P (training rows with maturity <= P, 100 trees,
    seed 20261125), so history residuals are walk-forward, not in-sample;
  * a history row without a usable feature vector is dropped and listed.
Nothing is fitted on cells 91-102. One scoring. Refuses reps other than 5000,
a seed other than 20261125, cells outside 91-102. --budget stops fitting
after N seconds (cache saved, exit 3, no scoring) so a run can resume.
"""
import argparse
import json
import os
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import score_qrf_centre_91plus as S  # noqa: E402
import replay_aci_conformal as RA  # noqa: E402

Q, R, A, bs, ens_mod = S.Q, S.R, S.A, S.bs, S.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
HIST_MAX_CELL = 90
ROWS_JSON = os.path.join(ROOT, "docs", "qrf_score_91plus", "score_cells_91_102.json")


def key3(r):
    return (r["ticker"], str(r["as_of"])[:10], r["horizon"])


def select_rows(trows_all, hrows, want):
    """(targets, hist). 1005f f-2: rows are NOT filtered on v2_sigma here, so a
    row with no sigma reaches S.centres, which reports it in its exclusion
    drops; band_pairs and residual_rows skip rows that have no centre."""
    return [r for r in trows_all if key3(r) in want], list(hrows)


def usable_history(targets, hist):
    """(kept, pruned) history rows. 1005 f-5: a history row of horizon h can only
    reach q for a target of horizon h whose cutoff T has row cutoff <= T - 35 days
    (RA.MATURITY_DAYS, the same test RA._eligible and RA._feedback apply). A row
    later than the latest target cutoff of its horizon minus 35 days can reach no
    target, so it is not fitted. A horizon with no target keeps no history."""
    import datetime as _dt
    last = {}
    for r in targets:
        d = RA._date(r["as_of"])
        if r["horizon"] not in last or d > last[r["horizon"]]:
            last[r["horizon"]] = d
    gap = _dt.timedelta(days=RA.MATURITY_DAYS)
    kept, pruned = [], []
    for r in hist:
        t = last.get(r["horizon"])
        (kept if t is not None and RA._date(r["as_of"]) <= t - gap else pruned).append(r)
    return kept, pruned


def residual_rows(hist_rows, centre_by_key):
    """History rows whose 'real' is the residual real - centre (a row with no
    centre is skipped). The ACI code then scores |residual| / half_v2."""
    out = []
    for r in hist_rows:
        c = centre_by_key.get(key3(r))
        if c is None:
            continue
        d = dict(r)
        d["real"] = r["real"] - c
        out.append(d)
    return out


def band_pairs(targets, centre_by_key, hist_raw, hist_res):
    """(pairs arm a, pairs arm r, q info). hist_* are the history rows of all
    horizons; q is looked up per (horizon, cutoff) from rows of that horizon."""
    # 1005a-7: the reference arm calibrates on the same row keys as arm (a):
    # raw history rows whose key has no centre (so no residual row) are left
    # out, each kept row keeping its original `real`.
    _keys = {key3(r) for r in hist_res}
    by_h_raw = {h: [r for r in hist_raw if r["horizon"] == h and key3(r) in _keys]
                for h in HORIZONS}
    by_h_res = {h: [r for r in hist_res if r["horizon"] == h] for h in HORIZONS}
    qc, pa, pr = {}, [], []
    for r in targets:
        k = key3(r)
        c = centre_by_key.get(k)
        if c is None:
            continue
        a, h = k[1], r["horizon"]
        if (a, h) not in qc:
            qc[(a, h)] = (RA.q_for(a, by_h_res[h]), RA.q_for(a, by_h_raw[h]))
        (q_a, al_a), (q_r, al_r) = qc[(a, h)]
        v2 = R.half_pct(r["v2_sigma"], h, ens_mod.V2_BAND_K[h], r["mult"])
        base = {"ticker": r["ticker"], "as_of": a, "horizon": h,
                "is_naive": R.row_is(r, r["naive_half"]),
                "is_v2": R.row_is(r, v2), "in_v2": abs(r["real"]) <= v2}
        ha = q_a * v2
        pa.append(dict(base, q=q_a, centre=c,
                       is_ch=bs.winkler_is(r["real"], c - ha, c + ha),
                       in_ch=abs(r["real"] - c) <= ha))
        hr = q_r * v2
        pr.append(dict(base, q=q_r, centre=0.0,
                       is_ch=bs.winkler_is(r["real"], -hr, hr),
                       in_ch=abs(r["real"]) <= hr))
    info = {"%s %s" % k: {"q_a": v[0][0], "alpha_a": v[0][1], "q_r": v[1][0],
                          "alpha_r": v[1][1]} for k, v in sorted(qc.items())}
    return pa, pr, info


def group_resumable(cache, ad, h, fit_tickers, fp):
    """1005a-6: a (cutoff, horizon) group may be skipped by the budget guard
    when every row S.centres can fit is cached. Rows it cannot fit (no
    disclosure file, no v2_sigma) never get a cache entry and must not block
    the resume; a group with nothing fittable has nothing left to fit."""
    if not fit_tickers:
        return True
    ent = cache.get("%s %s" % (ad, h))
    # 1005b-3: the same validity test S.centres applies; a stale-fingerprint
    # entry would be invalidated and refitted, so it is not resumable.
    return (ent is not None and ent.get("fp") == fp and ent.get("n") is not None
            and all(t in ent["c"] for t in fit_tickers))


def _group_resumable_now(cache, ad, h, sub, pool, store, counts, decisions, cpi):
    """The budget guard's check for one group, built from the same inputs
    S.centres fingerprints (training rows up to the cutoff, model size, the
    prediction vectors of the fittable tickers)."""
    need = {}
    for r in sub:
        if r.get("v2_sigma"):
            x = S.scored_vector(store, r["ticker"], ad, counts, decisions, cpi)[0]
            if x is not None:
                need[r["ticker"]] = x
    tr = [(v, y) for (m, v, y) in pool[h] if m <= ad]
    return group_resumable(cache, ad, h, list(need), S.fingerprint(tr, 100, need))


def split_gaps(gaps):
    """1005b-5: a "realised window rebuilt" gap is a repair the row survives
    (it is still scored); every other gap is an exclusion. 1004k F1: by the
    RebuildNote type, never by message text."""
    note = S.R.RebuildNote
    rep = [g for g in gaps if isinstance(g, note)]
    return rep, [g for g in gaps if not isinstance(g, note)]


def f3(v):
    return "n/a" if v is None else "%.3f" % v


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--hist-captures", nargs="+", required=True)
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
    ap.add_argument("--budget", type=float, default=None)
    a = ap.parse_args(argv)
    if not (S.MIN_CELL <= a.min_cell <= a.max_cell <= S.MAX_CELL):
        print("refusing: scoring covers cells %d-%d only" % (S.MIN_CELL, S.MAX_CELL))
        return 2
    if a.reps != REPS or a.seed != SEED:
        print("refusing: --reps %d and --seed %d are registered" % (REPS, SEED))
        return 2
    if a.budget is not None and not a.cache:
        # 1005d F7: the budget stop saves fits only into --cache; without it every
        # fit is lost while the stop message says the cache was saved.
        print("refusing: --budget needs --cache (the budget stop saves its fits only there)")
        return 2
    t0 = time.time()
    with open(ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    decisions, _rej = S.RM.load_decisions(a.decisions)
    cpi_skipped = []
    cpi = Q.load_cpi(a.cpi, cpi_skipped)
    counts = S.DC.load_counts(a.harvest)
    tcaps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell)
             if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
    hcaps = [c for c in A.find_captures(a.hist_captures, 1, HIST_MAX_CELL)
             if A.cell_number(c) is not None and A.cell_number(c) <= HIST_MAX_CELL]
    trows_all, tgaps = R.build_rows(tcaps, tcaps)
    hrows, hgaps = R.build_rows(hcaps, hcaps)
    targets, hist = select_rows(trows_all, hrows, want)
    hist, hist_pruned = usable_history(targets, hist)
    rejected = []
    pool, _tinfo = S.training_pool(a.store, counts, decisions, cpi, rejected)
    cache = {}
    if a.cache and os.path.exists(a.cache):
        with open(a.cache, encoding="utf-8") as f:
            cache = json.load(f)

    def save(c):
        if a.cache:
            with open(a.cache + ".tmp", "w", encoding="utf-8") as f:
                json.dump(c, f, allow_nan=False)
            os.replace(a.cache + ".tmp", a.cache)
    allrows = targets + hist
    keys = sorted({(str(r["as_of"])[:10], r["horizon"]) for r in allrows})
    drops, centre = [], {}
    for i, (ad, h) in enumerate(keys):
        sub = [r for r in allrows if str(r["as_of"])[:10] == ad and r["horizon"] == h]
        if a.budget is not None and time.time() - t0 > a.budget and \
                not _group_resumable_now(cache, ad, h, sub, pool, a.store, counts, decisions, cpi):
            print("INCOMPLETE: stopped before fit %d of %d; cache saved, re-run resumes"
                  % (i + 1, len(keys)))
            return 3
        pairs, dr, _info = S.centres(sub, pool, a.store, counts, decisions, cpi,
                                     cache=cache, save=save)
        drops += dr
        for p in pairs:
            centre[(p["ticker"], p["as_of"], p["horizon"])] = p["centre"]
    hres = residual_rows(hist, centre)
    pa, pr, qinfo = band_pairs(targets, centre, hist, hres)
    repairs, excl = split_gaps(tgaps + hgaps)
    not_scored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pa})   # 1005r-review r-4
    ex = ["excluded: %s" % g for g in excl] + drops
    print("COUNTS (printed before any statistic), scored cells %d-%d, history cells 1-%d"
          % (a.min_cell, a.max_cell, HIST_MAX_CELL))
    print("target rows=%d scored=%d of %d in the 179 set; history rows built=%d with a centre=%d; "
          "exclusions=%d" % (len(targets), len(pa), len(want), len(hist), len(hres), len(ex)))
    for h in HORIZONS:
        hp = [p for p in pa if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters); "
              "history rows with a centre=%d"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp}),
                 len([r for r in hres if r["horizon"] == h])))
    print("history rows not fitted (no target cutoff can use them, 35-day maturity): %d"
          % len(hist_pruned))
    Q.print_cpi_skipped(cpi_skipped)
    print("TRAINING ROWS REJECTED FOR UNDEFINED FEATURES (every one listed: ticker, date, missing): %d" % len(rejected))
    print("\n".join("  %s %s: undefined %s" % (t, d, ",".join(m)) for t, d, m in rejected))
    print("TARGET KEYS NOT SCORED (registered, no scored row; every one listed): %d" % len(not_scored))
    print("\n".join("not scored from the 179 set: %s %s %s" % u for u in not_scored))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    print("REPAIRS (rows kept and scored; not exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    print("ACI q and alpha per scored cutoff and horizon (a = on QRF residuals, r = on v2 scores)")
    for k, v in qinfo.items():
        print("  %s: q_a %s alpha_a %s | q_r %s alpha_r %s"
              % (k, f3(v["q_a"]), f3(v["alpha_a"]), f3(v["q_r"]), f3(v["alpha_r"])))
    out = {"descriptive": True, "excluded": ex, "repairs": repairs, "q": qinfo, "not_scored": [list(u) for u in not_scored], "cpi_skipped": cpi_skipped,
           "training_rejected": [[t, d, list(m)] for t, d, m in rejected], "arms": {}}
    for name, pairs, label in (("a", pa, "QRF centre + ACI (conformal-QRF)"),
                               ("r", pr, "reference: frozen v2 centre + ACI")):
        res = S.evaluate(pairs, a.reps, a.seed)
        print("ARM (%s) %s, %d reps seed %d, cutoff-clustered bootstrap, DESCRIPTIVE ONLY"
              % (name, label, a.reps, a.seed))
        for h in HORIZONS:
            c = res[h]
            print("%s: n=%d, %d cutoffs, %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
            print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
                f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
                f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
            print("  frozen v2: coverage %s RangeSkill %s" % (f3(c["cov_v2"]), f3(c["rs_v2"])))
            print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
                f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
        out["arms"][name] = res
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
