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
import csv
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

# 994v F1: ASCII digits only ([0-9]); \d would also match Arabic-Indic and other Unicode digits
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

def _is_real_date(value):
    """True only for a canonical, calendar-valid YYYY-MM-DD date."""
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return False
    try:
        datetime.datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True

def _json_asof(value):
    """994z F2: a ledger may carry a non-finite as_of (json.load accepts NaN/Infinity). NaN and
    Infinity are not JSON: the identity is recorded as None so excluded_rows stays valid JSON, and
    the reason still says why the row is out."""
    return _json_id(value)


def _json_id(value):
    """994ac F2: identity fields (ticker, as_of, sweep) of a ledger exclusion are normalized before
    the record is created: a string is kept, any other value (a non-finite float from json.load, a
    number, a list) becomes None, so strict JSON serialization of the report cannot raise."""
    return value if isinstance(value, str) else None


def _read_ohlc_resolved(sdir, base_date, resolved):
    """Read only indicator paths already resolved under the sweep root."""
    for rel in ("collected/pandas-ta/indicators.csv", "collected/talib/indicators.csv"):
        path = resolved.get(rel)
        if not path:
            continue
        try:
            with open(path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
        except (OSError, csv.Error, UnicodeDecodeError):
            continue
        bars = []
        for row in rows:
            date = str(row.get("Date") or "")[:10]
            if not _is_real_date(date):
                continue          # 994u F03: an undated or malformed Date ("0", "abc") never enters the EWMA
            if base_date and date > base_date:
                continue
            vals = [A.fnum(row.get(k)) for k in ("Open", "High", "Low", "Close")]
            if any(v is None for v in vals):
                continue
            bars.append(tuple(vals))
        if bars:
            return bars
    return []


def _inside_sweep(sdir, rel):
    """Resolve a sweep input and reject symlinks that escape the selected sweep."""
    root = os.path.realpath(sdir)
    path = os.path.realpath(os.path.join(sdir, *rel.split("/")))
    try:
        if path == root or os.path.commonpath([root, path]) != root:
            return None
    except ValueError:
        return None
    return path

HORIZON = "day"
MIN_CLUSTERS = 10
COV_BAND = (0.75, 0.85)
CLEAN_MIN_CELL = 91
SEEN_MAX_CELL = 90
HOLDOUT_AFTER = "2023-12-28"   # 995i name for the same bound (ported on the 994 merge-forward)
LEDGER_NEEDS = ("manifest.json", "realised.json")   # 995i (ported)
LEDGER_OHLC = (("collected", "pandas-ta", "indicators.csv"), ("collected", "talib", "indicators.csv"))
SCREEN_END = "2023-12-28"   # 994d: screening windows end here; scoring uses cutoffs AFTER it (prereg)


def _is_capture(dp, fn):
    """The capture test A.find_captures applies (kept in step with it): the three scoring
    inputs, under <cutoff>/<TICKER>/ with a dated cutoff, outside .tmp-/.old- paths."""
    if ".tmp-" in dp or ".old-" in dp:
        return False
    if not ("manifest.json" in fn and "realised.json" in fn
            and os.path.exists(os.path.join(dp, "digest", "ensemble.json"))):
        return False
    return _is_real_date(os.path.basename(os.path.dirname(dp)))


def _is_missing_realised(dp, fn):
    """994s F1: capture-shaped (dated cutoff, outside .tmp-/.old-) with manifest.json and
    digest/ensemble.json but NO realised.json. The guards mirror A.find_captures' rejects rule
    (dated cutoff, a non-manifest input present); a dir lacking the manifest or the ensemble is
    not covered here."""
    if ".tmp-" in dp or ".old-" in dp:
        return False
    # (called only for a dir _is_capture rejected: a dir with realised.json that reaches here
    # lacks the ensemble, which the next test rejects)
    if not ("manifest.json" in fn and os.path.exists(os.path.join(dp, "digest", "ensemble.json"))):
        return False
    return _is_real_date(os.path.basename(os.path.dirname(dp)))


def select_captures(roots, min_cell, max_cell=None, after=None):
    """(kept, excluded[(path, reason)]). Filtering uses the path only; no
    file inside an out-of-range capture is opened.
    995a: BOTH cell bounds are applied BEFORE the one-observation-per-(cutoff, ticker) dedup
    (lexically latest path wins), so an out-of-range rerun can never displace an in-range
    capture of the same cutoff and ticker. Every out-of-range or unnumbered capture is listed
    with its reason, and an in-range capture that loses the dedup to a later in-range rerun is
    listed as superseded.
    994d: with after="YYYY-MM-DD" (scoring runs pass SCREEN_END) a capture whose cutoff is on or
    before it is excluded before the dedup, with its reason; descriptive runs pass None. (Design choice, mine: kept local rather than editing the shared
    A.find_captures, whose main version already takes min_cell and max_cell.)"""
    kept, excl, found, incomplete = {}, [], [], set()
    for root in roots:
        for dp, _dn, fn in os.walk(root):
            if _is_capture(dp, fn):
                found.append(dp)
            elif _is_missing_realised(dp, fn):
                incomplete.add(dp)
    # 994s F1: a capture-shaped dir with manifest.json and digest/ensemble.json but no realised.json
    # is retained here (not silently dropped), put through the same cell and cutoff filters, and
    # ALWAYS listed as an exclusion with the missing-file reason. It is never scored and never takes
    # part in the dedup, so it cannot displace a complete capture.
    for dp in sorted(incomplete):
        why = "incomplete capture %s: missing realised.json" % dp
        n = A.cell_number(dp)
        cut = os.path.basename(os.path.dirname(dp))
        if n is None:
            why += "; unnumbered capture"
        elif n < min_cell:
            why += "; cell %d below min-cell %d" % (n, min_cell)
        elif max_cell is not None and n > max_cell:
            why += "; cell %d above max-cell %d" % (n, max_cell)
        elif after is not None and cut <= after:
            why += "; cutoff %s on or before %s (screening window)" % (cut, after)
        excl.append((dp, why))
    for dp in sorted(set(found)):
        n = A.cell_number(dp)
        if n is None:
            excl.append((dp, "unnumbered capture"))
        elif n < min_cell:
            excl.append((dp, "cell %d below min-cell %d" % (n, min_cell)))
        elif max_cell is not None and n > max_cell:
            excl.append((dp, "cell %d above max-cell %d" % (n, max_cell)))
        elif after is not None and os.path.basename(os.path.dirname(dp)) <= after:
            excl.append((dp, "cutoff %s on or before %s (screening window, outside the "
                         "registered scope)" % (os.path.basename(os.path.dirname(dp)), after)))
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
    mp = _inside_sweep(dp, "manifest.json")      # 994u F11: same containment as ensemble.json and the CSVs
    if mp is None:
        return None, "manifest.json resolves outside the sweep"
    try:
        with open(mp, encoding="utf-8") as fh:
            man = json.load(fh)
    except (OSError, ValueError) as e:
        return None, "unreadable manifest.json: %s" % type(e).__name__
    c = man.get("cutoff") if isinstance(man, dict) else None
    m = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", str(c)[:10])   # 995w R245-01: ASCII digits only ([0-9]), not Unicode \d
    try:
        if m:
            parsed = datetime.date(*(int(g) for g in m.groups())).isoformat()
            return (parsed, None) if _is_real_date(parsed) else (None, "manifest.json has no valid forecast cutoff")
    except ValueError:
        pass
    return None, "manifest.json has no valid forecast cutoff"


def _sweep_as_of(sp, ens):
    """994ab F4: the row as_of exactly as the producer derives it (scripts/ledger.py:1031 and :905-926):
    the ensemble's `date`, else the digest.json `date` (which replaces the directory date when present),
    else the sweep directory date. Returns the first 10 characters, or "" when none is a real date."""
    cands = [ens.get("date") if isinstance(ens, dict) else None]
    try:
        dpath = _inside_sweep(sp, "digest.json")
        if dpath is not None:
            with open(dpath, encoding="utf-8") as fh:
                dg = json.load(fh)
            cands.append(dg.get("date") if isinstance(dg, dict) else None)
    except (OSError, ValueError):
        pass
    cands.append(os.path.basename(os.path.dirname(sp)))
    for c in cands:
        if c:
            return str(c)[:10]
    return ""


def _sweep_history_problem(sp, ens, date, as_of=None):
    """994u F05/F07: reason a sweep cannot be staged, else None. Sigma history must end on or before
    the row boundary, and the ensemble base_date (where the shared builder cuts the OHLC) must be a valid
    date on or before it. 994ab F3: the boundary is the row as_of (`as_of`, derived as the producer does);
    the manifest cutoff `date` is the boundary only when no as_of is given. Checked at discovery, before
    a rerun can supersede an earlier eligible sweep, and again at staging."""
    bound = as_of if as_of and _is_real_date(as_of) else date
    label = "row as_of" if bound is as_of else "manifest cutoff"
    sigma_end, sigma_why = sigma_last_input_date(sp, ens)
    if sigma_end is None:
        return "sigma history unverified: %s" % sigma_why
    if sigma_end and sigma_end > bound:
        return "sigma history ends %s after %s %s" % (sigma_end, label, bound)
    bd = R.bs.ensemble_base_date(ens)
    if bd is None or not _is_real_date(str(bd)[:10]):
        return "ensemble base_date missing or unreadable"
    if str(bd)[:10] > bound:
        return "ensemble base_date %s after %s %s" % (str(bd)[:10], label, bound)
    return None


def select_ledger_sweeps(roots, after=None):
    """995i i-2: discovery for the forward-ledger sweep layout (sweeps/<date>/<run>/ensemble.json
    at the sweep root, no numbered capture directory, no digest/ subfolder). Returns
    (kept[(date, TICKER, path)], excluded[(path, reason)]). A sweep that lacks a field the scorer
    needs is excluded with the missing names, never dropped silently. Latest path wins per
    (date, ticker), the loser is listed as superseded. Nothing is read from a sweep that is not
    a dated sweep directory with a root ensemble.json.
    994v F6: with after="YYYY-MM-DD" (scoring runs pass SCREEN_END) a sweep whose row as_of is on or
    before it is excluded before staging and before the supersede step, with its reason; the next
    day stays eligible. 994z F1: the row as_of is the producer's (scripts/ledger.py:1031: the
    ensemble date, else the sweep date), the same value the direct loader screens, not the manifest
    cutoff that names the staged directory. None (descriptive mode) applies no date check."""
    found = []
    for root in roots:
        for dp, _dn, fn in os.walk(root):
            if ".tmp-" in dp or ".old-" in dp or "ensemble.json" not in fn:
                continue
            if _is_real_date(os.path.basename(os.path.dirname(dp))):
                found.append(dp)
    kept, excl = {}, []
    for dp in sorted(set(found)):
        date = os.path.basename(os.path.dirname(dp))
        try:
            ens_path = _inside_sweep(dp, "ensemble.json")
            if ens_path is None:
                raise ValueError("ensemble.json resolves outside the sweep")
            with open(ens_path, encoding="utf-8") as fh:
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
        # 994z F1: ONE screening boundary per row, its as_of, derived exactly as the producer does
        # (scripts/ledger.py:1031: the ensemble's `date`, else the sweep date). The direct loader
        # (load_ledger_rows) screens the same value, so a row can no longer pass one route and be
        # excluded in the other: a sweep finished after midnight UTC has a sweep date of the next day
        # and a manifest cutoff of the forecast day, and its row is as_of the sweep date. The manifest
        # cutoff stays the staging identity below (score_capture requires it to match the directory).
        as_of = _sweep_as_of(dp, ens)
        if after is not None:
            if not _is_real_date(as_of):
                excl.append((dp, "no valid as_of date: the cutoff cannot be checked against %s" % after))
                continue
            if as_of <= after:
                excl.append((dp, "cutoff %s on or before %s (screening window, outside the registered scope)"
                             % (as_of, after)))
                continue
        why = _sweep_history_problem(dp, ens, date, as_of if _is_real_date(as_of) else None)
        if why:
            excl.append((dp, why))     # ineligible: never supersedes an earlier eligible sweep
            continue
        key = (date, tk.strip().upper())
        if key in kept:
            excl.append((kept[key], "superseded by a later sweep %s" % dp))
        kept[key] = dp
    return [(k[0], k[1], kept[k]) for k in sorted(kept)], excl


def _copy_ohlc_dated(src, dst):
    """994v F2: copy an indicator CSV keeping only rows whose Date is a valid calendar date, so an
    undated or malformed Date ("0", "abc") never reaches the shared read_ohlc and the sigmas. Valid rows
    are kept unchanged and in order. A file whose header or encoding cannot be read is copied as is
    (the downstream readers already refuse it)."""
    try:
        with open(src, newline="", encoding="utf-8") as fh:
            rd = csv.DictReader(fh)
            names = rd.fieldnames
            rows = list(rd)
    except (OSError, csv.Error, UnicodeDecodeError):
        shutil.copy(src, dst)
        return
    if not names or "Date" not in names:
        shutil.copy(src, dst)
        return
    with open(dst, "w", newline="", encoding="utf-8") as out:
        w = csv.DictWriter(out, fieldnames=names, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            if _is_real_date(str(r.get("Date") or "")[:10]):
                w.writerow({k: r.get(k) for k in names})


def stage_ledger(sweeps, tmp, failures=None, staged_info=None):
    """Copy each kept sweep into the numbered-capture-free layout <tmp>/<date>/<TICKER>/ that
    the shared scorer reads (root ensemble.json becomes digest/ensemble.json).
    995o 2: a staging failure on one sweep (an unreadable file, a directory where a file should be)
    removes that sweep's partial staged directory and records (sweep path, reason) in `failures`
    when given; the remaining sweeps are still staged.
    994ab F5/F6: when `staged_info` is a dict it receives staged dir -> (sweep path, row as_of), so the
    sigma history is cut at each row's as_of and exclusion records keep their source sweep."""
    out = []
    for date, tk, sp in sweeps:
        dst = os.path.join(tmp, date, tk)
        try:
            ens_path = _inside_sweep(sp, "ensemble.json")
            if ens_path is None:
                raise ValueError("ensemble.json resolves outside the sweep")
            ens = R.bs.load_json(ens_path)
            if not isinstance(ens, dict):
                raise ValueError("unreadable ensemble.json")
            _ao = _sweep_as_of(sp, ens)
            why = _sweep_history_problem(sp, ens, date, _ao if _is_real_date(_ao) else None)
            if why:
                raise ValueError(why)
            os.makedirs(os.path.join(dst, "digest"))
            for n in LEDGER_NEEDS:
                src = _inside_sweep(sp, n)
                if src is None:
                    raise ValueError("%s resolves outside the sweep" % n)
                shutil.copy(src, os.path.join(dst, n))
            shutil.copy(ens_path, os.path.join(dst, "digest", "ensemble.json"))
            for rel in LEDGER_OHLC + (("collected", "kronos", "forecast.csv"),):
                relative = "/".join(rel)
                if os.path.lexists(os.path.join(sp, *rel)):
                    src = _inside_sweep(sp, relative)
                    if src is None:
                        raise ValueError("%s resolves outside the sweep" % relative)
                    os.makedirs(os.path.join(dst, *rel[:-1]), exist_ok=True)
                    if rel in LEDGER_OHLC:
                        _copy_ohlc_dated(src, os.path.join(dst, *rel))
                    else:
                        shutil.copy(src, os.path.join(dst, *rel))
        except (OSError, ValueError) as e:
            shutil.rmtree(dst, ignore_errors=True)
            if failures is None:
                raise
            failures.append((sp, "staging failed: %s: %s" % (type(e).__name__, e)))
            continue
        if staged_info is not None:
            staged_info[dst] = (sp, _sweep_as_of(sp, ens))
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


_SIGMA_SRC_RE = re.compile(r"^([^/\\]+)/(.+?) \(")


def sigma_last_input_date(sdir, ens):
    """994p p-2: (last_date, reason). The date of the last positive close in the price CSV that the
    stored sigma60_daily was computed from. ensemble.json records no such date, only
    `sigma_source` ("<tool>/<file>.csv (sigma60=..., sigma10=...)", scripts/ensemble.py
    realized_sigma), and realized_sigma uses the trailing 60 closes of that whole file with no cut at
    base_date. The file is read from the sweep's own collected/<tool>/ directory (file name matched
    case-insensitively, as realized_sigma lower-cases it) with the same close and date column rules.
    A default sigma ("default (...)") used no history, so it carries no date: ("", None).
    Returns (None, why) when the source cannot be verified."""
    src = str((ens or {}).get("sigma_source") or "")
    if src.startswith("default"):
        return "", None
    m = _SIGMA_SRC_RE.match(src)
    if not m:
        return None, "ensemble records no readable sigma_source"
    tool, name = m.group(1), m.group(2)
    # 994r F4: the tool and file name come from the ensemble text, so a '.', '..' or separator-bearing value is
    # refused before any path is built (the resolved path must stay inside the sweep's collected/<tool>/).
    if tool in (".", "..") or any(c in name for c in "/\\\x00") or name in (".", ".."):
        return None, "sigma_source %s/%s is not a plain tool and file name" % (tool, name)
    tdir = os.path.join(sdir, "collected", tool)
    # 995w R245-02: tdir containment is checked BEFORE it is listed, so a symlinked collected/ or
    # collected/<tool> never has its (outside) file names read or put in the ambiguity reason.
    try:
        _sw = os.path.realpath(sdir)
        _bs = os.path.realpath(os.path.join(sdir, "collected"))
        _td = os.path.realpath(tdir)
        if (os.path.commonpath([_sw, _bs]) != _sw or os.path.commonpath([_bs, _td]) != _bs):
            return None, "sigma_source directory %s resolves outside the sweep" % tool
    except (ValueError, OSError):
        return None, "sigma_source directory %s is not readable in the sweep" % tool
    try:
        # 994r F1: every case-insensitive match is collected; more than one (e.g. a.csv and A.CSV) makes the
        # source ambiguous, so it is unverifiable rather than whichever sorts first.
        matches = [f for f in sorted(os.listdir(tdir)) if f.lower() == name.lower()]
        if len(matches) > 1:
            return None, "sigma_source file %s/%s is ambiguous: %d case-insensitive matches (%s)" % (
                tool, name, len(matches), ", ".join(matches))
        fn = matches[0]
        base_real = os.path.realpath(os.path.join(sdir, "collected"))
        sweep_real = os.path.realpath(sdir)
        file_real = os.path.realpath(os.path.join(tdir, fn))
        if (os.path.commonpath([sweep_real, base_real]) != sweep_real
                or os.path.commonpath([base_real, file_real]) != base_real):
            return None, "sigma_source file %s/%s resolves outside the sweep" % (tool, name)
        with open(file_real, newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    except (OSError, IndexError, UnicodeDecodeError, csv.Error, ValueError):
        return None, "sigma_source file %s/%s is not readable in the sweep" % (tool, name)
    if not rows:
        return None, "sigma_source file %s/%s is empty" % (tool, name)
    col = next((c for c in rows[0] if c and c.strip().lower() in ("close", "adj close", "adjclose")), None)
    dcol = next((c for c in rows[0] if c and ("date" in c.strip().lower()
                 or c.strip().lower() in ("datetime", "index"))), None)
    if not col or not dcol:
        return None, "sigma_source file %s/%s has no close or date column" % (tool, name)
    last = ""
    for r in rows:
        c = R.bs.fnum(r.get(col))
        d = str(r.get(dcol) or "")[:10]
        if not (c and c > 0):
            continue                      # a non-positive or missing close is not a sigma input
        if not _is_real_date(d):
            # 994q q-1: ensemble.realized_sigma keeps a positive close whatever its date, so a contributing
            # close with an unreadable date makes the stored sigma history unverifiable: reject the source.
            return None, "sigma_source file %s/%s has a positive close with an unreadable date" % (tool, name)
        if d > last:
            last = d
    if not last:
        return None, "sigma_source file %s/%s has no dated positive close" % (tool, name)
    return last, None


def _risk_mult(ens):
    """RISK_MULT for an ensemble. 995w R245-03: a non-dict risk has no level: 1.0.
    A missing or None level also gives 1.0. 994y: on the live ledger path load_ledger_rows already
    excludes a row whose risk.level is present and not a string (994x F5) before this is called,
    so the non-string guard below is defensive only; direct callers still get 1.0, never a TypeError."""
    risk = ens.get("risk")
    level = risk.get("level") if isinstance(risk, dict) else None
    return ens_mod.RISK_MULT.get(level, 1.0) if isinstance(level, str) else 1.0


def load_ledger_rows(ledger_path, archive, after=None):
    """(rows, excluded_rows[dict], gaps[str], out_of_scope_count) from a
    ledger.json. Row set: forecasts_detail rows that are matured, day
    horizon, not dividend_gap, with a realised move and a published band.
    real comes from the ledger row; naive_half is the registered naive band
    of the existing scorers (V2_NAIVE_K x sigma60 x 100 from the sweep's
    ensemble.json, centre 0), the same one the capture arm scores, NOT half
    of the published band (994b). The ledger row carries no sigma, so the v2 sigma, the
    RISK_MULT level and the ewma94 sigma come from the row's sweep under
    `archive` (<archive>/<row.sweep>/ensemble.json and the sweep's
    indicator CSV), the same inputs build_rows reads from a capture.
    994f: with after="YYYY-MM-DD" (the scoring run passes SCREEN_END) a matured day row whose as_of is
    on or before it, or has no valid as_of date, is a registered exclusion with its identity and
    reason, as select_captures does for captures (the boundary day is excluded, the next day kept).
    None (descriptive mode) applies no date check."""
    with open(ledger_path, encoding="utf-8") as fh:
        det = json.load(fh).get("forecasts_detail") or []
    rows, excluded, gaps, other, skipped, malformed = [], [], [], 0, 0, 0
    cache = {}
    sig_dates = {}
    for r in det:
        if not isinstance(r, dict):
            # 994u F06: a null or non-object entry is skipped and counted, never read with .get()
            malformed += 1
            continue
        if r.get("horizon") != HORIZON:
            other += 1
            continue
        if r.get("status") in ("invalid", "error"):
            # 994n n-1: the ledger writes invalid (sweep data does not match the ticker) and error
            # (scoring failed) day rows. They are not maturity skips: each is an identified row-level
            # exclusion with its reason, whatever its date, and none is scored. Pending rows stay a
            # maturity skip below.
            why_ = r.get("invalid_reason") if r.get("status") == "invalid" else r.get("error")
            excluded.append({"ticker": _json_id(r.get("ticker")), "as_of": _json_asof(r.get("as_of")), "sweep": _json_id(r.get("sweep")), "cell": None,
                             "reason": "ledger status=%s: %s" % (
                                 r.get("status"), why_ if why_ else "no reason recorded")})
            continue
        if r.get("status") != "matured":
            skipped += 1
            continue
        if after is not None:
            d_ = str(r.get("as_of") or "")[:10]
            if not _is_real_date(d_):
                excluded.append({"ticker": _json_id(r.get("ticker")), "as_of": _json_asof(r.get("as_of")), "sweep": _json_id(r.get("sweep")), "cell": None,
                                 "reason": "no valid as_of date: the cutoff cannot be checked against %s" % after})
                continue
            if d_ <= after:
                excluded.append({"ticker": _json_id(r.get("ticker")), "as_of": _json_asof(r.get("as_of")), "sweep": _json_id(r.get("sweep")), "cell": None,
                                 "reason": "cutoff %s on or before %s (screening window, outside the "
                                           "registered scope)" % (d_, after)})
                continue
        if r.get("dividend_gap"):
            # 994d d-2: a matured dividend-gap row is a registered exclusion; keep its identity
            excluded.append({"ticker": _json_id(r.get("ticker")), "as_of": _json_asof(r.get("as_of")), "sweep": _json_id(r.get("sweep")), "cell": None,
                             "reason": "dividend_gap"})
            continue
        lo, hi = r.get("range_low_pct"), r.get("range_high_pct")
        real = r.get("realized_move_pct")
        who = {"ticker": _json_id(r.get("ticker")), "as_of": _json_asof(r.get("as_of")), "sweep": _json_id(r.get("sweep")),
               "cell": None}
        if any(R.bs.fnum(v) is None for v in (lo, hi, real)):
            # 994b item 4: None and non-finite (NaN, Infinity) are both refused at load time
            excluded.append(dict(who, reason="missing or non-finite band "
                                 "or realised move"))
            continue
        # 994i i-1: store what was validated. fnum accepts a finite numeric string such as "-1.15";
        # the stored band and realised move are its float value, so later arithmetic cannot raise.
        lo, hi, real = R.bs.fnum(lo), R.bs.fnum(hi), R.bs.fnum(real)
        raw_sweep = r.get("sweep")
        if not isinstance(raw_sweep, str):
            excluded.append(dict(who, reason="ledger sweep is not a string"))
            continue
        sweep = raw_sweep or ""
        # 994r F4: the row's sweep must be a relative path that stays inside the archive
        if sweep:
            _ab = os.path.realpath(archive)
            try:
                # 994x F4: an absolute reference is refused before the join (join would discard the
                # archive); a stored reference must stay relative so it survives moving the archive.
                # 994y: a Windows drive-letter reference (C:/x, C:\\x, C:x) is refused on every OS
                if os.path.isabs(sweep) or "\x00" in sweep or (len(sweep) > 1 and sweep[1] == ":"):
                    unsafe = True
                else:
                    _sd = os.path.realpath(os.path.join(archive, sweep))
                    unsafe = (os.path.commonpath([_ab, _sd]) != _ab or _sd == _ab)
            except (ValueError, OSError):
                unsafe = True
            if unsafe:
                excluded.append(dict(who, reason="ledger sweep %r is not inside the archive" % sweep))
                continue
        sdir = os.path.join(archive, sweep)
        ens_path = _inside_sweep(sdir, "ensemble.json")
        if ens_path is None and os.path.lexists(os.path.join(sdir, "ensemble.json")):
            excluded.append(dict(who, reason="sweep ensemble.json resolves outside the sweep: %s" % sweep))
            continue
        if ens_path is None:
            excluded.append(dict(who, reason="sweep ensemble.json unreadable: %s" % sweep))
            continue
        # 994j j-1: ONE boundary per row, its as_of. The sigma history keeps only bars dated on or
        # before the row's as_of[:10] (the date the scoring screen applies); the ensemble's base_date
        # can be later than as_of, so it is not used as the cutoff. The cache is keyed by
        # (sweep, cutoff) so a cached sigma never crosses boundaries.
        cut = str(r.get("as_of") or "")[:10]
        if not _is_real_date(cut):
            cut = ""
        ckey = (sweep, cut)
        if ckey not in cache:
            ens = R.bs.load_json(ens_path) if sweep else None
            # 994r F2: a parsed ensemble.json that is not an object (list, string, number) has no base_date;
            # the lookup is guarded here and the row is excluded below with its own reason.
            _eo = ens if isinstance(ens, dict) else {}
            base = cut or str(_eo.get("base_date") or _eo.get("date") or "")[:10]
            if ens is not None:
                indicator_paths = ["collected/pandas-ta/indicators.csv", "collected/talib/indicators.csv"]
                resolved = {rel: _inside_sweep(sdir, rel) for rel in indicator_paths
                            if os.path.lexists(os.path.join(sdir, rel))}
                bad_inputs = [rel for rel, path in resolved.items() if path is None]
                if bad_inputs:
                    cache[ckey] = ("unsafe-indicator", {}, base)
                else:
                    # Use only validated resolved files; read the already-resolved paths directly.
                    try:
                        cache[ckey] = (ens, R.sigmas(_read_ohlc_resolved(sdir, base, resolved)), base)
                    except (ValueError, OverflowError, ZeroDivisionError) as e:
                        # 994v F3: an unusable close history (e.g. 1e300 then 1e-300 gives a 0.0 ratio and
                        # math.log raises) excludes this history's rows, not the whole load
                        cache[ckey] = ("unusable-history", type(e).__name__, base)
            else:
                cache[ckey] = (ens, {}, base)
        ens, sig, base = cache[ckey]
        if ens == "unusable-history":
            excluded.append(dict(who, reason="sweep close history unusable for sigma (%s): %s" % (sig, sweep)))
            continue
        if ens == "unsafe-indicator":
            excluded.append(dict(who, reason="sweep indicator CSV resolves outside the sweep: %s" % sweep))
            continue
        if ens is not None and not isinstance(ens, dict):
            excluded.append(dict(who, reason="sweep ensemble.json is not an object: base date unreadable: %s" % sweep))
            continue
        if ens is None:
            excluded.append(dict(who, reason="sweep ensemble.json "
                                 "unreadable: %s" % sweep))
            continue
        # 994o o-1: the v2 sigma and the naive half come from the sweep's ensemble.json (sigma60_daily,
        # computed over the closes up to the ensemble's base_date). A row whose as_of is EARLIER than that
        # base_date would score its v2 and naive bands with closes after its as_of, while the ewma94 sigma
        # is cut at as_of. Design choice, mine (the review leaves it open): such a row is EXCLUDED, with
        # its identity and reason, for the challenger and both baselines together, so all three use only
        # information known at as_of and the registered v2 sigma source is unchanged. A row whose
        # base_date cannot be read is excluded the same way (the cutoff cannot be verified).
        # 994p p-1: base_date ONLY. The ensemble's `date` (the run day) is not a base date and must
        # not stand in for an unreadable one (with base_date null and date == as_of it would pass).
        ens_ticker = (ens or {}).get("ticker")
        if not isinstance(ens_ticker, str) or not ens_ticker.strip():
            # 994v F7: the sigma comes from this ensemble, so it must name a ticker (as archive discovery requires)
            excluded.append(dict(who, reason="sweep ensemble.json has no valid ticker: %s" % sweep))
            continue
        if ens_ticker.strip().upper() != str(r.get("ticker") or "").strip().upper():
            excluded.append(dict(who, reason="ledger ticker %s does not match sweep ensemble ticker %s" % (r.get("ticker"), ens_ticker)))
            continue
        _bd = str((ens or {}).get("base_date") or "")[:10]
        if (cut and (not _is_real_date(_bd) or _bd > cut)) or (not cut and not _is_real_date(_bd)):
            excluded.append(dict(who, reason=(
                "v2/naive sigma not known at as_of: ensemble base_date %s is %s as_of %s" % (
                    _bd or "missing", "unreadable against" if not _is_real_date(_bd) else "later than", cut or "the row boundary"))))
            continue
        # 994p p-2 / 994t F4: base_date is not necessarily the sigma history boundary. Check
        # the source's last positive close against the effective row boundary (as_of, else base_date).
        boundary = cut or _bd
        if ckey not in sig_dates:
            sig_dates[ckey] = sigma_last_input_date(sdir, ens)
        _ld, _why = sig_dates[ckey]
        if _ld is None:
            excluded.append(dict(who, reason="v2/naive sigma history unverified: %s" % _why))
            continue
        if boundary and _is_real_date(boundary) and _ld and _ld > boundary:
            excluded.append(dict(who, reason=(
                "v2/naive sigma history not known at boundary: its source ends %s, later than boundary %s"
                % (_ld, boundary))))
            continue
        # 994b item 2: the registered naive baseline of the existing scorers (backtest_score
        # naive-range): centre 0, half = V2_NAIVE_K x sigma60 x sqrt(V2_SESSIONS[day]) x 100,
        # no risk multiplier, sigma60 = sigma60_daily else sigma_daily (A._sigma60). It is the
        # same band the capture arm scores, not half of the published v2 band.
        s60 = A._sigma60(ens)
        if s60 is None or not s60 > 0:
            excluded.append(dict(who, reason="no usable naive sigma60 "
                                 "(sigma60_daily and sigma_daily missing "
                                 "or not positive)"))
            continue
        # 994g: the capture scorer rounds both naive endpoints to two decimals
        # (backtest_score._horizon_block) and build_rows takes half the rounded width;
        # the same rule here, so both paths score one naive band.
        half_pct = (ens_mod.V2_NAIVE_K * s60
                    * math.sqrt(ens_mod.V2_SESSIONS[HORIZON]) * 100)
        naive_half = (round(half_pct, 2) - round(-half_pct, 2)) / 2.0
        if lo > hi:
            # 994u F04: an inverted published interval is excluded, not scored (one row is never both)
            excluded.append(dict(who, reason="published interval inverted (lo > hi); row excluded, not scored"))
            continue
        _risk = ens.get("risk")
        if isinstance(_risk, dict) and "level" in _risk and _risk["level"] is not None \
                and not isinstance(_risk["level"], str):
            # 994x F5: a non-string level (e.g. a list: unhashable) is one corrupt ensemble; the row is
            # excluded with its identity, the load goes on
            excluded.append(dict(who, reason="sweep ensemble.json risk.level is not a string: %s" % sweep))
            continue
        row_asof = r.get("as_of")
        cutoff_key = str(row_asof)[:10] if _is_real_date(str(row_asof)[:10]) else boundary
        rows.append({
            "cell": None, "ticker": r["ticker"], "as_of": row_asof, "cluster_key": cutoff_key,
            "horizon": HORIZON, "real": real,
            "naive_half": naive_half,
            "mult": _risk_mult(ens),
            "v2_sigma": A._sigma60(ens), "sig": sig,
            "sweep": sweep, "pub_lo": lo, "pub_hi": hi})
    if skipped:
        gaps.append("ledger: %d day rows skipped (not matured)" % skipped)
    if malformed:
        gaps.append("ledger: %d forecasts_detail entries skipped (not an object)" % malformed)
    return rows, excluded, gaps, other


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
            # 994c item 3: a capture whose realised move is missing or non-finite (close "NaN"
            # gives a NaN move) would pair into NaN interval scores and non-standard JSON
            reason = "missing or non-finite realised move"
        elif not r.get("v2_sigma"):
            reason = "no usable v2 sigma"
        elif not se:
            reason = "no usable ewma94 sigma (fewer than 25 returns)"
        if reason:
            # 994z F3: the scoring-stage exclusion keeps the row's sweep, as the loader's records do
            excluded.append({"ticker": r["ticker"], "as_of": _json_asof(r["as_of"]),
                             "sweep": _json_id(r.get("sweep")), "cell": r.get("cell"), "reason": reason})
            continue
        ch = R.half_pct(se, HORIZON, k, r["mult"])
        v2 = R.half_pct(r["v2_sigma"], HORIZON, k, r["mult"])
        # 995f (ported on the 994 merge-forward): the interval scores are computed BEFORE the pair is appended;
        # a finite realised move such as 1e308 can overflow every Winkler score to infinity (RangeSkill would be
        # inf/inf = NaN and reach the JSON), so a non-finite score excludes the row with a reason.
        try:
            sc = (R.row_is(r, r["naive_half"]), R.row_is(r, v2), R.row_is(r, ch))
        except (OverflowError, ValueError):
            sc = (float("nan"),)
        if len(sc) != 3 or not all(math.isfinite(x) for x in sc):
            excluded.append({"ticker": r["ticker"], "as_of": _json_asof(r["as_of"]),
                             "sweep": _json_id(r.get("sweep")), "cell": r.get("cell"),
                             "reason": "non-finite interval score"})
            continue
        pairs.append({"ticker": r["ticker"], "as_of": r["as_of"],
                      "horizon": HORIZON,
                      "is_naive": sc[0], "is_v2": sc[1], "is_ch": sc[2],
                      "in_naive": abs(r["real"]) <= r["naive_half"],
                      "in_v2": abs(r["real"]) <= v2,
                      "in_ch": abs(r["real"]) <= ch,
                      "cluster_key": r.get("cluster_key", r["as_of"])})
        if r.get("pub_lo") is not None and r.get("pub_hi") is not None and r["pub_lo"] <= r["pub_hi"]:
            # 168d (c): the published band exactly (centre and width), as a
            # reference column only; not a challenger or a keep-rule input.
            # 994v F5: the reference score is validated before it joins the published aggregation; an
            # overflowing one (bounds +-1e308) is reported and left out of the published column only, the
            # primary pair stays scored.
            try:
                is_pub = R.bs.winkler_is(r["real"], r["pub_lo"], r["pub_hi"])
            except (OverflowError, ValueError):
                is_pub = float("nan")
            if isinstance(is_pub, (int, float)) and math.isfinite(is_pub):
                pairs[-1]["is_pub"] = is_pub
                pairs[-1]["in_pub"] = r["pub_lo"] <= r["real"] <= r["pub_hi"]
            else:
                excluded.append({"ticker": r["ticker"], "as_of": _json_asof(r["as_of"]),
                                 "sweep": _json_id(r.get("sweep")), "cell": r.get("cell"),
                                 "reason": "non-finite published reference score: left out of the published "
                                           "column only (the primary pair is still scored)"})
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
            "clusters": len({p.get("cluster_key", p["as_of"]) for p in pairs}),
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
        # 994z F3: the sweep a ledger row came from is printed with its identity when the record has one
        L.append("  excluded row: %s %s (cell %s%s): %s"
                 % (e["ticker"], e["as_of"], e["cell"],
                    ", sweep %s" % e["sweep"] if e.get("sweep") else "", e["reason"]))
    if res is None:
        if counts_only:   # 994b item 3: suppression is reported apart from the threshold
            L.append("STATISTICS: not printed, --counts-only")
            if c["clusters"] < MIN_CLUSTERS:
                L.append("  (also %d cutoff clusters < %d)"
                         % (c["clusters"], MIN_CLUSTERS))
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


def _merge_dropped(cap_excl, dropped):
    """995k k-2 on the 994 merge-forward: day rows build_rows(dropped=) lists (pending, invalid, dividend gap) join
    the 994e excluded list. Where 994e already lists the same cell/ticker/as_of/horizon (dividend_gap, invalid) its
    entry is kept (994 side wording) and the dropped duplicate is not added, so no row is counted twice."""
    have = {(e.get("cell"), e.get("ticker"), e.get("as_of"), e.get("horizon")) for e in cap_excl}
    extra = [d for d in dropped if d.get("horizon") == HORIZON
             and (d.get("cell"), d.get("ticker"), d.get("as_of"), d.get("horizon")) not in have]
    return extra + list(cap_excl)


def _cap_pre_excl(cap_excl, sweep_of=None):
    """994e/994i i-4 (shared by the cells path and the ported 995 sweep path): the excluded day rows from
    build_rows(excluded=...), one per capture/day; whole-capture ("all") records of one capture are combined
    into one entry that keeps every reason in order, joined by "; "."""
    pre_excl, merged = [], {}
    for e in cap_excl:
        if e["horizon"] not in (HORIZON, "all"):
            continue
        ent = {"ticker": e["ticker"], "as_of": e["as_of"], "cell": e["cell"], "reason": e["reason"]}
        sw = e.get("sweep") or (sweep_of(e) if sweep_of else None)
        if sw:
            ent["sweep"] = sw      # 994ab F6: keep the source sweep in the exclusion record
        if e["horizon"] == "all":
            k_ = (e["cell"], e["ticker"], e["as_of"])
            if k_ in merged:
                merged[k_]["reason"] += "; " + e["reason"]
                continue
            merged[k_] = ent
        pre_excl.append(ent)
    return pre_excl


def run(captures, source, min_cell, max_cell, descriptive, reps, seed,
        ledger=None, archive=None, counts_only=False):
    pre_excl = []
    if source == "ledger" and ledger:
        rows, pre_excl, gaps, other0 = load_ledger_rows(ledger, archive,
                                                        None if descriptive else SCREEN_END)
        kept, excl = [], []
        allc = 0
    elif source == "ledger":
        # 995i/995o (ported on the 994 merge-forward): the forward-ledger sweep layout read from --captures.
        # Dropped rows are listed through build_rows(excluded=...) exactly like the cells path (994e), so both
        # paths agree on what was dropped.
        other0 = 0
        sweeps, excl = select_ledger_sweeps(captures, None if descriptive else SCREEN_END)
        tmp = tempfile.mkdtemp(prefix="ledger-sweeps-")
        try:
            stage_fail = []
            staged_info = {}
            kept = stage_ledger(sweeps, tmp, stage_fail, staged_info)
            excl = excl + stage_fail
            allc = len(kept) + len(excl)
            cap_excl = []
            dropped = []
            # 994ab F5: staged sweeps are named <tmp>/<manifest cutoff>/<TICKER>, but the row as_of is the
            # producer's (ensemble date, else digest date, else sweep date). The sigma history is cut at that
            # row as_of, exactly as load_ledger_rows does, not at the manifest cutoff or the base_date.
            rows, gaps = R.build_rows(kept, kept, excluded=cap_excl, dropped=dropped,
                                      sigma_cut=lambda cap: (staged_info.get(cap, (None, ""))[1]
                                                             if _is_real_date(staged_info.get(cap, (None, ""))[1])
                                                             else os.path.basename(os.path.dirname(cap))))
            cap_excl = _merge_dropped(cap_excl, dropped)
            sweep_by = {(os.path.basename(c).upper(), ao): sp for c, (sp, ao) in staged_info.items()}
            pre_excl = _cap_pre_excl(cap_excl, lambda e: sweep_by.get(
                (str(e.get("ticker") or "").upper(), str(e.get("as_of") or "")[:10])))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        kept, excl = select_captures(captures, min_cell, max_cell,
                                       None if descriptive else SCREEN_END)
        allc = len(kept) + len(excl)
        cap_excl = []
        dropped = []
        rows, gaps = R.build_rows(kept, kept, excluded=cap_excl, dropped=dropped)
        cap_excl = _merge_dropped(cap_excl, dropped)
        pre_excl = _cap_pre_excl(cap_excl)
        other0 = 0
    pairs, excluded, other = score_rows(rows)
    excluded = pre_excl + excluded
    other += other0
    c = counts(pairs)
    res = cond = None
    if (pairs and not counts_only
            and (descriptive or c["clusters"] >= MIN_CLUSTERS)):
        res = R.evaluate(pairs, reps, seed)[HORIZON]
        res["naive_coverage"] = sum(p["in_naive"] for p in pairs) / len(pairs)
        res["published"] = published_column(pairs)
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
    s.add_argument("--captures", nargs="+", default=[])
    s.add_argument("--ledger", default=None,
                   help="ledger.json (with --source ledger)")
    s.add_argument("--archive", default=None,
                   help="archive checkout holding the ledger rows' sweeps")
    s.add_argument("--counts-only", action="store_true",
                   help="print counts and exclusions, no statistics")
    s.add_argument("--source", choices=("cells", "ledger"), default="cells")
    s.add_argument("--min-cell", type=int, default=None)
    s.add_argument("--max-cell", type=int, default=None)
    s.add_argument("--descriptive", action="store_true")
    s.add_argument("--reps", type=int, default=A.DEFAULT_REPS)
    s.add_argument("--seed", type=int, default=A.DEFAULT_SEED)
    s.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if a.min_cell is None:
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
        # 994u F02: with --source cells the ledger is never opened, so the flags would be silently ignored
        print("refusing: --ledger/--archive need --source ledger")
        return 2
    if a.source == "ledger" and a.ledger and not a.archive:
        print("refusing: --ledger needs --archive")
        return 2
    if a.source == "ledger" and a.archive and not a.ledger:
        # 995w R245-05: symmetric to the check above; without --ledger the archive would be silently ignored
        print("refusing: --archive needs --ledger")
        return 2
    if not (a.source == "ledger" and a.ledger) and not a.captures:
        print("refusing: --captures required")
        return 2
    c, excluded, other, res, cond, info = run(
        a.captures, a.source, a.min_cell, a.max_cell, a.descriptive,
        a.reps, a.seed, a.ledger, a.archive, a.counts_only)
    print(render(a.source, a.descriptive, info, c, excluded, other, res,
                 cond, counts_only=a.counts_only))
    if a.json:
        # 994ab F7: serialise first (allow_nan=False: a non-finite value is a bug, never a silently invalid
        # file), then write a temp file in the same directory and rename, so a failure never truncates the
        # previous report.
        payload = json.dumps({"source": a.source, "descriptive": a.descriptive,
                              "counts": c, "excluded_rows": excluded,
                              "excluded_captures": info["excluded"],
                              "gaps": info["gaps"], "stats": res,
                              "conditions": cond}, indent=1, allow_nan=False)
        tmp_json = "%s.tmp-%d" % (a.json, os.getpid())
        try:
            with open(tmp_json, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_json, a.json)
        finally:
            if os.path.lexists(tmp_json):
                os.remove(tmp_json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
