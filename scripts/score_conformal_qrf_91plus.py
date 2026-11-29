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
    # 986a G6: the reference arm calibrates on the SAME centred history rows
    # as arm (a): history rows with no QRF centre are left out of both.
    by_h_raw = {h: [r for r in hist_raw
                    if r["horizon"] == h and key3(r) in centre_by_key]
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


def unscored_keys(want, pairs):
    """986b F4: requested (ticker, as_of, horizon) keys with no scored row."""
    return sorted(want - {(p["ticker"], str(p["as_of"])[:10], p["horizon"]) for p in pairs})


def split_gaps(gaps):
    """(rebuild notes, removed gap notes). 986a G1: a rebuilt capture is a
    completed rebuild whose rows remain subject to the eligibility checks (it
    is not a calibration inclusion), and the rebuild itself is not an
    exclusion. Told apart by record type (R.RebuildNote), not by the note's
    wording."""
    notes = [g for g in gaps if isinstance(g, R.RebuildNote)]
    removed = [g for g in gaps if not isinstance(g, R.RebuildNote)]
    return notes, removed


def budget_blocks(sub, ad, h, pool, store, counts, decisions, cpi, cache):
    """986a G5: with the budget spent, stop (exit 3) only when a usable fit
    still remains for this (cutoff, horizon). Rows no centre is ever cached
    for (unscorable rows, NVDA, a key with no scorable row, no training
    rows) do not count as missing."""
    usable, _ = S.usable_rows(sub, store, counts, decisions, cpi)
    need = {r["ticker"]: x for r, _a, _h, x in usable}
    return S.needs_fit(ad, h, need, pool, cache)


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
        # 986b F3: a budget stop saves its fits to the cache; without one the stop would discard them
        print("refusing: --budget needs --cache (a stopped run must save its fits)")
        return 2
    t0 = time.time()
    with open(ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    decisions, _rej = S.RM.load_decisions(a.decisions)
    cpi = Q.load_cpi(a.cpi)
    counts = S.DC.load_counts(a.harvest)
    # 986e C: both cell bounds go into find_captures, so they apply BEFORE its
    # (cutoff, ticker) dedup; the post-filter below stays as a second check.
    tcaps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell)
             if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
    hcaps = [c for c in A.find_captures(a.hist_captures, 1, HIST_MAX_CELL)
             if A.cell_number(c) is not None and A.cell_number(c) <= HIST_MAX_CELL]
    trows_all, tgaps = R.build_rows(tcaps, tcaps)
    hrows, hgaps = R.build_rows(hcaps, hcaps)
    targets = [r for r in trows_all if key3(r) in want and r.get("v2_sigma")]
    hist = [r for r in hrows if r.get("v2_sigma")]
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
                budget_blocks(sub, ad, h, pool, a.store, counts, decisions, cpi, cache):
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
    rebuilt, removed = split_gaps(tgaps + hgaps)
    ex = ["excluded: %s" % g for g in removed] + drops
    # 986b F4: requested target keys against the rows actually scored. A key that
    # never produced a scored row is a SCOPE gap, listed apart from the row removals above.
    unscored = unscored_keys(want, pa)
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
    print("EXCLUSIONS (rows or captures actually removed; every one listed, before any statistic)")
    print("\n".join(ex))
    print("NOT SCORED from the 179 set (scope, not row removals): %d" % len(unscored))
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("REBUILT CAPTURES (realised window rebuilt to 21 sessions; completed rebuilds whose rows "
          "remain subject to eligibility checks, not calibration inclusions and not exclusions): %d" % len(rebuilt))
    print("\n".join("rebuilt: %s" % g for g in rebuilt))
    print("ACI q and alpha per scored cutoff and horizon (a = on QRF residuals, r = on v2 scores)")
    for k, v in qinfo.items():
        print("  %s: q_a %s alpha_a %s | q_r %s alpha_r %s"
              % (k, f3(v["q_a"]), f3(v["alpha_a"]), f3(v["q_r"]), f3(v["alpha_r"])))
    out = {"descriptive": True, "excluded": ex, "not_scored": [list(u) for u in unscored], "rebuilt_captures": [str(g) for g in rebuilt],
           "q": qinfo, "arms": {}}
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
