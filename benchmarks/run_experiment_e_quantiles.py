#!/usr/bin/env python3
"""LLM-free quantile runner for experiment E (round 94), control arms.

Follows docs/round94_experiment_e_prereg.md (branch
ins/round94-experiment-e-prereg). Zero-shot Chronos-2 and TimesFM 2.5,
no tuning, no covariates. For each capture it writes
  <out-root>/<cutoff>/<TICKER>/<model>.json
  {"model", "base_date", "last_close_date", "last_close",
   "context_sessions", "weights_revision", "packages": {...},
   "horizons": {"day": {"range_low_pct": x, "range_high_pct": y},
                "week": {...}, "month": {...}}}
range_low_pct / range_high_pct are the 0.1 / 0.9 quantile closes at step
1 / 5 / 21 as percent moves from the last close:
(quantile close / last close - 1) x 100. Nothing is rescaled, centred or
repaired; a non-finite value is written as null and the scorer lists the
row with its reason.

Context: the capture's own price.csv closes dated on or before the base
date (the <cutoff> directory name), the last 512. A capture with fewer
than 512 such closes is EXCLUDED and listed ("context under 512"). A capture
whose such closes repeat a date is EXCLUDED and listed ("duplicate dates",
no deduplication, so 512 closes always means 512 distinct sessions).

Guard: a capture whose base date is on or after 2025-10-20, or whose cell
number is missing, below 48 or above 90, is refused and listed. Cells 91+
are never read for E. Every refused, excluded or failed capture is listed.

Chronos-2 receives values only (no timestamps): predict_df cannot infer a
frequency from the Sunday to Thursday EGX calendar, so the tensor API
predict_quantiles is used with levels 0.1 and 0.9.
TimesFM 2.5: quantile crossing fix on, continuous quantile head on;
output column 1 is the 0.1 quantile and column 9 the 0.9 quantile (column
0 is the mean), asserted by assert_timesfm_levels().

Usage:
  python3 benchmarks/run_experiment_e_quantiles.py --captures DIR ...
      --out-root DIR [--models chronos-2 timesfm-2.5] [--force]
Needs torch, chronos-forecasting and timesfm only for the real models;
tests inject stub forecasters and never import them.
"""
import argparse
import csv
import json
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import score_adoption_594 as A  # noqa: E402

CONTEXT = 512
STEPS = {"day": 1, "week": 5, "month": 21}
MAX_STEP = 21
MAX_ORIGIN = "2025-10-20"       # base dates must be strictly before this
MIN_CELL, MAX_CELL = 48, 90
MODELS = ("chronos-2", "timesfm-2.5")
REPOS = {"chronos-2": "amazon/chronos-2",
         "timesfm-2.5": "google/timesfm-2.5-200m-pytorch"}
PACKAGES = {"chronos-2": ("chronos-forecasting", "torch"),
            "timesfm-2.5": ("timesfm", "torch")}


def base_date_of(capture):
    return os.path.basename(os.path.dirname(os.path.normpath(capture)))


def guard_reason(capture):
    """Why the capture may not be run for E, or None."""
    n = A.cell_number(capture)
    if n is None:
        return "no cell number"
    if n < MIN_CELL or n > MAX_CELL:
        return "cell %d outside %d-%d" % (n, MIN_CELL, MAX_CELL)
    b = base_date_of(capture)
    if not b < MAX_ORIGIN:
        return "base date %s is not before %s" % (b, MAX_ORIGIN)
    return None


def scoped_captures(roots):
    """997b b-1: (eligible, refused[(path, reason)], superseded[(path, winner)]). Scope (guard_reason)
    is applied to EVERY candidate capture BEFORE the one-observation-per-(cutoff, ticker) choice, so
    an out-of-scope rerun (e.g. cell 91) that sorts later cannot displace the eligible capture
    (cell 48) of the same cutoff and ticker. A candidate is a directory that A.find_captures accepts
    on its own. Among eligible candidates the rule is A.find_captures' (the lexically latest path
    wins); the losers are listed, not dropped silently. Every refused candidate is listed."""
    cands = set()
    for root in roots:
        for dp, _dn, fn in os.walk(root):
            if ".tmp-" in dp or ".old-" in dp or "manifest.json" not in fn:
                continue
            if A.find_captures([dp], None) == [dp]:
                cands.add(dp)
    refused, best, superseded = [], {}, []
    for dp in sorted(cands):
        why = guard_reason(dp)
        if why:
            refused.append((dp, why))
            continue
        key = (os.path.basename(os.path.dirname(dp)), os.path.basename(dp).upper())
        if key in best:
            superseded.append((best[key], dp))
        best[key] = dp
    return [best[k] for k in sorted(best)], refused, superseded


def read_closes(capture, base):
    """Ascending [(date, close)] with date <= base, or None when the
    file is unreadable. Blank closes are skipped."""
    try:
        with open(os.path.join(capture, "price.csv"), encoding="utf-8") as f:
            rows = [(r["date"][:10], float(r["close"]))
                    for r in csv.DictReader(f)
                    if r["date"][:10] <= base and r["close"] not in ("", None)]
    except (OSError, ValueError, KeyError):
        return None
    rows.sort()
    return rows


def to_horizons(last_close, steps):
    """steps: {k: (q10_price, q90_price)}. Returns the horizons dict;
    a non-finite price gives None for that end."""
    out = {}
    for h, k in STEPS.items():
        lo, hi = steps[k]
        vals = []
        for v in (lo, hi):
            v = float(v)
            vals.append(round((v / last_close - 1.0) * 100.0, 6)
                        if math.isfinite(v) else None)
        out[h] = {"range_low_pct": vals[0], "range_high_pct": vals[1]}
    return out


def assert_timesfm_levels(q):
    """q: (steps, 10) array-like of TimesFM output for one series. Column 0
    is the mean; columns 1..9 are the 0.1..0.9 quantiles, non-decreasing;
    column 5 is the median. Raises AssertionError otherwise. The shape is
    always checked. The order check uses the FINITE values of columns 1..9
    only, so a finite crossing across a NaN is still rejected while a NaN
    alone is not (a non-finite endpoint is written as null by
    to_horizons and listed by the scorer)."""
    rows = [list(map(float, r)) for r in q]
    for r in rows:
        assert len(r) == 10, "expected 10 output columns"
        fin = [v for v in r[1:10] if math.isfinite(v)]
        assert all(fin[i] <= fin[i + 1] + 1e-6 for i in range(len(fin) - 1)), \
            "finite quantile values in columns 1..9 are not non-decreasing"


def revision_of(model):
    """Hugging Face commit hash of the weights actually loaded (cache
    snapshot directory name), or None."""
    try:
        from huggingface_hub import snapshot_download
        return os.path.basename(snapshot_download(REPOS[model],
                                                  local_files_only=True))
    except Exception:
        return None


def package_versions(model):
    out = {"python": sys.version.split()[0]}
    try:
        from importlib import metadata
        for p in PACKAGES[model] + ("numpy",):
            try:
                out[p] = metadata.version(p)
            except Exception:
                out[p] = None
    except Exception:
        pass
    return out


def make_chronos2():
    """forecast(ctx) -> {k: (q10, q90)} price quantiles, k = 1..21."""
    import torch
    from chronos import Chronos2Pipeline
    pipe = Chronos2Pipeline.from_pretrained("amazon/chronos-2",
                                            device_map="cpu")

    def forecast(ctx):
        qs, _mean = pipe.predict_quantiles(
            [torch.tensor(ctx, dtype=torch.float32)], prediction_length=MAX_STEP,
            quantile_levels=[0.1, 0.9])
        q = qs[0][0].numpy()          # (steps, 2)
        return {k: (float(q[k - 1, 0]), float(q[k - 1, 1]))
                for k in range(1, MAX_STEP + 1)}
    return forecast


def make_timesfm25():
    import numpy as np
    import timesfm
    m = timesfm.TimesFM_2p5_200M_torch.from_pretrained(
        REPOS["timesfm-2.5"])
    m.compile(timesfm.ForecastConfig(
        max_context=CONTEXT, max_horizon=MAX_STEP, normalize_inputs=True,
        use_continuous_quantile_head=True, force_flip_invariance=True,
        infer_is_positive=True, fix_quantile_crossing=True))

    def forecast(ctx):
        _pt, qf = m.forecast(horizon=MAX_STEP,
                             inputs=[np.array(ctx, dtype=np.float32)])
        q = qf[0]                     # (steps, 10)
        assert_timesfm_levels(q)
        return {k: (float(q[k - 1, 1]), float(q[k - 1, 9]))
                for k in range(1, MAX_STEP + 1)}
    return forecast


FACTORIES = {"chronos-2": make_chronos2, "timesfm-2.5": make_timesfm25}


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1, allow_nan=False)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def run(captures, out_root, models, forecasters=None, force=False,
        revisions=None, packages=None):
    """Returns (written, lines). `forecasters` {model: forecast(ctx)}
    replaces the real models (tests)."""
    lines, todo = [], []
    eligible, refused, superseded = scoped_captures(captures)
    for cap, why in refused:
        lines.append("refused: %s: %s" % (cap, why))
    for loser, winner in superseded:
        lines.append("superseded: %s: same cutoff and ticker as the later in-scope %s" % (loser, winner))
    for cap in eligible:
        base = base_date_of(cap)
        closes = read_closes(cap, base)
        if closes is None:
            lines.append("excluded: %s: price.csv unreadable" % cap)
            continue
        nd = len({d for d, _c in closes})
        if nd != len(closes):
            lines.append("excluded: %s: duplicate dates (%d closes, %d distinct "
                         "dates up to %s)" % (cap, len(closes), nd, base))
            continue
        if len(closes) < CONTEXT:
            lines.append("excluded: %s: context under %d (%d closes up to %s)"
                         % (cap, CONTEXT, len(closes), base))
            continue
        todo.append((cap, base, closes[-CONTEXT:]))
    written = []
    for model in models:
        if not todo:
            continue
        try:
            fc = (forecasters or {}).get(model) or FACTORIES[model]()
            rev = (revisions or {}).get(model) if revisions else revision_of(model)
            pk = (packages or {}).get(model) if packages else package_versions(model)
        except Exception as e:      # model import or weights load failed
            for cap, _b, _c in todo:
                lines.append("failed: %s %s: model init: %s: %s" % (
                    cap, model, type(e).__name__, str(e)[:200]))
            continue
        for cap, base, ctx in todo:
            tk = os.path.basename(os.path.normpath(cap)).upper()
            dst = os.path.join(out_root, base, tk, model + ".json")
            if os.path.exists(dst) and not force:
                lines.append("kept: %s (exists, no --force)" % dst)
                continue
            vals = [c for _d, c in ctx]
            last = vals[-1]
            if not (math.isfinite(last) and last > 0):
                lines.append("excluded: %s %s: last close %r not finite positive"
                             % (cap, model, last))
                continue
            try:
                steps = fc(vals)
                hz = to_horizons(last, steps)
            except Exception as e:
                lines.append("failed: %s %s: %s: %s" % (
                    cap, model, type(e).__name__, str(e)[:200]))
                continue
            try:
                write_json(dst, {
                    "model": model, "base_date": base,
                    "last_close_date": ctx[-1][0], "last_close": last,
                    "context_sessions": len(ctx), "weights_revision": rev,
                    "packages": pk, "horizons": hz})
            except Exception as e:
                # 997b b-2: a publication failure (unwritable directory, non-serialisable value)
                # is one capture's failure: listed, never counted as written, the run continues.
                lines.append("failed: %s %s: write %s: %s: %s" % (
                    cap, model, dst, type(e).__name__, str(e)[:200]))
                continue
            written.append(dst)
    return written, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.
                                 RawDescriptionHelpFormatter)
    ap.add_argument("--captures", nargs="+", required=True)
    ap.add_argument("--out-root", required=True)
    ap.add_argument("--models", nargs="+", default=list(MODELS),
                    choices=MODELS)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    written, lines = run(a.captures, a.out_root, a.models, force=a.force)
    print("written: %d file(s)" % len(written))
    for w in written:
        print("  " + w)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
