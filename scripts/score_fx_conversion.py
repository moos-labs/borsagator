"""Conversion-profit scoring (INS-IMPROVE-158), per evaluation/pre_registration_fx_metals.md
section 12. Numbers only. Stdlib only. Training = sessions before 2026-01-01 (direction
only); hold-out = 2026-01-01 to the last matured session. 5000 reps, seed 20261125."""
import argparse
import datetime
import json
import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_descriptive as D  # noqa: E402
import fetch_fx_metals_store as F  # noqa: E402  (990t: the store's read pin and stranded-generation recovery)
import publish_core as PC

HOLDOUT_START = "2026-01-01"
MAJORS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "EURGBP", "EURJPY"]
EGP = ["USDEGP", "EUREGP", "GBPEGP", "SAREGP_DERIVED", "AEDEGP_DERIVED"]
COST_RT = {"major": 0.07, "egp": 0.2}
GRID = [0.1, 0.5, 1.0, 2.0]
MIN_TRAIN = 30
MIN_N = 30
MIN_CLUSTERS = 10
SLOTS = {"day": 1, "week": 5, "month": 21}
# (direct, path numerator legs [+1 multiply / -1 divide])
TRIANGLES = [("EURJPY", [("EURUSD", 1), ("USDJPY", 1)]),
             ("EURGBP", [("EURUSD", 1), ("GBPUSD", -1)]),
             ("EUREGP", [("EURUSD", 1), ("USDEGP", 1)]),
             ("GBPEGP", [("GBPUSD", 1), ("USDEGP", 1)])]


def sign(x):
    return 1 if x > 0 else (-1 if x < 0 else 0)


def boot_lower(vals, reps=D.REPS, seed=D.SEED, clusters=None):
    """2.5th percentile of the bootstrap mean. A13 (pre-registration section 6, block bootstrap): when
    `clusters` (one label per value, the calendar month of the slot start) is given, whole clusters are
    resampled with replacement and the mean is taken over every drawn row, so serial dependence inside a
    month is kept. Without labels it falls back to the iid row bootstrap (kept only for callers that have none)."""
    rng = random.Random(seed)
    if clusters is None:
        n = len(vals)
        means = sorted(sum(vals[rng.randrange(n)] for _ in range(n)) / n for _ in range(reps))
        return means[int(0.025 * reps)]
    groups = {}
    for v, c in zip(vals, clusters):
        groups.setdefault(c, []).append(v)
    keys = sorted(groups)
    sums = [sum(groups[k]) for k in keys]
    cnts = [len(groups[k]) for k in keys]
    m = len(keys)
    means = []
    for _ in range(reps):
        idx = [rng.randrange(m) for _ in range(m)]
        means.append(sum(sums[i] for i in idx) / sum(cnts[i] for i in idx))
    means.sort()
    return means[int(0.025 * reps)]


def load(data_dir, name, asof, egp, counts_out=None):
    """Sessions before asof (EGP: the float regime only). 990g g-2: the loader's own drop counts
    (hold-out rows, weekend bars, null closes in window) are handed back through the optional
    `counts_out` dict (backward-compatible out-param, my design choice) and run() publishes them."""
    s, counts = D.load_sessions(os.path.join(data_dir, name + ".csv"), holdout=asof)
    if counts_out is not None:
        counts_out.update(counts)
    s = [x for x in s if x[0] < asof]
    if egp:
        s = [x for x in s if x[0] >= D.EGP_FLOAT_FIRST and x[0] not in D.EGP_EXCLUDED]
    return s


def slot_rows(sessions, slot):
    """[(start_date, weekday, month, logret_pct or None)] for every slot start."""
    h = SLOTS[slot]
    rows, prev_month = [], None
    for i, (d, c) in enumerate(sessions):
        dt = datetime.date.fromisoformat(d)
        month = d[:7]
        first_of_month = month != prev_month
        prev_month = month
        if slot == "week" and dt.weekday() != 0:
            continue
        if slot == "month" and not first_of_month:
            continue
        r = D.log_ratio(c, sessions[i + h][1]) * 100 if i + h < len(sessions) else None
        end = sessions[i + h][0] if i + h < len(sessions) else None
        rows.append((d, dt.weekday(), dt.month, r, end))
    return rows


def training_rows(rows):
    """Rows that START before the hold-out; a return whose end session is in the
    hold-out is not a training return (its return is set to None)."""
    return [r if (r[4] is None or r[4] < HOLDOUT_START) else r[:3] + (None, r[4])
            for r in rows if r[0] < HOLDOUT_START]


def buckets(rows, slot):
    """bucket label -> rows. day: weekday; week: all; month: all; plus month-of-year."""
    out = {}
    for r in rows:
        if slot == "day":
            out.setdefault("dow%d" % r[1], []).append(r)
        else:
            out.setdefault("all", []).append(r)
            if slot == "month":
                out.setdefault("moy%02d" % r[2], []).append(r)
    return out


def score_bucket(train, hold, cost, reps=D.REPS, seed=D.SEED):
    tr = [r[3] for r in train if r[3] is not None]
    rec = {"train_n": len(tr)}
    if len(tr) < MIN_TRAIN:
        rec["abstain"] = "train_n_under_%d" % MIN_TRAIN
        return rec
    d = sign(sum(tr) / len(tr))
    rec["train_mean_pct"] = sum(tr) / len(tr)   # 990l l-2: the predicted move behind every cost gate is recorded
    if d == 0:
        rec["abstain"] = "zero_training_mean"
        return rec
    # 990k k-2: section 6 gate, |predicted move| (training mean) must exceed the round-trip cost
    default_abstain = abs(sum(tr) / len(tr)) <= cost
    mature = [r for r in hold if r[3] is not None]
    # a month cluster is mature only when EVERY intended row in it has a realised close
    pending = {r[0][:7] for r in hold if r[3] is None}
    clusters = {r[0][:7] for r in mature} - pending
    unmatured = len(hold) - len(mature)
    rec.update({"direction": d, "n": len(mature), "unmatured": unmatured, "clusters": len(clusters)})
    if default_abstain:
        # the class-level default-cost abstention stays; 990n n-1: each grid value is still evaluated on its
        # own eligibility (|training mean| above that grid cost, enough mature rows and clusters).
        rec["abstain"] = "training_mean_not_above_cost"
    if len(mature) < MIN_N or len(clusters) < MIN_CLUSTERS:
        rec["counts_only"] = True      # A5: counts-only whether or not the default cost also abstains
        return rec
    gains = [d * r[3] for r in mature]
    cl = [r[0][:7] for r in mature]
    edge = boot_lower(gains, reps, seed, cl)
    long_base = sum(r[3] for r in mature) / len(mature)
    # A11: the base means are recorded for every cell that passes the maturity gates, abstaining or not
    rec["long_base_mean_pct"] = long_base
    rec["short_base_mean_pct"] = -long_base
    if default_abstain:
        rec["grid_edge_pct"] = edge      # not conservative_edge_pct: the cell is not a scored cell at the default cost
    else:
        rec["mean_gain_pct"] = sum(gains) / len(gains)
        rec["conservative_edge_pct"] = edge
        rec["cost_rt_pct"] = cost
        rec["lower_gt_cost"] = rec["conservative_edge_pct"] > cost
        # A14 (pre-registration section 6): net = gain minus round-trip cost, and skill = net minus each registered
        # benchmark, with a block-bootstrap lower bound. hold_base: keep the base currency (USD for USDEGP), no
        # conversion, no cost. hold_quote: keep the quote currency (EGP for USDEGP), valued in base terms.
        # convert_at_slot_start: always convert base to quote at slot start and back, no prediction, costs paid.
        rec["net_gain_pct"] = rec["mean_gain_pct"] - cost
        rec["benchmark_hold_base_mean_pct"] = long_base
        rec["benchmark_hold_quote_mean_pct"] = -long_base
        rec["benchmark_convert_at_slot_start_net_mean_pct"] = long_base - cost
        for nm, bench in (("hold_base", [r[3] for r in mature]), ("hold_quote", [-r[3] for r in mature]),
                          ("convert_at_slot_start", [r[3] - cost for r in mature])):
            per_row = [g - cost - b for g, b in zip(gains, bench)]
            rec["skill_vs_%s_pct" % nm] = sum(per_row) / len(per_row)
            rec["skill_vs_%s_ci_lower_pct" % nm] = boot_lower(per_row, reps, seed, cl)
    # 990l l-3: section 6 per grid value. A grid result is true only when BOTH the predicted move (the
    # training mean) and the conservative edge exceed that grid cost. Where |training mean| <= the grid
    # cost the grid result abstains: it is false, named in grid_abstentions and counted.
    mean_abs = abs(sum(tr) / len(tr))
    rec["lower_gt_grid"], rec["grid_abstentions"] = {}, {}
    for g in GRID:
        k = "%g" % g
        if mean_abs <= g:
            rec["lower_gt_grid"][k] = False
            rec["grid_abstentions"][k] = "training_mean_not_above_grid_cost"
        else:
            rec["lower_gt_grid"][k] = edge > g
    rec["n_grid_abstentions"] = len(rec["grid_abstentions"])
    return rec


def triangle_resid(series, direct, legs):
    # 990f f-4: each close mapping is built once per triangle, not once per common date
    dmap = dict(series[direct])
    lmaps = [(dict(series[n]), s) for n, s in legs]
    dates = set(dmap)
    for m, _ in lmaps:
        dates &= set(m)
    out = []
    for d in sorted(dates):
        v = math.log(dmap[d])
        for m, s in lmaps:
            v -= s * math.log(m[d])
        out.append((d, v * 100))
    return out


def score_triangle(resid, cost_rt, reps=D.REPS, seed=D.SEED):
    tr = [v for d, v in resid if d < HOLDOUT_START]
    hold = [(d, v) for d, v in resid if d >= HOLDOUT_START]
    rec = {"train_n": len(tr), "n": len(hold), "clusters": len({d[:7] for d, _ in hold})}
    if len(tr) < MIN_TRAIN or not tr:
        rec["abstain"] = "train_n_under_%d" % MIN_TRAIN
        return rec
    d = sign(sum(tr) / len(tr))
    rec["train_mean_pct"] = sum(tr) / len(tr)   # 990l l-2
    if d == 0:
        rec["abstain"] = "zero_training_mean"
        return rec
    cycle_cost = 1.5 * cost_rt
    # 990k k-2: section 6 gate with the section 12 cycle cost (1.5 x round trip)
    if abs(sum(tr) / len(tr)) <= cycle_cost:
        rec["abstain"] = "training_mean_not_above_cycle_cost"
        rec["cycle_cost_pct"] = cycle_cost
        return rec
    rec["direction"] = d
    rec["cycle_cost_pct"] = cycle_cost
    if rec["n"] < MIN_N or rec["clusters"] < MIN_CLUSTERS:
        rec["counts_only"] = True
        return rec
    gains = [d * v for _, v in hold]
    rec["mean_residual_gain_pct"] = sum(gains) / len(gains)
    rec["conservative_edge_pct"] = boot_lower(gains, reps, seed, [dt[:7] for dt, _ in hold])
    rec["lower_gt_cost"] = rec["conservative_edge_pct"] > cycle_cost
    return rec


def run(data_dir, asof, reps=D.REPS, seed=D.SEED):
    """990t: the whole store read happens under the store's publish lock (see score_fx_descriptive.run):
    one pinned generation, and a stranded generation restored before the read."""
    with F.pinned_store(data_dir) as pinned:   # 990v F7: open files through the pinned path
        return _run(pinned, asof, reps, seed)


def _run(data_dir, asof, reps=D.REPS, seed=D.SEED):
    series, load_counts = {}, {}
    for n in MAJORS:
        load_counts[n] = {}
        series[n] = load(data_dir, n, asof, False, load_counts[n])
    for n in EGP:
        load_counts[n] = {}
        series[n] = load(data_dir, n, asof, True, load_counts[n])
    out = {"asof": asof, "holdout_start": HOLDOUT_START, "reps": reps, "seed": seed,
           "cost_rt_pct": COST_RT, "grid_pct": GRID, "cells": {}, "triangles": {},
           "load_counts": load_counts}
    for n, s in series.items():
        cls = "egp" if n in EGP else "major"
        for slot in SLOTS:
            rows = slot_rows(s, slot)
            # training returns must END before the hold-out: a row that starts in
            # December but closes in January has no training return (pre-reg: training only)
            tr = training_rows(rows)
            ho = [r for r in rows if r[0] >= HOLDOUT_START]
            tb, hbk = buckets(tr, slot), buckets(ho, slot)
            # 990p F2: the day slot scores ALL five expected weekday labels; a label with no training rows
            # gets an empty list and is recorded as a train_n_under_30 abstention (not silently absent)
            if slot == "day":
                labels = ["dow%d" % i for i in range(5)]
            elif slot == "week":
                labels = ["all"]
            else:
                labels = ["all"] + ["moy%02d" % i for i in range(1, 13)]
            labels += [b for b in tb if b not in labels]
            for b in labels:
                out["cells"]["%s|%s|%s" % (n, slot, b)] = score_bucket(tb.get(b, []), hbk.get(b, []), COST_RT[cls], reps, seed)
    for direct, legs in TRIANGLES:
        cls = "egp" if direct in EGP or any(l[0] in EGP for l in legs) else "major"
        out["triangles"][direct] = score_triangle(triangle_resid(series, direct, legs), COST_RT[cls], reps, seed)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--asof", required=True)
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--reps", type=int, default=D.REPS)
    a = ap.parse_args(argv)
    msg = D.refuse_bad_asof(a.asof)
    if msg:
        print(msg)
        return 2
    if a.reps != D.REPS:
        print("refusing: --reps must be the registered %d" % D.REPS)
        return 2
    try:
        res = run(a.data, a.asof, a.reps)
    except D.DataError as e:
        print("refusing: %s" % e)
        return 2
    # publish_core: serialise first, then one atomic publish (temp beside the target, one os.replace), so a
    # failure leaves the previous report in place and no temp file behind.
    text = json.dumps(res, indent=1, sort_keys=True, allow_nan=False)
    try:
        PC.publish_file(a.out_json, text, validate=None, policy="closed")
    except PC.PublishError as e:
        print("refusing: %s" % e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
