"""First FX descriptive cell set (INS-IMPROVE-155), per
evaluation/pre_registration_fx_metals.md. Numbers only: no verdict word.
Stdlib only. Reads harvested csv (scripts/fetch_fx_metals_store.py output).
Training block only: sessions dated before HOLDOUT_START are loaded; hold-out
rows are dropped at load time, before any computation, and never read further.
"""
import argparse
import csv
import datetime
import json
import math
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_fx_metals_store as F  # noqa: E402  (990t: the store's read pin and stranded-generation recovery)
import publish_core as PC

HOLDOUT_START = "2026-01-01"
TRAIN_START = "2019-01-01"
EGP_FLOAT_FIRST = "2024-03-07"   # first session of the float regime; 2024-03-06 excluded
EGP_EXCLUDED = {"2024-03-06"}
JUMP_MULT = 5.0
JUMP_WINDOW = 60
SIGMA_WINDOW = 60
HORIZONS = {"day": 1, "week": 5, "month": 21}
V2_K = {"day": 1.15, "week": 1.28, "month": 1.20}   # frozen v2 values (scripts/ensemble.py V2_BAND_K), not refit
NAIVE_K = 1.2816
ALPHA = 0.2
REPS = 5000
SEED = 20261125
MIN_CLUSTERS = 10     # pre-reg section 8: under this, counts only
CELLS = [("EURUSD", False), ("USDJPY", False), ("USDEGP", True)]


class DataError(ValueError):
    """Unusable input data (e.g. a non-finite close); the CLIs refuse with the message."""


def parse_close(path, date, text):
    """float(text); a NaN or infinite close is rejected with the file and date (990b b-2).
    A finite value is returned as is, so callers keep their own > 0 handling."""
    try:
        c = float(text)
    except ValueError:
        raise DataError("non-numeric close %r in %s on %s" % (text, path, date)) from None
    if not math.isfinite(c):
        raise DataError("non-finite close %r in %s on %s" % (text, path, date))
    return c


def valid_asof(text):
    """Strict YYYY-MM-DD (zero padded, real calendar date). Shared by every --asof CLI."""
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%d").date().isoformat() == text
    except ValueError:
        return False


def refuse_bad_asof(text):
    """Message for a bad --asof, or None when it is valid (the CLIs return exit code 2)."""
    if valid_asof(text):
        return None
    return "refusing: --asof must be a calendar date written YYYY-MM-DD, got %r" % text


def winkler(real, lo, hi, alpha=ALPHA):
    w = hi - lo
    if lo <= real <= hi:
        return w
    return w + (2 / alpha) * ((lo - real) if real < lo else (real - hi))


def next_monday(d):
    dt = datetime.date.fromisoformat(d)
    return (dt + datetime.timedelta(days=(7 - dt.weekday()) % 7)).isoformat()


def load_sessions(path, holdout=HOLDOUT_START, start=TRAIN_START):
    """Return (sessions, counts). sessions = [(date, close)] ascending.
    Hold-out and pre-start rows dropped first. Sat/Sun bars merge into the
    following Monday: kept only when a Monday bar exists (session close = the
    Monday close); a weekend bar with no Monday bar is dropped and counted."""
    bars = {}
    dropped_holdout = 0
    null_close = 0   # 990e e-2: in-window rows with an empty close, counted after the date filters
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            d = r["date"]
            if d >= holdout:
                dropped_holdout += 1
                continue
            if d < start:
                continue
            if not r["close"]:
                null_close += 1
                continue
            c = parse_close(path, d, r["close"])
            if c <= 0:
                # 990k k-3: only an empty (NULL) close may be dropped; a zero or negative close is a data error
                raise DataError("non-positive close %r in %s on %s" % (r["close"], path, d))
            bars[d] = c
    sess, merged, orphan = {}, 0, 0
    for d in sorted(bars):
        wd = datetime.date.fromisoformat(d).weekday()
        if wd >= 5:
            m = next_monday(d)
            if m in bars and m < holdout:
                merged += 1
            else:
                orphan += 1
            continue
        sess[d] = bars[d]
    return sorted(sess.items()), {"weekend_bars_merged": merged,
                                   "weekend_bars_dropped_no_monday": orphan,
                                   "holdout_rows_dropped_at_load": dropped_holdout,
                                   "null_close_rows_dropped_in_window": null_close}


def log_ratio(a, b):
    """F8: math.log(b / a) that survives a ratio that under/overflows (1e300 -> 1e-300 gives 0.0): falls back to
    log(b) - log(a). A non-positive input raises DataError instead of a bare ValueError."""
    try:
        r = b / a
        if 0.0 < r < math.inf:
            return math.log(r)
    except (ZeroDivisionError, OverflowError):
        pass
    if not (a > 0 and b > 0):
        raise DataError("non-positive close in a return (%r, %r)" % (a, b))
    return math.log(b) - math.log(a)


def jump_flags(closes):
    """flag[j] True when |ret j| > 5 x median |ret| of the prior 60 returns."""
    rets = [log_ratio(closes[j - 1], closes[j]) for j in range(1, len(closes))]
    flags = [False] * len(closes)
    for j in range(1, len(closes)):
        prior = [abs(x) for x in rets[max(0, j - 1 - JUMP_WINDOW):j - 1]]
        if len(prior) >= JUMP_WINDOW and abs(rets[j - 1]) > JUMP_MULT * statistics.median(prior):
            flags[j] = True
    return flags


def build_rows(sessions, h, egp, drop_jumps):
    """Non-overlapping cutoffs every h sessions from index SIGMA_WINDOW."""
    if egp:
        sessions = [s for s in sessions if s[0] >= EGP_FLOAT_FIRST and s[0] not in EGP_EXCLUDED]
    dates = [s[0] for s in sessions]
    closes = [s[1] for s in sessions]
    flags = jump_flags(closes) if egp else [False] * len(closes)
    rows, excluded_jump = [], 0
    i = SIGMA_WINDOW
    while i + h < len(closes):
        rets = [log_ratio(closes[j - 1], closes[j]) for j in range(i - SIGMA_WINDOW + 1, i + 1)]
        mean = sum(rets) / len(rets)
        sigma = math.sqrt(sum((x - mean) ** 2 for x in rets) / (len(rets) - 1))
        real = log_ratio(closes[i], closes[i + h]) * 100
        if drop_jumps and any(flags[i - SIGMA_WINDOW + 1:i + h + 1]):
            excluded_jump += 1
        else:
            rows.append({"cutoff": dates[i], "cluster": dates[i][:7], "real": real, "sigma": sigma})
        i += h
    return rows, excluded_jump


def pending_clusters(sessions, h, egp):
    """Calendar months of intended cutoffs (same grid as build_rows) whose realised close is
    not in the sessions: such a month is not a mature cluster (990b b-2). The intended grid is
    walked before any unrealised cutoff is discarded."""
    if egp:
        sessions = [s for s in sessions if s[0] >= EGP_FLOAT_FIRST and s[0] not in EGP_EXCLUDED]
    out, i = set(), SIGMA_WINDOW
    while i < len(sessions):
        if i + h >= len(sessions):
            out.add(sessions[i][0][:7])
        i += h
    return out


def score(rows, hname):
    h = HORIZONS[hname]
    clusters = {}
    for r in rows:
        half_n = NAIVE_K * r["sigma"] * math.sqrt(h) * 100
        half_v = V2_K[hname] * r["sigma"] * math.sqrt(h) * 100
        c = clusters.setdefault(r["cluster"], [0, 0.0, 0.0, 0, 0, 0.0, 0])
        c[0] += 1
        c[1] += winkler(r["real"], -half_v, half_v)
        c[2] += winkler(r["real"], -half_n, half_n)
        c[3] += abs(r["real"]) <= half_v
        c[4] += abs(r["real"]) <= half_n
        c[5] += abs(r["real"])
        c[6] += r["real"] > 0
    return list(clusters.values())


def counts_only(n_clusters):
    """Pre-reg section 8: under MIN_CLUSTERS mature clusters, output is counts only."""
    return n_clusters < MIN_CLUSTERS


def stats(cl):
    n = sum(c[0] for c in cl)
    isv = sum(c[1] for c in cl) / n
    isn = sum(c[2] for c in cl) / n
    return {"n": n, "clusters": len(cl), "mean_is_v2": isv, "mean_is_naive": isn,
            # zero naive loss: skill undefined (None), never a ZeroDivisionError (990b b-3)
            "range_skill_v2_vs_naive": (1 - isv / isn) if isn != 0 else None,
            "coverage_v2": sum(c[3] for c in cl) / n, "coverage_naive": sum(c[4] for c in cl) / n,
            "rw_mean_abs_move_pp": sum(c[5] for c in cl) / n,
            "share_up": sum(c[6] for c in cl) / n}


def percentile_ci(v):
    """[2.5th, 97.5th] percentile using the number of DEFINED replicates m (not the requested
    reps); None when no replicate is defined (990b: index by the defined count)."""
    v = sorted(v)
    m = len(v)
    if not m:
        return None
    return [v[int(0.025 * m)], v[min(m - 1, int(0.975 * m))]]


def boot(cl, reps=REPS, seed=SEED):
    rng = random.Random(seed)
    k = len(cl)
    rs, cv, cn, undefined = [], [], [], 0
    for _ in range(reps):
        s = [cl[rng.randrange(k)] for _ in range(k)]
        n = sum(c[0] for c in s)
        isv, isn = sum(c[1] for c in s), sum(c[2] for c in s)
        if isn == 0:       # zero naive loss: skill undefined for this replicate; coverage still used
            undefined += 1
        else:
            rs.append(1 - isv / isn)
        cv.append(sum(c[3] for c in s) / n)
        cn.append(sum(c[4] for c in s) / n)
    out = {"skill_undefined_replicates": undefined}
    for name, v in (("range_skill_ci95", rs), ("coverage_v2_ci95", cv), ("coverage_naive_ci95", cn)):
        out[name] = percentile_ci(v)
    return out


def run(data_dir, reps=REPS):
    """990t (the 990s partial): the whole store read happens under the store's publish lock, as in
    score_fx_holdout.run - a publish cannot swap the store between the per-cell CSV opens, and a
    generation stranded by a publish killed between its two renames (publish_dir's documented
    SIGKILL/power-loss window) is restored before the read, so a descriptive run never sees the
    store absent only because a publish died."""
    with F.pinned_store(data_dir) as pinned:   # 990v F7: open files through the pinned path
        return _run(pinned, reps)


def _run(data_dir, reps=REPS):
    out = {"holdout_start": HOLDOUT_START, "train_start": TRAIN_START, "reps": reps, "seed": SEED,
           "v2_k": V2_K, "naive_k": NAIVE_K, "cells": {}}
    for name, egp in CELLS:
        sessions, counts = load_sessions(os.path.join(data_dir, name + ".csv"))
        variants = [("all_rows", False), ("jump_days_excluded", True)] if egp else [("all_rows", False)]
        cell = {"load_counts": counts, "sessions": len(sessions), "horizons": {}}
        for hname, h in HORIZONS.items():
            for vname, dj in variants:
                rows, exj = build_rows(sessions, h, egp, dj)
                if not rows:
                    # keep the jump-exclusion count: an all-excluded cell is not a cell that had no cutoff
                    cell["horizons"]["%s/%s" % (hname, vname)] = {
                        "n": 0, "clusters": 0, "clusters_mature": 0, "rows_dropped_for_jump_days": exj}
                    continue
                pend = pending_clusters(sessions, h, egp)
                # 990q: stats() and boot() describe the mature clusters only - the population n_mature counts -
                # so the pending months' rows are dropped before scoring. score() returns value-lists with no
                # cluster identity, so the filter has to happen on the rows.
                mature_rows = [r for r in rows if r["cluster"] not in pend]
                cl = score(mature_rows, hname)
                n_mature = len({r["cluster"] for r in mature_rows})
                if counts_only(n_mature):
                    # pre-reg section 8: under 10 mature clusters, counts only. A month whose last
                    # intended cutoff has no realised close yet is not mature (990b b-2).
                    cell["horizons"]["%s/%s" % (hname, vname)] = {
                        # 990q: the counts-only record keeps reporting every cluster present in the rows
                        "n": len(rows), "clusters": len({r["cluster"] for r in rows}),
                        "clusters_mature": n_mature, "counts_only": True,
                        "rows_dropped_for_jump_days": exj,
                        "first_cutoff": rows[0]["cutoff"], "last_cutoff": rows[-1]["cutoff"]}
                    continue
                s = stats(cl)
                s["clusters_mature"] = n_mature
                s.update(boot(cl, reps))
                s["rows_dropped_for_jump_days"] = exj
                # 990s: the statistical branch's bounds name the rows the statistics describe. With a
                # pending month, rows[-1] names a cluster stats() and boot() exclude, so last_cutoff and the
                # numbers would describe two different populations. The counts-only branch above keeps rows.
                s["first_cutoff"], s["last_cutoff"] = mature_rows[0]["cutoff"], mature_rows[-1]["cutoff"]
                cell["horizons"]["%s/%s" % (hname, vname)] = s
        out["cells"][name] = cell
    return out


def ci_text(ci, fmt):
    """'lo, hi' or 'undefined' when no replicate was defined."""
    return "undefined" if ci is None else (fmt + ", " + fmt) % tuple(ci)


def render(res):
    L = ["# FX first descriptive cell set (numbers only)", "",
         "Training block only (sessions %s to before %s; EGP from %s, 2024-03-06 excluded). "
         "Cutoffs every h sessions (non-overlapping), cluster = calendar month of the cutoff. "
         "Bands are +/- k x sigma60 x sqrt(h) on the h-session log close-to-close move (pp); "
         "v2 k = frozen EGX values %s, not refit; naive k = %s. Bootstrap: %d reps, seed %d, "
         "whole-cluster resampling." % (res["train_start"], res["holdout_start"], EGP_FLOAT_FIRST,
                                        res["v2_k"], res["naive_k"], res["reps"], res["seed"]), "",
         "| Cell | Horizon / rows | n | clusters | v2 IS | naive IS | RangeSkill v2 vs naive [95% CI] | cov v2 [CI] | cov naive [CI] | RW mean abs move pp | share up |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for cn, cell in res["cells"].items():
        for hk, s in cell["horizons"].items():
            if not s.get("n"):
                L.append("| %s | %s | 0 | 0 | no usable row (jump-excluded: %d) | | | | | | |"
                         % (cn, hk, s.get("rows_dropped_for_jump_days", 0)))
                continue
            if s.get("counts_only"):
                L.append("| %s | %s | %d | %d | counts only: %d mature clusters, under %d, no statistic | | | | | | |"
                         % (cn, hk, s["n"], s["clusters"], s["clusters_mature"], MIN_CLUSTERS))
                continue
            rsk = ("undefined (zero naive loss) [%s]" % ci_text(s["range_skill_ci95"], "%.4f")
                   if s["range_skill_v2_vs_naive"] is None else
                   "%.4f [%s]" % (s["range_skill_v2_vs_naive"], ci_text(s["range_skill_ci95"], "%.4f")))
            L.append("| %s | %s | %d | %d | %.4f | %.4f | %s | %.3f [%s] | %.3f [%s] | %.4f | %.3f |" % (
                cn, hk, s["n"], s["clusters"], s["mean_is_v2"], s["mean_is_naive"], rsk,
                s["coverage_v2"], ci_text(s["coverage_v2_ci95"], "%.3f"),
                s["coverage_naive"], ci_text(s["coverage_naive_ci95"], "%.3f"),
                s["rw_mean_abs_move_pp"], s["share_up"]))
    return "\n".join(L) + "\n"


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
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--out-md", required=True)
    a = ap.parse_args(argv)
    # 6112464884 F3: one destination for both reports would leave only the MD (the second write replaces
    # the first) while exiting 0 - refuse a shared destination before writing either file.
    if os.path.realpath(a.out_json) == os.path.realpath(a.out_md):
        print("refusing: --out-json and --out-md resolve to the same path (%s)" % os.path.realpath(a.out_json))
        return 2
    # the pair publishes as ONE generation, which holds the files of one directory
    if os.path.dirname(os.path.realpath(a.out_json)) != os.path.dirname(os.path.realpath(a.out_md)):
        print("refusing: --out-json and --out-md must be in one directory (the pair publishes as one generation)")
        return 2
    try:
        res = run(a.data)
    except DataError as e:
        print("refusing: %s" % e)
        return 2
    # publish_core: the two reports are ONE directory generation, switched by one symlink replace, so a reader
    # that resolves the link once never sees the new MD beside the old JSON. Both are serialised before anything
    # is written: a NaN or a render failure publishes nothing and leaves the previous generation live.
    json_text = json.dumps(res, indent=2, sort_keys=True, allow_nan=False)
    md_text = render(res)
    texts = {os.path.basename(a.out_json): json_text, os.path.basename(a.out_md): md_text}
    link = os.path.join(os.path.dirname(os.path.realpath(a.out_json)), "published")

    def build(gen):
        for name, text in sorted(texts.items()):
            with open(os.path.join(gen, name), "w", encoding="utf-8") as f:
                f.write(text)

    try:
        PC.publish_dir(link, build, validate=_generation_validator(sorted(texts)), policy="closed")
    except PC.PublishError as e:
        print("refusing: %s" % e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
