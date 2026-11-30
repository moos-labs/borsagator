#!/usr/bin/env python3
"""Shadow challenger: ewma94 day band (INS-IMPROVE-168).

Built from the pre-registration docs/ewma94_day_challenger_prereg.md
(INS-IMPROVE-167 b). Day horizon only. The frozen v2 day band is
  half = 1.15 x sigma60 x sqrt(1) x RISK_MULT x 100  (percent).
This challenger replaces ONLY sigma60 with R.sigmas(...)["ewma94"]
(lambda 0.94 as-is, nothing fitted): centre 0, half = V2_BAND_K["day"]
x sigma_ewma94 x sqrt(1) x RISK_MULT(row) x 100. RISK_MULT is the one the
v2 band carries on that row (the pre-registration's design choice, flagged
there for Moos to confirm), so only sigma differs. Comparison column:
frozen v2 on the same rows. Naive band as in the existing scorers
(row naive_half).

Scope: the 91+ cells and the forward ledger, one reading per source, run
as separate invocations (--source cells | ledger), never pooled. A run
holds exactly one source label and one capture root set.

Keep rule, exactly as pre-registered, per source: (1) RangeSkill
cutoff-clustered CI lower bound > 0, (2) the cutoff-clustered coverage CI
overlaps [0.75, 0.85], (3) at least 10 cutoff clusters. 5000 reps, seed
20261125 (A.DEFAULT_REPS / A.DEFAULT_SEED). With fewer than 10 clusters the
scoring prints counts and reasons only (no coverage, skill or CI).

Output: counts first; every excluded capture and row listed with its
reason; no verdict word anywhere. The three conditions print as
true/false values, and not at all in --descriptive mode.

Guards: scoring (no --descriptive) refuses --min-cell below 91.
--descriptive is for seen cells only and refuses any capture above
--max-cell (default 90): captures outside [min-cell, max-cell] are
filtered by their cell number BEFORE any file inside them is read.
Unnumbered captures never enter. Nothing edits scripts/ensemble.py.

Usage:
  python3 benchmarks/replay_ewma94_day.py score --source cells \\
      --captures DIR ... [--min-cell 91] [--reps 5000] [--json OUT]
  python3 benchmarks/replay_ewma94_day.py score --source ledger \\
      --captures DIR ...   (a forward-ledger sweep root: sweeps/<date>/<run>/ensemble.json)
  995i: --source cells keeps only cutoffs after 2023-12-28 (the registered holdout bound);
  --source ledger discovers dated sweep directories with a root ensemble.json, scores those
  that carry manifest.json, realised.json and an OHLC csv, and lists every other sweep as an
  excluded capture with the names of what it lacks. --min-cell/--max-cell do not apply to it.
  python3 benchmarks/replay_ewma94_day.py score --descriptive \\
      --captures DIR ... --min-cell 48 --max-cell 90
"""
import argparse
import datetime
import json
import math
import os
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import replay_band_candidates as R  # noqa: E402
import score_adoption_594 as A  # noqa: E402
import ensemble as ens_mod  # noqa: E402

HORIZON = "day"
MIN_CLUSTERS = 10
COV_BAND = (0.75, 0.85)
CLEAN_MIN_CELL = 91
SEEN_MAX_CELL = 90
HOLDOUT_AFTER = "2023-12-28"   # prereg: the 91+ holdout holds cutoffs strictly after this date
LEDGER_NEEDS = ("manifest.json", "realised.json")
LEDGER_OHLC = (("collected", "pandas-ta", "indicators.csv"), ("collected", "talib", "indicators.csv"))


def _is_capture(dp, fn):
    """The capture test A.find_captures applies (kept in step with it): the three scoring
    inputs, under <cutoff>/<TICKER>/ with a dated cutoff, outside .tmp-/.old- paths."""
    if ".tmp-" in dp or ".old-" in dp:
        return False
    if not ("manifest.json" in fn and "realised.json" in fn
            and os.path.exists(os.path.join(dp, "digest", "ensemble.json"))):
        return False
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", os.path.basename(os.path.dirname(dp))))


def _is_incomplete_capture(dp, fn):
    """995o 1: a capture-shaped directory (dated cutoff parent, outside .tmp-/.old-) that holds
    manifest.json and digest/ensemble.json but no realised.json: an interrupted capture."""
    if ".tmp-" in dp or ".old-" in dp:
        return False
    return ("manifest.json" in fn and "realised.json" not in fn
            and os.path.exists(os.path.join(dp, "digest", "ensemble.json"))
            and bool(re.match(r"^\d{4}-\d{2}-\d{2}$", os.path.basename(os.path.dirname(dp)))))


def select_captures(roots, min_cell, max_cell=None, holdout_after=None):
    """(kept, excluded[(path, reason)]). Filtering uses the path only; no
    file inside an out-of-range capture is opened.
    995a: BOTH cell bounds are applied BEFORE the one-observation-per-(cutoff, ticker) dedup
    (lexically latest path wins), so an out-of-range rerun can never displace an in-range
    capture of the same cutoff and ticker. Every out-of-range or unnumbered capture is listed
    with its reason, and an in-range capture that loses the dedup to a later in-range rerun is
    listed as superseded. (Design choice, mine: kept local rather than editing the shared
    A.find_captures, whose main version already takes min_cell and max_cell.)"""
    kept, excl, found, incomplete = {}, [], [], set()
    for root in roots:
        for dp, _dn, fn in os.walk(root):
            if _is_capture(dp, fn):
                found.append(dp)
            elif _is_incomplete_capture(dp, fn):
                found.append(dp)
                incomplete.add(dp)
    for dp in sorted(set(found)):
        n = A.cell_number(dp)
        cutoff = os.path.basename(os.path.dirname(dp))
        if holdout_after and n is not None and n >= CLEAN_MIN_CELL and cutoff <= holdout_after:
            # 995i i-1: the registered date bound, applied before the dedup like the cell bounds
            excl.append((dp, "cutoff %s is not after the registered holdout bound %s" % (cutoff, holdout_after)))
        elif n is None:
            excl.append((dp, "unnumbered capture"))
        elif n < min_cell:
            excl.append((dp, "cell %d below min-cell %d" % (n, min_cell)))
        elif max_cell is not None and n > max_cell:
            excl.append((dp, "cell %d above max-cell %d" % (n, max_cell)))
        elif dp in incomplete:
            # 995o 1: in scope (cell and date filters passed) but not scorable: listed, never kept, and
            # never entering the dedup (it can neither displace nor supersede a complete capture)
            excl.append((dp, "missing realised.json"))
        else:
            key = (os.path.basename(os.path.dirname(dp)), os.path.basename(dp).upper())
            if key in kept:      # sorted ascending: the later path wins
                excl.append((kept[key], "superseded by a later in-range rerun %s" % dp))
            kept[key] = dp
    return [kept[k] for k in sorted(kept)], excl


def _unsafe_ticker(tk):
    """995j j-1: a ticker is later used as a staging directory name, so a path separator, an absolute
    path (POSIX or Windows) or a '..' component is refused. Ordinary symbols such as AAA.CA are safe."""
    import ntpath
    if "/" in tk or "\\" in tk or "\x00" in tk:
        return True
    if ntpath.splitdrive(tk)[0]:    # 'C:x' has no separator; a rooted path always has one, caught above
        return True
    return ".." in tk.replace("\\", "/").split("/") or tk in (".", "..")


def _manifest_cutoff(dp):
    """995k k-1: (manifest cutoff as YYYY-MM-DD, None) or (None, reason). The cutoff is the first 10
    characters of manifest.json "cutoff", the same slice bs.score_capture compares to the directory."""
    mp = os.path.join(dp, "manifest.json")
    try:
        with open(mp, encoding="utf-8") as fh:
            man = json.load(fh)
    except (OSError, ValueError) as e:
        return None, "unreadable manifest.json: %s" % type(e).__name__
    c = man.get("cutoff") if isinstance(man, dict) else None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", str(c)[:10])   # canonical text only, on every Python version
    try:
        if m:
            return datetime.date(*(int(g) for g in m.groups())).isoformat(), None
    except ValueError:
        pass
    return None, "manifest.json has no valid forecast cutoff"


def select_ledger_sweeps(roots):
    """995i i-2: discovery for the forward-ledger sweep layout (sweeps/<date>/<run>/ensemble.json
    at the sweep root, no numbered capture directory, no digest/ subfolder). Returns
    (kept[(date, TICKER, path)], excluded[(path, reason)]). A sweep that lacks a field the scorer
    needs is excluded with the missing names, never dropped silently. Latest path wins per
    (date, ticker), the loser is listed as superseded. Nothing is read from a sweep that is not
    a dated sweep directory with a root ensemble.json."""
    found = []
    for root in roots:
        for dp, _dn, fn in os.walk(root):
            if ".tmp-" in dp or ".old-" in dp or "ensemble.json" not in fn:
                continue
            if re.match(r"^\d{4}-\d{2}-\d{2}$", os.path.basename(os.path.dirname(dp))):
                found.append(dp)
    kept, excl = {}, []
    for dp in sorted(set(found)):
        date = os.path.basename(os.path.dirname(dp))
        try:
            with open(os.path.join(dp, "ensemble.json"), encoding="utf-8") as fh:
                ens = json.load(fh)
        except (OSError, ValueError) as e:
            excl.append((dp, "unreadable ensemble.json: %s" % type(e).__name__))
            continue
        tk = ens.get("ticker") if isinstance(ens, dict) else None
        if not isinstance(tk, str) or not tk.strip():
            excl.append((dp, "ensemble.json has no ticker"))
            continue
        if _unsafe_ticker(tk.strip()):
            excl.append((dp, "ensemble.json ticker is not a safe path component (separator, absolute path or '..')"))
            continue
        missing = [n for n in LEDGER_NEEDS if not os.path.exists(os.path.join(dp, n))]
        if not any(os.path.exists(os.path.join(dp, *o)) for o in LEDGER_OHLC):
            missing.append("collected/pandas-ta|talib/indicators.csv")
        if missing:
            excl.append((dp, "sweep lacks %s (not scorable: the realised outcome is not stored in the sweep)"
                         % ", ".join(missing)))
            continue
        # 995k k-1: the scoring identity is the sweep's MANIFEST forecast cutoff, not the archive
        # directory date. bs.score_capture requires manifest cutoff == the staged directory name, so a
        # sweep finished after midnight UTC (directory date = the next day) must be staged and keyed
        # under its manifest cutoff, or it is skipped as a mismatch and never scored.
        date, why = _manifest_cutoff(dp)
        if date is None:
            excl.append((dp, why))
            continue
        key = (date, tk.strip().upper())
        if key in kept:
            excl.append((kept[key], "superseded by a later sweep %s" % dp))
        kept[key] = dp
    return [(k[0], k[1], kept[k]) for k in sorted(kept)], excl


def stage_ledger(sweeps, tmp, failures=None):
    """Copy each kept sweep into the numbered-capture-free layout <tmp>/<date>/<TICKER>/ that
    the shared scorer reads (root ensemble.json becomes digest/ensemble.json).
    995o 2: a staging failure on one sweep (an unreadable file, a directory where a file should be)
    removes that sweep's partial staged directory and records (sweep path, reason) in `failures`
    when given; the remaining sweeps are still staged."""
    out = []
    for date, tk, sp in sweeps:
        dst = os.path.join(tmp, date, tk)
        try:
            os.makedirs(os.path.join(dst, "digest"))
            for n in LEDGER_NEEDS:
                shutil.copy(os.path.join(sp, n), os.path.join(dst, n))
            shutil.copy(os.path.join(sp, "ensemble.json"), os.path.join(dst, "digest", "ensemble.json"))
            for rel in LEDGER_OHLC + (("collected", "kronos", "forecast.csv"),):
                src = os.path.join(sp, *rel)
                if os.path.exists(src):
                    os.makedirs(os.path.join(dst, *rel[:-1]), exist_ok=True)
                    shutil.copy(src, os.path.join(dst, *rel))
        except OSError as e:
            shutil.rmtree(dst, ignore_errors=True)
            if failures is None:
                raise
            failures.append((sp, "staging failed: %s" % type(e).__name__))
            continue
        out.append(dst)
    return out


def cov_overlaps(ci, band=COV_BAND):
    """995a: the registered rule for this challenger is overlap only: the cutoff-clustered
    coverage CI overlaps [0.75, 0.85]. R.coverage_ci_ok also rejects a CI wider than its
    MAX_CI_WIDTH, which this challenger's registration does not contain. An undefined CI
    (None bound) is not an overlap."""
    if not ci or ci[0] is None or ci[1] is None:
        return False
    return ci[0] <= band[1] and ci[1] >= band[0]


def score_rows(rows):
    """(pairs, excluded[dict], out_of_scope_count). Day rows only. A row
    without a usable ewma94 sigma or v2 sigma is dropped for v2 and the
    challenger together and listed with its reason."""
    pairs, excluded, other = [], [], 0
    k = ens_mod.V2_BAND_K[HORIZON]
    for r in rows:
        if r["horizon"] != HORIZON:
            other += 1
            continue
        se = (r.get("sig") or {}).get("ewma94")
        reason = None
        if R.bs.fnum(r.get("real")) is None:
            # 995e e-2 (994c item 3): a capture whose realised move is missing or non-finite (close
            # "NaN" gives a NaN move) would pair into NaN interval scores and non-standard JSON
            reason = "missing or non-finite realised move"
        elif not r.get("v2_sigma"):
            reason = "no usable v2 sigma"
        elif not se:
            reason = "no usable ewma94 sigma (fewer than 25 returns)"
        if reason:
            excluded.append({"ticker": r["ticker"], "as_of": r["as_of"],
                             "cell": r.get("cell"), "reason": reason})
            continue
        ch = R.half_pct(se, HORIZON, k, r["mult"])
        v2 = R.half_pct(r["v2_sigma"], HORIZON, k, r["mult"])
        # 995f: the interval scores are computed BEFORE the pair is appended; a finite realised move
        # such as 1e308 can overflow every Winkler score to infinity (RangeSkill would be inf/inf = NaN
        # and reach the JSON), so a non-finite score excludes the row with a reason.
        try:
            sc = (R.row_is(r, r["naive_half"]), R.row_is(r, v2), R.row_is(r, ch))
        except (OverflowError, ValueError):
            sc = (float("nan"),)
        if not all(math.isfinite(x) for x in sc) or len(sc) != 3:
            excluded.append({"ticker": r["ticker"], "as_of": r["as_of"],
                             "cell": r.get("cell"), "reason": "non-finite interval score"})
            continue
        pairs.append({"ticker": r["ticker"], "as_of": r["as_of"],
                      "horizon": HORIZON,
                      "is_naive": sc[0], "is_v2": sc[1], "is_ch": sc[2],
                      "in_naive": abs(r["real"]) <= r["naive_half"],
                      "in_v2": abs(r["real"]) <= v2,
                      "in_ch": abs(r["real"]) <= ch})
    return pairs, excluded, other


def counts(pairs):
    return {"rows": len(pairs),
            "clusters": len({p["as_of"] for p in pairs}),
            "tickers": len({p["ticker"] for p in pairs})}


def conditions(res):
    """The three pre-registered conditions as booleans (None when the
    statistic is undefined)."""
    lo = res["ch_ci_cutoff"][0]
    ci = res["ch_cov_ci_cutoff"]
    return {"skill_ci_lower_gt_0": None if lo is None else lo > 0,
            "coverage_ci_overlaps_0.75_0.85": cov_overlaps(ci, COV_BAND),
            "clusters_ge_10": res["cutoffs"] >= MIN_CLUSTERS}


def _f(v, nd=3):
    return "n/a" if v is None else ("%.*f" % (nd, v))


def render(source, descriptive, cap_info, c, excluded, other, res, cond):
    L = ["source: %s%s" % (source, " (descriptive, seen cells)"
                           if descriptive else ""),
         "challenger: ewma94 day, k = %s (v2 day k), centre 0, RISK_MULT "
         "as the v2 row" % ens_mod.V2_BAND_K[HORIZON],
         "COUNTS",
         "  captures found %d, kept %d, excluded %d"
         % (cap_info["found"], cap_info["kept"], len(cap_info["excluded"])),
         "  day rows scored %d, day rows excluded %d, other-horizon rows "
         "not in scope %d" % (c["rows"], len(excluded), other),
         "  cutoff clusters %d, tickers %d" % (c["clusters"], c["tickers"])]
    for p, why in cap_info["excluded"]:
        L.append("  excluded capture: %s: %s" % (p, why))
    for g in cap_info["gaps"]:
        L.append("  capture gap: %s" % g)
    for e in excluded:
        L.append("  excluded row: %s %s (cell %s): %s"
                 % (e["ticker"], e["as_of"], e["cell"], e["reason"]))
    if res is None:
        L.append("STATISTICS: not printed, %d cutoff clusters < %d"
                 % (c["clusters"], MIN_CLUSTERS))
        return "\n".join(L)
    L += ["STATISTICS (day, %d reps, seed %d)" % (res["_reps"], res["_seed"]),
          "  challenger coverage %s  RangeSkill %s  CI cutoff [%s, %s]  "
          "coverage CI cutoff [%s, %s]"
          % (_f(res["ch"]["coverage"]), _f(res["ch"]["range_skill"]),
             _f(res["ch_ci_cutoff"][0]), _f(res["ch_ci_cutoff"][1]),
             _f(res["ch_cov_ci_cutoff"][0]), _f(res["ch_cov_ci_cutoff"][1])),
          "  frozen v2   coverage %s  RangeSkill %s"
          % (_f(res["v2"]["coverage"]), _f(res["v2"]["range_skill"])),
          "  naive coverage %s" % _f(res["naive_coverage"])]
    if cond is not None:
        L.append("CONDITIONS " + "  ".join(
            "%s=%s" % (k, str(v).lower()) for k, v in cond.items()))
    return "\n".join(L)


def run(captures, source, min_cell, max_cell, descriptive, reps, seed):
    tmp = None
    dropped = []
    if source == "ledger":
        sweeps, excl = select_ledger_sweeps(captures)
        tmp = tempfile.mkdtemp(prefix="ledger-sweeps-")
        try:
            stage_fail = []
            kept = stage_ledger(sweeps, tmp, stage_fail)
            excl = excl + stage_fail   # 995o 2: listed with the other excluded sweeps
            allc = len(kept) + len(excl)
            rows, gaps = R.build_rows(kept, kept, dropped=dropped)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        kept, excl = select_captures(captures, min_cell, max_cell,
                                     None if descriptive else HOLDOUT_AFTER)
        allc = len(kept) + len(excl)
        rows, gaps = R.build_rows(kept, kept, dropped=dropped)
    pairs, excluded, other = score_rows(rows)
    # 995k k-2: a day row R.build_rows dropped after scoring (pending, invalid or dividend-gap) is an
    # excluded row too, listed with its reason, never silently absent when the capture kept other rows.
    excluded = [d for d in dropped if d["horizon"] == HORIZON] + excluded
    c = counts(pairs)
    res = cond = None
    if pairs and (descriptive or c["clusters"] >= MIN_CLUSTERS):
        res = R.evaluate(pairs, reps, seed)[HORIZON]
        res["naive_coverage"] = sum(p["in_naive"] for p in pairs) / len(pairs)
        res["_reps"], res["_seed"] = reps, seed
        if not descriptive:
            cond = conditions(res)
    info = {"found": allc, "kept": len(kept), "excluded": excl, "gaps": gaps}
    return c, excluded, other, res, cond, info


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.
                                 RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("score")
    s.add_argument("--captures", nargs="+", required=True)
    s.add_argument("--source", choices=("cells", "ledger"), default="cells")
    s.add_argument("--min-cell", type=int, default=None)   # 995d d-3: unset until the mode is known
    s.add_argument("--max-cell", type=int, default=None)
    s.add_argument("--descriptive", action="store_true")
    s.add_argument("--reps", type=int, default=A.DEFAULT_REPS)
    s.add_argument("--seed", type=int, default=A.DEFAULT_SEED)
    s.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if a.min_cell is None:
        # 995d d-3 (my choice): the default minimum follows the mode, so --descriptive without an
        # explicit minimum reads every seen cell (1..max) instead of min 91 with max 90 (no capture).
        a.min_cell = 1 if a.descriptive else CLEAN_MIN_CELL
    if a.descriptive:
        if a.source != "cells":
            print("refusing: --descriptive is for seen cells only")
            return 2
        if a.max_cell is None:
            a.max_cell = SEEN_MAX_CELL
        if a.max_cell > SEEN_MAX_CELL:
            print("refusing: --descriptive reads cells up to %d only"
                  % SEEN_MAX_CELL)
            return 2
    elif a.source == "cells" and a.min_cell < CLEAN_MIN_CELL:
        print("refusing: scoring needs --min-cell >= %d (cells below are "
              "seen; use --descriptive)" % CLEAN_MIN_CELL)
        return 2
    if a.source == "cells" and a.max_cell is not None and a.min_cell > a.max_cell:
        # 995m F1: the ledger source ignores both cell bounds, so an inverted pair is refused for
        # cell scoring only (a ledger run with --max-cell 90 and the default min 91 proceeds)
        print("refusing: --min-cell %d is above --max-cell %d (no cell can match)"
              % (a.min_cell, a.max_cell))
        return 2
    c, excluded, other, res, cond, info = run(
        a.captures, a.source, a.min_cell, a.max_cell, a.descriptive,
        a.reps, a.seed)
    print(render(a.source, a.descriptive, info, c, excluded, other, res,
                 cond))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"source": a.source, "descriptive": a.descriptive,
                       "counts": c, "excluded_rows": excluded,
                       "excluded_captures": info["excluded"],
                       "gaps": info["gaps"], "stats": res,
                       "conditions": cond}, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
