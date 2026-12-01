"""FX hold-out scoring run (INS-IMPROVE-156), per evaluation/pre_registration_fx_metals.md
(sections 2, 3, 7, 8). Numbers only. Stdlib only. Scores ONLY the hold-out block:
cutoffs dated HOLDOUT_START to the last matured session. Frozen v2 k, naive k,
5000 reps and seed are fixed constants; nothing is refit. Metals are not in this run.

Gate 1 (runs first, per cell/horizon/variant): zero-move falsification. A band
collapsed to [0, 0] has interval score 10 x |real| (alpha 0.2). If its RangeSkill
against the naive band is > 0 on any hold-out set, the run STOPS with exit code 3
and writes only the gate block: no v2 number is produced.

Gate 2 (pre-reg section 8): under MIN_CLUSTERS fully mature cutoff clusters for a
cell/horizon/variant the output is COUNTS ONLY (no skill, coverage or CI).
"""
import argparse
import csv
import hashlib
import json
import math
import os
import random
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import score_fx_descriptive as D  # noqa: E402
import fetch_fx_metals_store as F  # noqa: E402  (990s: the store's read pin and stranded-generation recovery)
import publish_core as PC

HOLDOUT_START = "2026-01-01"
MIN_CLUSTERS = 10
MIN_N = 30
KEEP_SKILL = 0.10
COV_BAND = (0.75, 0.85)
CELLS = [("EURUSD", False), ("USDJPY", False), ("USDEGP", True),
         ("SAREGP_DERIVED", True), ("AEDEGP_DERIVED", True)]
CROSS = {"SAREGP_DERIVED": "USDSAR", "AEDEGP_DERIVED": "USDAED"}


def gate_positive(skill_value):
    """The falsification gate fires on any positive zero-move skill."""
    return skill_value > 0


def zero_move_check(cl):
    """(RangeSkill of the [0,0] band vs naive, gate fires). Single call site
    for the falsification threshold: a positive value stops the run."""
    z = skill(cl, col=5)
    if z is None:          # zero naive loss: the gate is undefined, reported as such
        return None, False
    return z, gate_positive(z)


def zero_is(real):
    return D.winkler(real, 0.0, 0.0)


def load_all(path, asof):
    """Sessions for the whole history (training bars are only the point-in-time
    sigma warm-up). Bars dated on or after asof (UTC date of the run) are the
    partial day and are dropped (pre-reg section 3)."""
    # asof is the loader's exclusive upper bound, so a weekend bar is merged (or
    # counted as an orphan) only against Mondays that are inside the window
    s, counts = D.load_sessions(path, holdout=asof)
    counts = dict(counts)
    counts["partial_day_sessions_dropped"] = counts.pop("holdout_rows_dropped_at_load", 0)
    return s, counts


class Rows(list):
    """990d: the scored rows plus what the intended grid says about maturity and warm-up.
    `pending` = calendar months holding an intended cutoff with no realised close yet, recorded
    BEFORE jump exclusion (d-1); `warmup_dropped` = [{"cutoff", "reason"}] for cutoffs without a
    full sigma window (d-2). Both are metadata; the list itself is only the scored rows."""
    pending = frozenset()
    warmup_dropped = ()


def build_rows(sessions, h, egp, drop_jumps):
    """(rows, dropped_jump). Cutoffs: the first session dated >= HOLDOUT_START, then every h
    sessions (the grid is anchored on that first cutoff, whatever the history before it). A
    cutoff whose realised close (index + h) does not exist yet is an INTENDED row that is not
    matured. 990d d-1: its month is recorded in rows.pending even when the jump filter drops the
    cutoff, so maturity follows the intended grid for every variant. 990d d-2: warm-up is per
    cutoff: a cutoff with fewer than SIGMA_WINDOW prior returns is listed in rows.warmup_dropped
    with its reason and later cutoffs with a full window are still scored (design choice mine:
    skip, not reject)."""
    if egp:
        sessions = [s for s in sessions if s[0] >= D.EGP_FLOAT_FIRST and s[0] not in D.EGP_EXCLUDED]
    dates = [s[0] for s in sessions]
    closes = [s[1] for s in sessions]
    flags = D.jump_flags(closes) if egp else [False] * len(closes)
    i0 = next((k for k, d in enumerate(dates) if d >= HOLDOUT_START), None)
    rows, dropped = Rows(), 0
    pend, warm = set(), []
    rows.pending, rows.warmup_dropped = pend, warm
    if i0 is None:
        return rows, dropped
    i = i0
    while i < len(closes):
        matured = i + h < len(closes)
        if not matured:
            pend.add(dates[i][:7])
        if i < D.SIGMA_WINDOW:
            warm.append({"cutoff": dates[i], "reason": "only %d prior returns, SIGMA_WINDOW is %d" % (i, D.SIGMA_WINDOW)})
            i += h
            continue
        rets = [D.log_ratio(closes[j - 1], closes[j]) for j in range(i - D.SIGMA_WINDOW + 1, i + 1)]
        mean = sum(rets) / len(rets)
        sigma = math.sqrt(sum((x - mean) ** 2 for x in rets) / (len(rets) - 1))
        end = min(i + h, len(closes) - 1)
        if drop_jumps and any(flags[i - D.SIGMA_WINDOW + 1:end + 1]):
            dropped += 1
        else:
            real = D.log_ratio(closes[i], closes[i + h]) * 100 if matured else None
            rows.append({"cutoff": dates[i], "cluster": dates[i][:7], "real": real,
                         "sigma": sigma, "matured": matured})
        i += h
    return rows, dropped


def mature_clusters(rows):
    """Clusters whose every intended row has a realised close. 990d d-1: a month in rows.pending
    (an intended cutoff without a realised close, even one the jump filter dropped) is not mature."""
    pend = getattr(rows, "pending", ())
    by = {}
    for r in rows:
        by.setdefault(r["cluster"], []).append(r["matured"])
    return {k for k, v in by.items() if all(v) and k not in pend}


def fill(rows, hname):
    h = D.HORIZONS[hname]
    for r in rows:
        r["half_v2"] = D.V2_K[hname] * r["sigma"] * math.sqrt(h) * 100
        r["half_naive"] = D.NAIVE_K * r["sigma"] * math.sqrt(h) * 100
        if r["real"] is not None:
            x = r["real"]
            r["is_v2"] = D.winkler(x, -r["half_v2"], r["half_v2"])
            r["is_naive"] = D.winkler(x, -r["half_naive"], r["half_naive"])
            r["is_zero"] = zero_is(x)
            r["in_v2"] = abs(x) <= r["half_v2"]
            r["in_naive"] = abs(x) <= r["half_naive"]


def cluster_tuples(rows, mature):
    cl = {}
    for r in rows:
        if r["cluster"] in mature:
            c = cl.setdefault(r["cluster"], [0, 0.0, 0.0, 0, 0, 0.0])
            c[0] += 1
            c[1] += r["is_v2"]
            c[2] += r["is_naive"]
            c[3] += r["in_v2"]
            c[4] += r["in_naive"]
            c[5] += r["is_zero"]
    return list(cl.values())


def skill(cl, col=1):
    """RangeSkill, or None when the naive loss is zero (undefined, not a pass)."""
    den = sum(c[2] for c in cl)
    if den == 0:
        return None
    return 1 - sum(c[col] for c in cl) / den


def boot(cl, reps, seed):
    rng = random.Random(seed)
    k = len(cl)
    rs, cv, cn, undefined = [], [], [], 0
    for _ in range(reps):
        s = [cl[rng.randrange(k)] for _ in range(k)]
        n = sum(c[0] for c in s)
        r = skill(s)
        if r is None:      # resample with zero naive loss: skill undefined, replicate not used
            undefined += 1
        else:
            rs.append(r)
        cv.append(sum(c[3] for c in s) / n)
        cn.append(sum(c[4] for c in s) / n)
    out = {"skill_undefined_replicates": undefined}
    for name, v in (("range_skill_ci95", rs), ("coverage_v2_ci95", cv), ("coverage_naive_ci95", cn)):
        v.sort()
        m = len(v)
        out[name] = [v[int(0.025 * m)], v[min(m - 1, int(0.975 * m))]] if m else None
    return out


def keep_block(s):
    lo, hi = s["coverage_v2_ci95"]
    rsk = s["range_skill_v2_vs_naive"]
    conds = {"range_skill_ge_0.10": rsk is not None and rsk >= KEEP_SKILL,
             "coverage_ci_overlaps_0.75_0.85": lo <= COV_BAND[1] and hi >= COV_BAND[0],
             "n_ge_30": s["n"] >= MIN_N,
             "clusters_ge_10": s["clusters"] >= MIN_CLUSTERS}
    return {"conditions": conds, "all_met": all(conds.values())}


def cross_counts(data_dir, name, asof):
    """Dropped-date counts and overlap rate for a derived cross-rate, hold-out
    window [HOLDOUT_START, asof) on the raw input files (dates with a positive close)."""
    other = CROSS[name]

    def dates(fn):
        out = set()
        with open(os.path.join(data_dir, fn + ".csv"), newline="") as f:
            for r in csv.DictReader(f):
                d = r["date"]
                if HOLDOUT_START <= d < asof and r["close"] and D.parse_close(fn + ".csv", d, r["close"]) > 0:
                    out.add(d)
        return out
    e, o = dates("USDEGP"), dates(other)
    common, union = e & o, e | o
    return {"window": [HOLDOUT_START, "before " + asof], "usdegp_dates": len(e), other.lower() + "_dates": len(o),
            "common_dates_kept": len(common), "dropped_usdegp_only": len(e - o),
            "dropped_%s_only" % other.lower(): len(o - e), "dropped_total": len(union - common),
            "overlap_rate_common_over_union": len(common) / len(union) if union else None,
            "overlap_rate_common_over_usdegp": len(common) / len(e) if e else None}


def counts_only_rows(rows, name, hname, vname, mature, with_cutoff=False):
    """Audit rows of a counts-only group: maturity flags only. Realised move, sigma, band halves,
    interval scores and coverage flags would let a reader rebuild the withheld metrics (990b b-6),
    so none is carried. No cluster identity either.
    with_cutoff (990c, the 157 and 159 runs, Moos's decision): the cutoff is an identifier, and without
    it a counts-only row cannot be joined to the full row of the same cell, horizon and cutoff. When
    True the cutoff is the ONLY field added. The default (False, the 156 run) is unchanged.
    The aggregate exclusion and maturity counts stay in the group's summary.
    vname None leaves the variant key out (groups without variants)."""
    out = []
    for r in rows:
        d = {"cell": name, "horizon": hname, "matured": r["matured"],
             "in_mature_cluster": r["cluster"] in mature}
        if with_cutoff:
            d["cutoff"] = r["cutoff"]
        if vname is not None:
            d["variant"] = vname
        out.append(d)
    return out


def run(data_dir, asof, reps=D.REPS, seed=D.SEED):
    """990s: the whole store read happens under the store's publish lock, so a publish between the derived
    series load and cross_counts() cannot leave the cross-rate diagnostics describing another generation."""
    with F.pinned_store(data_dir) as pinned:   # 990v F7: open files through the pinned path
        return _run(pinned, asof, reps, seed)


def _run(data_dir, asof, reps=D.REPS, seed=D.SEED):
    out = {"holdout_start": HOLDOUT_START, "asof_utc_date": asof, "reps": reps, "seed": seed,
           "v2_k": D.V2_K, "naive_k": D.NAIVE_K, "min_clusters": MIN_CLUSTERS,
           "cells": {}, "rows": [], "gate": {"zero_move": []}}
    # 990e e-1: variant-specific cutoff identities of COUNTS-ONLY groups. They are kept out of the
    # counts-only report (cells, rows) and published as a separate section/file, because the
    # first/last cutoff of a one-row group joined to the all_rows record of the same cell, horizon and
    # cutoff gives back the withheld scores and coverage. Aggregate counts stay in the report.
    out["cutoff_identities"] = []
    prepared = []
    for name, egp in CELLS:
        sessions, counts = load_all(os.path.join(data_dir, name + ".csv"), asof)
        cell = {"load_counts": counts, "sessions": len(sessions), "horizons": {}}
        if name in CROSS:
            cell["cross_rate_counts"] = cross_counts(data_dir, name, asof)
        variants = [("all_rows", False), ("jump_days_excluded", True)] if egp else [("all_rows", False)]
        for hname, h in D.HORIZONS.items():
            for vname, dj in variants:
                rows, dropped = build_rows(sessions, h, egp, dj)
                fill(rows, hname)
                mature = mature_clusters(rows)
                scored = [r for r in rows if r["cluster"] in mature]
                prepared.append((name, hname, vname, rows, scored, mature, dropped, cell))
                out["cells"][name] = cell
    # Gate 1 first: nothing else is computed until every zero-move check is done.
    failed = False
    for name, hname, vname, rows, scored, mature, dropped, cell in prepared:
        if not scored:
            continue
        cl = cluster_tuples(scored, mature)
        z, fires = zero_move_check(cl)
        ok = not fires
        failed = failed or not ok
        # A12: the gate decision stays for every group, but the numeric value is withheld below MIN_CLUSTERS
        # (a counts-only group must not publish a score); undefined_zero_naive_loss still reflects the real value.
        out["gate"]["zero_move"].append({"cell": name, "horizon": hname, "rows": vname, "n": len(scored),
                                         "range_skill_zero_move_vs_naive": z if len(cl) >= MIN_CLUSTERS else None,
                                         "value_withheld_counts_only": len(cl) < MIN_CLUSTERS, "positive_skill": not ok,
                                         "undefined_zero_naive_loss": z is None})
    out["gate"]["stop_positive_skill"] = failed
    if failed:
        return out
    for name, hname, vname, rows, scored, mature, dropped, cell in prepared:
        key = "%s/%s" % (hname, vname)
        info = {"rows_intended": len(rows) + dropped + len(getattr(rows, "warmup_dropped", ())), "rows_matured": sum(r["matured"] for r in rows),
                "rows_in_mature_clusters": len(scored), "clusters_total": len({r["cluster"] for r in rows}),
                "clusters_mature": len(mature), "rows_dropped_for_jump_days": dropped,
                "cutoffs_dropped_no_warmup": list(getattr(rows, "warmup_dropped", ()))}
        if not scored:
            info["n"] = 0
            cell["horizons"][key] = info
            out["rows"] += counts_only_rows(rows, name, hname, vname, mature)
            continue
        cl = cluster_tuples(scored, mature)
        n = sum(c[0] for c in cl)
        info.update({"n": n, "clusters": len(cl)})
        if len(cl) < MIN_CLUSTERS:
            out["cutoff_identities"].append({"cell": name, "horizon": hname, "variant": vname,
                                             "first_cutoff": min(r["cutoff"] for r in rows),
                                             "last_cutoff": max(r["cutoff"] for r in rows)})
            info["counts_only"] = True
            info["keep_rule"] = "COUNTS ONLY (fewer than %d mature clusters)" % MIN_CLUSTERS
            cell["horizons"][key] = info
            out["rows"] += counts_only_rows(rows, name, hname, vname, mature)
            continue
        else:
            info["first_cutoff"] = min(r["cutoff"] for r in scored)    # 990w F3: scored rows only; pending rows stay in the audit list
            info["last_cutoff"] = max(r["cutoff"] for r in scored)
            info["counts_only"] = False
            info.update({"mean_is_v2": sum(c[1] for c in cl) / n, "mean_is_naive": sum(c[2] for c in cl) / n,
                         "range_skill_v2_vs_naive": skill(cl),
                         "coverage_v2": sum(c[3] for c in cl) / n, "coverage_naive": sum(c[4] for c in cl) / n})
            info.update(boot(cl, reps, seed))
            kb = keep_block(info)
            info["keep_rule_conditions"] = kb["conditions"]
            info["keep_rule_all_met"] = kb["all_met"]
            if name in CROSS:
                info["keep_rule"] = "DESCRIPTIVE ONLY (derived cross-rate)"
            else:
                info["keep_rule"] = "KEEP-ELIGIBLE" if kb["all_met"] else "NOT KEEP-ELIGIBLE"
        if info["range_skill_v2_vs_naive"] is None:
            info["range_skill_note"] = "undefined: zero naive loss in the mature clusters; not a pass"
            info["keep_rule"] = "NOT KEEP-ELIGIBLE (RangeSkill undefined)" if name not in CROSS else info["keep_rule"]
        cell["horizons"][key] = info
        for r in rows:
            out["rows"].append(dict(r, cell=name, horizon=hname, variant=vname,
                                    in_mature_cluster=r["cluster"] in mature))
    return out


def render(res):
    L = ["# FX hold-out run (numbers only)", "",
         "Hold-out sessions %s to the last matured session (asof UTC date %s, partial day dropped). v2 k %s (frozen, not refit), "
         "naive k %s, %d reps, seed %d, whole-cluster resampling, cluster = calendar month of the cutoff." % (
             res["holdout_start"], res["asof_utc_date"], res["v2_k"], res["naive_k"], res["reps"], res["seed"]), "",
         "Zero-move gate (RangeSkill of a [0,0] band vs naive; positive = stop):", ""]
    for g in res["gate"]["zero_move"]:
        if g["range_skill_zero_move_vs_naive"] is None:
            L.append("- %s %s %s n=%d: undefined (zero naive loss), not a pass" % (g["cell"], g["horizon"], g["rows"], g["n"]))
            continue
        L.append("- %s %s %s n=%d: %.4f" % (g["cell"], g["horizon"], g["rows"], g["n"], g["range_skill_zero_move_vs_naive"]))
    if res["gate"]["stop_positive_skill"]:
        L += ["", "STOPPED: positive zero-move skill; no v2 numbers produced."]
        return "\n".join(L) + "\n"
    L += ["", "| Cell | Horizon/rows | n | mature clusters | RangeSkill [CI] | cov v2 [CI] | rule |", "|---|---|---|---|---|---|---|"]
    for cn, cell in res["cells"].items():
        for hk, s in cell["horizons"].items():
            if s.get("counts_only") is False and s["range_skill_v2_vs_naive"] is None:
                L.append("| %s | %s | %d | %d | undefined (zero naive loss) | %.3f [%.3f, %.3f] | %s |" % (
                    cn, hk, s["n"], s["clusters"], s["coverage_v2"], *s["coverage_v2_ci95"], s["keep_rule"]))
            elif s.get("counts_only") is False:
                L.append("| %s | %s | %d | %d | %.4f [%.4f, %.4f] | %.3f [%.3f, %.3f] | %s |" % (
                    cn, hk, s["n"], s["clusters"], s["range_skill_v2_vs_naive"], *s["range_skill_ci95"],
                    s["coverage_v2"], *s["coverage_v2_ci95"], s["keep_rule"]))
            else:
                L.append("| %s | %s | %s | %s | counts only | counts only | %s |" % (
                    cn, hk, s.get("n", 0), s.get("clusters", 0), s.get("keep_rule", "no matured rows")))
    for cn, cell in res["cells"].items():
        if "cross_rate_counts" in cell:
            L += ["", "%s: %s" % (cn, json.dumps(cell["cross_rate_counts"], sort_keys=True))]
    return "\n".join(L) + "\n"


valid_asof = D.valid_asof


def _atomic_write(path, write):
    """Write and validate beside the destination before replacing the previous report."""
    parent = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".%s." % os.path.basename(path), suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            write(f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _generation_validator(names):
    """validate(gen) for publish_core.publish_dir: every file of the report set is present, regular and non-empty."""
    def validate(gen):
        for name in names:
            p = os.path.join(gen, name)
            if not os.path.isfile(p) or os.path.islink(p):
                raise RuntimeError("report set is missing %s" % name)
            if os.path.getsize(p) == 0:
                raise RuntimeError("%s is empty" % name)
        return True
    return validate


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--asof", required=True, help="UTC date of the run; bars on or after it are partial and dropped")
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--out-md", required=True)
    ap.add_argument("--out-cutoffs-json", default=None,
                    help="separate file for the cutoff identities of counts-only groups (990e e-1); "
                         "not written when omitted")
    ap.add_argument("--reps", type=int, default=D.REPS)
    a = ap.parse_args(argv)
    if not valid_asof(a.asof):
        print("refusing: --asof must be a calendar date written YYYY-MM-DD, got %r" % a.asof)
        return 2
    if a.reps != D.REPS:
        print("refusing: --reps must be the registered %d" % D.REPS)
        return 2
    try:
        res = run(a.data, a.asof, a.reps)
    except D.DataError as e:
        print("refusing: %s" % e)
        return 2
    ids = res.pop("cutoff_identities", [])      # never part of the counts-only report
    # publish_core: the JSON, the MD and the hold-out-cutoff file are ONE directory generation, switched by one
    # symlink replace. The .generation commit marker is gone: the symlink is the commit point, and a reader that
    # needs one set resolves the link once (publish_core.resolve_dir) and opens every file beneath it.
    outs = [a.out_json, a.out_md] + ([a.out_cutoffs_json] if a.out_cutoffs_json else [])
    if len({os.path.realpath(p) for p in outs}) != len(outs):
        print("refusing: report destinations must be distinct paths")
        return 2
    if len({os.path.dirname(os.path.realpath(p)) for p in outs}) != 1:
        print("refusing: the report set publishes as ONE generation, so every destination must be in one directory")
        return 2
    link = os.path.join(os.path.dirname(os.path.realpath(a.out_json)), "published")
    if any(os.path.abspath(p) == link for p in outs):
        print("refusing: a report destination is the published link itself (%s)" % link)
        return 2
    texts = {a.out_json: json.dumps(res, indent=1, sort_keys=True, allow_nan=False),
             a.out_md: render(res)}
    if a.out_cutoffs_json:
        cutoff_doc = {"asof_utc_date": a.asof, "note": "cutoff identities of counts-only groups; do not join to the all_rows records in a counts-only release",
                      "cutoff_identities": ids}
        texts[a.out_cutoffs_json] = json.dumps(cutoff_doc, indent=1, sort_keys=True, allow_nan=False)
    by_name = {os.path.basename(p): t for p, t in texts.items()}

    def build(gen):
        for name, text in sorted(by_name.items()):
            with open(os.path.join(gen, name), "w", encoding="utf-8", newline="") as f:
                f.write(text)

    try:
        PC.publish_dir(link, build, validate=_generation_validator(sorted(by_name)), policy="closed")
    except PC.PublishError as e:
        print("refusing: %s" % e)
        return 2
    if res["gate"]["stop_positive_skill"]:
        print("STOP: zero-move band shows positive skill on the hold-out; treat as leakage/bug")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
