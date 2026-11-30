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
      --captures DIR ...   (a ledger capture root, read separately)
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
SEEN_MIN_CELL = 0     # 991j F2: descriptive lower bound when --min-cell is not given (every numbered seen cell)
CLEAN_AFTER = "2023-12-28"   # 991b: the pre-registered 91+ evaluation scores cutoffs AFTER this date
HOLDOUT_AFTER = CLEAN_AFTER   # 995i name for the same registered bound (ported on the 991 merge)
LEDGER_NEEDS = ("manifest.json", "realised.json")   # 995i (ported on the 991 merge)
LEDGER_OHLC = (("collected", "pandas-ta", "indicators.csv"), ("collected", "talib", "indicators.csv"))


def _finite(x):
    """A real, finite number (bool and strings are not)."""
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return False
    try:
        return math.isfinite(x)
    except OverflowError:   # 991n F1: an int too large for a float (10**400) is not finite
        return False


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


def select_captures(roots, min_cell, max_cell=None, after=None):
    """(kept, excluded[(path, reason)]). Filtering uses the path only; no
    file inside an out-of-range capture is opened.
    995a: BOTH cell bounds are applied BEFORE the one-observation-per-(cutoff, ticker) dedup
    (lexically latest path wins), so an out-of-range rerun can never displace an in-range
    capture of the same cutoff and ticker. Every out-of-range or unnumbered capture is listed
    with its reason, and an in-range capture that loses the dedup to a later in-range rerun is
    listed as superseded. (Design choice, mine: kept local rather than editing the shared
    A.find_captures, whose main version already takes min_cell and max_cell.)
    991b: `after` (a YYYY-MM-DD string, default None = no check) excludes every capture whose dated
    cutoff directory is on or before it, listed with its reason, BEFORE the dedup like the cell
    bounds. The caller passes CLEAN_AFTER for the pre-registered (non-descriptive) evaluation and
    None for the descriptive mode (my choice of the mode boundary)."""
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
        if n is None:
            excl.append((dp, "unnumbered capture"))
        elif n < min_cell:
            excl.append((dp, "cell %d below min-cell %d" % (n, min_cell)))
        elif max_cell is not None and n > max_cell:
            excl.append((dp, "cell %d above max-cell %d" % (n, max_cell)))
        elif after is not None and os.path.basename(os.path.dirname(dp)) <= after:
            excl.append((dp, "cutoff %s on or before %s" % (os.path.basename(os.path.dirname(dp)), after)))
        elif dp in incomplete:
            # 995o 1: in scope but not scorable: listed, never kept, never entering the dedup
            excl.append((dp, "missing realised.json"))
        else:
            key = (os.path.basename(os.path.dirname(dp)), os.path.basename(dp).upper())
            if key in kept:      # sorted ascending: the later path wins
                excl.append((kept[key], "superseded by a later in-range rerun %s" % dp))
            kept[key] = dp
    return [kept[k] for k in sorted(kept)], excl


class LedgerRefusal(ValueError):
    """991q: the ledger input itself is invalid (not JSON, wrong container type). main() refuses these with
    exit 2; it does not catch other ValueErrors."""


def load_ledger_rows(ledger_path, archive):
    """(rows, excluded_rows[dict], gaps[str], out_of_scope_count) from a
    ledger.json. Row set: forecasts_detail rows that are matured, day
    horizon, not dividend_gap, with a realised move and a published band.
    real comes from the ledger row. naive_half is the registered naive
    baseline (991b): a band centred at zero with half-width
    V2_NAIVE_K x sigma60 x sqrt(V2_SESSIONS[day]) x 100, from the row's sweep
    ensemble (sigma60_daily, else sigma_daily, as backtest_score does); it is
    NOT derived from the published band. A row whose band endpoints or
    realised move are not finite numbers, or whose sweep gives no positive
    finite sigma, is excluded with its reason. The ledger row carries no sigma, so the v2 sigma, the
    RISK_MULT level and the ewma94 sigma come from the row's sweep under
    `archive` (<archive>/<row.sweep>/ensemble.json and the sweep's
    indicator CSV), the same inputs build_rows reads from a capture.
    991n F5: one row per (ticker, as_of). When several sweeps carry the same pair, the row from the
    lexicographically greatest sweep path is kept (the latest dated sweep; the first listed wins a
    tie) and each other row is excluded with a reason, so a cutoff is weighted once, as the capture
    path weights each (cutoff, ticker)."""
    try:
        with open(ledger_path, encoding="utf-8") as fh:
            try:
                doc = json.load(fh)
            except ValueError as e:
                raise LedgerRefusal("ledger is not valid JSON: %s: %s" % (ledger_path, e))
    except OSError as e:
        # 991u B7: a missing or unreadable --ledger is refused like an invalid one; main() catches LedgerRefusal only
        raise LedgerRefusal("ledger is unreadable: %s: %s" % (ledger_path, e))
    # 991p Minor 2: the container is validated; a document that is not an object, or a forecasts_detail that
    # is not a list, is refused with a clear error, and an entry that is not an object is excluded by index.
    if not isinstance(doc, dict):
        raise LedgerRefusal("ledger document is not a JSON object: %s" % ledger_path)
    # INS-FIX-991r F3: a missing key is an empty ledger; any present non-list value ({}, false, null, 0, "") is refused
    det = doc.get("forecasts_detail", [])
    if not isinstance(det, list):
        raise LedgerRefusal("ledger forecasts_detail is not a list: %s" % ledger_path)
    rows, excluded, gaps, other, skipped = [], [], [], 0, 0
    cache, seen = {}, {}
    late_level = 0
    seen_who = {}   # 991t F5: original ticker/as_of of each kept row, by index into rows
    for _idx, r in enumerate(det):
        if not isinstance(r, dict):
            excluded.append({"ticker": None, "as_of": None, "cell": None,
                             "reason": "ledger entry %d is not an object" % _idx})
            continue
        if r.get("horizon") != HORIZON:
            other += 1
            continue
        if r.get("status") != "matured" or r.get("dividend_gap"):
            skipped += 1
            continue
        lo, hi = r.get("range_low_pct"), r.get("range_high_pct")
        real = r.get("realized_move_pct")
        who = {"ticker": r.get("ticker"), "as_of": r.get("as_of"),
               "cell": None}
        # 991o F2: the row identity is validated before any score row is built. A ticker or as_of that is not a
        # non-empty string (a list, a dict, a number, null) would reach counts() as an unhashable or mixed key
        # (a TypeError even under --counts-only) and the dedup key fallback used to keep such a row.
        if not all(isinstance(who[k], str) and who[k] for k in ("ticker", "as_of")):
            excluded.append(dict(who, reason="ledger row identity invalid: ticker and as_of must be non-empty text"))
            continue
        # 991s F8: the ticker is normalised ONCE here and that form is used for the ensemble-ticker check, the
        # (ticker, as_of) dedup key and the scoring row, so "AAA" and "aaa" on one cutoff are one identity. The
        # original spelling stays in `who`, so exclusion messages quote the ledger as it was written.
        _tk = who["ticker"].strip().upper()
        # 991t F2: the identity is validated on the NORMALISED ticker, so a whitespace-only ticker (which
        # normalises to "") is excluded here, before matching or dedup. " AAA " stays valid.
        if not _tk:
            excluded.append(dict(who, reason="ledger row identity invalid: ticker and as_of must be non-empty text"))
            continue
        # 991d d-3: a day row is a one-session forecast; a ledger row whose `sessions` is not 1 is not
        # comparable and is excluded with a reason (missing counts as not 1)
        sess = r.get("sessions")
        if isinstance(sess, bool) or sess != 1:
            excluded.append(dict(who, reason="sessions is %r, not 1" % (sess,)))
            continue
        if lo is None or hi is None or real is None:
            excluded.append(dict(who, reason="missing band or realised "
                                 "move"))
            continue
        if not (_finite(lo) and _finite(hi) and _finite(real)):
            excluded.append(dict(who, reason="non-finite or non-numeric "
                                 "band endpoint or realised move"))
            continue
        if lo > hi:
            # 991c F3: an inverted interval can satisfy no coverage comparison and would enter the reference
            # statistics; ordered asymmetric and zero-width bands are unchanged
            excluded.append(dict(who, reason="published band inverted (range_low_pct above range_high_pct)"))
            continue
        # INS-FIX-991r F2/F9: the cutoff must parse as an ISO date BEFORE any OHLC is read. The parsed date (not the raw
        # text) is what the cap, the (ticker, as_of) dedup and the cutoff clustering use, so garbage text cannot
        # form its own cluster and "2026-11-10T09:00" and "2026-11-10" are one cutoff.
        _asof = R.bs.ensemble_base_date({"base_date": r.get("as_of")})
        if _asof is None:
            excluded.append(dict(who, reason="ledger as_of is not a parseable ISO date"))
            continue
        sweep = r.get("sweep") or ""
        # 991k F5 (same rule and reason as 994r F4): the row's sweep must be a text path that stays strictly
        # inside the resolved archive root (an absolute path, "..", "." or a symlink out is excluded)
        if sweep:
            if not isinstance(sweep, str) or "\x00" in sweep:
                excluded.append(dict(who, reason="ledger sweep %r is not inside the archive" % (sweep,)))
                continue
            # 991t F3: sweep identifiers are archive-relative; an absolute path (POSIX, rooted or drive form) is
            # refused BEFORE it is joined to the archive. Relative identifiers keep the resolved containment check.
            import ntpath
            if os.path.isabs(sweep) or ntpath.isabs(sweep) or ntpath.splitdrive(sweep)[0]:
                excluded.append(dict(who, reason="ledger sweep %r is not inside the archive" % sweep))
                continue
            _ab = os.path.realpath(archive)
            _sd = os.path.realpath(os.path.join(archive, sweep))
            if os.path.commonpath([_ab, _sd]) != _ab or _sd == _ab:
                excluded.append(dict(who, reason="ledger sweep %r is not inside the archive" % sweep))
                continue
        sdir = os.path.join(archive, sweep)
        if sweep:
            # 991c F4: resolve the files actually opened (ensemble.json and the indicator CSVs), not only the
            # sweep directory; a symlink beneath an accepted sweep must not redirect a read outside the root
            _out = [rel for rel in ("ensemble.json", "collected/pandas-ta/indicators.csv", "collected/talib/indicators.csv")
                    if os.path.lexists(os.path.join(sdir, rel))
                    and os.path.commonpath([_ab, os.path.realpath(os.path.join(sdir, rel))]) != _ab]
            if _out:
                excluded.append(dict(who, reason="ledger sweep %r file %s is not inside the archive" % (sweep, _out[0])))
                continue
        if sweep not in cache:
            ens = R.bs.load_json(os.path.join(sdir, "ensemble.json")) \
                if sweep else None
            cache[sweep] = ens
        ens = cache[sweep]
        # 991k F3: a parsed ensemble.json that is not an object has no fields; no field access on it.
        _eo = ens if isinstance(ens, dict) else {}
        # 991k F4: the cutoff is CANONICALISED (YYYY-MM-DD, parsed) before the OHLC read; the old
        # str(...)[:10] kept bars sorting after a compact "20261110" cutoff. Same fallback chain as
        # before (base_date, date, as_of); an unparseable or non-text cutoff gives None (row excluded
        # below, as the cells path rejects a capture with no valid base_date).
        # 991n F2: resolved PER ROW (the ensemble is cached by sweep, the sigmas by (sweep, cutoff)),
        # so a later row with an earlier as_of never reuses sigma built from bars after its own cutoff.
        _raw = _eo.get("base_date") or _eo.get("date") or r.get("as_of")
        base = R.bs.ensemble_base_date({"base_date": _raw}) if _raw else None
        # 991p Major: the row clusters under as_of, so no bar after as_of may feed its EWMA94 sigma; a sweep
        # whose base_date is later than the row's as_of is read only up to as_of (min(base_date, as_of)).
        # 991s F6: the sweep's own cutoff is kept, so a stored sigma60_daily computed up to it is known to cover
        # bars after this row's as_of.
        _sweep_cut = base
        if base and _asof < base:
            base = _asof
        if isinstance(ens, dict) and base:
            if (sweep, base) not in cache:
                _ohlc = R.read_ohlc(sdir, base)
                cache[(sweep, base)] = (R.sigmas(_ohlc),
                                        R._returns_count(R._closes(_ohlc)))
            sig, _nret = cache[(sweep, base)]
        else:
            sig, _nret = {}, 0
        if ens is not None and not isinstance(ens, dict):
            excluded.append(dict(who, reason="sweep ensemble.json is not an object: %s" % sweep))
            continue
        if ens is not None and base is None:
            excluded.append(dict(who, reason="sweep cutoff date missing or not an ISO date, capture "
                                 "history cannot be bounded: %s" % sweep))
            continue
        if ens is None:
            excluded.append(dict(who, reason="sweep ensemble.json "
                                 "unreadable: %s" % sweep))
            continue
        # INS-FIX-991r F1: the ensemble's declared ticker must be the row's ticker (the capture path checks this too),
        # or a sweep of one ticker would be scored under another. A declared ticker that differs, or is not text,
        # excludes the row; an ensemble that declares none is not a mismatch.
        if "ticker" in ens:
            _et = ens.get("ticker")
            if not isinstance(_et, str) or _et.strip().upper() != _tk:
                excluded.append(dict(who, reason="sweep ensemble ticker %r != ledger row ticker %r: %s"
                                     % (_et, r["ticker"], sweep)))
                continue
        sig60 = A._sigma60(ens)
        # 991s F6 (Major, point-in-time): the sweep's stored sigma60_daily is computed from bars up to the sweep
        # cutoff, which can be AFTER this row's as_of (a 2026-11-03 row on a 2026-11-10 sweep), so using it leaks
        # post-cutoff bars into both comparison bands. When the cutoff is later than as_of the 60-day sigma is
        # recomputed from the same bars <= as_of the ewma94 sigma is bounded to.
        if _sweep_cut and _asof < _sweep_cut:
            sig60 = sig.get("s60")
        if not (_finite(sig60) and sig60 > 0):
            excluded.append(dict(who, reason="no positive finite sigma60 in %s: naive baseline cannot be built"
                                 % ("the sweep history up to as_of" if _sweep_cut and _asof < _sweep_cut
                                    else "the sweep ensemble")))
            continue
        # 991o F3: the EWMA94 sigma check score_rows applies later runs BEFORE the (ticker, as_of) dedup, so an
        # unscorable rerun (fewer than 25 returns) is excluded here and cannot displace a scorable sweep.
        if not sig.get("ewma94"):
            excluded.append(dict(who, reason=R.ewma94_reason(_nret)))
            continue
        # 991i i-2: the scorer's two-decimal endpoint rounding (backtest_score._horizon_block rounds the
        # naive range endpoints to 2 decimals), so this baseline is the one the scorer publishes.
        naive_half = round(ens_mod.V2_NAIVE_K * sig60
                           * math.sqrt(ens_mod.V2_SESSIONS[HORIZON]) * 100.0, 2)
        # 991t F4 (point-in-time): risk.level is produced from news and price data with no cutoff, so a sweep whose
        # cutoff is after this row's as_of carries information from after as_of and cannot be rebuilt here. Such a row
        # takes the neutral level (multiplier 1.0) for BOTH the challenger and frozen-v2 bands, and is counted in gaps.
        _late_level = bool(_sweep_cut and _asof < _sweep_cut)
        if _late_level:
            late_level += 1
        _new = {
            "cell": None, "ticker": _tk, "as_of": _asof,
            "horizon": HORIZON, "real": real,
            "naive_half": naive_half,
            # 991n F3: the level is read only from an object risk; any other shape gives the default 1.0
            "mult": 1.0 if _late_level else ens_mod.RISK_MULT.get(
                ens["risk"].get("level") if isinstance(ens.get("risk"), dict) else None, 1.0),
            # 991u B8: the sweep's own level multiplier, unadjusted for a late cutoff. The published band was
            # built with this one, so measure_ledger_sigma divides the published half by it; `mult` stays the
            # loader's band input (1.0 on late-cutoff rows).
            "sweep_mult": ens_mod.RISK_MULT.get(
                ens["risk"].get("level") if isinstance(ens.get("risk"), dict) else None, 1.0),
            "v2_sigma": sig60, "sig": sig, "sig_n": _nret,
            "sweep": sweep, "pub_lo": lo, "pub_hi": hi}
        # 991p Minor 3: the non-finite interval-score exclusion runs BEFORE the (ticker, as_of) dedup (same
        # position as the ewma94 check), so an unscorable later sweep cannot displace a scorable earlier one.
        if not _scores_finite(_new, sig["ewma94"]):
            excluded.append(dict(who, reason="non-finite interval score"))
            continue
        _key = (_tk, _asof)
        if _key in seen:
            _i = seen[_key]
            _old = rows[_i]
            if str(sweep) > str(_old["sweep"]):
                # 991t F5: the displaced row is the one excluded, under its own original ticker and as_of
                excluded.append(dict(seen_who[_i], reason="duplicate (ticker, as_of): sweep %r kept over %r" % (sweep, _old["sweep"])))
                rows[_i] = _new
                seen_who[_i] = who
            else:
                excluded.append(dict(who, reason="duplicate (ticker, as_of): sweep %r kept over %r" % (_old["sweep"], sweep)))
            continue
        seen[_key] = len(rows)
        seen_who[len(rows)] = who
        rows.append(_new)
    if late_level:
        gaps.append("ledger: %d rows use a sweep cut off after their as_of; the risk level cannot be rebuilt at as_of, "
                    "so the neutral level (1.0) is used for their bands" % late_level)
    if skipped:
        gaps.append("ledger: %d day rows skipped (not matured, or "
                    "dividend_gap)" % skipped)
    return rows, excluded, gaps, other


def _scores_finite(r, se):
    """991p Minor 3: the three interval scores score_rows computes (naive, v2, challenger) are all finite."""
    sc = _interval_scores(r, se)
    return all(math.isfinite(sc[x]) for x in ("is_naive", "is_v2", "is_ch"))


def _interval_scores(r, se):
    """INS-FIX-991r F8: the one place the naive, frozen v2 and challenger half-widths and their interval scores are
    computed (shared by _scores_finite and score_rows)."""
    k = ens_mod.V2_BAND_K[HORIZON]
    ch = R.half_pct(se, HORIZON, k, r["mult"])
    v2 = R.half_pct(r["v2_sigma"], HORIZON, k, r["mult"])
    return {"ch": ch, "v2": v2,
            "is_naive": R.row_is(r, r["naive_half"]),
            "is_v2": R.row_is(r, v2), "is_ch": R.row_is(r, ch)}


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
    """991c c-1 (port of 995a): the registered rule for this challenger is overlap only: the
    cutoff-clustered coverage CI overlaps [0.75, 0.85]. R.coverage_ci_ok also rejects a CI wider
    than its MAX_CI_WIDTH, which this challenger's registration does not contain. An undefined CI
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
            # 991c c-2 (port of 995e e-2 / 994c item 3): a missing or non-finite realised move (close
            # "NaN" gives a NaN move) would pair into NaN interval scores and non-standard JSON
            reason = "missing or non-finite realised move"
        elif not (_finite(r.get("v2_sigma")) and r["v2_sigma"] > 0):
            # 991i i-5: finite and strictly positive, as load_ledger_rows already requires
            reason = "no usable v2 sigma"
        elif not se:
            # 991s F7: a short history is named as short; a long one whose estimate failed is not
            reason = R.ewma94_reason(r.get("sig_n"))
        if reason:
            excluded.append({"ticker": r["ticker"], "as_of": r["as_of"],
                             "cell": r.get("cell"), "reason": reason})
            continue
        sc = _interval_scores(r, se)
        ch, v2 = sc["ch"], sc["v2"]
        pair = {"ticker": r["ticker"], "as_of": r["as_of"],
                "horizon": HORIZON,
                "is_naive": sc["is_naive"],
                "is_v2": sc["is_v2"], "is_ch": sc["is_ch"],
                "in_naive": abs(r["real"]) <= r["naive_half"],
                "in_v2": abs(r["real"]) <= v2,
                "in_ch": abs(r["real"]) <= ch}
        if not all(math.isfinite(pair[x]) for x in ("is_naive", "is_v2", "is_ch")):
            # 991h h-2: a finite realised move can still overflow the Winkler score to inf
            excluded.append({"ticker": r["ticker"], "as_of": r["as_of"],
                             "cell": r.get("cell"),
                             "reason": "non-finite interval score"})
            continue
        pairs.append(pair)
        if r.get("pub_lo") is not None and r.get("pub_hi") is not None:
            # 168d (c): the published band exactly (centre and width), as a
            # reference column only; not a challenger or a keep-rule input.
            # 991n F4: a finite-but-huge band can overflow the Winkler score to inf, which would make
            # RangeSkill None for the whole published column; such a reference entry is skipped
            # 991t F6: float operands, so an integer width near the limit gives inf (skipped below), not OverflowError
            try:
                pub = R.bs.winkler_is(float(r["real"]), float(r["pub_lo"]), float(r["pub_hi"]))
            except OverflowError:
                pub = float("inf")
            if math.isfinite(pub):
                pairs[-1]["is_pub"] = pub
                # 991u B1: boundary equality is a miss. The ledger's realised move is rounded, so a miss that
                # rounds onto an endpoint would count as in under <=; only the strict interior is covered.
                pairs[-1]["in_pub"] = r["pub_lo"] < r["real"] < r["pub_hi"]
    return pairs, excluded, other


def published_column(pairs):
    """168d (c): coverage and RangeSkill (vs naive, same IS) of the published
    lo/hi over the pairs that carry it; None when no pair does."""
    pp = [p for p in pairs if "is_pub" in p]
    if not pp:
        return None
    return {"rows": len(pp),
            "coverage": sum(p["in_pub"] for p in pp) / len(pp),
            "range_skill": A.range_skill(pp, "pub")}


def counts(pairs):
    return {"rows": len(pairs),
            "clusters": len({p["as_of"] for p in pairs}),
            "tickers": len({p["ticker"] for p in pairs})}


def finite_or_none(v):
    """991h h-2: a copy of v with every non-finite float replaced by None (a sum of finite
    scores can still overflow, and RangeSkill then divides inf by inf)."""
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: finite_or_none(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [finite_or_none(x) for x in v]
    return v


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


def render(source, descriptive, cap_info, c, excluded, other, res, cond,
           counts_only=False):
    L = ["source: %s%s" % (source, " (descriptive, seen cells)"
                           if descriptive else ""),
         "challenger: ewma94 day, k = %s (v2 day k), centre 0, RISK_MULT "
         "as the v2 row; v2 column = recomputed uncalibrated frozen v2, "
         "centre 0" % ens_mod.V2_BAND_K[HORIZON],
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
        if counts_only:   # 991a: suppression is reported apart from the threshold
            L.append("STATISTICS: not printed, --counts-only")
            if c["clusters"] < MIN_CLUSTERS and not descriptive:   # INS-FIX-991r F6
                L.append("  (also %d cutoff clusters < %d)"
                         % (c["clusters"], MIN_CLUSTERS))
        elif descriptive:   # 991p Minor 4: the cluster threshold does not apply to --descriptive
            L.append("STATISTICS: not printed, no scorable day rows")
        else:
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
    pc = res.get("published")
    if pc:
        L.append("  published band (reference column, lo/hi exactly, %d rows) "
                 "coverage %s  RangeSkill %s"
                 % (pc["rows"], _f(pc["coverage"]), _f(pc["range_skill"])))
    if cond is not None:
        L.append("CONDITIONS " + "  ".join(
            "%s=%s" % (k, str(v).lower()) for k, v in cond.items()))
    return "\n".join(L)


def run(captures, source, min_cell, max_cell, descriptive, reps, seed,
        ledger=None, archive=None, counts_only=False):
    pre_excl = []
    dropped = []
    if source == "ledger" and ledger:
        rows, pre_excl, gaps, other0 = load_ledger_rows(ledger, archive)
        kept, excl = [], []
        allc = 0
    elif source == "ledger":
        # 995i/995o (ported on the 991 merge): the forward-ledger sweep layout read from --captures
        other0 = 0
        sweeps, excl = select_ledger_sweeps(captures)
        tmp = tempfile.mkdtemp(prefix="ledger-sweeps-")
        try:
            stage_fail = []
            kept = stage_ledger(sweeps, tmp, stage_fail)
            excl = excl + stage_fail
            allc = len(kept) + len(excl)
            rows, gaps = R.build_rows(kept, kept, dropped=dropped)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        kept, excl = select_captures(captures, min_cell, max_cell,
                                     None if descriptive else CLEAN_AFTER)
        allc = len(kept) + len(excl)
        rows, gaps = R.build_rows(kept, kept, dropped=dropped)
        other0 = 0
    pairs, excluded, other = score_rows(rows)
    # 995k k-2: a day row R.build_rows dropped after scoring is an excluded row too, listed with its reason
    excluded = pre_excl + [d for d in dropped if d.get("horizon") == HORIZON] + excluded
    other += other0
    c = counts(pairs)
    res = cond = None
    if (pairs and not counts_only
            and (descriptive or c["clusters"] >= MIN_CLUSTERS)):
        res = R.evaluate(pairs, reps, seed)[HORIZON]
        res["naive_coverage"] = sum(p["in_naive"] for p in pairs) / len(pairs)
        res["published"] = published_column(pairs)
        res["_reps"], res["_seed"] = reps, seed
        res = finite_or_none(res)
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
    s.add_argument("--captures", nargs="+", default=[])
    s.add_argument("--ledger", default=None,
                   help="ledger.json (with --source ledger)")
    s.add_argument("--archive", default=None,
                   help="archive checkout holding the ledger rows' sweeps")
    s.add_argument("--counts-only", action="store_true",
                   help="print counts and exclusions, no statistics")
    s.add_argument("--source", choices=("cells", "ledger"), default="cells")
    s.add_argument("--min-cell", type=int, default=None,
                   help="default: %d for scoring, %d for --descriptive" % (CLEAN_MIN_CELL, SEEN_MIN_CELL))
    s.add_argument("--max-cell", type=int, default=None)
    s.add_argument("--descriptive", action="store_true")
    s.add_argument("--reps", type=int, default=A.DEFAULT_REPS)
    s.add_argument("--seed", type=int, default=A.DEFAULT_SEED)
    s.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    # 991s F9: an explicitly empty --ledger or --archive is refused before the input source is chosen. "" used to
    # count as absent, so `--ledger "" --captures DIR` silently reported on the captures instead of the ledger.
    for _flag, _val in (("--ledger", a.ledger), ("--archive", a.archive)):
        if _val is not None and not _val.strip():
            print("refusing: %s was given an empty value" % _flag)
            return 2
    # 991j F2: the default lower bound depends on the mode, so it is resolved only after the mode is known
    # (a fixed default of 91 with a descriptive max of 90 excluded every numbered capture). An explicit
    # --min-cell is kept as given in both modes; scoring still refuses one below 91.
    if a.min_cell is None:
        a.min_cell = SEEN_MIN_CELL if a.descriptive else CLEAN_MIN_CELL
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
    elif a.source == "cells" and a.min_cell < CLEAN_MIN_CELL:   # 995m (ported): the ledger source ignores cell bounds
        print("refusing: scoring needs --min-cell >= %d (cells below are "
              "seen; use --descriptive)" % CLEAN_MIN_CELL)
        return 2
    if a.source == "cells" and a.max_cell is not None and a.min_cell > a.max_cell:
        # 995m F1 (ported): the ledger source ignores both cell bounds, so an inverted pair is refused for cells only
        print("refusing: --min-cell %d is above --max-cell %d (no cell can match)"
              % (a.min_cell, a.max_cell))
        return 2
    if a.source != "ledger" and (a.ledger or a.archive):
        # 991o F4: --ledger and --archive are read only by the ledger source; in cell mode they used to be ignored silently
        print("refusing: --ledger and --archive need --source ledger (cell mode ignores them)")
        return 2
    if a.source == "ledger" and a.ledger and not a.archive:
        print("refusing: --ledger needs --archive")
        return 2
    if not (a.source == "ledger" and a.ledger) and not a.captures:
        print("refusing: --captures required")
        return 2
    if a.source == "ledger":
        # 991p Minor 5: the ledger source reads --ledger and --archive; a mixed input form is refused, not ignored
        if a.ledger and a.captures:
            print("refusing: --captures is ignored by the ledger source (--ledger and --archive); drop --captures")
            return 2
        if a.captures and a.archive and not a.ledger:
            print("refusing: --archive is ignored without --ledger; use --ledger and --archive, or --captures alone")
            return 2
    if a.archive is not None and not os.path.isdir(a.archive):
        # 991u B2: a missing --archive would exclude every sweep and exit 0 with an empty report; refuse up front
        print("refusing: --archive is not an existing directory: %s" % a.archive)
        return 2
    try:
        c, excluded, other, res, cond, info = run(
        a.captures, a.source, a.min_cell, a.max_cell, a.descriptive,
        a.reps, a.seed, a.ledger, a.archive, a.counts_only)
    except LedgerRefusal as e:   # 991q: ledger validation only; any other ValueError is an internal error and propagates
        print("refusing: %s" % e)
        return 2
    print(render(a.source, a.descriptive, info, c, excluded, other, res,
                 cond, counts_only=a.counts_only))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            # 991n F6: every report field goes through finite_or_none (an as_of of 1e400 parses to inf and
            # would make json.dump raise after the counts print); allow_nan=False stays as the guard
            json.dump(finite_or_none({"source": a.source, "descriptive": a.descriptive,
                       "counts": c, "excluded_rows": excluded,
                       "excluded_captures": info["excluded"],
                       "gaps": info["gaps"], "stats": res,
                       "conditions": cond}), fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
