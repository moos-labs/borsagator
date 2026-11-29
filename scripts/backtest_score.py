#!/usr/bin/env python3
"""Thin scorer for the #436 walk-forward backtest (design §6.2).

Reads staged captures (backtest/<cutoff>/<ticker>/, written by
scripts/backtest.py) and scores them with the ledger's own rule —
ledger.score_forecast() imported verbatim — so backtest numbers
are comparable in DEFINITION to the forward ledger while living in
a separate publication (backtest/backtest.json + backtest.md,
tool "walkforward-backtest"). The scorer NEVER reads the archive
branch, NEVER reads ledger/, and NEVER writes to ledger/:
the two series are never mixed (design §0).

Entrants (design §5.1 + §2.2), built from each capture's
ensemble.json + Kronos path with the benchmark_freeze.py
formulas (family-alone, kronos-alone, buy-and-hold — mirrored,
cross-checked by tests/test_backtest_436.py against the freeze
itself):
  2-family-ensemble, kronos-alone, family-technicals,
  buy-and-hold, index-baseline (flat 0% scored on the index's
  realised closes — EGX30 for EGX tickers, S&P 500 for US — a
  market-difficulty reference; benchmark_freeze.py does NOT freeze
  an index baseline, so the scorer builds this reference directly
  from the capture's index closes).
  - "naive-range" (#594): the centre-0 trailing-volatility range
    — 0 +/- 1.2816 x sigma60 x sqrt(ledger sessions). The gate
    baseline: an ensemble only beats it by having a better CENTRE,
    not a better width.
  - "tilt-technicals" (#594): the v2 shadow tilt — the ensemble's
    own tilt_centre_pct with the ensemble's own v2 band re-centred
    on the tilt (direction via bf.direction_of). Tests whether the
    capped technicals tilt has edge over the naive centre.

Scoring is by the ledger's session counts (day 1 / week 5 /
month 21, ledger.DEFAULT_SESSIONS), not the ensemble's Kronos
bars; the forecast's own session count is recorded per row as
sessions_forecast (design §1.1).

Stdlib only (plus the repo's own ledger/benchmark_freeze
modules). No network.
"""
import argparse
import csv
import datetime
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import ledger  # noqa: E402
import benchmark_freeze as bf  # noqa: E402
import ensemble as ens_mod  # noqa: E402

TOOL = "walkforward-backtest"
VERSION = 2
ENTRANTS = ("2-family-ensemble", "kronos-alone", "family-technicals",
            "buy-and-hold", "index-baseline", "naive-range",
            "tilt-technicals")

FLATTERY_WARNING = (
    "Kronos-small (NeoQuasar/Kronos-small) is a pretrained model "
    "whose training data is historical market data. Backtest scores "
    "are therefore an UPPER BOUND on live skill, not an estimate of "
    "it. The forward ledger (issue #79) remains the only basis for "
    "accuracy claims (decision D4 unchanged).")
EXCLUSION_STATEMENT = (
    "Out of scope for this backtest (design §5.2): sentiment/news "
    "(no complete historical headline archive exists), agent/LLM "
    "(training knowledge leaks the future), fundamentals (no "
    "verified point-in-time statement vintages), and validation / "
    "backtest-category tools (qlib, vectorbt, backtrader) which are "
    "not direction voters. Only price-forecast (Kronos) and "
    "technicals (pandas-ta voter + talib cross-check) are scored, "
    "separately and as a 2-family ensemble.")


def fnum(v):
    try:
        x = float(v)
    except Exception:
        return None
    return x if math.isfinite(x) else None


def ensemble_base_date(ens):
    """1005n n-2: the canonical ISO date (YYYY-MM-DD, parsed from the first 10 chars) of ens["base_date"], or None when the
    ensemble is not an object, the field is missing, empty, not text or not an ISO date.
    Callers reject such a capture: reading OHLC with no usable base_date would keep every
    bar, including bars after the as-of date."""
    if not isinstance(ens, dict):
        return None
    v = ens.get("base_date")
    if not isinstance(v, str):
        return None
    try:
        # 1005o o-1: return the PARSED date in canonical YYYY-MM-DD. A compact "20250815" parses
        # (Python 3.11+) but as raw text sorts after every ISO date, which would keep post-cutoff bars.
        return datetime.date.fromisoformat(v.strip()[:10]).isoformat()
    except ValueError:
        return None
def _finite_only(o):
    """958t F1: non-finite floats are written as null, never as the
    nonstandard NaN/Infinity JSON literals. Finite values are unchanged."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite_only(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite_only(v) for v in o]
    return o


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def read_kronos_path(path):
    """Kronos forecast path from an explicit CSV path — the same
    DictReader logic as benchmark_freeze.read_kronos_csv, but the
    freeze reads the module-level KRONOS_CSV (cwd-bound); the
    scorer reads the capture's file. Returns (path_list,
    first_row_date) or (None, None)."""
    if not os.path.exists(path):
        return None, None
    try:
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception:
        return None, None
    out, first_date = [], None
    for row in rows:
        c = fnum(row.get("close"))
        if not c:
            continue
        if first_date is None:
            raw = str(row.get("date") or "")[:10]
            import re
            first_date = raw if re.match(r"^\d{4}-\d{2}-\d{2}$", raw) \
                else None
        h, l = fnum(row.get("high")), fnum(row.get("low"))
        out.append((c, h or c, l or c))
    return (out, first_date) if out else (None, None)


def _horizon_block(direction, expected_pct, low_pct, high_pct,
                   confidence, net_score, families, ens_h,
                   sessions_forecast):
    block = {"direction": direction,
             "expected_move_pct": round(expected_pct, 2)
             if expected_pct is not None else None,
             "range_low_pct": round(low_pct, 2)
             if low_pct is not None else None,
             "range_high_pct": round(high_pct, 2)
             if high_pct is not None else None,
             "confidence": confidence, "net_score": net_score,
             "families": families,
             "trading_sessions": (ens_h or {}).get("trading_sessions"),
             "sessions_forecast": sessions_forecast,
             "horizon_short": bool((ens_h or {}).get("horizon_short"))}
    if isinstance((ens_h or {}).get("corporate_action"), dict):
        block["corporate_action"] = (ens_h or {}).get("corporate_action")
    return block


def build_entrants(ens, kronos_path, kronos_first_date):
    """Entrant horizon blocks for one capture. Formulas mirror
    benchmark_freeze.freeze_family_alone / freeze_kronos_alone /
    freeze_buy_and_hold exactly (same combine, same risk mult,
    same conf formula); the ensemble entrant is the ensemble's
    own horizons verbatim. Returns {entrant: {horizon: block}}."""
    base = fnum(ens.get("base_price"))
    sigma = fnum(ens.get("sigma_daily")) or 0.0
    density = fnum(ens.get("sessions_per_calendar_day")) or (5 / 7)
    risk = ens.get("risk") or {}
    conf_cap = risk.get("conf_cap")
    if conf_cap is None:
        conf_cap = 0.6
    risk_mult = bf.RISK_MULT.get(risk.get("level"), 1.0)
    kronos, kronos_rescale = bf.rescale_kronos(kronos_path, ens)
    scores = ens.get("family_scores") or {}
    out = {}

    # 2-family ensemble: the ensemble's own horizons, verbatim.
    out["2-family-ensemble"] = {}
    # #689: skipped horizons recorded here as (entrant, horizon,
    # reason) and drained into the capture's gaps by score_capture,
    # so a skip is never silent.
    build_entrants.range_gaps = []
    for h in ledger.HORIZONS:
        hb = (ens.get("horizons") or {}).get(h)
        if not isinstance(hb, dict):
            continue
        # #689: the range fields go through fnum() — a NaN or a
        # non-numeric string becomes None (the row then carries no
        # range and no interval score) instead of crashing round()
        # here or poisoning the Winkler score downstream. An
        # inverted range skips the horizon with an explicit gap.
        rlo, rhi = (fnum(hb.get("range_low_pct")),
                    fnum(hb.get("range_high_pct")))
        if rlo is not None and rhi is not None and rhi < rlo:
            build_entrants.range_gaps.append((
                "2-family-ensemble", h,
                "inverted range (high %.2f < low %.2f) — horizon "
                "skipped (#689)" % (rhi, rlo)))
            continue
        out["2-family-ensemble"][h] = _horizon_block(
            hb.get("direction"), hb.get("expected_move_pct"),
            rlo, rhi,
            hb.get("confidence"), hb.get("net_score"),
            {k: fnum(v) for k, v in (hb.get("families") or {}).items()
             if fnum(v) is not None},
            hb, hb.get("trading_sessions"))

    # Kronos-alone: mirror freeze_kronos_alone — kronos_at row
    # rule, expected from the row close vs the base, range from
    # the row's own high/low.
    out["kronos-alone"] = {}
    if kronos and base:
        for h, sessions in bf.HORIZONS.items():
            hb = (ens.get("horizons") or {}).get(h)
            if not isinstance(hb, dict):
                continue
            bar = sessions
            ka = bf.kronos_at(kronos, base, bar)
            if ka is None:
                continue
            h_eff = hb.get("trading_sessions")
            if not isinstance(h_eff, int) or h_eff <= 0:
                h_eff = sessions
            vol_h = sigma * math.sqrt(h_eff)
            price_score = (max(-1.0, min(1.0, ka["move"] / (2.0 * vol_h)))
                           if vol_h > 0 else 0.0)
            i = min(bar, len(kronos)) - 1
            _c, _h, _l = kronos[i]
            klo, khi = (_l / base - 1) * 100, (_h / base - 1) * 100
            # #689: a Kronos row with high < low is bad data — skip
            # the horizon with an explicit gap instead of scoring a
            # negative-width interval.
            if khi < klo:
                build_entrants.range_gaps.append((
                    "kronos-alone", h,
                    "inverted range from the Kronos row (high %.2f "
                    "< low %.2f) — horizon skipped (#689)"
                    % (khi, klo)))
                continue
            out["kronos-alone"][h] = _horizon_block(
                bf.direction_of(ka["move"]), ka["move"] * 100,
                klo, khi,
                None, round(price_score, 3),
                {"price-forecast": round(price_score, 3)},
                hb, hb.get("trading_sessions"))

    # Technicals-alone: mirror freeze_family_alone — the combine
    # re-run with the technicals weight 1, kmove zeroed, via the
    # extracted ensemble.expected_move() (design §5.3).
    out["family-technicals"] = {}
    tech = fnum(scores.get("technicals"))
    if tech is not None:
        for h, sessions in bf.HORIZONS.items():
            hb = (ens.get("horizons") or {}).get(h)
            if not isinstance(hb, dict):
                continue
            h_eff = hb.get("trading_sessions")
            if not isinstance(h_eff, int) or h_eff <= 0:
                h_eff = sessions
            vol_h = sigma * math.sqrt(h_eff)
            expected = ens_mod.expected_move(0.0, tech, vol_h)
            half = max(1.28 * vol_h, 0.0) * risk_mult * 1.0
            conf = min(conf_cap, .20 + .45 * 1.0 + .10 * (1 / 5))
            out["family-technicals"][h] = _horizon_block(
                bf.direction_of(expected), expected * 100,
                (expected - half) * 100, (expected + half) * 100,
                round(conf, 2), round(tech, 3),
                {"technicals": round(tech, 3)}, hb,
                hb.get("trading_sessions"))

    # Buy-and-hold: mirror freeze_buy_and_hold — flat 0% with a
    # pure ±1.28σ√h_eff range.
    out["buy-and-hold"] = {}
    for h, sessions in bf.HORIZONS.items():
        hb = (ens.get("horizons") or {}).get(h)
        if not isinstance(hb, dict):
            continue
        h_eff = hb.get("trading_sessions")
        if not isinstance(h_eff, int) or h_eff <= 0:
            h_eff = sessions
        half_pct = 1.28 * sigma * math.sqrt(h_eff) * 100
        out["buy-and-hold"][h] = _horizon_block(
            "flat", 0.0, -half_pct, half_pct, None, None, {}, hb,
            hb.get("trading_sessions"))

    # Index baseline: flat 0%, no range (a market-difficulty
    # reference scored on the index's own realised closes — see
    # score_capture). No confidence, no families.
    out["index-baseline"] = {}
    for h, sessions in bf.HORIZONS.items():
        hb = (ens.get("horizons") or {}).get(h)
        if not isinstance(hb, dict):
            continue
        out["index-baseline"][h] = _horizon_block(
            "flat", 0.0, None, None, None, None, {}, hb,
            hb.get("trading_sessions"))

    # Naive-range (#594): the gate baseline — centre 0 with
    # half-width 1.2816 x sigma60 x sqrt(LEDGER sessions). No risk
    # multiplier and no confidence: it is the interval to beat,
    # not a forecaster. sigma60 comes from the ensemble's
    # sigma60_daily; an older capture without it falls back to
    # sigma_daily as a proxy and is flagged in the capture's gaps.
    sigma60 = fnum(ens.get("sigma60_daily"))
    if sigma60 is None:
        sigma60 = sigma
        score_capture_gap = True
    else:
        score_capture_gap = False
    out["naive-range"] = {}
    for h in ledger.HORIZONS:
        hb = (ens.get("horizons") or {}).get(h)
        if not isinstance(hb, dict):
            continue
        half_pct = (ens_mod.V2_NAIVE_K * sigma60
                    * math.sqrt(ens_mod.V2_SESSIONS[h]) * 100)
        out["naive-range"][h] = _horizon_block(
            "flat", 0.0, -half_pct, half_pct, None, None, {}, hb,
            hb.get("trading_sessions"))
    if score_capture_gap:
        build_entrants.naive_sigma60_gap = True
    # Tilt-technicals (#594): the v2 shadow tilt — the ensemble's
    # own tilt_centre_pct with the ensemble's own v2 band
    # re-centred on it. Tests whether the capped technicals tilt
    # has edge over the naive centre.
    out["tilt-technicals"] = {}
    for h in ledger.HORIZONS:
        hb = (ens.get("horizons") or {}).get(h)
        if not isinstance(hb, dict):
            continue
        tilt = fnum(hb.get("tilt_centre_pct"))
        if tilt is None:
            # #689: an explicit gap entry, not a silent skip.
            build_entrants.range_gaps.append((
                "tilt-technicals", h,
                "no usable tilt_centre_pct — horizon skipped (#689)"))
            continue
        # #689: fnum() the band reads — the old raw subtraction
        # crashed on a None field and let a NaN through into the
        # scored range (the "if half_pct is None" check below was
        # dead code: the subtraction raises before it).
        rlo, rhi = (fnum(hb.get("range_low_pct")),
                    fnum(hb.get("range_high_pct")))
        if rlo is None or rhi is None:
            build_entrants.range_gaps.append((
                "tilt-technicals", h,
                "ensemble range missing or non-finite (low %r, "
                "high %r) — horizon skipped (#689)"
                % (hb.get("range_low_pct"), hb.get("range_high_pct"))))
            continue
        if rhi < rlo:
            build_entrants.range_gaps.append((
                "tilt-technicals", h,
                "inverted ensemble range (high %.2f < low %.2f) — "
                "horizon skipped (#689)" % (rhi, rlo)))
            continue
        half_pct = (rhi - rlo) / 2
        out["tilt-technicals"][h] = _horizon_block(
            bf.direction_of(tilt / 100), tilt,
            tilt - half_pct, tilt + half_pct, None,
            hb.get("net_score"),
            {k: fnum(v) for k, v in (hb.get("families") or {}).items()
             if fnum(v) is not None},
            hb, hb.get("trading_sessions"))
    return out


def winkler_is(realised_pct, low_pct, high_pct, alpha=0.2):
    """Winkler interval score for one realised move against a
    central interval [low, high] (all in pp). alpha=0.2 = 80%
    interval (the #594 gate). Lower is better; a miss costs the
    interval width plus 2/alpha times the distance outside."""
    width = high_pct - low_pct
    if low_pct <= realised_pct <= high_pct:
        return width
    if realised_pct < low_pct:
        return width + (2 / alpha) * (low_pct - realised_pct)
    return width + (2 / alpha) * (realised_pct - high_pct)


def bootstrap_gap_ci(naive_scores, ens_scores, reps=2000, seed=20261125):
    """Paired-bootstrap 95% CI on the mean (naive IS − ensemble
    IS) — positive means the ensemble's interval beats the naive
    one. Deterministic (fixed seed). Returns (lo, hi) or
    (None, None) when there is nothing to resample."""
    import random
    if not naive_scores or len(naive_scores) != len(ens_scores):
        return None, None
    rng = random.Random(seed)
    n = len(naive_scores)
    gaps = [a - b for a, b in zip(naive_scores, ens_scores)]
    means = []
    for _ in range(reps):
        means.append(sum(rng.choice(gaps) for _ in range(n)) / n)
    means.sort()
    return (round(means[int(0.025 * reps)], 2),
            round(means[min(reps - 1, int(0.975 * reps))], 2))


def score_capture(capture_dir):
    """Score one capture dir. Returns (rows, gaps): rows are
    ledger-shaped forecast dicts after score_forecast(), gaps are
    strings for the report. A capture without realised.json is
    skipped with a gap, never scored on partial data."""
    rel = os.path.relpath(capture_dir)
    ens = load_json(os.path.join(capture_dir, "digest/ensemble.json"))
    realised = load_json(os.path.join(capture_dir, "realised.json"))
    man = load_json(os.path.join(capture_dir, "manifest.json"))
    gaps = []
    if not os.path.exists(os.path.join(capture_dir, "manifest.json")):
        gaps.append("%s: no manifest.json — incomplete capture, "
                    "skipped" % rel)
        return [], gaps
    if not isinstance(man, dict):
        gaps.append("%s: manifest.json unreadable — skipped" % rel)
        return [], gaps
    # The manifest labels its own cell: a manifest claiming a
    # different ticker/cutoff than the cell path is a moved or
    # copied capture, never scored as this cell's returns.
    path_ticker = os.path.basename(os.path.normpath(capture_dir))
    path_cutoff = os.path.basename(os.path.dirname(
        os.path.normpath(capture_dir)))
    if (str(man.get("ticker") or "").upper() != path_ticker.upper()
            or str(man.get("cutoff") or "")[:10] != path_cutoff):
        gaps.append("%s: manifest ticker/cutoff %r/%r != cell path "
                    "%s/%s — skipped"
                    % (rel, man.get("ticker"), man.get("cutoff"),
                       path_cutoff, path_ticker))
        return [], gaps
    if not isinstance(ens, dict) or not ens.get("base_price"):
        gaps.append("%s: no ensemble.json / no base — skipped" % rel)
        return [], gaps
    if ensemble_base_date(ens) is None:
        gaps.append("%s: ensemble.json has no valid base_date — skipped" % rel)
        return [], gaps
    if not isinstance(realised, dict):
        gaps.append("%s: no realised.json — not scored" % rel)
        return [], gaps
    ticker = ens.get("ticker")
    as_of = str(ens.get("date") or realised.get("cutoff") or "")[:10]
    # The realised file is labelled by its own ticker/cutoff — a
    # file staged under the wrong cell must never be scored as
    # this ticker's returns (an ETEL cell publishing a COMI file
    # would report COMI returns as ETEL's).
    rt, rc = realised.get("ticker"), realised.get("cutoff")
    if not rt or not rc:
        gaps.append("%s: realised.json has no ticker/cutoff — "
                    "identity cannot be validated, skipped" % rel)
        return [], gaps
    if str(rt).upper() != str(ticker or "").upper():
        gaps.append("%s: realised ticker %r != ensemble ticker %r — "
                    "skipped" % (rel, rt, ticker))
        return [], gaps
    if str(rc)[:10] != as_of:
        gaps.append("%s: realised cutoff %r != ensemble date %r — "
                    "skipped" % (rel, rc, as_of))
        return [], gaps
    if (str(man.get("ticker") or "").upper() != str(rt).upper()
            or str(man.get("cutoff") or "")[:10] != str(rc)[:10]):
        gaps.append("%s: manifest ticker/cutoff %r/%r != realised "
                    "%r/%r — skipped"
                    % (rel, man.get("ticker"), man.get("cutoff"),
                       rt, rc))
        return [], gaps
    base = fnum(ens.get("base_price"))
    kronos_path, kronos_first = read_kronos_path(
        os.path.join(capture_dir, "collected/kronos/forecast.csv"))
    entrants = build_entrants(ens, kronos_path, kronos_first)
    # #689: explicit gap entries for every horizon build_entrants
    # skipped (missing tilt, non-finite or inverted range); the
    # generic "has no horizon" line below is suppressed for these
    # so each skip is reported once, with its reason.
    explained_skips = set()
    for entrant, h, reason in getattr(build_entrants, "range_gaps", []):
        gaps.append("%s: %s %s: %s" % (rel, entrant, h, reason))
        explained_skips.add((entrant, h))
    if getattr(build_entrants, "naive_sigma60_gap", False):
        # The naive-range baseline fell back to sigma_daily because
        # the capture predates sigma60_daily (#594) — the gate
        # comparison for this capture is approximate, not exact.
        gaps.append("%s: ensemble.json has no sigma60_daily — "
                    "naive-range built from sigma_daily as proxy "
                    "(#594)" % rel)
        build_entrants.naive_sigma60_gap = False
    # Series for scoring: the C close plus the 21 realised
    # sessions (design §1.4.4 — fetched separately, never visible
    # to the forecast). Provenance is a single backtest source;
    # own_sweep is a value that never appears in it, so every
    # post-cutoff session is usable (unlike the forward ledger,
    # where maturity must come from another sweep).
    series = {}
    if realised.get("base_close") is not None and realised.get(
            "base_date"):
        series[realised["base_date"]] = float(realised["base_close"])
    for s in realised.get("sessions") or []:
        try:
            series[s["date"]] = float(s["close"])
        except Exception:
            continue
    # The index base is parsed ONCE, here: an offline realised
    # file can carry an empty string (or a non-finite /
    # non-positive value) for it, and float("") would raise
    # before the index-gap check below is reached, aborting
    # the whole capture and losing the stock rows. An unusable
    # base is the index-gap condition: index rows are omitted,
    # stock rows still score.
    index_base = fnum(realised.get("index_base_close"))
    if index_base is not None and index_base <= 0:
        index_base = None
    index_series = {}
    if index_base is not None and realised.get("base_date"):
        index_series[realised["base_date"]] = index_base
    for s in realised.get("index_sessions") or []:
        try:
            index_series[s["date"]] = float(s["close"])
        except Exception:
            continue
    provenance = {d: {"backtest"} for d in series}
    index_prov = {d: {"backtest"} for d in index_series}
    # Corporate actions for scoring: the forecast-known actions
    # (ex <= C) plus the scoring-window actions (C < ex <=
    # maturity), normalised through ledger.normalize_actions so
    # the ex-date == as-of cum-dividend test and the dedup behave
    # exactly as in the forward ledger.
    merged_actions = list(ens.get("corporate_actions") or [])
    for a in realised.get("actions") or []:
        merged_actions.append({
            "type": "dividend", "dps": a.get("dps"),
            "ex_date": a.get("ex_date"),
            "entitlement_end": a.get("entitlement_end"),
            "mechanical_pct": a.get("mechanical_pct")})
    norm = ledger.normalize_actions(
        {"corporate_actions": merged_actions}, {})
    splits = realised.get("splits") or []
    # An explicit index gap (the harness recorded it when the
    # index fetch exhausted its retries): the stock capture is
    # preserved, but index scores and deltas stay unavailable —
    # no index-baseline rows are emitted for this capture. A
    # missing index base is the same condition: the index fetch
    # returned no bar on/before the cutoff, so there is no base
    # to score the index baseline against (a None base would
    # crash ledger.score_forecast when the row matures).
    index_gap = realised.get("index_gap")
    if index_gap is None and index_base is None:
        index_gap = ("no index close on or before the cutoff"
                     if realised.get("index_base_close") is None
                     else "index base close %r is not a usable "
                          "number"
                          % (realised.get("index_base_close"),))
    if index_gap:
        gaps.append("%s: index-baseline unavailable — %s"
                    % (rel, index_gap))
    # Maturity date per horizon, from the ticker's own realised
    # sessions (the dates score_forecast() itself uses): the Nth
    # session after the cutoff, or the last available session when
    # the horizon has not matured yet — a split on/before that
    # date sits inside the first N sessions either way, while a
    # later split leaves the row pending (its maturity is unknown).
    after_dates = sorted(d for d in series if d > as_of)
    maturity = {}
    for h in ledger.HORIZONS:
        n = ledger.DEFAULT_SESSIONS[h]
        maturity[h] = (after_dates[n - 1] if len(after_dates) >= n
                       else after_dates[-1] if after_dates else None)
    rows = []
    for entrant in ENTRANTS:
        for h in ledger.HORIZONS:
            hb = (entrants.get(entrant) or {}).get(h)
            if not isinstance(hb, dict):
                if (entrant, h) not in explained_skips:
                    gaps.append("%s: %s has no %s horizon — no row"
                                % (rel, entrant, h))
                continue
            if entrant == "index-baseline" and index_gap:
                continue  # no usable index evidence — see above
            # The index baseline is a forecast ON the index, so
            # its base is the index close at the cutoff — scoring
            # it against the ticker's base would divide an index
            # close by a stock price.
            fc_base = (index_base
                       if entrant == "index-baseline" else base)
            fc = {"ticker": ticker, "as_of": as_of,
                  "sweep": rel, "horizon": h,
                  "direction": hb.get("direction"),
                  "expected_move_pct": fnum(hb.get("expected_move_pct")),
                  "range_low_pct": fnum(hb.get("range_low_pct")),
                  "range_high_pct": fnum(hb.get("range_high_pct")),
                  "confidence": fnum(hb.get("confidence")),
                  "net_score": fnum(hb.get("net_score")),
                  "base_price": fc_base,
                  "families": {k: fnum(v) for k, v in
                               (hb.get("families") or {}).items()
                               if fnum(v) is not None},
                  "sessions": ledger.DEFAULT_SESSIONS[h],
                  "sessions_forecast": hb.get("sessions_forecast"),
                  # The index baseline is a forecast ON the index:
                  # it must not carry the ticker's actions — a
                  # ticker dividend inside the horizon would raise
                  # the index return via score_forecast().
                  "corporate_actions": (
                      [] if entrant == "index-baseline" else norm),
                  "entrant": entrant}
            # A stock split invalidates only the stock rows whose
            # own horizon spans it (ex-date after the cutoff, on
            # or before that horizon's maturity date). Day/week
            # rows maturing before the split stay valid, and the
            # index baseline — a different price series — is never
            # touched by a stock split.
            if entrant != "index-baseline" and splits and maturity[h]:
                hit = [s for s in splits
                       if s.get("ex_date")
                       and as_of < str(s["ex_date"])[:10] <= maturity[h]]
                if hit:
                    r = dict(fc)
                    r.update(status="invalid",
                             invalid_reason=(
                                 "split inside the horizon (%s) — the "
                                 "price scale changes and the ledger "
                                 "has no split adjustment"
                                 % ", ".join(str(s.get("ex_date"))
                                             for s in hit)))
                    rows.append(r)
                    continue
            use_series = (index_series if entrant == "index-baseline"
                          else series)
            use_prov = (index_prov if entrant == "index-baseline"
                        else provenance)
            scored = ledger.score_forecast(
                fc, use_series, use_prov, "__backtest__")
            # 958t F1: a matured row whose realised move is not a finite
            # number (a "NaN"/inf close parsed by float()) is excluded as
            # invalid BEFORE any scoring arm sees it, like the split rows.
            if scored.get("status") == "matured" and fnum(
                    scored.get("realized_move_pct")) is None:
                scored = dict(fc)
                scored.update(
                    status="invalid",
                    invalid_reason="non-finite realised move (a realised "
                                   "close at maturity is not a finite "
                                   "number)")
            rows.append(scored)
    return rows, gaps


def agg(subset):
    """ledger.py:agg, mirrored (same definitions, same rounding):
    hit rate + MAE over all rows, range coverage only over rows
    that carry a range."""
    n = len(subset)
    if not n:
        return {"n": 0, "hit_rate": None, "mean_abs_error_pp": None,
                "range_coverage": None, "mean_interval_score": None}
    ranged = [r for r in subset if r.get("in_range") is not None]
    # Issue #594: the Winkler interval score (80%) per row, so
    # the RangeSkill gate can be computed per (entrant, horizon).
    # Rows without a range carry no interval score.
    is_rows = [winkler_is(r["realized_move_pct"], r["range_low_pct"],
                          r["range_high_pct"])
               for r in ranged
               if r.get("range_low_pct") is not None
               and r.get("range_high_pct") is not None]
    return {"n": n,
            "hit_rate": round(sum(r["direction_hit"] for r in subset) / n, 3),
            "mean_abs_error_pp": round(
                sum(r["move_error_pp"] for r in subset) / n, 2),
            "range_coverage": (round(
                sum(r["in_range"] for r in ranged) / len(ranged), 3)
                if ranged else None),
            "mean_interval_score": (round(sum(is_rows) / len(is_rows), 2)
                                    if is_rows else None)}


def range_gate_decision(cell):
    """The #594 RangeSkill gate for one (entrant, horizon) cell.
    PASS needs RangeSkill > 0 with the paired-bootstrap 95% CI
    lower bound on the IS gap above 0 AND pooled coverage in
    75–85% at n >= 30. Anything else is 'n<30' or 'FAIL'."""
    if cell["n"] < 30:
        return "n<30"
    if (cell.get("range_skill") is None
            or cell.get("range_coverage") is None):
        return "FAIL"
    lo = (cell.get("range_skill_gap_ci") or [None, None])[0]
    if (cell["range_skill"] > 0 and lo is not None and lo > 0
            and 0.75 <= cell["range_coverage"] <= 0.85):
        return "PASS"
    return "FAIL"


def score_all(captures_root):
    """Score every complete capture under the root. Directories
    without a manifest.json are incomplete (a failed rerun's
    staging, or a superseded backup) and are ignored, never
    scored. Returns the backtest document (JSON-serialisable) plus
    the markdown text."""
    rows, gaps = [], []
    captures = []
    seen_canonical = {}
    for cutoff in sorted(os.listdir(captures_root)):
        cdir = os.path.join(captures_root, cutoff)
        if not os.path.isdir(cdir):
            continue
        for ticker in sorted(os.listdir(cdir)):
            tdir = os.path.join(cdir, ticker)
            if not os.path.isdir(tdir):
                continue
            if ".tmp-" in ticker or ".old-" in ticker:
                continue  # unpublished staging / superseded backup
            if not os.path.exists(os.path.join(tdir, "manifest.json")):
                gaps.append("%s: no manifest.json — incomplete "
                            "capture, ignored"
                            % os.path.relpath(tdir))
                continue
            # One capture reached by two paths (a symlinked
            # cutoff/ticker dir) is one observation, not two:
            # the second path's sweep key would otherwise count
            # it twice toward the quality threshold.
            canon = os.path.realpath(tdir)
            if canon in seen_canonical:
                gaps.append("%s: same capture as %s (aliased "
                            "path) — counted once"
                            % (os.path.relpath(tdir),
                               seen_canonical[canon]))
                continue
            # Validate BEFORE claiming the canonical path: an
            # alias whose own path disagrees with its manifest
            # (a 2025-03-31 link to the 2025-06-30 capture) is
            # rejected by score_capture — if it claimed the
            # canonical entry first, the valid capture would be
            # skipped as its duplicate and the report would
            # count 0 forecasts for a capture that exists. The
            # check mirrors score_capture's own path check.
            man = load_json(os.path.join(tdir, "manifest.json"))
            if isinstance(man, dict):
                if (str(man.get("ticker") or "").upper()
                        != ticker.upper()
                        or str(man.get("cutoff") or "")[:10]
                        != cutoff):
                    gaps.append("%s: manifest ticker/cutoff "
                                "%r/%r != cell path %s/%s — "
                                "skipped"
                                % (os.path.relpath(tdir),
                                   man.get("ticker"),
                                   man.get("cutoff"),
                                   cutoff, ticker))
                    continue
            seen_canonical[canon] = os.path.relpath(tdir)
            captures.append(tdir)
    for cap in sorted(captures):
        r, g = score_capture(cap)
        rows.extend(r)
        gaps.extend(g)
    matured = [r for r in rows if r["status"] == "matured"]
    invalid = [r for r in rows if r["status"] == "invalid"]
    pending = [r for r in rows if r["status"] == "pending"]
    flagged = [r for r in matured if r.get("dividend_gap")]
    skill_rows = [r for r in matured if not r.get("dividend_gap")]
    by_ticker = {}
    for t in sorted({r["ticker"] for r in rows}):
        by_ticker[t] = {
            "found": sum(1 for r in rows if r["ticker"] == t),
            "matured": sum(1 for r in matured if r["ticker"] == t),
            "pending": sum(1 for r in pending if r["ticker"] == t),
            "invalid": sum(1 for r in invalid if r["ticker"] == t)}
    # Per (entrant, horizon) cells, with deltas vs the two
    # baselines (design §2.2 — hit rate and MAE relative to the
    # baselines, not just absolute). Standalone aggregates cover
    # every matured row; each DELTA is computed on rows matched by
    # capture and horizon (both the entrant and the baseline
    # matured there), so a capture missing one entrant's path
    # cannot move a baseline's aggregate and fake a skill gap.
    def cell(entrant, h):
        return agg([r for r in skill_rows
                    if r["entrant"] == entrant and r["horizon"] == h])

    def paired(entrant, baseline, h):
        """(entrant_rows, baseline_rows) matched by capture and
        horizon after status/gap filtering."""
        by_key = {(r["sweep"], r["horizon"], r["entrant"]): r
                  for r in skill_rows}
        e_rows, b_rows = [], []
        for r in skill_rows:
            if r["entrant"] == entrant and r["horizon"] == h:
                b = by_key.get((r["sweep"], h, baseline))
                if b is not None:
                    e_rows.append(r)
                    b_rows.append(b)
        return e_rows, b_rows

    by_entrant = {}
    for entrant in ENTRANTS:
        by_entrant[entrant] = {}
        for h in ledger.HORIZONS:
            a = cell(entrant, h)
            e_bah, b_bah = paired(entrant, "buy-and-hold", h)
            e_idx, b_idx = paired(entrant, "index-baseline", h)
            a_bah, b_bah_a = agg(e_bah), agg(b_bah)
            a_idx, b_idx_a = agg(e_idx), agg(b_idx)
            a["hit_rate_vs_buy_and_hold"] = (
                round(a_bah["hit_rate"] - b_bah_a["hit_rate"], 3)
                if a_bah["hit_rate"] is not None
                and b_bah_a["hit_rate"] is not None else None)
            a["mae_vs_buy_and_hold_pp"] = (
                round(a_bah["mean_abs_error_pp"]
                      - b_bah_a["mean_abs_error_pp"], 2)
                if a_bah["mean_abs_error_pp"] is not None
                and b_bah_a["mean_abs_error_pp"] is not None else None)
            a["paired_n_vs_buy_and_hold"] = len(e_bah)
            a["hit_rate_vs_index"] = (
                round(a_idx["hit_rate"] - b_idx_a["hit_rate"], 3)
                if a_idx["hit_rate"] is not None
                and b_idx_a["hit_rate"] is not None else None)
            a["mae_vs_index_pp"] = (
                round(a_idx["mean_abs_error_pp"]
                      - b_idx_a["mean_abs_error_pp"], 2)
                if a_idx["mean_abs_error_pp"] is not None
                and b_idx_a["mean_abs_error_pp"] is not None else None)
            a["paired_n_vs_index"] = len(e_idx)
            # Issue #594: the RangeSkill gate vs the naive-range
            # baseline, paired by capture and horizon. PASS needs
            # RangeSkill > 0 with the paired-bootstrap 95% CI on
            # the IS gap above 0 AND pooled coverage in 75–85%
            # at n >= 30. Frozen v2 baseline on the 41 cells:
            # RangeSkill -1.06 / -1.59 / -2.48 (day / week / month,
            # at 1/5/14 sessions — month now scores at 21, so the
            # adoption test re-measures it there).
            e_naive, b_naive = paired(entrant, "naive-range", h)
            a_naive = agg(b_naive)
            a["naive_interval_score"] = a_naive["mean_interval_score"]
            if (a["mean_interval_score"] is not None
                    and a_naive["mean_interval_score"]):
                a["range_skill"] = round(
                    1 - a["mean_interval_score"]
                    / a_naive["mean_interval_score"], 3)
                lo, hi = bootstrap_gap_ci(
                    [winkler_is(r["realized_move_pct"], r["range_low_pct"],
                                r["range_high_pct"]) for r in b_naive],
                    [winkler_is(r["realized_move_pct"], r["range_low_pct"],
                                r["range_high_pct"]) for r in e_naive])
                a["range_skill_gap_ci"] = [lo, hi]
            else:
                a["range_skill"] = None
                a["range_skill_gap_ci"] = [None, None]
            a["paired_n_vs_naive"] = len(e_naive)
            a["range_gate"] = range_gate_decision(a)
            # No quality claim for a cell with n < 10 (design §2.2).
            a["quality_claim"] = a["n"] >= 10
            by_entrant[entrant][h] = a
    fam_vals = {}
    for r in skill_rows:
        if r["entrant"] != "2-family-ensemble":
            continue
        for fam, v in (r.get("family_skill") or {}).items():
            fam_vals.setdefault(fam, []).append(v)
        if r.get("net_skill") is not None:
            fam_vals.setdefault("ensemble (net_score)", []).append(
                r["net_skill"])
    family_skill = {fam: {"mean_skill": round(sum(v) / len(v), 3),
                          "n": len(v)}
                    for fam, v in sorted(fam_vals.items())}
    doc = {
        "tool": TOOL, "version": VERSION, "issue": 436,
        "flattery_warning": FLATTERY_WARNING,
        "exclusions": EXCLUSION_STATEMENT,
        "counts": {"captures": len(captures),
                   "forecasts": len(rows), "matured": len(matured),
                   "pending": len(pending), "invalid": len(invalid),
                   "excluded_flagged": len(flagged)},
        "by_ticker": by_ticker,
        "by_entrant": by_entrant,
        "family_skill": family_skill,
        "forecasts_detail": rows,
        "gaps": gaps,
    }
    return doc, render_md(doc)


def render_md(doc):
    L = ["# 🐊 Borsagator — walk-forward backtest (v2)", "",
         "> ⚠️ **Flattery warning:** " + FLATTERY_WARNING, "",
         "> " + EXCLUSION_STATEMENT, "",
         f"**Forecasts found: {doc['counts']['forecasts']} · "
         f"matured: {doc['counts']['matured']} · "
         f"pending: {doc['counts']['pending']} · "
         f"invalid: {doc['counts']['invalid']}"
         + (f" · excluded from skill: "
            f"{doc['counts']['excluded_flagged']} gap-flagged row(s)"
            if doc["counts"]["excluded_flagged"] else "")
         + f" · captures: {doc['counts']['captures']}**", "",
         "No quality claim is made for any (entrant, horizon) cell "
         "with n < 10 matured rows. Backtest n never counts toward "
         "the forward ledger's D4 threshold (n ≥ 30 matured).", "",
         "## By ticker", "",
         "| Ticker | Found | Matured | Pending | Invalid |",
         "|---|---|---|---|---|"]
    for t, b in doc["by_ticker"].items():
        L.append(f"| {t} | {b['found']} | {b['matured']} | "
                 f"{b['pending']} | {b['invalid']} |")
    L += ["", "## By entrant and horizon (matured only, gap-flagged "
          "rows excluded from skill)", "",
          "| Entrant | Horizon | n | Hit rate | MAE pp | Range cov. | "
          "Hit vs B&H | MAE vs B&H | Hit vs index | MAE vs index |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    fmt = lambda v, suf="": "—" if v is None else f"{v}{suf}"
    for entrant in ENTRANTS:
        for h in ledger.HORIZONS:
            a = doc["by_entrant"][entrant][h]
            claim = "" if a["quality_claim"] else " (n < 10 — no claim)"
            L.append(f"| {entrant} | {h} | {a['n']} | "
                     f"{fmt(a['hit_rate'])}{claim} | "
                     f"{fmt(a['mean_abs_error_pp'])} | "
                     f"{fmt(a['range_coverage'])} | "
                     f"{fmt(a['hit_rate_vs_buy_and_hold'])} | "
                     f"{fmt(a['mae_vs_buy_and_hold_pp'])} | "
                     f"{fmt(a['hit_rate_vs_index'])} | "
                     f"{fmt(a['mae_vs_index_pp'])} |")
    L += ["", "Deltas vs buy-and-hold / index are computed on matched "
          "captures only (both the entrant and the baseline matured "
          "there); the paired n per cell is in backtest.json."]
    # Issue #594: the RangeSkill gate table — the primary gate for
    # the v2 adoption test.
    L += ["", "## RangeSkill gate vs naive-range (issue #594)", "",
          "RangeSkill = 1 − mean interval score / naive mean interval "
          "score (Winkler, 80%). PASS needs RangeSkill > 0 with the "
          "paired-bootstrap 95% CI lower bound on the IS gap above 0 "
          "AND pooled coverage in 75–85% at n ≥ 30. Frozen v2 "
          "baseline on the 41 cells: RangeSkill −1.06 / −1.59 / −2.48 "
          "(day / week / month, at 1/5/14 sessions — month now scores "
          "at 21, so the adoption test re-measures it there).", "",
          "| Entrant | Horizon | n | Mean IS | Naive IS | RangeSkill | "
          "Gap 95% CI | Coverage | Gate |",
          "|---|---|---|---|---|---|---|---|---|"]
    for entrant in ENTRANTS:
        for h in ledger.HORIZONS:
            a = doc["by_entrant"][entrant][h]
            ci = a.get("range_skill_gap_ci") or [None, None]
            ci_s = ("—" if ci[0] is None
                    else f"[{ci[0]}, {ci[1]}]")
            L.append(f"| {entrant} | {h} | {a['n']} | "
                     f"{fmt(a['mean_interval_score'])} | "
                     f"{fmt(a['naive_interval_score'])} | "
                     f"{fmt(a['range_skill'])} | {ci_s} | "
                     f"{fmt(a['range_coverage'])} | "
                     f"{a['range_gate']} |")
    L += ["", "## Family skill (2-family ensemble rows only; mean of "
          "family_score × sign(realized), matured only)", "",
          "| Family | Mean skill | n |", "|---|---|---|"]
    if doc["family_skill"]:
        for fam, v in doc["family_skill"].items():
            L.append(f"| {fam} | {v['mean_skill']:+.3f} | {v['n']} |")
    else:
        L.append("| — | no matured forecasts yet | 0 |")
    L += ["", "## Forecasts", "",
          "| Ticker | As of | Horizon | Entrant | Dir | Expected % | "
          "Realized % | Hit | |Err| pp | In range | Adj | Status |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in doc["forecasts_detail"]:
        if r["status"] == "matured":
            f2 = lambda v: "—" if v is None else f"{v:+.2f}"
            f0 = lambda v: "—" if v is None else f"{v:.2f}"
            L.append(f"| {r['ticker']} | {r['as_of']} | {r['horizon']} | "
                     f"{r['entrant']} | {r['direction']} | "
                     f"{f2(r.get('expected_move_pct'))} | "
                     f"{f2(r.get('realized_move_pct'))} | "
                     f"{'✅' if r.get('direction_hit') else '❌'} | "
                     f"{f0(r.get('move_error_pp'))} | "
                     f"{'✅' if r.get('in_range') else '❌'} | "
                     f"{'💰' if r.get('dividend_adjusted') else ''} | "
                     f"matured {r.get('maturity_date', '')} |")
        elif r["status"] == "invalid":
            L.append(f"| {r['ticker']} | {r['as_of']} | {r['horizon']} | "
                     f"{r['entrant']} | {r['direction']} | "
                     f"{r.get('expected_move_pct')} | — | — | — | — | | "
                     f"invalid — {r.get('invalid_reason', '')} |")
        else:
            L.append(f"| {r['ticker']} | {r['as_of']} | {r['horizon']} | "
                     f"{r['entrant']} | {r['direction']} | "
                     f"{r.get('expected_move_pct')} | — | — | — | — | | "
                     f"pending ({r.get('sessions_available', 0)}/"
                     f"{r.get('sessions')} sessions) |")
    L += ["", "## Data gaps & notes", ""]
    for g in doc["gaps"]:
        L.append(f"- {g}")
    L += ["", "_Backtest scores are an upper bound on live skill "
          "(see the warning above). The forward ledger remains the "
          "only basis for accuracy claims._"]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--captures", required=True,
                    help="Capture root (backtest/<cutoff>/<ticker>/).")
    ap.add_argument("--out", default=None,
                    help="Output dir for backtest.json + backtest.md "
                         "(default: the captures root).")
    args = ap.parse_args(argv)
    out_dir = args.out or args.captures
    last = os.path.basename(os.path.normpath(out_dir))
    if last == "ledger":
        ap.error("refusing to write backtest output into a ledger/ "
                 "directory — the two series must never mix")
    if not os.path.isdir(args.captures):
        ap.error("captures root not found: %s" % args.captures)
    doc, md = score_all(args.captures)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "backtest.json"), "w",
              encoding="utf-8") as f:
        json.dump(_finite_only(doc), f, indent=1, ensure_ascii=False,
                  allow_nan=False)
    with open(os.path.join(out_dir, "backtest.md"), "w",
              encoding="utf-8") as f:
        f.write(md)
    print("backtest: %d forecasts (%d matured, %d invalid, %d pending) "
          "from %d captures -> %s"
          % (doc["counts"]["forecasts"], doc["counts"]["matured"],
             doc["counts"]["invalid"], doc["counts"]["pending"],
             doc["counts"]["captures"], out_dir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
