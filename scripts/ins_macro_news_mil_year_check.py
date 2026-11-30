#!/usr/bin/env python3
"""INS-MIL-BUILD-001 year check: run the frozen pipeline over a completed year
of the HF archive and report the bag shapes it produces.

This is a SHAPE CHECK, not a tuning run and not a scoring run. It reports the
per-day instance counts against the pre-registration's descriptive ~120 and
asserts the frozen shapes (424-dim instances, unit centroids, 38 alias bits,
singleton preservation). Nothing here reads prices or outcomes.

Status: the embedding text field is an open point of the pre-registration
(scripts/ins_macro_news_mil.py, SPEC-OPEN 1). GKG rows carry URL and metadata
only, never article text. The --text presets below are provisional stand-ins
so the harness can be exercised; a run with one of them is NOT a
spec-conformant run and must be labelled as such in whatever it reports.

Usage (needs pandas/pyarrow and, for real vectors, fastembed):

  python3 scripts/ins_macro_news_mil_year_check.py \
      --macro 2021/macro_matches.parquet \
      --company 2021/company_matches.parquet \
      --tickers evaluation/gdelt_alias_table.csv \
      --text themes+geo+source --embedder fastembed \
      --days 30 --out /tmp/year-check.json

  python3 scripts/ins_macro_news_mil_year_check.py --self-test
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ins_macro_news_mil as mil  # noqa: E402

PROVISIONAL_TEXT_PRESETS = ("themes+geo+source", "url")


def text_for_row(preset):
    """Provisional embedding text. Not ruled by the pre-registration."""
    if preset == "themes+geo+source":
        def fn(row):
            parts = [" ".join(mil._as_list(row.get("themes"))),
                     " ".join(mil._as_list(row.get("geo"))),
                     str(row.get("source") or "")]
            return " ".join(p for p in parts if p).strip() or "empty"
        return fn
    if preset == "url":
        def fn(row):
            return mil.canonical_url(row.get("url") or "") or "empty"
        return fn
    raise SystemExit("unknown --text preset %r; provisional presets are %s"
                     % (preset, ", ".join(PROVISIONAL_TEXT_PRESETS)))


def fastembed_embedder(model_name="BAAI/bge-small-en-v1.5", batch=64):
    """bge-small-en-v1.5 through fastembed/onnx on CPU (frozen model)."""
    from fastembed import TextEmbedding
    model = TextEmbedding(model_name=model_name)

    def embed(texts):
        out = []
        for i in range(0, len(texts), batch):
            out.extend(list(model.embed(texts[i:i + batch])))
        return [list(map(float, v)) for v in out]
    return embed


def stub_embedder(dim=mil.EMBED_DIM):
    """Deterministic stand-in so the harness runs without the model."""
    def embed(texts):
        vecs = []
        for t in texts:
            seed = 0
            for ch in t.encode("utf-8"):
                seed = (seed * 131 + ch) % 1000003
            vec = [((seed * (i + 7)) % 1000) / 1000.0 - 0.5 for i in range(dim)]
            vecs.append(vec)
        return vecs
    return embed


def load_rows(macro_path, company_path=None, date_prefix=None):
    """Read macro rows (and, when given, the company channel's alias hits).

    SPEC-OPEN 2: the alias bits come from the company channel; this joins on
    (gkg_record_id, url), which the pre-registration does not fix.
    """
    import pandas as pd
    macro = pd.read_parquet(macro_path)
    if date_prefix:
        macro = macro[macro["date"].astype(str).str.startswith(str(date_prefix))]
    rows = macro.to_dict("records")
    if company_path:
        company = pd.read_parquet(company_path)
        if date_prefix:
            company = company[company["date"].astype(str).str.startswith(
                str(date_prefix))]
        alias_by_key = {}
        for r in company.to_dict("records"):
            key = (str(r.get("gkg_record_id")), str(r.get("url")))
            tickers = mil._as_list(r.get("tickers"))
            if tickers:
                alias_by_key.setdefault(key, set()).update(tickers)
        for r in rows:
            key = (str(r.get("gkg_record_id")), str(r.get("url")))
            if key in alias_by_key:
                r["tickers"] = sorted(alias_by_key[key])
    return rows


def day_windows(rows, day_fn=mil.day_key):
    """Rows grouped by day, each day carrying the previous day as the 24h
    dedup tail so a duplicate that straddles midnight is still caught."""
    by_day = {}
    for r in rows:
        by_day.setdefault(day_fn(r), []).append(r)
    return by_day


def check_shapes(instances, lag_days=0):
    """The frozen shapes, checked on real output."""
    problems = []
    for inst in instances:
        if len(inst["centroid"]) != mil.EMBED_DIM:
            problems.append("centroid dims %d" % len(inst["centroid"]))
        norm = mil._l2(inst["centroid"])
        # NaN/inf compare False against the tolerance, so test finiteness
        # explicitly (F-1045e-1)
        if not math.isfinite(norm) or abs(norm - 1.0) > 1e-6:
            problems.append("centroid not unit: %.6f" % norm)
        if len(inst["alias_onehot"]) != mil.ALIAS_DIM:
            problems.append("alias bits %d" % len(inst["alias_onehot"]))
        try:
            if len(mil.instance_vector(inst)) != mil.BAG_INSTANCE_DIM:
                problems.append("instance vector dims")
        except ValueError as exc:
            problems.append(str(exc))
        if inst["cluster"] == -1 and not inst["singleton"]:
            problems.append("noise point not preserved as a singleton")
        # row-day membership: a row belongs to the instance day its
        # availability cutoff assigns it to, never to another day's instance
        if inst.get("day") is not None:
            for r in inst["rows"]:
                if mil.availability_day(r, lag_days) != inst["day"]:
                    problems.append("row available on day %s in a day %s instance"
                                    % (mil.availability_day(r, lag_days),
                                       inst["day"]))
                    break
    return problems


def run(rows, tickers, embedder, text_fn, days=None, day_fn=mil.day_key,
        theme_map=None, lag_days=0):
    by_day = day_windows(rows, day_fn)
    # the days to build are the days the availability rule assigns rows to, not
    # the UTC source days: a late row on the last source day belongs to the
    # next instance day and must still be built (F-1045c-2)
    assigned = sorted({mil.availability_day(r, lag_days) for r in rows})
    keys = list(assigned)
    sampled = False
    if days:
        # evenly spread days across the year, so the sample is not one season
        if len(keys) > days:
            sampled = True
            step = len(keys) / float(days)
            keys = [keys[int(i * step)] for i in range(days)]
    build_days = set(keys)
    report = []
    # one URL dedup history for the whole run, so first-seen survives every
    # daily build instead of restarting at each batch (F-1045-4)
    url_seen = {}
    # the embedding dedup keeps its 24h survivors across builds too, so a
    # near-duplicate pair straddling midnight is compared (F-1045c-3)
    emb_seen = []
    last_selected = max(build_days) if build_days else None
    for d in assigned:
        # nothing after the last selected day can affect a built day, so the
        # sampled-out tail is not embedded at all
        if last_selected is not None and d > last_selected:
            break
        # the window reaches back far enough that a lagged run still sees the
        # rows whose availability day is d (a row can be up to lag+1 days old)
        window = []
        for back in range(lag_days + 1, -1, -1):
            window.extend(by_day.get(d - back, []))
        if not window:
            continue
        if d not in build_days:
            # Sampled-out days still consume both URL and embedding survivors,
            # so later selected days dedup as they would in a full run. Keep
            # the history changes staged until embedding/dedup succeeds.
            staged_url = mil.StagedSeen(url_seen)
            day_rows, _ = mil.dedup_by_url(
                mil.rows_for_instance_day(window, d, lag_days=lag_days),
                seen=staged_url)
            staged_emb = list(emb_seen)
            embedded = mil.embed_rows(day_rows, text_fn, embedder)
            _, _ = mil.dedup_by_embedding(embedded, history=staged_emb)
            url_seen.update(staged_url)
            emb_seen[:] = staged_emb
            continue
        try:
            # the previous days are in the window because a late row on day d-1
            # belongs to day d's instance; the assignment is by availability
            # day, so no row is duplicated across days
            instances, stats = mil.build_daily_instances(
                window, tickers, embedder=embedder, text_fn=text_fn,
                theme_map=theme_map, instance_day=d, lag_days=lag_days,
                url_seen=url_seen, emb_seen=emb_seen)
        except mil.SpecOpen as exc:
            return {"blocked": str(exc), "days_run": len(report),
                    "per_day": report}
        problems = check_shapes(instances, lag_days=lag_days)
        report.append({
            "day": d,
            "instances": len(instances),
            "clusters": stats["clusters"],
            "singletons": stats["singletons"],
            "groups": stats["grouping"]["groups"],
            "rows_kept": stats["url_dedup"]["kept"],
            "problems": problems[:5],
        })
    counts = [r["instances"] for r in report]
    built = {r["day"] for r in report}
    missing = [d for d in assigned if d not in built]
    # a selected day that produced no instance run is never excused by sampling
    selected_missing = sorted(build_days - built)
    summary = {
        "days_run": len(report),
        "days_scored": sum(1 for c in counts if c > 0),
        "instances_total": sum(counts),
        "instances_scored": sum(counts),
        "instances_per_day_min": min(counts) if counts else 0,
        "instances_per_day_max": max(counts) if counts else 0,
        "instances_per_day_mean": (sum(counts) / float(len(counts))) if counts else 0,
        "expected_per_day": 120,
        "singletons_total": sum(r["singletons"] for r in report),
        "shape_problems": sum(len(r["problems"]) for r in report),
        # coverage: every day the availability rule assigns rows to must be
        # built, unless the run is a deliberate sample (F-1045c-2)
        "assigned_days": len(assigned),
        "days_built": len(built),
        "days_missing": len(missing),
        "missing_days": missing[:10],
        "sampled": sampled,
        "selected_missing_days": selected_missing[:10],
        "lag_days": lag_days,
        "per_day": report,
    }
    # an empty run is never a pass: at least one instance must actually have
    # been built and shape-checked, or check_shapes([]) == [] reads as clean
    # while nothing was scored at all (F-1045-1)
    summary["ok"] = (summary["days_run"] >= 1
                     and summary["days_scored"] >= 1
                     and summary["instances_scored"] >= 1
                     and summary["shape_problems"] == 0
                     and not selected_missing
                     and (sampled or not missing))
    return summary


def lag_sensitivity(rows, tickers, embedder, text_fn, days=None,
                    theme_map=None, lags=(0, 1, 2)):
    """The pre-registration requires the 0/1/2-day lag sensitivity check
    before the lag is fixed. It reports; it does not choose."""
    out = {}
    for lag in lags:
        res = run(rows, tickers, embedder, text_fn, days=days,
                  theme_map=theme_map, lag_days=lag)
        out[str(lag)] = {
            "days_run": res.get("days_run", 0),
            "days_scored": res.get("days_scored", 0),
            "instances_per_day_mean": res.get("instances_per_day_mean", 0),
            "instances_total": res.get("instances_total", 0),
            "instances_scored": res.get("instances_scored", 0),
            "shape_problems": res.get("shape_problems", 0),
            # a lag that built no instance at all has not been validated, so
            # its run cannot report ok (F-1045-6)
            "ok": bool(res.get("ok", False))
                  and res.get("instances_scored", 0) >= 1,
        }
    return out


def self_test():
    """Exercise the harness without data, a model or the network."""
    rows = []
    for day in range(20000, 20003):
        for i in range(60):
            rows.append({
                "gkg_record_id": "r%d_%d" % (day, i),
                "date": "2024%02d%02d%02d%02d%02d" % (5, 1 + (day % 3), 10,
                                                      i % 60, 0),
                "stream": "en", "source": "ex.com",
                "url": "https://ex.com/%d/%d" % (day, i),
                "themes": ["ENV_OIL"] if i % 2 else ["TOURISM"],
                "families": ["energy"] if i % 2 else ["tourism"],
                "geo": ["Egypt"], "tone": -2.0 if i % 2 else 0.5,
                "word_count": 100,
            })
    tickers = mil.alias_tickers(os.path.join(os.path.dirname(HERE),
                                             "evaluation",
                                             "gdelt_alias_table.csv"))
    theme_map = mil.theme_family_map(os.path.join(os.path.dirname(HERE),
                                                  "evaluation",
                                                  "gdelt_macro_themes.csv"))
    out = run(rows, tickers, stub_embedder(), text_for_row("themes+geo+source"),
              theme_map=theme_map)
    assert out["days_run"] > 0, out
    assert out["shape_problems"] == 0, out
    assert out["ok"], out
    print(json.dumps({k: v for k, v in out.items() if k != "per_day"},
                     indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--macro")
    ap.add_argument("--company")
    ap.add_argument("--tickers", default=os.path.join(
        os.path.dirname(HERE), "evaluation", "gdelt_alias_table.csv"))
    ap.add_argument("--text", default="themes+geo+source",
                    choices=PROVISIONAL_TEXT_PRESETS)
    ap.add_argument("--embedder", default="stub", choices=("stub", "fastembed"))
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--lag", type=int, default=0,
                    help="availability lag in days (0/1/2); -1 runs all three")
    ap.add_argument("--date-prefix")
    ap.add_argument("--themes", default=os.path.join(
        os.path.dirname(HERE), "evaluation", "gdelt_macro_themes.csv"))
    ap.add_argument("--out")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    if not args.macro:
        ap.error("--macro is required unless --self-test")
    tickers = mil.alias_tickers(args.tickers)
    rows = load_rows(args.macro, args.company, args.date_prefix)
    embedder = stub_embedder() if args.embedder == "stub" else fastembed_embedder()
    theme_map = mil.theme_family_map(args.themes) if os.path.exists(args.themes) else None
    if args.lag == -1:
        out = {"lag_sensitivity": lag_sensitivity(
            rows, tickers, embedder, text_for_row(args.text), days=args.days,
            theme_map=theme_map)}
        # every lag must have built and shape-checked at least one instance
        out["ok"] = (bool(out["lag_sensitivity"])
                     and all(v["ok"] and v["instances_scored"] >= 1
                             for v in out["lag_sensitivity"].values()))
    else:
        out = run(rows, tickers, embedder, text_for_row(args.text),
                  days=args.days, theme_map=theme_map, lag_days=args.lag)
    out["provisional_text_preset"] = args.text
    out["note"] = ("provisional: the embedding text field is an open point of "
                   "the pre-registration; this run is a shape check, not a "
                   "spec-conformant run")
    text = json.dumps(out, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    print(text)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
