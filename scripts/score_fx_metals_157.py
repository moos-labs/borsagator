"""INS-IMPROVE-157. (1) FX-fit challengers: k fitted per series and horizon on the
2019-2025 training block only (sessions before 2026-01-01), then scored on the SAME
hold-out rows as scripts/score_fx_holdout.py. (2) Metals hold-out on the futures proxy
(GC=F / SI=F, research only, never spot) with the roll-window rule. Numbers only.
Stdlib only. Same gates as the 156 run: zero-move falsification first, then counts-only
under 10 fully mature clusters. Reuses the 156 and 155 scorers; frozen v2 k and naive k
are not edited."""
import argparse
import csv
import datetime
import json
import math
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_descriptive as D  # noqa: E402
import score_fx_holdout as H  # noqa: E402
import fetch_fx_metals_store as F  # noqa: E402  (990t: the store's read pin and stranded-generation recovery)

K_GRID = [round(0.50 + 0.05 * i, 2) for i in range(51)]   # 0.50 .. 3.00
MIN_TRAIN_ROWS = 20
METAL_MIN_SIGMA_RETS = 40
METALS = [("GC=F", "XAUUSD_FUTURES_PROXY"), ("SI=F", "XAGUSD_FUTURES_PROXY")]


def train_rows(sessions, h, egp):
    """Non-overlapping training rows (cutoffs every h sessions from index 60 of the
    training sessions) whose realised close is dated before the hold-out."""
    sess = [s for s in sessions if s[0] < H.HOLDOUT_START]
    rows, _ = D.build_rows(sess, h, egp, False)
    return rows


def fit_k(rows, h):
    """Grid k minimising the mean 80% Winkler score of +/- k x sigma60 x sqrt(h) on the
    training rows. Ties go to the smaller k. None when fewer than MIN_TRAIN_ROWS rows."""
    if len(rows) < MIN_TRAIN_ROWS:
        return None
    best, bk = None, None
    for k in K_GRID:
        m = sum(D.winkler(r["real"], -k * r["sigma"] * math.sqrt(h) * 100, k * r["sigma"] * math.sqrt(h) * 100)
                for r in rows) / len(rows)
        if best is None or m < best - 1e-12:
            best, bk = m, k
    return bk


def fill_k(rows, hname, k_ch):
    h = D.HORIZONS[hname]
    for r in rows:
        sq = r["sigma"] * math.sqrt(h) * 100
        r["half_v2"], r["half_naive"], r["half_ch"] = D.V2_K[hname] * sq, D.NAIVE_K * sq, k_ch * sq
        if r["real"] is not None:
            x = r["real"]
            r["is_v2"] = D.winkler(x, -r["half_v2"], r["half_v2"])
            r["is_naive"] = D.winkler(x, -r["half_naive"], r["half_naive"])
            r["is_ch"] = D.winkler(x, -r["half_ch"], r["half_ch"])
            r["is_zero"] = H.zero_is(x)
            r["in_v2"] = abs(x) <= r["half_v2"]
            r["in_ch"] = abs(x) <= r["half_ch"]


def tuples(rows, mature):
    cl = {}
    for r in rows:
        if r["cluster"] in mature:
            c = cl.setdefault(r["cluster"], [0, 0.0, 0.0, 0, 0, 0.0, 0.0, 0])
            c[0] += 1
            c[1] += r["is_ch"]
            c[2] += r["is_naive"]
            c[3] += r["in_ch"]
            c[4] += r["in_v2"]
            c[5] += r["is_zero"]
            c[6] += r["is_v2"]
    return list(cl.values())


def stat(s):
    """rs_ch / rs_v2 are None (undefined) when the naive loss is zero, never a ZeroDivisionError (990b b-4)."""
    n = sum(c[0] for c in s)
    isn = sum(c[2] for c in s)
    return {"rs_ch": (1 - sum(c[1] for c in s) / isn) if isn != 0 else None,
            "rs_v2": (1 - sum(c[6] for c in s) / isn) if isn != 0 else None,
            "cov_ch": sum(c[3] for c in s) / n, "cov_v2": sum(c[4] for c in s) / n, "n": n}


def pct(v, reps=None):
    """[2.5th, 97.5th] percentile by the number of DEFINED values (reps is ignored, kept for
    callers); None when there is none."""
    return D.percentile_ci(v)


def boot(cl, reps, seed):
    rng = random.Random(seed)
    k = len(cl)
    a, b, c, undefined = [], [], [], 0
    for _ in range(reps):
        s = stat([cl[rng.randrange(k)] for _ in range(k)])
        if s["rs_ch"] is None:     # zero naive loss in this replicate: excluded and counted, coverage still used
            undefined += 1
        else:
            a.append(s["rs_ch"])
            b.append(s["rs_ch"] - s["rs_v2"])
        c.append(s["cov_ch"])
    return {"range_skill_ch_ci95": pct(a), "delta_vs_v2_ci95": pct(b), "coverage_ch_ci95": pct(c),
            "skill_undefined_replicates": undefined}


def keep_block(info, s, cl, derived):
    """Keep-rule fields of a challenger block (shared by the 157 FX run and the 159 run).
    Undefined skill (zero naive loss) is NOT KEEP-ELIGIBLE (same policy as score_fx_holdout, my choice)."""
    lo, hi = info["coverage_ch_ci95"]
    dci = info["delta_vs_v2_ci95"]
    conds = {"range_skill_ge_0.10": s["rs_ch"] is not None and s["rs_ch"] >= H.KEEP_SKILL,
             "coverage_ci_overlaps_0.75_0.85": lo <= H.COV_BAND[1] and hi >= H.COV_BAND[0],
             "n_ge_30": s["n"] >= H.MIN_N, "clusters_ge_10": len(cl) >= H.MIN_CLUSTERS,
             "delta_vs_v2_ci_lower_gt_0": dci is not None and dci[0] > 0}
    info["keep_rule_conditions"] = conds
    info["keep_rule_all_met"] = all(conds.values())
    if s["rs_ch"] is None:
        info["range_skill_note"] = "undefined: zero naive loss in the mature clusters; not a pass"
    info["keep_rule"] = ("DESCRIPTIVE ONLY (derived cross-rate)" if derived else
                         "KEEP-ELIGIBLE" if all(conds.values()) else
                         "NOT KEEP-ELIGIBLE (RangeSkill undefined)" if s["rs_ch"] is None else "NOT KEEP-ELIGIBLE")
    return info


def challenger_block(info, cl, reps, seed, derived):
    """Statistics, bootstrap and keep rule for a group with enough mature clusters."""
    s = stat(cl)
    d = None if s["rs_ch"] is None else s["rs_ch"] - s["rs_v2"]
    info.update({"counts_only": False, "range_skill_ch_vs_naive": s["rs_ch"], "range_skill_v2_vs_naive": s["rs_v2"],
                 "delta_ch_minus_v2": d, "coverage_ch": s["cov_ch"], "coverage_v2": s["cov_v2"]})
    info.update(boot(cl, reps, seed))
    return keep_block(info, s, cl, derived)


def evaluate(cell, hname, rows, mature, k_ch, n_train, reps, seed, derived, dropped_jump=0):
    """Per cell/horizon result block (after the gate has passed)."""
    scored = [r for r in rows if r["cluster"] in mature]
    info = {"k_fit": k_ch, "k_v2": D.V2_K[hname], "k_naive": D.NAIVE_K, "n_train_rows": n_train,
            "rows_intended": len(rows) + dropped_jump + len(getattr(rows, "warmup_dropped", ())),   # 990x F15: retained + jump-dropped + warm-up-dropped, as score_fx_holdout
            "rows_matured": sum(r["matured"] for r in rows),
            "clusters_total": len({r["cluster"] for r in rows}), "clusters_mature": len(mature),
            "n": len(scored),
            # 990n n-2: the warm-up exclusions are reported before any early return (NO FIT, too few clusters)
            "cutoffs_dropped_no_warmup": list(getattr(rows, "warmup_dropped", ()))}
    if k_ch is None:
        info["counts_only"] = True
        info["keep_rule"] = "NO FIT (fewer than %d training rows), counts only" % MIN_TRAIN_ROWS
        return info
    cl = tuples(scored, mature)
    info["clusters"] = len(cl)
    if len(cl) < H.MIN_CLUSTERS:
        info["counts_only"] = True
        info["keep_rule"] = "COUNTS ONLY (fewer than %d mature clusters)" % H.MIN_CLUSTERS
        return info
    return challenger_block(info, cl, reps, seed, derived)


def run_fx(data_dir, asof, reps=D.REPS, seed=D.SEED):
    """990t: the whole store read happens under the store's publish lock (see score_fx_descriptive.run):
    one pinned generation, and a stranded generation restored before the read."""
    with F.pinned_store(data_dir) as pinned:   # 990v F7: open files through the pinned path
        return _run_fx(pinned, asof, reps, seed)


def _run_fx(data_dir, asof, reps=D.REPS, seed=D.SEED):
    out = {"mode": "fx_fit_challenger", "holdout_start": H.HOLDOUT_START, "asof_utc_date": asof, "reps": reps,
           "seed": seed, "k_grid": [K_GRID[0], K_GRID[-1], 0.05], "gate": {"zero_move": []}, "cells": {}, "rows": []}
    prepared = []
    for name, egp in H.CELLS:
        sessions, counts = H.load_all(os.path.join(data_dir, name + ".csv"), asof)
        cell = {"load_counts": counts, "horizons": {}}
        out["cells"][name] = cell
        for hname, h in D.HORIZONS.items():
            tr = train_rows(sessions, h, egp)
            k = fit_k(tr, h)
            # 990f f-2: EGP cells run both row variants (all_rows, jump_days_excluded), as the 159 run does;
            # the fitted k is the same for both (it comes from the training rows only).
            for vname, dj in ([("all_rows", False), ("jump_days_excluded", True)] if egp else [("all_rows", False)]):
                rows, dropped_jump = H.build_rows(sessions, h, egp, dj)
                fill_k(rows, hname, k if k is not None else D.V2_K[hname])
                mature = H.mature_clusters(rows)
                prepared.append((name, hname, vname, rows, mature, k, len(tr), cell, dropped_jump))
    failed = False
    for name, hname, vname, rows, mature, k, ntr, cell, dropped_jump in prepared:
        scored = [r for r in rows if r["cluster"] in mature]
        if not scored:
            continue
        z, fires = H.zero_move_check(tuples(scored, mature_clusters_dummy(mature)))
        failed = failed or fires
        out["gate"]["zero_move"].append({"cell": name, "horizon": hname, "rows": vname, "n": len(scored),
                                         "range_skill_zero_move_vs_naive": z, "positive_skill": fires})
    out["gate"]["stop_positive_skill"] = failed
    if failed:
        return out
    for name, hname, vname, rows, mature, k, ntr, cell, dropped_jump in prepared:
        # all_rows keeps the plain horizon key (the earlier result, unchanged); the variant adds "<horizon>/<variant>"
        key = hname if vname == "all_rows" else "%s/%s" % (hname, vname)
        info = cell["horizons"][key] = evaluate(name, hname, rows, mature, k, ntr, reps, seed, name in H.CROSS, dropped_jump)
        info["rows_variant"] = vname
        # 990h h-2: keep the jump-exclusion count so a variant whose jumps remove every cutoff is not
        # mistaken for an empty hold-out (0 for the unfiltered variant, as in the descriptive path)
        info["rows_dropped_for_jump_days"] = dropped_jump
        out["rows"] += serialise_rows(rows, name, hname, vname, mature, info)
    return out


def serialise_rows(rows, name, hname, vname, mature, info):
    """Row listing of one group. Counts-only groups (including NO FIT) carry maturity flags
    plus the cutoff identifier (H.counts_only_rows with_cutoff, 990c); eligible groups keep their
    full rows (990b b-8). The 159 run serialises through this function too."""
    if info.get("counts_only"):
        return H.counts_only_rows(rows, name, hname, vname, mature, with_cutoff=True)
    out = []
    for r in rows:
        d = dict(r, cell=name, horizon=hname, in_mature_cluster=r["cluster"] in mature)
        if vname is not None:
            d["variant"] = vname
        out.append(d)
    return out


def mature_clusters_dummy(m):
    return m


# ---------------------------------------------------------------- metals
def load_metal(path, asof):
    """[(date, close, roll_flag)] Mon-Fri sessions, positive closes, bars on or after asof dropped.
    An empty close is dropped and counted; a non-positive close raises D.DataError (990l l-4)."""
    out, null = [], 0
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if r["date"] >= asof:
                continue
            if not r["close"]:
                null += 1
                continue
            c = D.parse_close(path, r["date"], r["close"])    # non-finite close: refused with file and date
            if c <= 0:
                # 990l l-4: only an empty (NULL) close may be dropped; a zero or negative close is a data
                # error (as in score_fx_descriptive.load_sessions), never a silently skipped session
                raise D.DataError("non-positive close %r in %s on %s" % (r["close"], path, r["date"]))
            try:
                wd = datetime.date.fromisoformat(r["date"]).weekday()
            except ValueError:
                raise D.DataError("unreadable date %r in %s" % (r["date"], path))
            if wd >= 5:
                # 990m m-2: the Mon-Fri contract is enforced here, not left to the producer. A weekend
                # bar with a close is a data error (as a non-positive close is), never a session in
                # the positional grid (design choice, mine: raise, not drop-and-count)
                raise D.DataError("weekend-dated bar %s in %s (futures sessions are Mon-Fri)"
                                  % (r["date"], path))
            out.append((r["date"], c, r["roll_window"] == "1"))
    out.sort()
    return out, {"null_close_dropped": null}


def metal_rows(sess, h, sigma_mode="last60_unflagged"):
    """Cutoffs: first session >= HOLDOUT_START then every h sessions. The return ending on a
    flagged roll date is never used. sigma_mode 'last60_unflagged' (primary, DESIGN CHOICE):
    sample std of the 60 most recent unflagged returns ending at or before the cutoff;
    'window60_strict': unflagged returns inside the last 60 sessions only, row dropped when fewer
    than METAL_MIN_SIGMA_RETS remain. A row whose realised window (i, i+h] holds a flagged return is
    dropped. Dropped rows are counted by reason, not scored."""
    dates = [s[0] for s in sess]
    cl = [s[1] for s in sess]
    fl = [s[2] for s in sess]
    i0 = next((k for k, d in enumerate(dates) if d >= H.HOLDOUT_START), None)
    # 990e e-3: H.Rows carries .pending, the months holding an intended cutoff with no realised close,
    # recorded BEFORE the sigma and roll-flag filters can drop that cutoff, so H.mature_clusters does
    # not call such a month mature.
    rows, drop = H.Rows(), {"sigma_window_too_few_unflagged_returns": 0, "roll_flag_in_realised_window": 0}
    pend = set()
    rows.pending = pend
    if i0 is None:
        return rows, drop
    i = i0
    while i < len(cl):
        if sigma_mode == "last60_unflagged":
            rets, j = [], i
            while j >= 1 and len(rets) < D.SIGMA_WINDOW:
                if not fl[j]:
                    rets.append(D.log_ratio(cl[j - 1], cl[j]))
                j -= 1
        else:
            rets = [D.log_ratio(cl[j - 1], cl[j]) for j in range(max(1, i - D.SIGMA_WINDOW + 1), i + 1) if not fl[j]]
        matured = i + h < len(cl)
        if not matured:
            pend.add(dates[i][:7])
        if len(rets) < (D.SIGMA_WINDOW if sigma_mode == "last60_unflagged" else METAL_MIN_SIGMA_RETS):
            drop["sigma_window_too_few_unflagged_returns"] += 1
        elif matured and any(fl[i + 1:i + h + 1]):
            drop["roll_flag_in_realised_window"] += 1
        else:
            m = sum(rets) / len(rets)
            sigma = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
            real = D.log_ratio(cl[i], cl[i + h]) * 100 if matured else None
            rows.append({"cutoff": dates[i], "cluster": dates[i][:7], "real": real, "sigma": sigma, "matured": matured})
        i += h
    return rows, drop


def run_metals(data_dir, asof, reps=D.REPS, seed=D.SEED, sigma_mode="last60_unflagged"):
    """990t: the whole store read happens under the store's publish lock (see score_fx_descriptive.run)."""
    with F.pinned_store(data_dir) as pinned:   # 990v F7: open files through the pinned path
        return _run_metals(pinned, asof, reps, seed, sigma_mode)


def _run_metals(data_dir, asof, reps=D.REPS, seed=D.SEED, sigma_mode="last60_unflagged"):
    out = {"mode": "metals_futures_proxy_holdout", "label": "futures research proxy, NOT tradeable spot", "holdout_start": H.HOLDOUT_START,
           "asof_utc_date": asof, "reps": reps, "seed": seed, "sigma_mode": sigma_mode, "gate": {"zero_move": []}, "cells": {}, "rows": []}
    prepared = []
    for sym, fn in METALS:
        sess, counts = load_metal(os.path.join(data_dir, fn + ".csv"), asof)
        cell = {"symbol": sym, "load_counts": counts, "sessions": len(sess),
                "flagged_sessions_in_holdout": sum(1 for s in sess if s[0] >= H.HOLDOUT_START and s[2]),
                "sessions_in_holdout": sum(1 for s in sess if s[0] >= H.HOLDOUT_START), "horizons": {}}
        out["cells"][sym] = cell
        for hname, h in D.HORIZONS.items():
            rows, drop = metal_rows(sess, h, sigma_mode)
            H.fill(rows, hname)
            mature = H.mature_clusters(rows)
            prepared.append((sym, hname, rows, mature, drop, cell))
    failed = False
    for sym, hname, rows, mature, drop, cell in prepared:
        scored = [r for r in rows if r["cluster"] in mature]
        if not scored:
            continue
        z, fires = H.zero_move_check(H.cluster_tuples(scored, mature))
        failed = failed or fires
        out["gate"]["zero_move"].append({"cell": sym, "horizon": hname, "n": len(scored),
                                         "range_skill_zero_move_vs_naive": z, "positive_skill": fires})
    out["gate"]["stop_positive_skill"] = failed
    if failed:
        return out
    for sym, hname, rows, mature, drop, cell in prepared:
        scored = [r for r in rows if r["cluster"] in mature]
        info = {"rows_dropped_by_reason": drop, "rows_intended": len(rows) + sum(drop.values()),   # 990x F15: retained + every dropped cutoff
                "rows_matured": sum(r["matured"] for r in rows),
                "clusters_total": len({r["cluster"] for r in rows}), "clusters_mature": len(mature), "n": len(scored)}
        cl = H.cluster_tuples(scored, mature) if scored else []
        info["clusters"] = len(cl)
        if len(cl) < H.MIN_CLUSTERS:
            info["counts_only"] = True
            info["keep_rule"] = "COUNTS ONLY (fewer than %d mature clusters)" % H.MIN_CLUSTERS
        else:
            n = info["n"]
            info.update({"counts_only": False, "mean_is_v2": sum(c[1] for c in cl) / n, "mean_is_naive": sum(c[2] for c in cl) / n,
                         "range_skill_v2_vs_naive": H.skill(cl), "coverage_v2": sum(c[3] for c in cl) / n,
                         "coverage_naive": sum(c[4] for c in cl) / n})
            info.update(H.boot(cl, reps, seed))
            kb = H.keep_block(info)
            info["keep_rule_conditions"], info["keep_rule_all_met"] = kb["conditions"], kb["all_met"]
            info["keep_rule"] = "RESEARCH PROXY: " + ("KEEP-ELIGIBLE" if kb["all_met"] else "NOT KEEP-ELIGIBLE")
        cell["horizons"][hname] = info
        out["rows"] += serialise_rows(rows, sym, hname, None, mature, info)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("fx", "metals"))
    ap.add_argument("--data", required=True)
    ap.add_argument("--asof", required=True)
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--sigma-mode", default="last60_unflagged", choices=("last60_unflagged", "window60_strict"))
    a = ap.parse_args(argv)
    msg = D.refuse_bad_asof(a.asof)
    if msg:
        print(msg)
        return 2
    try:
        res = run_fx(a.data, a.asof) if a.mode == "fx" else run_metals(a.data, a.asof, sigma_mode=a.sigma_mode)
    except D.DataError as e:
        print("refusing: %s" % e)
        return 2
    # 990q: write beside the target and os.replace onto it only once write and close succeeded, so a failed
    # serialisation leaves the previous report in place (same pattern as score_fx_shrinkage_159.publish_json)
    dest = os.path.dirname(os.path.abspath(a.out_json))
    fd, tmp = tempfile.mkstemp(prefix=".fx-metals-157-", suffix=".tmp", dir=dest)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(res, f, indent=1, sort_keys=True, allow_nan=False)
        os.replace(tmp, a.out_json)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if res["gate"]["stop_positive_skill"]:
        print("STOP: zero-move band shows positive skill; treat as leakage/bug")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
