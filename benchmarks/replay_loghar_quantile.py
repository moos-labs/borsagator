#!/usr/bin/env python3
"""Round 85 challenger 2: log-HAR vol forecast + quantile-regression band width.

Pre-registration: docs/round85_loghar_quantile_prereg.md (committed before
any number). Reuses replay_log_har.py unchanged for the volatility
forecast; the new part is the width map half = exp(a) * unit**b, with
(a, b) the tau = 0.80 linear quantile regression of ln|move| on ln(unit)
fitted per horizon on training cells 1-47 only. Additive: nothing edits
scripts/ensemble.py or frozen values.

Usage:
  replay_loghar_quantile.py fit --captures DIR ... --out FILE
  replay_loghar_quantile.py describe --frozen FILE --captures DIR ... [--min-cell 48 --max-cell 102]
      (numbers only, no verdict; plain log-HAR control alongside)
  replay_loghar_quantile.py score --frozen FILE --captures DIR ... [--min-cell 91]
"""
import argparse
import json
import math
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import replay_log_har as H  # noqa: E402
import replay_band_candidates as R  # noqa: E402
import score_adoption_594 as A  # noqa: E402
import loop_bar  # noqa: E402

HORIZONS = A.HORIZONS
TAU = 0.80
MOVE_FLOOR = 0.01
MIN_TRAIN_ROWS = 8
def windowed_captures(roots, lo, hi=None):
    """944d: capture dirs whose cell number is in [lo, hi], deduplicated WITHIN
    that window with the find_captures rule (one observation per (cutoff,
    ticker), lexically latest path wins). The window is applied BEFORE the
    dedup, so a rerun in another cell cannot replace the capture inside the
    window (same pattern as replay_bayes_shrinkage.windowed_captures).
    Unnumbered captures never enter a window."""
    found = {}
    for root in roots:
        for dp, _dn, fn in os.walk(root):
            if ".tmp-" in dp or ".old-" in dp:
                continue
            if not ("manifest.json" in fn and "realised.json" in fn
                    and os.path.exists(os.path.join(dp, "digest", "ensemble.json"))):
                continue
            cutoff = os.path.basename(os.path.dirname(dp))
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", cutoff):
                continue
            n = A.cell_number(dp)
            if n is None or n < lo or (hi is not None and n > hi):
                continue
            key = (cutoff, os.path.basename(dp).upper())
            if key not in found or dp > found[key]:
                found[key] = dp
    return [found[k] for k in sorted(found)]


def cap_key(dp):
    """(cutoff, TICKER) of a capture dir: the observation key windowed_captures dedups on."""
    return (os.path.basename(os.path.dirname(dp)), os.path.basename(dp).upper())


def exclude_fitted(caps, fitted):
    """944e: split caps into (kept, dropped) where dropped are the captures whose
    (cutoff, ticker) was fitted on. The same realised outcome sits inside the
    frozen coefficients' fit set, so such a row is not out-of-sample."""
    fitted = {tuple(k) for k in fitted}
    kept = [c for c in caps if cap_key(c) not in fitted]
    return kept, [c for c in caps if cap_key(c) in fitted]


TRAIN_MAX_CELL = 47
CLEAN_MIN_CELL = 91
KEY = H.KEY


def pinball(points, a, b, tau=TAU):
    t = 0.0
    for x, y in points:
        e = y - (a + b * x)
        t += tau * e if e >= 0 else (tau - 1.0) * e
    return t


TIE_REL = 1e-12


def _better(k, best):
    """k = (loss, |b - 1|, a). Strictly lower loss beyond TIE_REL wins; within
    TIE_REL it is a tie, decided by |b - 1| then a."""
    tol = TIE_REL * max(abs(k[0]), abs(best[0]))
    if k[0] < best[0] - tol:
        return True
    if k[0] > best[0] + tol:
        return False
    return (k[1], k[2]) < (best[1], best[2])


class _Near:
    """1037a a-1: order-independent selection. Collects (loss, |b - 1|, a, b) candidates and keeps
    only those that can still be within TIE_REL of the GLOBAL minimum loss (a candidate is dropped
    once it is beyond the tolerance of the running minimum, which can only fall, so a dropped one is
    never eligible at the end). result() is the eligible candidate with the smallest |b - 1|, then
    the smaller a (then b), whatever the enumeration order. This replaces the pairwise scan against
    a moving best, whose tolerance band moved with the best and so made the pick order-dependent."""

    def __init__(self):
        self.lmin = None
        self.cands = []
        self._seen = set()   # 1037b: exact (loss, db, a, b) tuples already retained

    @staticmethod
    def _ok(loss, lmin):
        return loss <= lmin + TIE_REL * max(abs(loss), abs(lmin))

    def add(self, loss, db, a, b):
        if self.lmin is None or loss < self.lmin:
            self.lmin = loss
            self.cands = [c for c in self.cands if self._ok(c[0], loss)]
            self._seen = set(self.cands)
        if self._ok(loss, self.lmin):
            # 1037b: an exact duplicate of a retained tuple adds nothing (result() ranks by
            # (db, a, b), so the winner and the tie-break are unchanged); exact-line inputs give
            # the same zero-loss tuple for every pair and would otherwise keep all C(n, 2)
            t = (loss, db, a, b)
            if t not in self._seen:
                self._seen.add(t)
                self.cands.append(t)

    def result(self):
        if self.lmin is None:
            return None
        # invariant kept by add(): every kept candidate is within the tolerance of the current minimum
        return min(self.cands, key=lambda c: (c[1], c[2], c[3]))


def fit_quantile(points, tau=TAU):
    """Exact line QR for (x, y) points: the pinball optimum passes
    through two points. Candidates are ranked by the unrounded pinball loss
    (944h, no 9-place rounding, so it is scale-free). Two losses count as tied
    when they differ by at most TIE_REL of the larger one (float noise: two
    mathematically tied lines differ in the last bits); a tie goes to the
    smaller |b - 1|, then the smaller a. 1037a: the tie is measured against the GLOBAL minimum loss,
    so the pick does not depend on enumeration order. The stored "loss" is rounded to 9
    places for display only and never enters the ranking."""
    if len(points) < MIN_TRAIN_ROWS:
        return None
    best = _Near()
    for i in range(len(points)):
        for j in range(i + 1, len(points)):
            x1, y1 = points[i]
            x2, y2 = points[j]
            if x1 == x2:
                continue
            b = (y2 - y1) / (x2 - x1)
            a = y1 - b * x1
            best.add(pinball(points, a, b, tau), abs(b - 1.0), a, b)
    top = best.result()
    if top is None:
        # No two distinct x (constant unit): the slope is not identified.
        # Fix b = 1 (width proportional to unit) and fit the intercept
        # alone: the tau pinball optimum of y - x, ties to the smaller a.
        res = sorted({y - x for x, y in points})
        near = _Near()
        for a in res:
            near.add(pinball(points, a, 1.0, tau), 0.0, a, 1.0)
        top = near.result()
        loss, a = top[0], top[2]
        return {"a": a, "b": 1.0, "loss": round(loss, 9), "n": len(points)}
    return {"a": top[2], "b": top[3], "loss": round(top[0], 9), "n": len(points)}


def unit_pct(row):
    return R.half_pct(row[KEY], row["horizon"], 1.0, row["mult"])


def train_points(rows, h):
    pts = []
    for r in rows:
        if r["horizon"] != h or not r.get(KEY):
            continue
        u = unit_pct(r)
        if u <= 0:
            continue
        pts.append((math.log(u), math.log(max(abs(r["real"]), MOVE_FLOOR))))
    return pts


def quantile_half(row, ab):
    return math.exp(ab["a"] + ab["b"] * math.log(unit_pct(row)))


def fit(rows):
    q = {}
    for h in HORIZONS:
        q[h] = fit_quantile(train_points(rows, h))
    cells = sorted({r["cell"] for r in rows if r["cell"] is not None})
    return {"spec": {"tau": TAU, "move_floor": MOVE_FLOOR,
                     "min_train_rows": MIN_TRAIN_ROWS, "rv": H.RV["mode"]},
            "quantile": q,
            "plain_k_control": {h: H.V.fit_k([r for r in rows if r.get(KEY)], h, KEY)
                                for h in HORIZONS},
            "fit_cells": [cells[0], cells[-1]] if cells else None}


def score_rows(rows, frozen):
    out = []
    for r in rows:
        s = r.get(KEY)
        ab = frozen["quantile"].get(r["horizon"])
        if not s or not r["v2_sigma"] or not ab:
            continue
        h = r["horizon"]
        ch = quantile_half(r, ab)
        v2 = R.half_pct(r["v2_sigma"], h, H.ens_mod.V2_BAND_K[h], r["mult"])
        out.append({"ticker": r["ticker"], "as_of": r["as_of"], "horizon": h,
                    "is_naive": R.row_is(r, r["naive_half"]),
                    "is_v2": R.row_is(r, v2), "is_ch": R.row_is(r, ch),
                    "in_v2": abs(r["real"]) <= v2, "in_ch": abs(r["real"]) <= ch})
    return out


def _line(h, c, tag):
    return "%s %s: n=%d cutoffs=%d coverage %s RangeSkill %s CI cutoff [%s, %s] cov CI [%s, %s]" % (
        h, tag, c["n"], c["cutoffs"], R._f(c["ch"]["coverage"]), R._f(c["ch"]["range_skill"]),
        R._f(c["ch_ci_cutoff"][0]), R._f(c["ch_ci_cutoff"][1]),
        R._f(c["ch_cov_ci_cutoff"][0]), R._f(c["ch_cov_ci_cutoff"][1]))


TIE_EPS = 1e-9   # 944 F1: RangeSkill gaps below this count as a tie


def control_rows(rows, k):
    """944 F2: rows of horizons with a fitted control coefficient, and the
    horizons skipped (fit_k returns None for a horizon with no training rows;
    H.score_rows would raise on k * sigma)."""
    skipped = [h for h in HORIZONS if k.get(h) is None]
    return [r for r in rows if k.get(r["horizon"]) is not None], skipped


def control_eval(rows, k, reps):
    cr, skipped = control_rows(rows, k)
    return R.evaluate(H.score_rows(cr, {"k": k}), reps), skipped


def tie_loss(q_rs, c_rs):
    """944 F1: pre-reg line 26 disclosure, quantile vs plain log-HAR control."""
    if q_rs is None or c_rs is None:
        return "NO COMPARISON (RangeSkill n/a)"
    if abs(q_rs - c_rs) <= TIE_EPS:
        return "TIE with the plain log-HAR control"
    return ("quantile beats the plain log-HAR control" if q_rs > c_rs
            else "LOSS to the plain log-HAR control")


def fit_report(rows, fz, reps):
    """The in-sample fit-mode lines (944 F1: the plain control is scored on the
    same training rows and the tie/loss is printed)."""
    L = ["TRAINING CELLS 1-%d" % TRAIN_MAX_CELL]
    for h in HORIZONS:
        q = fz["quantile"][h]
        L.append("%s: quantile a=%s b=%s n=%s | plain log-HAR k=%s" % (
            h, R._f(q and q["a"]), R._f(q and q["b"]), q and q["n"],
            R._f(fz["plain_k_control"][h])))
    res = R.evaluate(score_rows(rows, fz), reps)
    ctl, skipped = control_eval(rows, fz["plain_k_control"], reps)
    for h in HORIZONS:
        L.append(_line(h, res[h], "quantile (in-sample)") +
                 " | v2 coverage %s RangeSkill %s" % (R._f(res[h]["v2"]["coverage"]),
                                                      R._f(res[h]["v2"]["range_skill"])))
        if h in skipped:
            L.append("%s plain log-HAR control (in-sample): skipped, no fitted k" % h)
            continue
        L.append("%s plain log-HAR control (in-sample): coverage %s RangeSkill %s | %s" % (
            h, R._f(ctl[h]["ch"]["coverage"]), R._f(ctl[h]["ch"]["range_skill"]),
            tie_loss(res[h]["ch"]["range_skill"], ctl[h]["ch"]["range_skill"])))
    L.append("IN-SAMPLE: training rows only, both the quantile and the control are fitted on them; "
             "not evidence of out-of-sample skill")
    return L


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    f = sub.add_parser("fit")
    f.add_argument("--captures", nargs="+", required=True)
    f.add_argument("--out", required=True)
    f.add_argument("--reps", type=int, default=A.DEFAULT_REPS)
    d = sub.add_parser("describe")
    d.add_argument("--captures", nargs="+", required=True)
    d.add_argument("--frozen", required=True)
    d.add_argument("--min-cell", type=int, default=48)
    d.add_argument("--max-cell", type=int, default=102)
    d.add_argument("--reps", type=int, default=A.DEFAULT_REPS)
    d.add_argument("--json", default=None)
    s = sub.add_parser("score")
    s.add_argument("--frozen", required=True)
    s.add_argument("--captures", nargs="+", required=True)
    s.add_argument("--min-cell", type=int, default=CLEAN_MIN_CELL)
    s.add_argument("--reps", type=int, default=A.DEFAULT_REPS)
    s.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if a.mode == "score" and a.min_cell < CLEAN_MIN_CELL:
        print("refusing: score is for cells >= %d only" % CLEAN_MIN_CELL)
        return 2
    # allc is only the build_rows reference set (every capture, deduped across
    # all cells). The fit / descriptive / score window is applied BEFORE the
    # dedup (944d), so an out-of-window rerun cannot displace an in-window capture.
    allc = A.find_captures(a.captures, None)
    if a.mode == "fit":
        caps = windowed_captures(a.captures, 1, TRAIN_MAX_CELL)
        rows, _g = H.build_rows(caps, allc)
        fz = fit(rows)
        # 944e: the fitted (cutoff, ticker) keys travel with the frozen values
        fz["fit_keys"] = sorted([list(cap_key(c)) for c in caps])
        print("\n".join(fit_report(rows, fz, a.reps)))
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump({"frozen": fz}, fh, indent=1)
        return 0
    fz = json.load(open(a.frozen))["frozen"]
    hi = a.max_cell if a.mode == "describe" else 10 ** 9
    caps = windowed_captures(a.captures, a.min_cell, hi if a.mode == "describe" else None)
    fitted_dropped = []
    if a.mode == "score":
        # 944e: a (cutoff, ticker) that was fitted on is not clean. Newer frozen
        # files record fit_keys; the committed file has none, so the fit-window
        # keys are rebuilt from the captures with the same windowed_captures rule.
        if fz.get("fit_keys") is not None:
            fitted, src = fz["fit_keys"], "frozen fit_keys"
        else:
            fitted = [cap_key(c) for c in windowed_captures(a.captures, 1, TRAIN_MAX_CELL)]
            src = "rebuilt from cells 1-%d" % TRAIN_MAX_CELL
        if not fitted:
            # 944f: an empty fitted-key set would drop nothing, so a rerun of a
            # fitted (cutoff, ticker) in cells >= 91 could enter the clean score.
            # Same refusal path as the minimum-cell check: named, nothing scored,
            # nothing written. Applies to a rebuild and to a present-but-empty
            # frozen fit_keys alike.
            print("refusing: no fitted keys (%s); a clean score needs the fit window to exclude "
                  "fitted (cutoff, ticker) reruns" % src)
            return 2
        caps, fitted_dropped = exclude_fitted(caps, fitted)
        print("FITTED-KEY EXCLUSION (%s): %d fitted keys, %d scored capture(s) dropped as not clean"
              % (src, len(fitted), len(fitted_dropped)))
        for c in fitted_dropped:
            print("  dropped %s %s: this (cutoff, ticker) was fitted on in cells 1-%d" % (cap_key(c) + (TRAIN_MAX_CELL,)))
    rows, _g = H.build_rows(caps, allc)
    res = R.evaluate(score_rows(rows, fz), a.reps)
    if a.mode == "describe":
        ctl, skipped = control_eval(rows, fz["plain_k_control"], a.reps)
        print("DESCRIPTIVE ONLY cells %d-%d, no verdict" % (a.min_cell, a.max_cell))
        for h in skipped:
            print("%s plain log-HAR control: skipped, no fitted k" % h)
        for h in HORIZONS:
            print(_line(h, res[h], "quantile") + " | v2 coverage %s RangeSkill %s" % (
                R._f(res[h]["v2"]["coverage"]), R._f(res[h]["v2"]["range_skill"])))
            if h not in skipped:
                print(_line(h, ctl[h], "plain log-HAR control"))
        if a.json:
            json.dump({"descriptive": True, "results": res, "control": ctl},
                      open(a.json, "w", encoding="utf-8"), indent=1)
        return 0
    v, why = loop_bar.loop_bar_verdict(res)
    print("CLEAN SCORING cells >= %d" % a.min_cell)
    if v == "COUNTS ONLY":
        # 944c: fewer than 10 cutoff clusters on a horizon means counts only.
        # stdout and --json carry rows and cutoff clusters plus the reasons;
        # no coverage, RangeSkill or CI value leaves a COUNTS ONLY run.
        for h in HORIZONS:
            print("%s: n=%d cutoffs=%d" % (h, res[h]["n"], res[h]["cutoffs"]))
        print("LOOP BAR: %s%s" % (v, " (" + "; ".join(why) + ")" if why else ""))
        if a.json:
            json.dump({"results": {h: {"n": res[h]["n"], "cutoffs": res[h]["cutoffs"]}
                                   for h in HORIZONS},
                       "verdict": v, "reasons": why,
                       "excluded_fitted": [list(cap_key(c)) for c in fitted_dropped]},
                      open(a.json, "w", encoding="utf-8"), indent=1)
        return 0
    for h in HORIZONS:
        print(_line(h, res[h], "quantile") + " | v2 coverage %s RangeSkill %s" % (
            R._f(res[h]["v2"]["coverage"]), R._f(res[h]["v2"]["range_skill"])))
    print("LOOP BAR: %s%s" % (v, " (" + "; ".join(why) + ")" if why else ""))
    if a.json:
        json.dump({"results": res, "verdict": v, "reasons": why,
                   "excluded_fitted": [list(cap_key(c)) for c in fitted_dropped]},
                  open(a.json, "w", encoding="utf-8"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
