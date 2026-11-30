#!/usr/bin/env python3
"""Tests for scripts/ins_macro_news_mil.py (INS-MIL-BUILD-001).

Standalone, stdlib only, synthetic rows and vectors, no network. Every frozen
value asserted here is copied from docs/ins-macro-news-001-preregistration.md
section 6 (PR #850 + #853), so an accidental edit to the module fails a test
instead of silently changing the pre-registration.

Run: python3 scripts/test_ins_macro_news_mil.py
"""
import importlib.util
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


def load(name, fn):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, "scripts", fn))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


mil = load("ins_macro_news_mil", "ins_macro_news_mil.py")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def vec(seed, dim=384):
    """Deterministic pseudo-vector, unit length."""
    out = []
    x = seed * 2654435761 % 4294967296
    for _ in range(dim):
        x = (1103515245 * x + 12345) % 2147483648
        out.append((x / 2147483648.0) - 0.5)
    return mil.unit(out)


def near(base, eps=0.01):
    out = list(base)
    out[0] += eps
    return mil.unit(out)


def row(ts, url="https://ex.com/a", tone=0.0, families=("energy",),
        themes=("ENV_OIL",), stream="en", **kw):
    r = {"gkg_record_id": url, "date": ts, "stream": stream, "source": "ex.com",
         "url": url, "themes": list(themes), "families": list(families),
         "geo": ["Egypt"], "tone": tone, "positive": 0.0, "negative": 0.0,
         "word_count": 100}
    r.update(kw)
    return r


def blob(center, n, spread=0.05):
    """A dense 4-d blob. Deterministic: a fixed lattice plus a tiny offset."""
    pts = []
    for i in range(n):
        p = list(center)
        p[0] += spread * ((i % 3) - 1) + 0.003 * i
        p[1] += spread * ((i // 3) - 1)
        p[2] += spread * (((i + 1) % 3) - 1)
        pts.append(p)
    return pts


# --------------------------------------------------------------------------
# frozen values (pre-registration section 6)
# --------------------------------------------------------------------------
check("frozen embed dim", mil.EMBED_DIM == 384, mil.EMBED_DIM)
check("frozen alias dim", mil.ALIAS_DIM == 38, mil.ALIAS_DIM)
check("frozen instance dim", mil.BAG_INSTANCE_DIM == 424, mil.BAG_INSTANCE_DIM)
check("frozen min_cluster_size", mil.HDBSCAN_MIN_CLUSTER_SIZE == 5)
check("frozen min_samples", mil.HDBSCAN_MIN_SAMPLES == 1)
check("frozen metric", mil.HDBSCAN_METRIC == "euclidean")
check("frozen method", mil.HDBSCAN_CLUSTER_SELECTION_METHOD == "eom")
check("frozen epsilon", mil.HDBSCAN_CLUSTER_SELECTION_EPSILON == 0.0)
check("frozen cosine dedup", mil.EMBED_DEDUP_COSINE == 0.85)
check("frozen dedup window", mil.EMBED_DEDUP_WINDOW_HOURS == 24)
check("frozen event window", mil.EVENT_WINDOW == (5, 1), mil.EVENT_WINDOW)
check("frozen sector floor", mil.SECTOR_EXPOSURE_FLOOR == 0.30)
check("frozen trailing days", mil.TRAILING_DAYS == 30)
check("frozen large instance", mil.LARGE_INSTANCE_MIN == 10)
check("twelve signal columns", len(mil.SIGNAL_COLUMNS) == 12,
      len(mil.SIGNAL_COLUMNS))
check("signal column names", mil.SIGNAL_COLUMNS == (
    "alias_present", "sector_flag", "theme_spike", "tone_negative",
    "tone_positive", "count_spike", "llm_anomaly", "llm_severity_high",
    "geo_core", "singleton", "large_instance", "multi_family"),
      mil.SIGNAL_COLUMNS)

# --------------------------------------------------------------------------
# tone buckets (frozen boundaries)
# --------------------------------------------------------------------------
cases = [(-9.0, "T1"), (-3.0, "T1"), (-2.999, "T2"), (-1.0, "T2"),
         (-0.999, "T3"), (0.0, "T3"), (0.999, "T3"), (1.0, "T4"),
         (2.999, "T4"), (3.0, "T5"), (9.0, "T5")]
for tone, want in cases:
    got = mil.tone_bucket(tone)
    check("tone bucket %s" % tone, got == want, "%s != %s" % (got, want))
try:
    mil.tone_bucket(None)
    check("tone bucket rejects None", False)
except ValueError:
    check("tone bucket rejects None", True)

# --------------------------------------------------------------------------
# Stage 1a: canonical URL and first-seen dedup across both streams
# --------------------------------------------------------------------------
check("canonical strips tracking and folds http into https",
      mil.canonical_url("HTTP://Ex.com/Path/?utm_source=x&b=2&a=1#frag")
      == "https://ex.com/Path?a=1&b=2",
      mil.canonical_url("HTTP://Ex.com/Path/?utm_source=x&b=2&a=1#frag"))
check("canonical drops the fragment so anchors are one document",
      mil.canonical_url("https://ex.com/a#one")
      == mil.canonical_url("https://ex.com/a#two") == "https://ex.com/a",
      (mil.canonical_url("https://ex.com/a#one"),
       mil.canonical_url("https://ex.com/a#two")))
check("two anchors on one page hash as one document",
      mil.url_hash("https://ex.com/a#one") == mil.url_hash("https://ex.com/a#two"))
check("canonical drops trailing slash",
      mil.canonical_url("https://ex.com/a/") == "https://ex.com/a")
check("canonical same across streams",
      mil.url_hash("https://ex.com/a") == mil.url_hash("http://EX.com/a/"))
rows = [
    row("20240501000000", url="https://ex.com/a", stream="translation"),
    row("20240501000500", url="https://ex.com/a", stream="en"),
    row("20240501000600", url="https://ex.com/b", stream="en"),
]
kept, stats = mil.dedup_by_url(rows)
check("url dedup keeps first-seen", len(kept) == 2, len(kept))
check("url dedup keeps the earlier row",
      kept[0]["date"] == "20240501000000" and kept[0]["stream"] == "translation",
      kept[0])
check("url dedup counts", stats["dropped_duplicate_url"] == 1, stats)

# --------------------------------------------------------------------------
# Stage 1b: embedding dedup (cosine > 0.85 in 24h)
# --------------------------------------------------------------------------
base = vec(7)
rows = [
    dict(row("20240501000000", url="u1"), vector=base),
    dict(row("20240501010000", url="u2"), vector=near(base, 0.01)),   # dup
    dict(row("20240502020000", url="u3"), vector=near(base, 0.01)),   # >24h later
]
kept, stats = mil.dedup_by_embedding(rows)
check("embedding dedup drops near-duplicate", len(kept) == 2, len(kept))
check("embedding dedup keeps the later copy outside the window",
      [r["url"] for r in kept] == ["u1", "u3"], [r["url"] for r in kept])
far = vec(11)
rows = [dict(row("20240501000000", url="u1"), vector=base),
        dict(row("20240501010000", url="u2"), vector=far)]
kept, _ = mil.dedup_by_embedding(rows)
check("embedding dedup keeps unrelated rows", len(kept) == 2, len(kept))

# --------------------------------------------------------------------------
# Stage 2: embeddings
# --------------------------------------------------------------------------
check("embed_rows normalizes to unit length",
      abs(mil._l2(mil.embed_rows(
          [row("20240501000000")],
          lambda r: "text",
          lambda texts: [[0.5] * 384])[0]["vector"]) - 1.0) < 1e-9)
try:
    mil.embed_rows([row("20240501000000")], lambda r: "t",
                   lambda texts: [[0.5] * 10])
    check("embed_rows rejects wrong dim", False)
except ValueError:
    check("embed_rows rejects wrong dim", True)
for bad in (float("nan"), float("inf"), float("-inf")):
    try:
        mil.embed_rows([row("20240501000000")], lambda r: "t",
                       lambda texts, b=bad: [[0.5] * 383 + [b]])
        check("embed_rows rejects non-finite component %r" % bad, False)
    except ValueError:
        check("embed_rows rejects non-finite component %r" % bad, True)
_seen = {}
_nan_tickers = mil.alias_tickers(os.path.join(ROOT, "evaluation",
                                              "gdelt_alias_table.csv"))
_nan_msg = ""
try:
    mil.build_daily_instances([row("20240501000000", url="u-nan")], _nan_tickers,
                              embedder=lambda texts: [[float("nan")] * 384],
                              text_fn=lambda r: "t", url_seen=_seen)
    check("non-finite embedding aborts build before history commit", False)
except ValueError as exc:
    _nan_msg = str(exc)
    check("non-finite embedding aborts build before history commit",
          "non-finite" in _nan_msg and "u-nan" not in _seen and not _seen,
          (_nan_msg, _seen))
check("finite embedding still normalizes after non-finite guard",
      abs(mil._l2(mil.embed_rows([row("20240501000000")], lambda r: "t",
          lambda texts: [[0.25] * 384])[0]["vector"]) - 1.0) < 1e-9)
try:
    mil.embed_text(row("20240501000000"))
    check("embed_text refuses to guess the text field", False)
except mil.SpecOpen:
    check("embed_text refuses to guess the text field", True)

# theme-family map: the dominant family wins when a row matches several
tmap = mil.theme_family_map(os.path.join(ROOT, "evaluation",
                                         "gdelt_macro_themes.csv"))
check("theme map loads the verified families", tmap.get("ENV_OIL") == "energy"
      and tmap.get("ECON_INFLATION") == "monetary_fx", len(tmap))
multi_row = {"families": ["energy", "monetary_fx"],
             "themes": ["ENV_OIL", "ECON_OILPRICE", "ECON_INFLATION"],
             "_theme_to_family": tmap}
check("dominant family is the one with the most matched themes",
      mil.row_family(multi_row) == "energy", mil.row_family(multi_row))
check("without a map the first family in order is used",
      mil.row_family({"families": ["monetary_fx", "energy"],
                      "themes": ["ENV_OIL"]}) == "energy",
      mil.row_family({"families": ["monetary_fx", "energy"], "themes": ["ENV_OIL"]}))
check("a row with no family is dropped by grouping",
      mil.row_family({"families": [], "themes": []}) is None)
check("attach_theme_map leaves the row usable",
      mil.attach_theme_map([multi_row], tmap)[0]["_theme_to_family"] is tmap)

# --------------------------------------------------------------------------
# Stage 3: grouping and unit-norm group averages
# --------------------------------------------------------------------------
rows = [
    dict(row("20240501000000", url="a", tone=-2.0, families=["energy"],
             themes=["ENV_OIL"]), vector=vec(1)),
    dict(row("20240501000100", url="b", tone=-2.5, families=["energy"],
             themes=["ENV_OIL"]), vector=vec(2)),
    dict(row("20240501000200", url="c", tone=0.5, families=["tourism"],
             themes=["TOURISM"]), vector=vec(3)),
]
groups, gstats = mil.group_rows(rows)
check("grouping keys are (family, tone bucket)",
      sorted(groups) == [("energy", "T2"), ("tourism", "T3")], sorted(groups))
check("grouping counts", gstats["rows_grouped"] == 3 and gstats["groups"] == 2,
      gstats)
gvecs = mil.group_vectors(groups)
for key, v in gvecs.items():
    check("group average %s is unit norm" % (key,),
          abs(mil._l2(v) - 1.0) < 1e-9, mil._l2(v))

# --------------------------------------------------------------------------
# Stage 4: HDBSCAN (frozen parameters, pure stdlib)
# --------------------------------------------------------------------------
pts = blob([1.0, 0.0, 0.0, 0.0], 8) + blob([0.0, 1.0, 0.0, 0.0], 8)
labels = mil.hdbscan_labels(pts)
check("hdbscan finds the two dense blobs",
      len({l for l in labels if l != -1}) == 2, labels)
check("hdbscan clusters the bulk of both blobs",
      sum(1 for l in labels if l != -1) >= 12, labels)
check("hdbscan blobs do not share a label",
      not (set(labels[:8]) & set(labels[8:]) - {-1}), labels)

outlier = [5.0, 5.0, 5.0, 5.0]
labels2 = mil.hdbscan_labels(pts + [outlier])
check("hdbscan marks the far point as noise", labels2[-1] == -1, labels2)
check("hdbscan keeps the far point out of every cluster", labels2[-1] == -1,
      labels2)

check("hdbscan degenerate small input is all noise",
      mil.hdbscan_labels([[0.0, 0.0]] * 3) == [-1, -1, -1])
check("hdbscan empty input", mil.hdbscan_labels([]) == [])
try:
    mil.hdbscan_labels(pts, cluster_selection_method="leaf")
    check("hdbscan refuses a non-frozen method", False)
except NotImplementedError:
    check("hdbscan refuses a non-frozen method", True)

# all-noise input stays all noise (the feed cannot carry exact duplicates:
# embedding dedup removes anything above cosine 0.85 upstream)
labels3 = mil.hdbscan_labels([[0.0, 0.0, 0.0], [0.0, 0.0, 0.1],
                              [0.0, 0.1, 0.0], [0.1, 0.0, 0.0],
                              [0.0, 0.0, 0.2], [0.2, 0.0, 0.0]])
check("hdbscan returns noise for a loose scatter",
      all(l == -1 for l in labels3), labels3)

# --------------------------------------------------------------------------
# Stage 5: bag instances and the 424-dim shape
# --------------------------------------------------------------------------
tickers = mil.alias_tickers(os.path.join(ROOT, "evaluation",
                                         "gdelt_alias_table.csv"))
check("alias universe is the frozen 38", len(tickers) == 38, len(tickers))
check("alias universe order starts with ACGC", tickers[0] == "ACGC", tickers[0])

groups = {}
for i in range(5):
    key = ("energy", "T%d" % (i + 1))
    groups[key] = [
        dict(row("2024050100%02d00" % i, url="e%d_%d" % (i, j), tone=-2.0,
                 families=["energy"], themes=["ENV_OIL"],
                 tickers=["ETEL"] if i == 0 else []), vector=vec(100))
        for j in range(2)
    ]
for i in range(5):
    key = ("tourism", "T%d" % (i + 1))
    groups[key] = [
        dict(row("2024050101%02d00" % i, url="t%d_%d" % (i, j), tone=0.5,
                 families=["tourism"], themes=["TOURISM"]), vector=vec(200))
        for j in range(2)
    ]
noise_key = ("health", "T3")
groups[noise_key] = [dict(row("20240501020000", url="h0", tone=0.0,
                             families=["health"], themes=["HEALTH_PANDEMIC"]),
                          vector=vec(300))]
gvecs = {k: mil.group_vectors({k: v})[k] for k, v in groups.items()}
keys = list(gvecs.keys())
labels = [0] * 5 + [1] * 5 + [-1]
instances = mil.build_instances(groups, gvecs, labels, tickers, day=20000)
check("one instance per cluster plus one per noise group", len(instances) == 3,
      len(instances))
check("noise group is a preserved singleton",
      [i["singleton"] for i in instances] == [False, False, True],
      [i["singleton"] for i in instances])
check("real clusters come before noise singletons",
      [i["cluster"] for i in instances] == [0, 1, -1],
      [i["cluster"] for i in instances])
for inst in instances:
    v = mil.instance_vector(inst)
    check("bag instance is 424 dims", len(v) == 424, len(v))
    check("centroid is unit norm", abs(mil._l2(inst["centroid"]) - 1.0) < 1e-9)
    check("alias one-hot is 38 bits", len(inst["alias_onehot"]) == 38)
    check("count matches the instance's rows", inst["count"] == len(inst["rows"]))
energy_inst = instances[0]
check("energy instance counts its rows", energy_inst["count"] == 10,
      energy_inst["count"])
check("energy instance mean tone", abs(energy_inst["mean_tone"] + 2.0) < 1e-9,
      energy_inst["mean_tone"])
check("energy instance carries the alias bits",
      energy_inst["alias_onehot"][tickers.index("ETEL")] == 1,
      energy_inst["alias_onehot"][:3])
check("tourism instance carries no alias bits",
      sum(instances[1]["alias_onehot"]) == 0, instances[1]["alias_onehot"][:3])
check("bag instance vector layout: centroid then count then tone then alias",
      mil.instance_vector(energy_inst)[384] == 10.0 and
      abs(mil.instance_vector(energy_inst)[385] + 2.0) < 1e-9,
      mil.instance_vector(energy_inst)[383:387])

# --------------------------------------------------------------------------
# Section 3: the 12 signals
# --------------------------------------------------------------------------
inst = {
    "day": 20000, "cluster": 0, "singleton": False, "groups": [("energy", "T2")],
    "count": 12, "mean_tone": -2.0,
    "alias_onehot": [1] + [0] * 37,
    "rows": [
        dict(row("20240501000000", tone=-2.0, families=["energy"],
                 themes=["ENV_OIL"], geo=["Egypt"], llm_anomaly=True,
                 llm_severity=5)),
        dict(row("20240501000100", tone=-2.0, families=["energy", "monetary_fx"],
                 themes=["ENV_OIL"], geo=["Cairo"])),
    ],
}
ctx = {
    "theme_family_z": {"energy": 2.5},
    "group_count_z": {("energy", "T2"): 2.4},
    "sector_exposure": {"energy": 0.5},
}
sig = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(inst, ctx)))
check("alias_present", sig["alias_present"] == 1, sig)
check("sector_flag above the 0.30 floor", sig["sector_flag"] == 1, sig)
check("theme_spike", sig["theme_spike"] == 1, sig)
check("tone_negative", sig["tone_negative"] == 1 and sig["tone_positive"] == 0, sig)
check("count_spike", sig["count_spike"] == 1, sig)
check("llm_anomaly", sig["llm_anomaly"] == 1, sig)
check("llm_severity_high", sig["llm_severity_high"] == 1, sig)
check("geo_core", sig["geo_core"] == 1, sig)
check("singleton", sig["singleton"] == 0, sig)
check("large_instance", sig["large_instance"] == 1, sig)
check("multi_family", sig["multi_family"] == 1, sig)

# sector floor is inclusive and a missing exposure is not a sector
sig2 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(
    inst, {"sector_exposure": {"energy": 0.30}})))
check("sector_flag at exactly 0.30", sig2["sector_flag"] == 1, sig2)
sig3 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(
    inst, {"sector_exposure": {"energy": 0.29}})))
check("sector_flag below 0.30", sig3["sector_flag"] == 0, sig3)
sig4 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(inst, {})))
check("sector_flag without a map", sig4["sector_flag"] == 0, sig4)

# count_spike takes the MAX over member groups (PR #853)
multi = dict(inst)
multi["groups"] = [("energy", "T2"), ("energy", "T3")]
sig5 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(multi, {
    "group_count_z": {("energy", "T2"): 0.4, ("energy", "T3"): 3.1}})))
check("count_spike uses the member maximum", sig5["count_spike"] == 1, sig5)
sig6 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(multi, {
    "group_count_z": {("energy", "T2"): 0.4}})))
check("count_spike skips undefined members", sig6["count_spike"] == 0, sig6)
sig7 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(multi, {})))
check("count_spike is not set when all members are undefined",
      sig7["count_spike"] == 0, sig7)
sig8 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(multi, {
    "group_count_z": {("energy", "T2"): 0.4, ("energy", "T3"): None}})))
check("count_spike with one defined low and one undefined",
      sig8["count_spike"] == 0, sig8)

# singleton instance
sing = dict(inst)
sing["singleton"] = True
sing["cluster"] = -1
sig9 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(sing, ctx)))
check("singleton signal", sig9["singleton"] == 1, sig9)

# tone_positive
pos = dict(inst)
pos["mean_tone"] = 1.0
sig10 = dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(pos, ctx)))
check("tone_positive at +1", sig10["tone_positive"] == 1 and
      sig10["tone_negative"] == 0, sig10)

# --------------------------------------------------------------------------
# trailing z-scores
# --------------------------------------------------------------------------
counts = {d: 10 + (d % 5) for d in range(100, 130)}
counts[130] = 25
z = mil.trailing_z(counts, 130)
check("trailing_z computes a spike", z is not None and z > 2.0, z)
check("trailing_z is None without history",
      mil.trailing_z({130: 5}, 130) is None)
check("trailing_z is None on zero spread",
      mil.trailing_z({d: 4 for d in range(100, 131)}, 130) is None)
baseline = [10 + (d % 5) for d in range(100, 130)]
mu = sum(baseline) / 30.0
sd = math.sqrt(sum((x - mu) ** 2 for x in baseline) / 29.0)
expected = (25 - mu) / sd
check("trailing_z uses the preceding 30 days only",
      abs(mil.trailing_z(counts, 130) - expected) < 1e-9,
      (mil.trailing_z(counts, 130), expected))
with_today = baseline + [25]
mu2 = sum(with_today) / 31.0
sd2 = math.sqrt(sum((x - mu2) ** 2 for x in with_today) / 30.0)
check("a baseline that included the current day would give a different z",
      abs((25 - mu2) / sd2 - expected) > 0.5,
      ((25 - mu2) / sd2, expected))

# --------------------------------------------------------------------------
# availability cutoff, instance day, canonical ports, dominant family
# --------------------------------------------------------------------------
inside = row("20240501%02d0000" % 13)     # 13:00 UTC = 15:00 EET, on the line
after = row("20240501%02d0000" % 14)      # 14:00 UTC = 16:00 EET, too late
early = row("20240501%02d0000" % 9)
day_20000 = mil.day_key(inside)
kept = mil.available_for_day([inside, after, early], day_20000)
check("availability cutoff keeps rows ingested by 15:00 EET",
      kept == [inside, early], len(kept))
check("a one-day lag shifts the cutoff back",
      mil.available_for_day([inside], day_20000, lag_days=1) == [], "lag 1")
check("the cutoff is inclusive at exactly 15:00 EET",
      inside in mil.available_for_day([inside], day_20000))

# the availability cutoff and the instance day are separate tests: a row the
# cutoff excludes from its own day is not lost, it belongs to the next day
late = row("20240501200000")    # 20:00 UTC = 22:00 EET, after the cutoff
check("a row before the cutoff belongs to its own instance day",
      mil.availability_day(inside) == mil.day_key(inside),
      mil.availability_day(inside))
check("a row after the cutoff belongs to the next instance day",
      mil.availability_day(after) == mil.day_key(after) + 1,
      mil.availability_day(after))
check("a late evening row belongs to the next instance day",
      mil.availability_day(late) == mil.day_key(late) + 1,
      mil.availability_day(late))
check("a lag shifts the instance day back by the lag",
      mil.availability_day(inside, lag_days=2) == mil.day_key(inside) + 2,
      mil.availability_day(inside, lag_days=2))
check("the instance-day assignment keeps every row exactly once",
      mil.rows_for_instance_day([inside, after, early], day_20000)
      == [inside, early]
      and mil.rows_for_instance_day([inside, after, early], day_20000 + 1)
      == [after],
      (mil.rows_for_instance_day([inside, after, early], day_20000),
       mil.rows_for_instance_day([inside, after, early], day_20000 + 1)))

# the URL dedup history outlives one daily build, and only kept rows enter it
hist = {}
kept1, _ = mil.dedup_by_url([row("20240501100000", url="https://ex.com/x")],
                            seen=hist)
kept2b, _ = mil.dedup_by_url([row("20240502100000", url="https://ex.com/x/")],
                             seen=hist)
check("url dedup history survives across daily builds",
      len(kept1) == 1 and kept2b == [], (len(kept1), kept2b))
hist2 = {}
mil.dedup_by_url([row("20240501100000", url="https://ex.com/z"),
                  row("20240501110000", url="https://ex.com/z")], seen=hist2)
check("a dropped row does not reserve its hash",
      len(hist2) == 1, hist2)
hist3 = {}
mil.build_daily_instances(
    [row("20240501200000", url="https://ex.com/v")], tickers,
    embedder=lambda texts: [vec(1) for _ in texts],
    text_fn=lambda r: "t",
    instance_day=mil.day_key(row("20240501200000")), url_seen=hist3)
check("a row assigned to another day never enters the dedup history",
      hist3 == {}, hist3)
kept_late, _ = mil.dedup_by_url([row("20240501200000", url="https://ex.com/v")],
                                seen=hist3)
check("the row a later day keeps was not suppressed", len(kept_late) == 1)

check("a non-default port stays in the canonical URL",
      mil.canonical_url("http://ex.com:8080/a")
      == "https://ex.com:8080/a", mil.canonical_url("http://ex.com:8080/a"))
check("a default http port is stripped before the https fold",
      mil.canonical_url("http://ex.com:80/a") == "https://ex.com/a",
      mil.canonical_url("http://ex.com:80/a"))
check("a default https port is stripped",
      mil.canonical_url("https://ex.com:443/a") == "https://ex.com/a",
      mil.canonical_url("https://ex.com:443/a"))

mixed = dict(inst)
mixed["rows"] = [
    dict(row("20240501000000", families=["tourism"], themes=["TOURISM"],
             tone=-2.0)),
    dict(row("20240501000100", families=["energy"], themes=["ENV_OIL"],
             tone=-2.0)),
    dict(row("20240501000200", families=["energy"], themes=["ENV_OIL"],
             tone=-2.0)),
]
mixed_ctx = {"sector_exposure": {"energy": 0.9, "tourism": 0.0},
             "theme_family_z": {"energy": 3.0, "tourism": 0.0}}
mixed_sig = dict(zip(mil.SIGNAL_COLUMNS,
                     mil.instance_signals(mixed, mixed_ctx)))
check("the dominant family is aggregated over all rows, not rows[0]",
      mixed_sig["sector_flag"] == 1 and mixed_sig["theme_spike"] == 1,
      mixed_sig)

# --------------------------------------------------------------------------
# daily bag and walk-forward scaffolding
# --------------------------------------------------------------------------
by_day = {d: [{"day": d, "cluster": 0, "singleton": False, "groups": [],
               "count": 1, "mean_tone": 0.0, "alias_onehot": [0] * 38,
               "centroid": vec(1), "rows": [row("20240501000000")]}]
          for d in range(100, 140)}
bag = mil.bag_for_cutoff(by_day, 110)
check("bag covers [t-5, t-1]", len(bag) == 5, len(bag))
check("bag excludes the cutoff day itself",
      all(i["day"] != 110 for i in bag))
check("lookback days are the frozen window",
      mil.lookback_days(110) == [105, 106, 107, 108, 109], mil.lookback_days(110))
ctx_by_day = {d: {"sector_exposure": {"energy": 0.9 if d % 2 else 0.0},
                  "theme_family_z": {"energy": 3.0 if d % 2 else 0.0},
                  "group_count_z": {}}
              for d in range(100, 140)}
folds = mil.walk_forward([110, 111], by_day, signal_ctx_by_day=ctx_by_day)
check("walk-forward takes each instance's own day context",
      all(f["instances"][0]["day"] != f["cutoff"] for f in folds),
      [f["instances"][0]["day"] for f in folds])
check("walk-forward signals follow the instance day, not the cutoff day",
      [f["instances"][0]["signals"][mil.SIGNAL_COLUMNS.index("sector_flag")]
       for f in folds] == [1, 0],
      [f["instances"][0]["signals"] for f in folds])
check("walk-forward emits one fold per cutoff", len(folds) == 2)
check("walk-forward folds carry 424-dim instance vectors",
      all(len(f["instances"][0]["vector"]) == 424 for f in folds))
check("walk-forward folds carry the 12 signals",
      all(len(f["instances"][0]["signals"]) == 12 for f in folds))

# several noise groups are several singletons, never one pooled instance
noise_groups = {("energy", "T2"): [dict(row("20240501000000", tone=-2.0,
                                            families=["energy"]), vector=vec(1))],
                ("tourism", "T3"): [dict(row("20240501000100", tone=0.5,
                                             families=["tourism"]), vector=vec(2))]}
noise_vecs = {("energy", "T2"): vec(1), ("tourism", "T3"): vec(2)}
noise_inst = mil.build_instances(noise_groups, noise_vecs, [-1, -1], tickers)
check("each noise group is its own singleton instance", len(noise_inst) == 2,
      len(noise_inst))
check("noise instances carry one group each",
      all(len(i["groups"]) == 1 for i in noise_inst),
      [i["groups"] for i in noise_inst])

# --------------------------------------------------------------------------
# year-check harness (plumbing only; no data, no model, no network)
# --------------------------------------------------------------------------
yc = load("ins_macro_news_mil_year_check", "ins_macro_news_mil_year_check.py")
synthetic = []
for day in range(20000, 20004):
    for i in range(60):
        synthetic.append({
            "gkg_record_id": "r%d_%d" % (day, i),
            "date": "2024%02d%02d%02d%02d%02d" % (5, 1 + (day % 3), 10, i % 60, 0),
            "stream": "en", "source": "ex.com",
            "url": "https://ex.com/%d/%d" % (day, i),
            "themes": ["ENV_OIL"] if i % 2 else ["TOURISM"],
            "families": ["energy"] if i % 2 else ["tourism"],
            "geo": ["Egypt"], "tone": -2.0 if i % 2 else 0.5,
            "word_count": 100,
        })
out = yc.run(synthetic, tickers, yc.stub_embedder(),
             yc.text_for_row("themes+geo+source"))
check("year-check harness runs on synthetic rows", out["days_run"] == 3, out["days_run"])
check("year-check reports no shape problems", out["shape_problems"] == 0, out)
check("year-check reports the descriptive expectation",
      out["expected_per_day"] == 120, out["expected_per_day"])
bad = [{"centroid": [0.0] * 10, "alias_onehot": [0] * 38, "cluster": -1,
        "singleton": False, "count": 1, "mean_tone": 0.0, "groups": [],
        "rows": []}]
check("year-check shape checker catches a bad instance",
      len(yc.check_shapes(bad)) >= 3, yc.check_shapes(bad))
mixed_day = dict(instances[0])
mixed_day["day"] = mil.availability_day(instances[0]["rows"][0]) + 1
check("year-check flags a row from another day inside an instance",
      any("row available on day" in p for p in yc.check_shapes([mixed_day])),
      yc.check_shapes([mixed_day]))

# an empty run must never report success (F-1045-1, F-1045-6)
empty = yc.run([], tickers, yc.stub_embedder(), yc.text_for_row("url"))
check("an empty year-check run is not ok",
      empty["ok"] is False and empty["instances_scored"] == 0, empty)
sens_empty = yc.lag_sensitivity([], tickers, yc.stub_embedder(),
                                yc.text_for_row("url"), lags=(0, 1))
check("lag sensitivity with no instances is not ok",
      all(v["ok"] is False and v["instances_scored"] == 0
          for v in sens_empty.values()), sens_empty)

# every lag must actually build instances, not pass vacuously (F-1045-3)
sens = yc.lag_sensitivity(synthetic, tickers, yc.stub_embedder(),
                          yc.text_for_row("themes+geo+source"), lags=(0, 1, 2))
check("every requested lag key is present",
      set(sens.keys()) == {"0", "1", "2"}, sorted(sens))
check("every lag builds and scores instances",
      all(sens[k]["instances_scored"] >= 1 and sens[k]["ok"]
          for k in ("0", "1", "2")),
      sens)
check("a lagged run keeps the per-day counts non-empty",
      all(v["instances_per_day_mean"] > 0 for v in sens.values()), sens)
for preset in yc.PROVISIONAL_TEXT_PRESETS:
    fn = yc.text_for_row(preset)
    check("text preset %s produces text" % preset,
          bool(fn(row("20240501000000", url="https://ex.com/x"))))
try:
    yc.text_for_row("nope")
    check("unknown text preset is refused", False)
except SystemExit:
    check("unknown text preset is refused", True)

# F3: sampled-out day survivors seed embedding dedup for a later selected day.
sampled_rows = [
    row("20240501090000", url="https://ex.com/sample-day-0"),
    row("20240502125900", url="https://ex.com/sample-day-1"),
    row("20240503120000", url="https://ex.com/sample-day-2"),
    row("20240504100000", url="https://ex.com/sample-day-3"),
    row("20240505100000", url="https://ex.com/sample-day-4"),
    row("20240506100000", url="https://ex.com/sample-day-5"),
]
sampled_embedding_stats = []
real_dedup_embedding = mil.dedup_by_embedding
def record_embedding_dedup(rows, *args, **kwargs):
    kept, stats = real_dedup_embedding(rows, *args, **kwargs)
    sampled_embedding_stats.append((
        [r.get("url") for r in rows], stats))
    return kept, stats
mil.dedup_by_embedding = record_embedding_dedup

def sampled_embedder(texts):
    # Selected days 0/1 are distinct; skipped day 2 and selected day 3
    # share an embedding, isolating the required cross-day case.
    out = []
    for text in texts:
        if "sample-day-2" in text or "sample-day-3" in text:
            seed = 21
        elif "sample-day-1" in text:
            seed = 31
        else:
            seed = 37
        out.append(vec(seed))
    return out
try:
    sampled_emb_check = yc.run(
        sampled_rows, tickers, sampled_embedder,
        lambda r: r.get("url", ""), days=4)
finally:
    mil.dedup_by_embedding = real_dedup_embedding
selected_day_url_stats = [stats for urls, stats in sampled_embedding_stats
                          if "https://ex.com/sample-day-3" in urls]
check("sampled-out near-duplicate suppresses later selected-day row",
      sampled_emb_check["sampled"] is True and len(selected_day_url_stats) == 1
      and selected_day_url_stats[0]["input"] == 1
      and selected_day_url_stats[0]["kept"] == 0,
      (sampled_embedding_stats, sampled_emb_check.get("per_day")))

# F4: the harness self-test must reject a run with days built but ok=False.
real_yc_run = yc.run
try:
    yc.run = lambda *args, **kwargs: {"days_run": 1, "shape_problems": 0,
                                      "ok": False}
    try:
        yc.self_test()
        self_test_rejected_false_ok = False
    except AssertionError:
        self_test_rejected_false_ok = True
finally:
    yc.run = real_yc_run
check("year-check self-test asserts the run's ok result",
      self_test_rejected_false_ok)

# --------------------------------------------------------------------------
# INS-FIX-1045c: staged histories, assigned-day coverage, cross-day
# embedding dedup, cached norms
# --------------------------------------------------------------------------
day1 = mil.day_key(row("20240501100000"))

# a build that fails must leave the caller's histories untouched (c-1, c-4)
def boom(texts):
    raise RuntimeError("embedder failed")


hist_fail = {}
emb_fail = []
try:
    mil.build_daily_instances(
        [row("20240501100000", url="https://ex.com/fail")], tickers,
        embedder=boom, text_fn=lambda r: "t", instance_day=day1,
        url_seen=hist_fail, emb_seen=emb_fail)
    check("a failed build leaves the histories unchanged", False)
except RuntimeError:
    check("a failed build leaves the URL history unchanged", hist_fail == {},
          hist_fail)
    check("a failed build leaves the embedding history unchanged",
          emb_fail == [], emb_fail)
kept_retry, _ = mil.dedup_by_url(
    [row("20240501100000", url="https://ex.com/fail")], seen=hist_fail)
check("a retry after a failed build still keeps its rows",
      len(kept_retry) == 1)
hist_noemb = {}
try:
    mil.build_daily_instances(
        [row("20240501100000", url="https://ex.com/noemb")], tickers,
        embedder=None, instance_day=day1, url_seen=hist_noemb)
    check("a build without an embedder is refused", False)
except mil.SpecOpen:
    check("a build without an embedder leaves the URL history unchanged",
          hist_noemb == {}, hist_noemb)

# embedding dedup state crosses the day boundary (c-3)
emb_hist = []
same = lambda texts: [vec(1) for _ in texts]  # noqa: E731
_, st_a = mil.build_daily_instances(
    [row("20240501100000", url="https://ex.com/p1")], tickers,
    embedder=same, text_fn=lambda r: "t", instance_day=day1, emb_seen=emb_hist)
_, st_b = mil.build_daily_instances(
    [row("20240502100000", url="https://ex.com/p2")], tickers,
    embedder=same, text_fn=lambda r: "t", instance_day=day1 + 1,
    emb_seen=emb_hist)
check("an adjacent-day near-duplicate is dropped with the carried state",
      st_a["embedding_dedup"]["kept"] == 1
      and st_b["embedding_dedup"]["kept"] == 0, (st_a, st_b))
_, st_c = mil.build_daily_instances(
    [row("20240502100000", url="https://ex.com/p2")], tickers,
    embedder=same, text_fn=lambda r: "t", instance_day=day1 + 1)
check("without the carried state the pair is invisible to each other",
      st_c["embedding_dedup"]["kept"] == 1, st_c)

# F2: URL history passed to successive builds must suppress duplicates while
# preserving the first-seen timestamp in the caller's history.
url_hist = {}
_, first_url_stats = mil.build_daily_instances(
    [row("20240501100000", url="https://ex.com/cross-day")], tickers,
    embedder=same, text_fn=lambda r: "first", url_seen=url_hist, emb_seen=[])
first_seen_ts = mil._ts_seconds("20240501100000")
_, second_url_stats = mil.build_daily_instances(
    [row("20240502100000", url="https://ex.com/cross-day/")], tickers,
    embedder=same, text_fn=lambda r: "second", url_seen=url_hist, emb_seen=[])
url_key = mil.url_hash("https://ex.com/cross-day")
check("successive daily builds suppress repeated URL and retain first timestamp",
      first_url_stats["url_dedup"]["kept"] == 1
      and second_url_stats["url_dedup"]["kept"] == 0
      and url_hist.get(url_key) == first_seen_ts,
      (first_url_stats, second_url_stats, url_hist.get(url_key)))

# 1045e F1: a NaN centroid norm must record a problem and never report ok.
nan_inst = [{"centroid": [float("nan")] * mil.EMBED_DIM,
             "alias_onehot": [0] * mil.ALIAS_DIM, "cluster": -1,
             "singleton": False, "count": 1, "mean_tone": 0.0, "groups": [],
             "rows": []}]
check("1045e F1: check_shapes flags a NaN centroid",
      any("centroid not unit" in p for p in yc.check_shapes(nan_inst)),
      yc.check_shapes(nan_inst))
try:
    nan_out = yc.run(synthetic, tickers,
                     lambda texts: [[float("nan")] * mil.EMBED_DIM for _ in texts],
                     yc.text_for_row("themes+geo+source"))
    nan_ok = nan_out.get("ok") is not True
except ValueError:
    nan_ok = True  # 1045f F1: non-finite embeddings now raise before build
check("1045e F1: a NaN-producing embedder never reports ok", nan_ok)

# 1045e F2: a build stages only its new URL entries, not a copy of the history.
big_hist = {"h%d" % i: i for i in range(1000)}
staged_probe = mil.StagedSeen(big_hist)
mil.dedup_by_url([row("20240501100000", url="https://ex.com/new-only")],
                 seen=staged_probe)
check("1045e F2: staged URL history holds only the new entries",
      len(staged_probe) == 1 and "h5" in staged_probe and len(big_hist) == 1000,
      len(staged_probe))
dup_probe = mil.StagedSeen({mil.url_hash("https://ex.com/old"): 1})
_, dstats = mil.dedup_by_url([row("20240501100000", url="https://ex.com/old")],
                             seen=dup_probe)
check("1045e F2: staged history still dedups against the base",
      dstats["kept"] == 0 and len(dup_probe) == 0, dstats)
grow = {}
mil.build_daily_instances([row("20240501100000", url="https://ex.com/g1")],
                          tickers, embedder=same, text_fn=lambda r: "g",
                          url_seen=grow, emb_seen=[])
check("1045e F2: build merges the delta into the caller history",
      mil.url_hash("https://ex.com/g1") in grow and len(grow) == 1, grow)

# cosine takes precomputed norms, and dedup computes each norm once (c-5)
a, b = vec(1), vec(2)
check("cosine with precomputed norms equals cosine without",
      abs(mil.cosine(a, b, mil._l2(a), mil._l2(b)) - mil.cosine(a, b)) < 1e-12)
check("a zero vector still scores 0 with precomputed norms",
      mil.cosine(a, [0.0] * 384, 1.0, 0.0) == 0.0)
orig_l2 = mil._l2
calls = {"n": 0}


def counting_l2(v):
    calls["n"] += 1
    return orig_l2(v)


pair = [dict(row("20240501100000", url="https://ex.com/a"), vector=vec(1)),
        dict(row("20240501100100", url="https://ex.com/b"), vector=vec(2))]
try:
    mil._l2 = counting_l2
    mil.dedup_by_embedding(pair)
finally:
    mil._l2 = orig_l2
check("dedup computes each norm once, not once per pair", calls["n"] == 2,
      calls)

# the year check builds the days the availability rule assigns (c-2)
late_rows = [row("20240501100000", url="https://ex.com/a"),
             row("20240501200000", url="https://ex.com/late",
                 themes=("TOURISM",), families=("tourism",))]
cov = yc.run(late_rows, tickers, yc.stub_embedder(),
             yc.text_for_row("themes+geo+source"))
late_day = mil.availability_day(late_rows[1])
check("the year check builds the day a late row is assigned to",
      cov["days_built"] == 2 and cov["days_missing"] == 0
      and any(d["day"] == late_day and d["instances"] >= 1
              for d in cov["per_day"]), cov["per_day"])
check("a full run with no missing assigned day is ok",
      cov["days_missing"] == 0 and cov["ok"] is True, cov)
gap_rows = [row("20240501100000", url="https://ex.com/a"),
            row("20240510100000", url="https://ex.com/gap")]
gap_day = mil.availability_day(gap_rows[1])


def _gap_day_fn(r):
    # the second row's window bucket is shifted away, so its assigned day
    # has no rows to build and must be reported as missing
    d = mil.day_key(r)
    return d + 20 if r["url"].endswith("/gap") else d


missed = yc.run(gap_rows, tickers, yc.stub_embedder(),
                yc.text_for_row("themes+geo+source"), day_fn=_gap_day_fn)
check("a full run that misses an assigned day is not ok",
      missed["days_missing"] == 1 and missed["ok"] is False, missed)
sampled = yc.run(synthetic, tickers, yc.stub_embedder(),
                 yc.text_for_row("themes+geo+source"), days=1)
check("a sampled run reports the days it did not build",
      sampled["sampled"] is True and sampled["days_missing"] >= 1, sampled)

# F1: absorbing a small merge child into one qualifying condensed node must
# preserve the node-size invariant without changing its member/label semantics.
absorb_nodes, _, _ = mil._condense_tree(
    6, [(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0), (3, 4, 1.0),
        (0, 5, 2.0)], 5)
check("single-child absorption keeps node size equal to membership",
      len(absorb_nodes) == 1 and absorb_nodes[0]["size"] == 6
      and len(absorb_nodes[0]["points"]) == 6,
      absorb_nodes)

# --------------------------------------------------------------------------
# hard limit: no outcome fitting
# --------------------------------------------------------------------------
try:
    mil.bag_label("anything")
    check("bag_label is gated on the archive", False)
except mil.OutcomeGateClosed:
    check("bag_label is gated on the archive", True)

src = open(os.path.join(ROOT, "scripts", "ins_macro_news_mil.py")).read().lower()
for banned in ("import sklearn", "import numpy", "import hdbscan",
               "import pandas", "from sklearn", "import pyarrow"):
    check("module stays stdlib-only (%s)" % banned, banned not in src)

# F1 (1045g): large finite components normalise instead of collapsing to zero
big = mil.unit([1e200, 1e200, 0.0])
check("unit() normalises 1e200 components",
      all(math.isfinite(x) for x in big)
      and abs(math.sqrt(sum(x * x for x in big)) - 1.0) < 1e-9, big)
big_rows = mil.embed_rows([row("20240501000000")], lambda r: "t",
                          lambda t: [[1e200] + [0.0] * 383 for _ in t])
check("embed_rows keeps a finite 1e200 embedding unit-norm",
      abs(mil._l2(big_rows[0]["vector"]) - 1.0) < 1e-9)

# F2 (1045g): 'reference' is not the tracking key 'ref'
check("reference= params canonicalize differently",
      mil.canonical_url("https://ex.com/a?reference=alpha")
      != mil.canonical_url("https://ex.com/a?reference=beta"))
check("ref= and utm_* tracking keys are still stripped",
      mil.canonical_url("https://ex.com/a?ref=x&utm_source=y")
      == mil.canonical_url("https://ex.com/a"))

# F2 (1045 review): named tracking keys match exactly; ref_id / partner_id are content
for _k in ("ref_id", "partner_id", "ref-id", "smid_x", "gclid_2"):
    check("%s= is not a tracking key" % _k,
          mil.canonical_url("https://ex.com/a?%s=1" % _k)
          != mil.canonical_url("https://ex.com/a?%s=2" % _k))
check("exact tracking keys and utm_* family still stripped",
      mil.canonical_url("https://ex.com/a?ref=x&partner=p&gclid=g&fbclid=f"
                        "&mc_cid=1&mc_eid=2&cmpid=c&ncid=n&smid=s&utm_medium=m")
      == mil.canonical_url("https://ex.com/a"))

# F6 (1045g): exactly opposite vectors give a zero centroid; fail loudly
_a = vec(7)
_opp = [-x for x in _a]
_hist_u, _hist_e = {}, []
try:
    mil.build_daily_instances(
        [row("20240501000000", url="https://ex.com/o1"),
         row("20240501000100", url="https://ex.com/o2")], tickers,
        embedder=lambda texts: [_a, _opp][:len(texts)],
        text_fn=lambda r: "t", url_seen=_hist_u, emb_seen=_hist_e)
    check("zero centroid aborts build", False)
except ValueError:
    check("zero centroid aborts build and commits no history",
          not _hist_u and not _hist_e, (_hist_u, _hist_e))

# F7 (1045g): history keeps its own copy of each vector
_rows7 = [dict(row("20240501000000", url="https://ex.com/c1"), vector=vec(3))]
_h7 = []
_kept7, _ = mil.dedup_by_embedding(_rows7, history=_h7)
_n0 = _h7[0][2]
_kept7[0]["vector"][0] += 5.0
check("mutating a returned row vector does not touch history",
      abs(mil._l2(_h7[0][1]) - _n0) < 1e-12, (mil._l2(_h7[0][1]), _n0))

# F3 (1045g): geo_core comes from the carried full-field flag, not the capped list
_f3 = dict(inst, rows=[dict(row("20240501000000", geo=["P%d" % i for i in range(5)]),
                            geo_core=1)])
_f3n = dict(inst, rows=[dict(row("20240501000000", geo=["P%d" % i for i in range(5)]),
                             geo_core=0)])
check("instance_signals geo_core=1 from carried flag with non-core geo list",
      dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(_f3, {})))["geo_core"] == 1)
check("instance_signals geo_core=0 without flag or core name",
      dict(zip(mil.SIGNAL_COLUMNS, mil.instance_signals(_f3n, {})))["geo_core"] == 0)

# ---- review findings (1045h) ----
def _raises(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


check("NaN tone rejected by tone_bucket", _raises(lambda: mil.tone_bucket(float("nan"))))
check("inf tone rejected by tone_bucket", _raises(lambda: mil.tone_bucket(float("inf"))))
check("NaN tone row rejected by group_rows",
      _raises(lambda: mil.group_rows([row("20240501000000", tone=float("nan"))])))
check("tone exactly 3.0 still buckets T5", mil.tone_bucket(3.0) == "T5")

check("repeated-key order matters in url_hash",
      mil.url_hash("https://ex.com/p?id=7&id=9") != mil.url_hash("https://ex.com/p?id=9&id=7"))
check("different-key order still canonicalises equal",
      mil.canonical_url("https://ex.com/p?a=1&b=2") == mil.canonical_url("https://ex.com/p?b=2&a=1"))

_z = [row("20240501000000", url="https://ex.com/z1")]
check("all-zero embedding rejected",
      _raises(lambda: mil.embed_rows(_z, lambda r: "t", lambda texts: [[0.0] * mil.EMBED_DIM])))
_ok = mil.embed_rows(_z, lambda r: "t", lambda texts: [[2.0] + [0.0] * (mil.EMBED_DIM - 1)])
check("valid embedding still unit norm", abs(mil._l2(_ok[0]["vector"]) - 1.0) < 1e-12)

_h_u, _h_e = {}, []
_short = tickers[:37]
_refused = _raises(lambda: mil.build_daily_instances(
    [row("20240501000000", url="https://ex.com/w1")], _short,
    embedder=lambda texts: [vec(1)] * len(texts), text_fn=lambda r: "t",
    url_seen=_h_u, emb_seen=_h_e))
check("37-ticker build refused before any history written",
      _refused and not _h_u and not _h_e, (_h_u, _h_e))
_insts, _ = mil.build_daily_instances(
    [row("20240501000000", url="https://ex.com/w1")], tickers,
    embedder=lambda texts: [vec(1)] * len(texts), text_fn=lambda r: "t",
    url_seen=_h_u, emb_seen=_h_e)
check("38-ticker build still commits", len(tickers) == 38 and _h_u and _h_e, (_h_u, _h_e))

# F-1045f-2: without instance_day each row's day comes from its own
# availability cutoff; a call whose rows map to more than one day must fail
# instead of stamping every row with the first row's day
check("build without instance_day refuses rows from two availability days",
      _raises(lambda: mil.build_daily_instances(
          [row("20240501000000", url="https://ex.com/a"),
           row("20240502000000", url="https://ex.com/b")], tickers,
          embedder=lambda texts: [vec(1)] * len(texts),
          text_fn=lambda r: "t")))
_same, _ = mil.build_daily_instances(
    [row("20240501000000", url="https://ex.com/c"),
     row("20240501100000", url="https://ex.com/d")], tickers,
    embedder=lambda texts: [vec(1)] * len(texts), text_fn=lambda r: "t")
check("build without instance_day derives the shared availability day",
      _same and all(i["day"] == mil.availability_day(row("20240501000000"))
                    for i in _same), str([i["day"] for i in _same]))

# F1 (1045 review): geo_core=0 needs a confirmed negative on every member row.
# A legacy row carries only the geo list capped at 5, so a missing flag with a
# non-core list is unresolved evidence, never a false 0.
def _geo_sig(rows_):
    return dict(zip(mil.SIGNAL_COLUMNS,
                    mil.instance_signals(dict(inst, rows=rows_), {})))["geo_core"]


_capped = ["P%d" % i for i in range(5)]
_legacy = row("20240501000000", geo=_capped)          # no geo_core key
_neg = dict(row("20240501000000", geo=_capped), geo_core=0)
_negs = dict(row("20240501000000", geo=_capped), geo_core="0")
_pos = dict(row("20240501000000", geo=_capped), geo_core=1)
_blank = dict(row("20240501000000", geo=_capped), geo_core="")
check("geo_core unresolved legacy row is rejected, not 0",
      _raises(lambda: _geo_sig([_legacy])))
check("geo_core blank flag is rejected, not 0",
      _raises(lambda: _geo_sig([_blank])))
check("geo_core mixed confirmed-negative and legacy rows is rejected",
      _raises(lambda: _geo_sig([_neg, _legacy])))
check("geo_core all confirmed negatives (int and str) emit 0",
      _geo_sig([_neg, _negs]) == 0)
check("geo_core one confirmed positive wins over an unresolved row",
      _geo_sig([_legacy, _pos]) == 1)
check("geo_core core name in list is positive without a flag",
      _geo_sig([row("20240501000000", geo=["Suez Canal"])]) == 1)
# F-1045f-1: the capped preview cannot override a carried negative
check("geo_core confirmed negative is authoritative over a core-name preview",
      _geo_sig([dict(row("20240501000000", geo=["Suez Township, Illinois"]),
                     geo_core="0")]) == 0)
_f1_ok = True
try:
    mil.walk_forward([110], {109: [dict(inst, day=109, rows=[_legacy])]})
    _f1_ok = False
except ValueError as exc:
    _f1_ok = "rebuild" in str(exc) or "replay" in str(exc)
except Exception:
    _f1_ok = False
check("walk_forward refuses unresolved geo evidence with a replay/rebuild hint",
      _f1_ok)
# F3 (1045 review): no work after the last selected day of a sampled run
_f3_calls = []
def _f3_embedder(texts):
    _f3_calls.append(len(texts))
    return [vec(5 + len(_f3_calls)) for _ in texts]
_f3_rows = [row("2024050%d120000" % d, url="https://ex.com/f3-%d" % d)
            for d in range(1, 6)]
_f3_out = yc.run(_f3_rows, tickers, _f3_embedder, lambda r: r.get("url", ""),
                 days=1)
check("sampled run stops embedding after the last selected day",
      _f3_out["sampled"] is True and len(_f3_calls) == 1,
      (_f3_calls, _f3_out.get("days_run")))


# F-1045d-1: walk_forward checks only the instances in a used bag
def _wf_inst(day, rows):
    return {"day": day, "cluster": 0, "singleton": False, "groups": [],
            "count": len(rows), "mean_tone": 0.0, "alias_onehot": [0] * 38,
            "centroid": vec(1), "rows": rows}
_wf_ok = _wf_inst(109, [_legacy, _pos])       # confirmed positive wins
_wf_far = _wf_inst(50, [_legacy])             # outside every bag
_wf_far2 = _wf_inst(111, [_legacy])           # on/after the cutoff day
try:
    _wf_f = mil.walk_forward([110], {109: [_wf_ok], 50: [_wf_far],
                                     111: [_wf_far2]})
    _wf_pass = len(_wf_f) == 1 and _wf_f[0]["instance_count"] == 1 and len(_wf_f[0]["instances"]) == 1
except Exception as exc:
    _wf_pass = False
    _wf_err = repr(exc)
check("walk_forward ignores unresolved rows outside bags and beside a positive",
      _wf_pass, locals().get("_wf_err"))
check("walk_forward still refuses an unresolved instance inside a used bag",
      _raises(lambda: mil.walk_forward(
          [110], {109: [_wf_inst(109, [_legacy])]})))
# F-1045f-3: a one-shot cutoffs iterable survives the preflight and the folds
check("walk_forward consumes a one-shot cutoffs iterable in both passes",
      len(mil.walk_forward(iter([110]), {109: [_wf_ok]})) == 1)

# F-1045d-4: duplicate tickers are refused before any history is written
_d_u, _d_e = {}, []
_dup = list(tickers[:37]) + [tickers[0]]
check("38 tickers with a duplicate refused before history written",
      len(_dup) == 38 and _raises(lambda: mil.build_daily_instances(
          [row("20240501000000", url="https://ex.com/dup")], _dup,
          embedder=lambda texts: [vec(1)] * len(texts), text_fn=lambda r: "t",
          url_seen=_d_u, emb_seen=_d_e)) and not _d_u and not _d_e,
      (_d_u, _d_e))

# F-1045f-6 (was F-1045d-3): isolate the missing-selected-day guard. The
# source days are spaced so their build windows never overlap, and only one
# selected day's rows are shifted out of their window; the other selected
# days still score, so ok=False can only come from the guard.
_s_rows = [row("202405%02d120000" % d, url="https://ex.com/s-%d" % d)
           for d in (1, 10, 15, 20, 25)]
def _s_day_fn(r):
    return 0 if str(r["date"]).startswith("20240501") else mil.day_key(r)
_s_out = yc.run(_s_rows, tickers, lambda texts: [vec(7)] * len(texts),
                lambda r: r.get("url", ""), days=3, day_fn=_s_day_fn)
_s_shifted = mil.availability_day(_s_rows[0])
_s_scored = [r for r in _s_out.get("per_day", []) if r["instances"] > 0]
check("sampled run with a selected day that built nothing is not ok",
      _s_out.get("sampled") is True
      and _s_out.get("selected_missing_days") == [_s_shifted]
      and _s_scored and all(r["day"] != _s_shifted for r in _s_scored)
      and _s_out.get("ok") is False, {k: _s_out.get(k) for k in
      ("sampled", "ok", "days_run", "selected_missing_days")})

# 1045 review F3: the 24h comparison window is two-sided.
_w3 = [{"date": "20240501000000", "vector": vec(31)},
       {"date": "20240503000000", "vector": vec(32)}]
_h3 = [(mil._ts_seconds("20240510000000"), near(vec(31)), 1.0)]
_k3, _ = mil.dedup_by_embedding([_w3[0]], history=_h3)
check("1045 F3: later history survivor beyond 24h does not drop a row",
      len(_k3) == 1, len(_k3))
_h3b = [(mil._ts_seconds("20240501120000"), vec(31), mil._l2(vec(31)))]
_k3b, _ = mil.dedup_by_embedding([_w3[0]], history=list(_h3b))
check("1045 F3: later history survivor inside 24h still dedups",
      len(_k3b) == 0, len(_k3b))
_h3c = [(mil._ts_seconds("20240510000000"), vec(31), mil._l2(vec(31))),
        (mil._ts_seconds("20240501120000"), vec(31), mil._l2(vec(31)))]
_k3c, _ = mil.dedup_by_embedding([_w3[0]], history=_h3c)
check("1045 F3: far-later entry does not hide an in-window duplicate",
      len(_k3c) == 0, len(_k3c))

# 1045 review F4: a blank flag never certifies core from a preview name.
_f4 = dict(row("20240501000000", geo=["Suez Township, Illinois"]), geo_core="")
check("1045 F4: blank flag with Suez Township preview is unresolved",
      mil.row_geo_core(_f4) is None, mil.row_geo_core(_f4))
check("1045 F4: blank flag with Suez Canal preview is unresolved",
      mil.row_geo_core(dict(_f4, geo=["Suez Canal"])) is None)
check("1045 F4: explicit positive flag still certifies",
      mil.row_geo_core(dict(_f4, geo_core=1)) == 1)

print("%d passed, %d failed" % (CHECKS["pass"], CHECKS["fail"]))
sys.exit(0 if CHECKS["fail"] == 0 else 1)
