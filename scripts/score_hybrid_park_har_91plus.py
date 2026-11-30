#!/usr/bin/env python3
"""Hybrid Parkinson-log-HAR width on cells 91-102 (INS-IMPROVE-183). Stdlib only.
Descriptive: counts first, no verdict word, no keep rule (2 cutoff clusters are
under the 10-cluster bar).

Reading of the dispatch (mine, stated for review): the log-HAR of #769
(benchmarks/replay_log_har.py) already fits on Parkinson range variance, so it
is reused unchanged (Parkinson rv, lags 1/5/22, floor 5%, 120-obs minimum, Duan
smearing, refit per capture on that capture's own pre-cutoff bars only). The
one change is the k table: frozen v2's ensemble.V2_BAND_K per horizon, not the
k fitted on cells 1-47 in frozen_log_har_r6.json. No k is fitted or refitted
here and nothing is fitted on cells 91-102.
  half = V2_BAND_K[h] x sigma_har_h x sqrt(sessions_h) x RISK_MULT (R.half_pct),
centre 0, scored with the same Winkler scoring against frozen v2 (v2_sigma of the
capture, as in 179-182) on the 179 row set (docs/qrf_score_91plus). A row with no
sigma_har (under 120 obs) is listed. Refuses reps other than 5000, a seed other
than 20261125, any cell outside 91-102.
"""
import argparse
import importlib.util
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import score_qrf_centre_91plus as S  # noqa: E402
import score_asymmetric_band_91plus as AS  # noqa: E402

R, A, bs, ens_mod = S.R, S.A, S.bs, S.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
ROWS_JSON = os.path.join(ROOT, "docs", "qrf_score_91plus", "score_cells_91_102.json")
_spec = importlib.util.spec_from_file_location(
    "lhar", os.path.join(ROOT, "benchmarks", "replay_log_har.py"))
L = importlib.util.module_from_spec(_spec)
sys.modules["lhar"] = L
_spec.loader.exec_module(L)


def _canon_date(s):
    """1006y F6: YYYY-MM-DD for a leading calendar date written as 2025-08-15, 20250815, 2025-W33-5,
    2025W335 or an ordinal 2025-227 (a time suffix is ignored); None when the text is not one."""
    import datetime as _dt
    import re
    s = str(s).strip()
    try:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?!\d)", s) or re.match(r"(\d{4})(\d{2})(\d{2})(?!\d)", s)
        if m:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        m = re.match(r"(\d{4})-?W(\d{2})-?([1-7])(?!\d)", s)
        if m:
            return _dt.date.fromisocalendar(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        m = re.match(r"(\d{4})-?(\d{3})(?!\d)", s)
        if m:
            return (_dt.date(int(m.group(1)), 1, 1) + _dt.timedelta(days=int(m.group(2)) - 1)).isoformat()
    except ValueError:
        return None
    return None


def valid_cutoff_caps(caps):
    """1006j j-3: (kept caps, exclusion lines). HAR enrichment trains on bars up to the capture's
    ensemble.base_date; an empty or invalid one would make R.read_ohlc accept every dated bar,
    post-cutoff bars included. A capture whose digest/ensemble.json is not an object or has no
    valid ISO base_date is excluded here, BEFORE build_rows and enrichment, and listed."""
    import datetime as _dt
    kept, ex = [], []
    for cap in caps:
        try:
            with open(os.path.join(cap, "digest", "ensemble.json"), encoding="utf-8") as fh:
                ens = json.load(fh)
        except (OSError, ValueError):
            ens = None
        bd = ens.get("base_date") if isinstance(ens, dict) else None
        if isinstance(bd, str):
            bd = bd.strip()     # 1006r 4735943575: strip BEFORE slicing and the canonical check
        ok = False
        if isinstance(bd, str) and len(bd) >= 10:
            try:
                # 1006k k-1: a canonical calendar date only. On Python 3.11+ fromisoformat also accepts
                # week dates ("2025-W33-5") and basic form ("20250815"); the prefix is forwarded
                # unchanged to a lexical comparison, so only YYYY-MM-DD round-trips.
                ok = _dt.date.fromisoformat(bd[:10]).isoformat() == bd[:10]
            except ValueError:
                pass
        late = False
        if ok:
            # 1006m m-5 / 1006n G3: the training boundary must not be later than the capture's scoring cutoff,
            # derived as backtest_score.score_capture derives its as_of: ensemble.date, else realised.json
            # cutoff (first 10 characters). base_date > cutoff would train on bars after the labelled
            # observation. An EARLIER base_date stays valid. With neither date readable there is no cutoff
            # to compare, and scoring's own identity checks decide (design choice mine).
            try:
                with open(os.path.join(cap, "realised.json"), encoding="utf-8") as fh:
                    rl = json.load(fh)
            except (OSError, ValueError):
                rl = None
            dd = str((ens.get("date") if isinstance(ens, dict) else None)
                     or (rl.get("cutoff") if isinstance(rl, dict) else None) or "").strip()
            if dd:
                # 1006y F6: the cutoff may be written in basic form (20250815) or as an ISO week date
                # (2025-W33-5); the old canonical round-trip test read those as "no cutoff" and skipped the
                # late check. Normalise to YYYY-MM-DD first; text that is not a date at all is not a cutoff.
                # 1006z F5: check the same ten characters scoring uses (score_capture's
                # as_of = str(ens.date or realised.cutoff)[:10]). Passing the whole string to _canon_date
                # made "2025-08-150" normalise to None, so the late check was skipped while scoring still
                # scored on its first ten characters.
                dd_n = _canon_date(dd[:10])
                if dd_n is not None:
                    dd = dd_n
                    late = bd[:10] > dd
        if late:
            ex.append("excluded capture %s: ensemble.base_date %s is after the scoring cutoff %s, HAR enrichment refused"
                      % (cap, bd[:10], dd[:10]))
        elif ok:
            kept.append(cap)
        else:
            ex.append("excluded capture %s: no valid ensemble.base_date cutoff, HAR enrichment refused" % cap)
    return kept, ex


def hybrid_pairs(rows, want):
    """(pairs, dropped lines). k is frozen v2's, per horizon."""
    pairs, dropped = [], []
    for r in rows:
        a, h = str(r["as_of"])[:10], r["horizon"]
        tag = "%s %s %s" % (r["ticker"], a, h)
        if (r["ticker"], a, h) not in want:
            dropped.append("outside the 179 row set: %s" % tag)
            continue
        if not r.get("v2_sigma"):
            dropped.append("excluded row %s: missing or zero v2_sigma" % tag)
            continue
        s = r.get(L.KEY)
        if not s:
            dropped.append("excluded row %s: log-HAR under %d obs" % (tag, L.MIN_OBS))
            continue
        half = R.half_pct(s, h, ens_mod.V2_BAND_K[h], r["mult"])
        v2h = R.half_pct(r["v2_sigma"], h, ens_mod.V2_BAND_K[h], r["mult"])
        pairs.append({"ticker": r["ticker"], "as_of": a, "horizon": h, "real": r["real"],
                      "half_har": half, "half_v2": v2h, "centre": 0.0,
                      "is_naive": R.row_is(r, r["naive_half"]),
                      "is_v2": R.row_is(r, v2h), "in_v2": abs(r["real"]) <= v2h,
                      "is_ch": R.row_is(r, half), "in_ch": abs(r["real"]) <= half})
    return pairs, dropped


_HAR_ROW = re.compile(r"^excluded row (\S+) (\S+) (\S+): log-HAR under \d+ obs$")
_HAR_GAP = re.compile(r"^(.+) (\S+): log-HAR under \d+ obs, row excluded$")


def dedupe_har_rows(dropped, gaps):
    """1006o o-12: build_rows reports a missing-HAR row once per (capture, horizon) and
    hybrid_pairs reports the same row again, so both lines reached the exclusion report. A row a
    capture-level gap already covers is not listed a second time: each missing-HAR row counts once."""
    covered = set()
    for g in gaps:
        m = _HAR_GAP.match(g)
        if not m:
            continue
        cap = m.group(1).rstrip("/")
        covered.add((os.path.basename(cap), os.path.basename(os.path.dirname(cap)), m.group(2)))
    out = []
    for d in dropped:
        m = _HAR_ROW.match(d)
        if m and (m.group(1), m.group(2), m.group(3)) in covered:
            continue
        out.append(d)
    return out


def mean_ratio(pairs, h):
    hp = [p for p in pairs if p["horizon"] == h]
    if not hp:
        return None
    return sum(p["half_har"] for p in hp) / sum(p["half_v2"] for p in hp)


def f3(v):
    return "n/a" if v is None else "%.3f" % v


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--min-cell", type=int, default=S.MIN_CELL)
    ap.add_argument("--max-cell", type=int, default=S.MAX_CELL)
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if not (S.MIN_CELL <= a.min_cell <= a.max_cell <= S.MAX_CELL):
        print("refusing: scoring covers cells %d-%d only" % (S.MIN_CELL, S.MAX_CELL))
        return 2
    if a.reps != REPS or a.seed != SEED:
        print("refusing: --reps %d and --seed %d are registered" % (REPS, SEED))
        return 2
    with open(ROWS_JSON, encoding="utf-8") as f:
        want = {(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(f)["rows"]}
    # 1006o caps_in: the call site returns to caps_in (the 05:11 decision), carrying the rejects
    # list main passes (1005v v-1), so an incomplete in-range capture is named.
    rejects = []
    caps = AS.caps_in(a.captures, a.min_cell, a.max_cell, rejects)
    caps_all = caps
    caps, no_cutoff = valid_cutoff_caps(caps)   # 1006j j-3: before any HAR enrichment
    rows, gaps = L.build_rows(caps, caps)
    pairs, dropped = hybrid_pairs(rows, want)
    dropped = dedupe_har_rows(no_cutoff + dropped, gaps)   # 1006o o-12: one line per missing-HAR row
    repairs, excl = AS.split_gaps(gaps)    # 1006d d-3: a rebuilt window is a repair, its rows are still scored
    ex = ["excluded: %s" % r for r in rejects] + ["excluded: %s" % g for g in excl] + dropped
    unscored = sorted(want - {(p["ticker"], p["as_of"], p["horizon"]) for p in pairs})
    print("COUNTS (printed before any statistic), cells %d-%d" % (a.min_cell, a.max_cell))
    print("captures=%d rows_built=%d rows_scored=%d of %d in the 179 set; exclusions=%d"
          % (len(caps_all), len(rows), len(pairs), len(want), len(ex)))
    for h in HORIZONS:
        hp = [p for p in pairs if p["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the keep rule's bar is 10 clusters)"
              % (h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp})))
    for u in unscored:
        print("not scored from the 179 set: %s %s %s" % u)
    print("REPAIRS (rows still scored, listed separately from exclusions): %d" % len(repairs))
    print("\n".join("repaired: %s" % g for g in repairs))
    print("EXCLUSIONS (every one listed, before any statistic)")
    print("\n".join(ex))
    res = S.evaluate(pairs, a.reps, a.seed)
    ratio = {h: mean_ratio(pairs, h) for h in HORIZONS}
    print("HYBRID Parkinson-log-HAR width, k = frozen v2 k %s, %d reps seed %d, "
          "cutoff-clustered bootstrap, DESCRIPTIVE ONLY"
          % (json.dumps(ens_mod.V2_BAND_K), a.reps, a.seed))
    for h in HORIZONS:
        c = res[h]
        print("%s: n=%d, %d cutoffs, %d tickers; mean HAR half / mean v2 half %s"
              % (h, c["n"], c["cutoffs"], c["tickers"], f3(ratio[h])))
        print("  arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
            f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
            f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
        print("  frozen v2: coverage %s RangeSkill %s" % (f3(c["cov_v2"]), f3(c["rs_v2"])))
        print("  arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
            f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"descriptive": True, "k": ens_mod.V2_BAND_K, "excluded": ex, "repairs": repairs,
                       "not_scored": [list(u) for u in unscored], "results": res,
                       "mean_half_ratio": ratio, "rows": pairs}, fh, indent=1, allow_nan=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
