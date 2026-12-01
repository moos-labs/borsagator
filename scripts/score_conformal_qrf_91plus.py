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
import score_asymmetric_band_91plus as AS  # noqa: E402
import replay_aci_conformal as RA  # noqa: E402

Q, R, A, bs, ens_mod = S.Q, S.R, S.A, S.bs, S.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
HIST_MAX_CELL = 90
ROWS_JSON = os.path.join(ROOT, "docs", "qrf_score_91plus", "score_cells_91_102.json")


def key3(r):
    return (r["ticker"], str(r["as_of"])[:10], r["horizon"])


def select_rows(trows_all, hrows, want):
    """(targets, hist). 1006p B10: rows are NOT filtered on v2_sigma here, so a registered row with a
    missing or zero sigma reaches S.centres, which reports it in its exclusion drops (and the TARGET KEYS
    NOT SCORED list names it); band_pairs and residual_rows skip rows that have no centre."""
    return [r for r in trows_all if key3(r) in want], list(hrows)


def usable_history(targets, hist):
    """(kept, pruned) history rows. 1006p B11: a history row of horizon h can only reach q for a target of
    horizon h whose cutoff T has row cutoff <= T - 35 days (RA.MATURITY_DAYS, the same test RA._eligible
    and RA._feedback apply). A row later than the latest target cutoff of its horizon minus 35 days can
    reach no target, so it is not fitted. A horizon with no target keeps no history."""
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
    # 1006a F6: q_r and q_a are computed over the SAME population, the history
    # rows with a fitted centre (hist_res is built from exactly those rows).
    fitted = {key3(r) for r in hist_res}
    by_h_raw = {h: [r for r in hist_raw if r["horizon"] == h and key3(r) in fitted]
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


def cache_complete(cache, ad, h, sub, store, counts, decisions, cpi, pool, n_trees=100):
    """1006a F5 + 1006b-5: the cache entry for (ad, h) is complete when it is VALID
    by the same decision S.centres makes (the stored fingerprint equals the current
    one over the training rows, tree count and scored vectors) and holds every row
    the scorer CAN fit. A stale entry (inputs changed, or an old cache without a
    fingerprint) is incomplete, so the budget gate exits 3 before the fit instead
    of letting S.centres refit past the budget. A row with no disclosure file
    (e.g. NVDA) is excluded by S.centres and never cached, so requiring it would
    make a finished group look unfinished forever."""
    tr = [(v, y) for (m, v, y) in pool[h] if m <= ad]
    if not tr:
        # 1006o o-11: with no matured training rows S.centres skips the group and stores nothing, so
        # requiring a cache entry made it permanently incomplete (--budget runs exited 3 there
        # forever). Nothing can be fitted, so there is nothing left to wait for.
        return True
    need = {}
    for r in sub:
        if not r.get("v2_sigma"):
            continue
        x, _why = S.scored_vector(store, r["ticker"], ad, counts, decisions, cpi)
        if x is not None:
            need[r["ticker"]] = x
    if not need:
        # 1006y ARCH-2: training rows exist but no prediction row of this group is eligible (no v2_sigma,
        # no disclosure file, no usable vector). S.centres builds no fit for it and caches nothing, so
        # requiring a cache entry made a finished group look unfinished after the budget expired.
        return True
    ent = cache.get("%s %s" % (ad, h))
    if ent is None or ent.get("n") is None:
        return False
    if ent.get("fp") != S.fingerprint(tr, n_trees, need):
        return False
    return all(tk in ent["c"] for tk in need)


def split_gaps(gaps):
    """1006a F7: a "realised window rebuilt" gap is a repair the row survives
    (it is still scored); every other gap is an exclusion."""
    rep = [g for g in gaps if "realised window rebuilt" in g]
    return rep, [g for g in gaps if "realised window rebuilt" not in g]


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
        # 1006p B9: the budget stop saves fits only into --cache; without it every completed fit is lost
        # while the stop message says the cache was saved. Refused before any work.
        print("refusing: --budget needs --cache (the budget stop saves its fits only there)")
        return 2
    t0 = time.time()
    with open(ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    decisions, _rej = S.RM.load_decisions(a.decisions)
    cpi_skipped = []
    cpi = Q.load_cpi(a.cpi, cpi_skipped)
    counts = S.DC.load_counts(a.harvest)
    # 1006o caps_in: the call sites return to caps_in (the 05:11 decision).
    cap_rejects, hist_rejects = [], []
    tcaps = AS.caps_in(a.captures, a.min_cell, a.max_cell, cap_rejects)
    hcaps = AS.caps_in(a.hist_captures, 1, HIST_MAX_CELL, hist_rejects)
    trows_all, tgaps = R.build_rows(tcaps, tcaps)
    hrows, hgaps = R.build_rows(hcaps, hcaps)
    targets, hist = select_rows(trows_all, hrows, want)
    hist, hist_pruned = usable_history(targets, hist)
    pool, _tinfo = S.training_pool(a.store, counts, decisions, cpi)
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
                not cache_complete(cache, ad, h, sub, a.store, counts, decisions, cpi, pool):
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
    not_scored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pa})
    ex = (["excluded: %s" % g for g in cap_rejects] + ["history: %s" % g for g in hist_rejects] +
          ["excluded: %s" % g for g in excl] + drops)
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
    Q.print_cpi_skipped(cpi_skipped)
    print("history rows not fitted (no target cutoff can use them, 35-day maturity): %d" % len(hist_pruned))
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
    out = {"descriptive": True, "excluded": ex, "repairs": repairs, "q": qinfo,
           "not_scored": [list(u) for u in not_scored], "history_pruned": len(hist_pruned), "arms": {}}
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
