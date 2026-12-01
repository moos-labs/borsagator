#!/usr/bin/env python3
"""Forward-path RangeSkill for the Decision 4 frozen challenger trial
(INS-SCI-FORWARD 10c; docs/parkinson_month_challenger_prereg.md
sections 4, 5, 6).

Offline, read-only. Reads the forward ledger (ledger.json,
forecasts_detail) and a checkout of the `archive` branch. Writes
nothing to the ledger, the archive or the queue.

Month horizon only. Per matured month row issued AFTER the
registration date (2026-12-01):

- naive: the registered genuinely naive band, as in
  benchmarks/replay_band_candidates.py (zero centre,
  half = 1.2816 x close-to-close sigma60 x sqrt(21), RISK_MULT 1.0),
  computed from the issuing sweep's own bars.
- P (primary candidate): symmetric Parkinson-60 band, centre 0,
  half = V2 month k (1.20) x sigma_park60 x sqrt(21) x RISK_MULT of
  the sweep's own risk level. P is NOT a shipped forecast
  (ensemble.py stays frozen); it is derived offline from the sweep's
  own pre-cutoff bars, reusing replay_band_candidates by import.
- shipped: the band the ensemble actually published for the row
  (range_low_pct / range_high_pct). Reported separately, never
  pooled, never gating. It may carry the band calibration layer.

Winkler = bs.winkler_is (default alpha). RangeSkill =
1 - mean IS(arm) / mean IS(naive). Cutoff-clustered bootstrap, 5000
reps, seed 20261125, clusters are cutoff dates. Below 10 clusters the
output is counts and exclusion reasons only: no coverage, skill, CI
and no verdict word.

Usage:
  python3 scripts/score_forward_rangeskill.py LEDGER_JSON ARCHIVE_ROOT
"""
import json
import math
import os
import random
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import backtest_score as bs  # noqa: E402
import ensemble as ens_mod  # noqa: E402
import replay_band_candidates as R  # noqa: E402

REG_DATE = "2026-12-01"          # rows with as_of > REG_DATE count
HORIZON = "month"
SEED = 20261125
REPS = 5000
MIN_CLUSTERS = 10
COV_BAND = (0.75, 0.85)
NAIVE_K = 1.2816
ARMS = ("p", "shipped")


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) \
        and math.isfinite(x) else None


def _score_row(r, archive_root, reg_date):
    """(pair, None) or (None, reason) for one month row. Every
    failure to score is a reason, never an exception."""
    as_of = str(r.get("as_of") or "")[:10]
    if as_of <= reg_date:
        return None, ("as_of %s not after registration %s (counting rule)"
                      % (as_of, reg_date))
    if r.get("status") != "matured":
        return None, "not matured (status %s)" % r.get("status")
    if r.get("dividend_gap"):
        return None, "dividend_gap"
    real = _num(r.get("realized_move_pct"))
    if real is None:
        return None, "no realized_move_pct"
    sweep = r.get("sweep")
    if not sweep:
        return None, "row carries no sweep dir"
    sdir = os.path.join(archive_root, sweep)
    ens = _load_json(os.path.join(sdir, "ensemble.json"))
    bdate = bs.ensemble_base_date(ens)
    if bdate is None:
        return None, "ensemble.json missing or no valid base_date"
    # The information set: bars read as of the earlier of the row's
    # as_of and the ensemble base_date. It is also the cluster key, so
    # a late sweep over the same bars stays in one cluster.
    cut = as_of if as_of < bdate else bdate
    try:
        sig = R.sigmas(R.read_ohlc(sdir, cut))
    except (ValueError, OverflowError, ZeroDivisionError) as e:
        return None, "bars unusable (%s)" % type(e).__name__
    s60, park = sig.get("s60"), sig.get("park60")
    # Zero sigma is a legitimate flat history (zero-width band, scored),
    # not a missing one: test None, never falsiness.
    if s60 is None:
        return None, "no usable pre-cutoff close history for sigma60"
    if park is None:
        return None, "fewer than 60 usable OHLC bars for Parkinson-60"
    level = ((ens or {}).get("risk") or {}).get("level")
    mult = ens_mod.RISK_MULT.get(level, 1.0)
    naive_half = R.half_pct(s60, HORIZON, NAIVE_K, 1.0)
    p_half = R.half_pct(park, HORIZON, ens_mod.V2_BAND_K[HORIZON], mult)
    lo, hi = _num(r.get("range_low_pct")), _num(r.get("range_high_pct"))
    pair = {
        "ticker": r["ticker"], "as_of": as_of, "horizon": HORIZON,
        "sweep": sweep, "cut": cut, "cluster_key": cut, "real": real,
        "is_naive": bs.winkler_is(real, -naive_half, naive_half),
        "is_p": bs.winkler_is(real, -p_half, p_half),
        "in_p": abs(real) <= p_half,
        "is_shipped": None, "in_shipped": None,
        "calibrated": bool((r.get("band_calibration") or {})
                           .get("applied")),
    }
    if lo is not None and hi is not None:
        pair["is_shipped"] = bs.winkler_is(real, lo, hi)
        pair["in_shipped"] = lo <= real <= hi
    return pair, None


def build_pairs(rows, archive_root, reg_date=REG_DATE):
    """(pairs, excluded, counts). One pair per scoreable month row."""
    pairs, excluded, seen = [], [], []
    for r in rows:
        if r.get("horizon") != HORIZON:
            continue
        seen.append(r)
        try:
            pair, why = _score_row(r, archive_root, reg_date)
        except Exception as e:      # exclude with a reason, never crash
            pair, why = None, "unscoreable (%s: %s)" % (type(e).__name__, e)
        if pair is None:
            excluded.append({"ticker": r.get("ticker"),
                             "as_of": r.get("as_of"),
                             "sweep": r.get("sweep"), "reason": why})
        else:
            pairs.append(pair)
    counts = {"month_rows_seen": len(seen),
              "captures_seen": len({r.get("sweep") for r in seen
                                    if r.get("sweep")}),
              "captures": len({p["sweep"] for p in pairs}),
              "scored": len(pairs), "excluded": len(excluded),
              "clusters": len({p["cluster_key"] for p in pairs}),
              "tickers": len({p["ticker"] for p in pairs})}
    return pairs, excluded, counts


def range_skill(pairs, arm):
    use = [p for p in pairs if p.get("is_" + arm) is not None]
    if not use:
        return None
    n = sum(p["is_naive"] for p in use)
    m = sum(p["is_" + arm] for p in use)
    if not math.isfinite(n) or n <= 0:
        return None
    s = 1.0 - m / n
    return s if math.isfinite(s) else None


def coverage(pairs, arm):
    use = [p for p in pairs if p.get("in_" + arm) is not None]
    return sum(p["in_" + arm] for p in use) / len(use) if use else None


def boot(pairs, arm, reps=REPS, seed=SEED):
    """Cutoff-clustered bootstrap: resample cutoff dates, rows of a
    date carried together. Returns (skill draws, coverage draws)."""
    use = [p for p in pairs if p.get("is_" + arm) is not None]
    groups = {}
    for p in use:
        groups.setdefault(p["cluster_key"], []).append(p)
    keys = sorted(groups)
    rng = random.Random(seed)
    skill, cov = [], []
    for _ in range(reps if keys else 0):
        draw = []
        for _ in keys:
            draw.extend(groups[rng.choice(keys)])
        c = coverage(draw, arm)
        if c is not None:
            cov.append(c)
        s = range_skill(draw, arm)
        if s is not None:
            skill.append(s)
    return skill, cov


def pct_ci(draws, level=0.95):
    if not draws:
        return None, None
    d = sorted(draws)
    a = (1 - level) / 2
    return d[int(a * len(d))], d[min(len(d) - 1, int((1 - a) * len(d)))]


def cov_ci_overlaps(ci):
    lo, hi = ci
    return lo is not None and hi is not None and lo <= COV_BAND[1] \
        and hi >= COV_BAND[0]


def arm_clusters(pairs, arm):
    return len({p["cluster_key"] for p in pairs
                if p.get("is_" + arm) is not None})


def gate_p(arm):
    """Prereg section 4 on a gated P result: skill CI lower bound > 0
    AND coverage CI overlaps [0.75, 0.85] AND >= 10 clusters.
    Returns (passed, reasons)."""
    bad = []
    if arm["clusters"] < MIN_CLUSTERS:
        bad.append("fewer than %d clusters" % MIN_CLUSTERS)
    lo = arm["skill_ci"][0]
    if lo is None or not lo > 0:
        bad.append("RangeSkill CI lower bound %s is not > 0"
                   % ("n/a" if lo is None else "%.3f" % lo))
    if not cov_ci_overlaps(arm["cov_ci"]):
        bad.append("coverage CI [%s, %s] does not overlap [%.2f, %.2f]"
                   % (tuple("n/a" if v is None else "%.3f" % v
                            for v in arm["cov_ci"]) + COV_BAND))
    return (not bad), bad


def evaluate(pairs, reps=REPS, seed=SEED):
    """Each arm is gated on its OWN usable-cluster count; an arm under
    the bar reports counts only. The adoption gate is computed for P
    only; the shipped arm never gates."""
    res = {"clusters": len({p["cluster_key"] for p in pairs}),
           "arms": {}, "gate_p": None}
    for arm in ARMS:
        usable = [p for p in pairs if p.get("is_" + arm) is not None]
        a = {"n": len(usable), "clusters": arm_clusters(pairs, arm),
             "gated": arm_clusters(pairs, arm) >= MIN_CLUSTERS}
        if a["gated"]:
            sk, cv = boot(pairs, arm, reps, seed)
            a.update(coverage=coverage(pairs, arm),
                     range_skill=range_skill(pairs, arm),
                     skill_ci=list(pct_ci(sk)), cov_ci=list(pct_ci(cv)))
        res["arms"][arm] = a
    res["gated"] = res["arms"]["p"]["gated"]
    if res["gated"]:
        ok, why = gate_p(res["arms"]["p"])
        res["gate_p"] = {"passed": ok, "reasons": why}
    return res


def render(counts, excluded, res, pending=None):
    f = lambda v: "n/a" if v is None else "%.3f" % v
    L = ["FORWARD-PATH RangeSkill, month horizon (separate from the grid, "
         "never pooled)",
         "captures: %d scored of %d seen  rows: month rows seen %d, scored "
         "%d, excluded %d" % (counts["captures"], counts["captures_seen"],
                              counts["month_rows_seen"], counts["scored"],
                              counts["excluded"]),
         "cutoff clusters: %d  tickers: %d  (registration %s; each arm "
         "needs >= %d of its own clusters)"
         % (counts["clusters"], counts["tickers"], REG_DATE, MIN_CLUSTERS)]
    if pending is not None:
        L.append("pending (issued after registration, not matured): %d"
                 % pending)
    L.append("excluded rows:")
    for e in excluded or []:
        L.append("  %s %s %s: %s" % (e.get("ticker"), e.get("as_of"),
                                     e.get("sweep"), e["reason"]))
    if not excluded:
        L.append("  none")
    names = {"p": "P (primary, derived offline from each sweep's own bars)",
             "shipped": "shipped band (calibration layer may apply; "
                        "reported only, never gating)"}
    for arm in ARMS:
        a = res["arms"][arm]
        if not a["gated"]:
            L.append("%s: n %d, %d cluster(s), below %d: counts only, no "
                     "coverage, skill or CI printed."
                     % (names[arm], a["n"], a["clusters"], MIN_CLUSTERS))
            continue
        L.append("%s: n %d clusters %d coverage %s CI [%s, %s] RangeSkill "
                 "%s CI [%s, %s]" % (names[arm], a["n"], a["clusters"],
                                     f(a["coverage"]), f(a["cov_ci"][0]),
                                     f(a["cov_ci"][1]), f(a["range_skill"]),
                                     f(a["skill_ci"][0]),
                                     f(a["skill_ci"][1])))
    g = res.get("gate_p")
    if g is not None:
        L.append("ADOPTION GATE (P, month, forward path; prereg section 4): "
                 + ("PASS" if g["passed"] else "FAIL: " + "; ".join(
                     g["reasons"])))
        L.append("target +0.10 month RangeSkill is reported beside the "
                 "gate, not folded into it.")
    return "\n".join(L) + "\n"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(__doc__)
        return 2
    led = _load_json(argv[0])
    if not isinstance(led, dict):
        print("cannot read ledger %s" % argv[0])
        return 1
    rows = led.get("forecasts_detail") or []
    pairs, excluded, counts = build_pairs(rows, argv[1])
    pending = sum(1 for r in rows if r.get("horizon") == HORIZON
                  and str(r.get("as_of") or "")[:10] > REG_DATE
                  and r.get("status") == "pending")
    res = evaluate(pairs)
    sys.stdout.write(render(counts, excluded, res, pending))
    return 0


if __name__ == "__main__":
    sys.exit(main())
