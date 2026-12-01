#!/usr/bin/env python3
"""INS-MACRO-NEWS-001 v1: frozen MIL compression pipeline (build only).

Spec: docs/ins-macro-news-001-preregistration.md, merged as PR #850 and
corrected by PR #853. Every numeric parameter in FROZEN below is copied from
that document's section 6 table. Changing one is a new pre-registration, not
an edit here (section 7, no-tuning clause).

Pipeline (Amendment-2 Ruling 2, verbatim shape):
  Stage 1  dedup      canonical URL hash + first-seen UTC across both GKG
                      streams; then embedding dedup, cosine > 0.85 in 24h
  Stage 2  embeddings bge-small-en-v1.5, 384-d, fastembed/onnx, CPU,
                      L2-normalized
  Stage 3  grouping   average within (theme-family, tone-bucket), each group
                      average re-normalized to unit L2 norm
  Stage 4  clustering HDBSCAN(min_cluster_size=5, min_samples=1,
                      metric=euclidean, cluster_selection_method='eom',
                      cluster_selection_epsilon=0.0); noise kept as singletons
  Stage 5  instance   centroid(384, re-normalized) + count + mean tone +
                      38-dim alias one-hot  = 424 dims

HARD LIMIT (task INS-MIL-BUILD-001): this module builds and describes the
feed. It never mines patterns, never fits an outcome and never scores against
price moves. The one place a label would be consumed,
`bag_label`, refuses unless the caller opens the archive gate explicitly.

Deliberately open spec points (reported, not improvised). Each lives in a
single named function so a ruling changes one place:
  SPEC-OPEN 1  embed_text(): what string gets embedded. GKG rows carry URL and
               metadata only, never article text, and the pre-registration
               does not name a field.
  SPEC-OPEN 2  alias_one_hot(): the 38-dim bit comes from the company channel
               (company_matches.parquet); the doc does not fix the join key.
  SPEC-OPEN 3  row_family(): a row can match several section-5 theme families
               and the doc does not say whether it joins one dominant family
               or every matched family's group.
  SPEC-OPEN 4  day_key(): grouping day boundary, UTC (GKG filenames) or EET
               (the availability rule's clock).
  SPEC-OPEN 5  dedup_by_embedding(): which row survives a near-duplicate pair
               (this build keeps the first-seen row) and whether the 24h window
               is global or per group (this build uses a global window).
  SPEC-OPEN 6  trailing_z(): whether the current day is inside its own
               trailing 30-day baseline (this build excludes it).

Stdlib only, like every other script in this repo: no numpy, no sklearn, no
pyarrow. The embedder is injected, so the heavy model is only imported by the
caller that actually has it.
"""
import csv
import hashlib
import io
import json
import math
import os
import sys

# --------------------------------------------------------------------------
# Frozen parameters (pre-registration section 6). Do not tune.
# --------------------------------------------------------------------------
EMBED_DIM = 384
ALIAS_DIM = 38
BAG_INSTANCE_DIM = EMBED_DIM + 1 + 1 + ALIAS_DIM  # 424

# Stage 1
EMBED_DEDUP_COSINE = 0.85
EMBED_DEDUP_WINDOW_HOURS = 24

# Tone buckets (section 6): T1 <= -3; T2 (-3,-1]; T3 (-1,1); T4 [1,3); T5 >= 3
TONE_BUCKETS = (
    ("T1", None, -3.0, "le"),      # tone <= -3
    ("T2", -3.0, -1.0, "le"),      # -3 < tone <= -1
    ("T3", -1.0, 1.0, "lt"),       # -1 < tone < 1
    ("T4", 1.0, 3.0, "lt"),        # 1 <= tone < 3
    ("T5", 3.0, None, "ge"),       # tone >= 3
)

# Stage 4
HDBSCAN_MIN_CLUSTER_SIZE = 5
HDBSCAN_MIN_SAMPLES = 1
HDBSCAN_METRIC = "euclidean"
HDBSCAN_CLUSTER_SELECTION_METHOD = "eom"
HDBSCAN_CLUSTER_SELECTION_EPSILON = 0.0

# Section 3 signal thresholds
THEME_SPIKE_Z = 2.0
COUNT_SPIKE_Z = 2.0
LARGE_INSTANCE_MIN = 10
MULTI_FAMILY_MIN = 2
TRAILING_DAYS = 30
SECTOR_EXPOSURE_FLOOR = 0.30
LLM_SEVERITY_HIGH_MIN = 4

# Event window (Amendment 1) and the look-back bag
EVENT_WINDOW = (5, 1)          # [t-5, t-1]

SIGNAL_COLUMNS = (
    "alias_present", "sector_flag", "theme_spike", "tone_negative",
    "tone_positive", "count_spike", "llm_anomaly", "llm_severity_high",
    "geo_core", "singleton", "large_instance", "multi_family",
)

CORE_GEO_NAMES = ("egypt", "suez", "red sea")


class SpecOpen(RuntimeError):
    """A spec point the pre-registration leaves open. Never guessed."""


class OutcomeGateClosed(RuntimeError):
    """Outcome fitting is gated on the full 2019-2026 archive."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _as_list(value):
    """Rows carry list fields as ';'-joined strings after parquet write."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [v for v in value if v not in (None, "")]
    if isinstance(value, str):
        sep = ";" if ";" in value else ","
        return [p.strip() for p in value.split(sep) if p.strip()]
    return [value]


def _l2(vec):
    return math.sqrt(sum(v * v for v in vec))


def unit(vec):
    """L2-normalize. Zero vectors stay zero (no division by zero)."""
    # scale by max-abs first so a finite 1e200 component cannot overflow
    # in the squared sum (F1)
    m = max((abs(v) for v in vec), default=0.0)
    if m == 0.0:
        return [0.0 for _ in vec]
    scaled = [v / m for v in vec]
    n = _l2(scaled)
    return [v / n for v in scaled]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cosine(a, b, na=None, nb=None):
    """Cosine similarity. `na`/`nb` are the precomputed L2 norms of a and b;
    pass them when the same vector is compared many times, so each norm is
    reduced once instead of per pairwise comparison (F-1045c-5). The formula
    and the zero-norm guard are unchanged."""
    na = _l2(a) if na is None else na
    nb = _l2(b) if nb is None else nb
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot(a, b) / (na * nb)


def euclidean(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def mean(vecs):
    if not vecs:
        raise ValueError("mean of empty vector list")
    n = float(len(vecs))
    out = [0.0] * len(vecs[0])
    for v in vecs:
        for i, x in enumerate(v):
            out[i] += x
    return [x / n for x in out]


def tone_bucket(tone):
    """Frozen bucket boundaries (section 6)."""
    if tone is None:
        raise ValueError("tone is required for bucketing")
    if not math.isfinite(tone):
        # NaN fails every comparison below and would land silently in T5
        raise ValueError("tone must be finite for bucketing, got %r" % (tone,))
    if tone <= -3.0:
        return "T1"
    if tone <= -1.0:
        return "T2"
    if tone < 1.0:
        return "T3"
    if tone < 3.0:
        return "T4"
    return "T5"


def parse_gkg_timestamp(value):
    """GKG date field is YYYYMMDDHHMMSS (UTC)."""
    s = str(value).strip()
    if len(s) != 14 or not s.isdigit():
        raise ValueError("not a GKG timestamp: %r" % (value,))
    return (int(s[0:4]), int(s[4:6]), int(s[6:8]),
            int(s[8:10]), int(s[10:12]), int(s[12:14]))


def _ts_seconds(value):
    """Whole UTC seconds since 0000-01-01 for a GKG timestamp (no tz data)."""
    y, mo, d, h, mi, s = parse_gkg_timestamp(value)
    # days since epoch, proleptic Gregorian, no leap-second games
    a = (14 - mo) // 12
    y2 = y + 4800 - a
    m2 = mo + 12 * a - 3
    jdn = d + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045
    return jdn * 86400 + h * 3600 + mi * 60 + s


def day_key(row, tz="UTC"):
    """SPEC-OPEN 4: the grouping day boundary.

    The pre-registration fixes the feature availability cutoff (15:00 EET on T
    for day T+1) but never says whether the grouping day, the daily group
    counts and the trailing z-scores use the UTC day of the GKG filename or
    the EET day. Default is UTC; pass tz="EET" for the other reading. Both
    are one call away so a ruling is a one-line change, not a rewrite.
    """
    if tz not in ("UTC", "EET"):
        raise SpecOpen("day_key: unknown timezone %r" % (tz,))
    secs = _ts_seconds(row["date"])
    if tz == "EET":
        secs += 2 * 3600  # GDELT timestamps are UTC; EET is UTC+2
    return secs // 86400


def date_str(row):
    return str(row["date"]).strip()[:8]


# --------------------------------------------------------------------------
# Stage 1a: canonical URL hash + first-seen UTC across both streams
# --------------------------------------------------------------------------
_TRACKING_PREFIXES = ("utm_",)  # a family: utm_source, utm_medium, ...
_TRACKING_KEYS = frozenset(("gclid", "fbclid", "mc_cid", "mc_eid", "ref",
                            "cmpid", "ncid", "smid", "partner"))


def canonical_url(url):
    """Canonical form: lowercase scheme+host, no default port, no fragment,
    query parameters sorted with tracking parameters dropped, no trailing
    slash. The pre-registration freezes 'canonical URL hash' as the key and
    leaves the canonicalisation to implementation; this is that choice."""
    u = (url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "http://" + u
    scheme, rest = u.split("://", 1)
    scheme = scheme.lower()
    original_scheme = scheme
    if scheme == "http":
        scheme = "https"  # one document, whichever scheme it was published on
    frag = ""
    if "#" in rest:
        rest, frag = rest.split("#", 1)
    query = ""
    if "?" in rest:
        rest, query = rest.split("?", 1)
    slash = rest.find("/")
    if slash == -1:
        host, path = rest, ""
    else:
        host, path = rest[:slash], rest[slash:]
    host = host.lower()
    # strip the default port for the scheme the URL was published under, not
    # for the folded scheme; any other port is part of the document's identity
    if host.endswith(":80") and original_scheme == "http":
        host = host[:-3]
    elif host.endswith(":443") and original_scheme == "https":
        host = host[:-4]
    params = []
    for part in query.split("&"):
        if not part:
            continue
        key = part.split("=", 1)[0].lower()
        if key in _TRACKING_KEYS or key.startswith(_TRACKING_PREFIXES):
            continue
        params.append(part)
    # sort by key only: Python's sort is stable, so the order of repeated
    # values within one key is preserved (?id=7&id=9 differs from ?id=9&id=7)
    params.sort(key=lambda p: p.split("=", 1)[0])
    path = path.rstrip("/")
    out = "%s://%s%s" % (scheme, host, path)
    if params:
        out += "?" + "&".join(params)
    # the fragment is stripped above and never re-appended (F-1045-2): an
    # anchor is a position inside the page, not a different page, so
    # ex.com/a#one and ex.com/a#two are one document with one canonical hash.
    return out


def url_hash(url):
    return hashlib.sha256(canonical_url(url).encode("utf-8")).hexdigest()


class StagedSeen(dict):
    """Overlay over a URL history: reads see the base, writes land only in
    the overlay, so a build stages just its new entries (F-1045e-2) and
    merging back is `base.update(staged)` over the delta alone."""

    def __init__(self, base):
        super().__init__()
        self._base = base

    def __contains__(self, key):
        return dict.__contains__(self, key) or key in self._base

    def get(self, key, default=None):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        return self._base.get(key, default)

    def __getitem__(self, key):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        return self._base[key]


def dedup_by_url(rows, seen=None):
    """Keep the first-seen row per canonical URL hash, across both GKG
    streams. Returns (kept_rows, stats). Input rows must carry 'date',
    'stream' and 'url'.

    `seen` is the URL dedup history that outlives one daily build: a dict of
    canonical hash -> first-seen timestamp, used and updated in place. Pass
    the same dict to every daily build so the first-seen rule is global
    instead of restarting at each batch (F-1045-4). Only the rows this call
    keeps enter the history, so a row it drops can never suppress a later
    row that the chronological policy keeps (F-1045-5).
    """
    order = sorted(range(len(rows)),
                   key=lambda i: (_ts_seconds(rows[i]["date"]), i))
    history = {} if seen is None else seen
    kept = []
    for i in order:
        h = url_hash(rows[i].get("url", ""))
        if h in history:
            continue
        history[h] = _ts_seconds(rows[i]["date"])
        kept.append(rows[i])
    stats = {"input": len(rows), "kept": len(kept),
             "dropped_duplicate_url": len(rows) - len(kept)}
    return kept, stats


# --------------------------------------------------------------------------
# Stage 1b: embedding dedup (cosine > 0.85 within 24h)
# --------------------------------------------------------------------------
def dedup_by_embedding(rows, cosine_threshold=EMBED_DEDUP_COSINE,
                       window_hours=EMBED_DEDUP_WINDOW_HOURS, history=None):
    """Greedy first-seen suppression of near-duplicate rows.

    SPEC-OPEN 5: the pre-registration says "cosine > 0.85 within a 24h window"
    and does not say which row of a near-duplicate pair survives, nor whether
    the window is global or per group. This build keeps the first-seen row and
    uses one global window; both are parameters here.
    Rows need 'date' and 'vector'.

    `history` carries the (ts, vector) pairs the previous daily builds kept, so
    a near-duplicate pair that straddles midnight is compared across builds
    instead of being invisible to each other (F-1045c-3). Pass the same list to
    successive builds; it is pruned to the window and updated in place only
    after this call has its answer.
    """
    order = sorted(range(len(rows)),
                   key=lambda i: (_ts_seconds(rows[i]["date"]), i))
    window = window_hours * 3600
    prior = sorted(history or [], key=lambda p: p[0])
    kept = []
    kept_ts = []
    kept_vecs = []
    kept_norms = []
    for i in order:
        row = rows[i]
        ts = _ts_seconds(row["date"])
        vec = row["vector"]
        norm = _l2(vec)
        dup = False
        # walk backwards over kept rows still inside the window
        for j in range(len(kept) - 1, -1, -1):
            if abs(ts - kept_ts[j]) > window:
                # kept is ts-sorted; a later survivor can sit past the window
                # on the other side, so skip instead of stopping
                if ts - kept_ts[j] > window:
                    break
                continue
            if cosine(vec, kept_vecs[j], norm, kept_norms[j]) > cosine_threshold:
                dup = True
                break
        if not dup:
            # the previous builds' survivors inside the same window
            for p_ts, p_vec, p_norm in reversed(prior):
                if abs(ts - p_ts) > window:
                    # history is ts-sorted: an entry later than ts+window
                    # is skipped, one older than ts-window ends the walk
                    if ts - p_ts > window:
                        break
                    continue
                if cosine(vec, p_vec, norm, p_norm) > cosine_threshold:
                    dup = True
                    break
        if dup:
            continue
        kept.append(row)
        kept_ts.append(ts)
        kept_vecs.append(list(vec))  # defensive copy (F7)
        kept_norms.append(norm)
    stats = {"input": len(rows), "kept": len(kept),
             "dropped_embedding_duplicate": len(rows) - len(kept)}
    if history is not None:
        newest = max([ts for ts in kept_ts] + [p[0] for p in prior] or [0])
        fresh = [(ts, vec, norm) for ts, vec, norm in
                 zip(kept_ts, kept_vecs, kept_norms)]
        history[:] = [p for p in prior + fresh if newest - p[0] <= window]
    return kept, stats


# --------------------------------------------------------------------------
# Stage 2: embeddings
# --------------------------------------------------------------------------
def embed_text(row):
    """SPEC-OPEN 1: the string handed to bge-small-en-v1.5.

    The pre-registration names the model, the dimension and the runtime
    (fastembed/onnx, CPU) but never the text field. GKG rows carry no article
    text: the filter header says "GKG gives URL + metadata only, never article
    text". Any choice here is a guess, so this raises instead of guessing.
    Callers with a ruling pass their own function to `embed_rows(text_fn=...)`.
    """
    raise SpecOpen(
        "embed_text: the pre-registration does not name the text field to "
        "embed, and GKG rows carry no article text (URL + metadata only). "
        "Pass an explicit text_fn to embed_rows().")


def embed_rows(rows, text_fn, embedder):
    """Attach 'vector' to every row. `embedder(list[str]) -> list[list[float]]`
    is the bge-small-en-v1.5 fastembed callable in production and a stub in
    tests. Vectors are L2-normalized here, as Stage 2 requires."""
    texts = [text_fn(r) for r in rows]
    vecs = embedder(texts)
    if len(vecs) != len(rows):
        raise ValueError("embedder returned %d vectors for %d rows"
                         % (len(vecs), len(rows)))
    out = []
    for row, vec in zip(rows, vecs):
        if len(vec) != EMBED_DIM:
            raise ValueError("embedding has %d dims, frozen model is %d"
                             % (len(vec), EMBED_DIM))
        new = dict(row)
        comps = [float(v) for v in vec]
        for c in comps:
            if not math.isfinite(c):
                raise ValueError("embedding has a non-finite component")
        if all(c == 0.0 for c in comps):
            raise ValueError("embedding is all-zero (zero norm); cannot normalise")
        new["vector"] = unit(comps)
        out.append(new)
    return out


# --------------------------------------------------------------------------
# Stage 3: grouping by (theme-family, tone-bucket)
# --------------------------------------------------------------------------
def row_families(row):
    fams = [f for f in _as_list(row.get("families")) if f]
    return fams


def theme_family_map(path):
    """theme token -> family, from evaluation/gdelt_macro_themes.csv (the same
    lookup the filter uses). Rows can carry it as '_theme_to_family'."""
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if (r.get("kind") or "").strip() != "theme":
                continue
            tok = (r.get("value") or "").strip()
            fam = (r.get("family") or "").strip()
            if tok and fam:
                out[tok] = fam
    return out


def attach_theme_map(rows, theme_map):
    """Copy rows with '_theme_to_family' set, so row_family can count how many
    of a row's theme tokens belong to each of its families."""
    out = []
    for row in rows:
        new = dict(row)
        new["_theme_to_family"] = theme_map
        out.append(new)
    return out


def row_family(row):
    """SPEC-OPEN 3: which theme family a row joins for grouping.

    A row can carry several section-5 families (the macro rows store a
    `families` list). The pre-registration says grouping happens "within
    (theme-family, tone-bucket) pairs" and that signals use "the dominant
    theme family", but never says whether a multi-family row joins one
    dominant family or every matched family's group.

    This build assigns one family: with a theme->family map attached
    (`attach_theme_map`), the family with the most matched theme tokens, ties
    by family name; without a map, the alphabetically first of the row's
    families. It is one function so a ruling replaces it.
    """
    fams = row_families(row)
    if not fams:
        return None
    theme_map = row.get("_theme_to_family") or {}
    counts = {}
    for tok in _as_list(row.get("themes")):
        fam = theme_map.get(tok)
        if fam in fams:
            counts[fam] = counts.get(fam, 0) + 1
    if not counts:
        return sorted(fams)[0]
    best = max(counts.values())
    return sorted(f for f, c in counts.items() if c == best)[0]


def group_rows(rows, family_fn=row_family):
    """Bucket rows into (family, tone_bucket) groups. Rows with no family are
    dropped and counted: the envelope guarantees a family, so a miss here is a
    data finding, not a silent filter."""
    groups = {}
    no_family = 0
    for row in rows:
        fam = family_fn(row)
        if not fam:
            no_family += 1
            continue
        key = (fam, tone_bucket(float(row["tone"])))
        groups.setdefault(key, []).append(row)
    return groups, {"rows_grouped": len(rows) - no_family,
                    "rows_without_family": no_family,
                    "groups": len(groups)}


class ZeroCentroid(ValueError):
    """A group or instance centroid is not unit norm (e.g. exactly opposite
    vectors average to zero). Raised before any history is committed."""


def check_unit_norm(vectors, what, tol=1e-6):
    for k, v in (vectors.items() if isinstance(vectors, dict)
                 else enumerate(vectors)):
        n = _l2(v)
        if not (abs(n - 1.0) <= tol):
            raise ZeroCentroid("%s %r has norm %r, expected unit norm"
                               % (what, k, n))


def group_vectors(groups):
    """Stage 3 average, re-normalized to unit L2 norm (specified by the doc:
    a mean of unit vectors is not unit length and Stage 4 needs unit vectors
    for Euclidean to be cosine-equivalent)."""
    out = {}
    for key, rows in groups.items():
        vecs = [r["vector"] for r in rows]
        out[key] = unit(mean(vecs))
    return out


# --------------------------------------------------------------------------
# Stage 4: HDBSCAN (pure stdlib)
# --------------------------------------------------------------------------
def _core_distances(points, min_samples, metric):
    n = len(points)
    k = max(int(min_samples) - 1, 0)  # min_samples includes the point itself
    dist = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            d = metric(points[i], points[j])
            dist[i][j] = d
            dist[j][i] = d
    core = []
    for i in range(n):
        if k == 0:
            core.append(0.0)
            continue
        row = sorted(dist[i][j] for j in range(n) if j != i)
        core.append(row[k - 1] if k - 1 < len(row) else row[-1])
    return dist, core


def _mutual_reachability(dist, core, i, j):
    return max(core[i], core[j], dist[i][j])


def _mst(points, min_samples, metric):
    """Prim's algorithm on the mutual-reachability graph. n is a few hundred
    group vectors per day, so O(n^2) is the right trade for stdlib only."""
    n = len(points)
    if n == 0:
        return []
    dist, core = _core_distances(points, min_samples, metric)
    in_tree = [False] * n
    best = [float("inf")] * n
    parent = [-1] * n
    best[0] = 0.0
    edges = []
    for _ in range(n):
        u = -1
        for i in range(n):
            if not in_tree[i] and (u == -1 or best[i] < best[u]):
                u = i
        if u == -1 or best[u] == float("inf"):
            break
        in_tree[u] = True
        if parent[u] >= 0:
            edges.append((parent[u], u,
                          _mutual_reachability(dist, core, parent[u], u)))
        for v in range(n):
            if in_tree[v]:
                continue
            w = _mutual_reachability(dist, core, u, v)
            if w < best[v]:
                best[v] = w
                parent[v] = u
    return edges


LAMBDA_INF = 1e12  # a zero mutual-reachability distance, kept finite


def _condense_tree(n, edges, min_cluster_size):
    """Build the single-linkage dendrogram over the mutual-reachability MST,
    then condense it (Campello et al., the step HDBSCAN's own implementation
    calls `_condense_tree`).

    A merge whose union holds at least min_cluster_size points becomes a node
    of the condensed tree. A child subtree with fewer points than that falls
    out of its parent at the parent's lambda and is never clustered again.

    Returns (nodes, point_death, max_lambda):
      nodes[i] = {birth, children:[idx], parent, size, fallen:[(p, lam)],
                  points:[...]}
      point_death[p] = lambda at which p stopped being in play (max_lambda if
                       it survived to the top of the tree)
    """
    if n == 0:
        return [], [], 0.0
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    ref = {i: ("leaf", i) for i in range(n)}
    merges = []
    for a, b, w in sorted(edges, key=lambda e: (e[2], e[0], e[1])):
        ra, rb = find(a), find(b)
        if ra == rb:
            continue
        lam = 1.0 / w if w > 0 else LAMBDA_INF
        na, nb = ref[ra], ref[rb]
        pts = _ref_points(na, merges) + _ref_points(nb, merges)
        merges.append({"birth": lam, "children": [na, nb], "points": pts,
                       "size": len(pts)})
        parent[rb] = ra
        del ref[rb]
        ref[ra] = ("node", len(merges) - 1)
    if not merges:
        return [], [LAMBDA_INF] * n, LAMBDA_INF
    root = ref[find(0)]
    max_lambda = max(m["birth"] for m in merges)
    if _ref_size(root, merges) < min_cluster_size:
        return [], [max_lambda] * n, max_lambda

    nodes = []
    point_death = [max_lambda] * n

    def build(ref_):
        """A merge becomes a new condensed node only when both sides are
        clusters in their own right. When exactly one side qualifies, that
        child keeps its identity and the small side falls out of it at this
        merge's lambda (the identity-preserving absorption HDBSCAN's condensed
        tree uses). A merge whose union first reaches min_cluster_size with no
        qualifying side starts a new node."""
        kind, val = ref_
        merge = merges[val]
        qualifying = [c for c in merge["children"]
                      if _ref_size(c, merges) >= min_cluster_size]
        if len(qualifying) == 1:
            keep = qualifying[0]
            small = [c for c in merge["children"] if c != keep]
            idx = build(keep)
            for child in small:
                for p in _ref_points(child, merges):
                    nodes[idx]["fallen"].append((p, merge["birth"]))
                    point_death[p] = merge["birth"]
                nodes[idx]["points"].extend(_ref_points(child, merges))
                nodes[idx]["size"] += _ref_size(child, merges)
            return idx
        idx = len(nodes)
        nodes.append({"birth": merge["birth"], "children": [], "parent": None,
                      "size": merge["size"], "fallen": [], "points": []})
        if not qualifying:
            # the union first reaches min_cluster_size here: this merge is the
            # cluster's birth, and its points are members, not noise
            nodes[idx]["points"] = list(merge["points"])
            return idx
        for child in merge["children"]:
            if _ref_size(child, merges) >= min_cluster_size:
                cidx = build(child)
                nodes[cidx]["parent"] = idx
                nodes[idx]["children"].append(cidx)
                nodes[idx]["points"].extend(nodes[cidx]["points"])
            else:
                for p in _ref_points(child, merges):
                    nodes[idx]["fallen"].append((p, merge["birth"]))
                    point_death[p] = merge["birth"]
        nodes[idx]["points"] = list(merge["points"])
        return idx

    build(root)
    return nodes, point_death, max_lambda


def _ref_size(ref_, merges):
    kind, val = ref_
    return 1 if kind == "leaf" else merges[val]["size"]


def _ref_points(ref_, merges):
    kind, val = ref_
    return [val] if kind == "leaf" else merges[val]["points"]


def hdbscan_labels(points, min_cluster_size=HDBSCAN_MIN_CLUSTER_SIZE,
                   min_samples=HDBSCAN_MIN_SAMPLES, metric=euclidean,
                   cluster_selection_method=HDBSCAN_CLUSTER_SELECTION_METHOD,
                   cluster_selection_epsilon=HDBSCAN_CLUSTER_SELECTION_EPSILON):
    """HDBSCAN* with the frozen parameters. Returns labels (-1 = noise).

    cluster_selection_epsilon is frozen at 0.0, HDBSCAN's own default: no
    extra merging below an epsilon threshold, so the value is asserted rather
    than implemented.
    """
    if cluster_selection_method != "eom":
        raise NotImplementedError(
            "frozen cluster_selection_method is 'eom'; got %r"
            % (cluster_selection_method,))
    if float(cluster_selection_epsilon) != 0.0:
        raise NotImplementedError(
            "frozen cluster_selection_epsilon is 0.0; got %r"
            % (cluster_selection_epsilon,))
    n = len(points)
    if n == 0:
        return []
    if n < min_cluster_size:
        return [-1] * n
    edges = _mst(points, min_samples, metric)
    nodes, point_death, max_lambda = _condense_tree(n, edges, min_cluster_size)
    if not nodes:
        return [-1] * n

    # A point contributes to a node the lambda span it spends in that node:
    # (birth of the child it enters | its exclusion lambda | max_lambda)
    # minus the node's own birth. That is HDBSCAN's cluster stability.
    stability = []
    for idx, node in enumerate(nodes):
        birth = node["birth"]
        total = 0.0
        child_points = 0
        for c in node["children"]:
            total += nodes[c]["size"] * (nodes[c]["birth"] - birth)
            child_points += nodes[c]["size"]
        for _p, lam in node["fallen"]:
            # a point that falls out of this cluster leaves at its own
            # departure lambda, not at the global maximum
            total += max(lam - birth, 0.0)
        rest = node["size"] - child_points - len(node["fallen"])
        if rest > 0:
            total += rest * max(max_lambda - birth, 0.0)
        stability.append(total)

    # EOM: children are always later in the list than their parent, so a
    # reverse walk visits every child before its parent.
    selected = [False] * len(nodes)
    effective = list(stability)
    for idx in range(len(nodes) - 1, -1, -1):
        child_sum = sum(effective[c] for c in nodes[idx]["children"])
        if idx == 0:
            # the root is never a cluster: HDBSCAN's allow_single_cluster
            # defaults to False in both reference implementations, so the
            # whole day cannot collapse into one cluster.
            effective[idx] = child_sum
            continue
        if stability[idx] > 0.0 and stability[idx] >= child_sum:
            selected[idx] = True
            for c in nodes[idx]["children"]:
                _unselect(selected, nodes, c)
            effective[idx] = stability[idx]
        else:
            effective[idx] = child_sum

    # subtree membership and depth, children-first
    subtree = [list(node["points"]) for node in nodes]
    depth = [0] * len(nodes)
    for idx in range(len(nodes)):
        pidx = nodes[idx]["parent"]
        depth[idx] = 0 if pidx is None else depth[pidx] + 1

    best_depth = [-1] * n
    labels = [-1] * n
    for idx, node in enumerate(nodes):
        if not selected[idx]:
            continue
        for p in subtree[idx]:
            if depth[idx] > best_depth[p]:
                best_depth[p] = depth[idx]
                labels[p] = idx
    remap = {}
    out = []
    for lab in labels:
        if lab == -1:
            out.append(-1)
            continue
        if lab not in remap:
            remap[lab] = len(remap)
        out.append(remap[lab])
    return out


def _unselect(selected, nodes, idx):
    selected[idx] = False
    for c in nodes[idx]["children"]:
        _unselect(selected, nodes, c)


# --------------------------------------------------------------------------
# Stage 5: bag instances
# --------------------------------------------------------------------------
def alias_tickers(path):
    """The 38-ticker universe, in alias-table order (evaluation/
    gdelt_alias_table.csv)."""
    tickers = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            t = (r.get("ticker") or "").strip()
            if t and t not in tickers:
                tickers.append(t)
    if len(tickers) != ALIAS_DIM:
        raise ValueError("alias table has %d tickers, frozen universe is %d"
                         % (len(tickers), ALIAS_DIM))
    return tickers


def alias_one_hot(rows, tickers):
    """SPEC-OPEN 2: the 38-dim alias bit per instance.

    The doc: "38-dim alias one-hot (one bit per ticker in evaluation/
    gdelt_alias_table.csv)" and "The company-alias match is a derived signal
    column inside the feature matrix ... never a row filter". Macro rows carry
    no organization field, so the bit has to come from the company channel
    (company_matches.parquet) and the doc does not fix the join key. This build
    reads a 'tickers' field already carried on the row (the company channel's
    own per-row pairing, joined upstream on (gkg_record_id, url)); a row
    without one contributes no bit.
    """
    hot = [0] * len(tickers)
    index = {t: i for i, t in enumerate(tickers)}
    for row in rows:
        for t in _as_list(row.get("tickers")):
            i = index.get(t.strip().upper())
            if i is not None:
                hot[i] = 1
    return hot


def build_instances(groups, group_vecs, labels, tickers, day=None):
    """Turn HDBSCAN labels over group vectors into bag instances.

    One instance per cluster; every noise point becomes its own singleton
    instance (Amendment-2 Ruling 2, singleton preservation). A label of -1
    means noise.
    """
    keys = list(group_vecs.keys())
    if len(keys) != len(labels):
        raise ValueError("labels and group vectors disagree: %d vs %d"
                         % (len(labels), len(keys)))
    clusters = {}
    for key, lab in zip(keys, labels):
        clusters.setdefault(lab, []).append(key)

    # A noise label is not one cluster: every noise group is its own
    # singleton instance (Amendment-2 Ruling 2, singleton preservation).
    units = []
    for lab, member_keys in clusters.items():
        if lab == -1:
            units.extend((lab, [k]) for k in member_keys)
        else:
            units.append((lab, member_keys))
    instances = []
    # real clusters first, noise singletons last: the daily bag reads in that
    # order and a caller never has to special-case -1
    for lab, member_keys in sorted(units, key=lambda u: (u[0] == -1, u[0])):
        inst_rows = []
        for key in member_keys:
            inst_rows.extend(groups[key])
        vecs = [group_vecs[k] for k in member_keys]
        centroid = unit(mean(vecs))
        tones = [float(r["tone"]) for r in inst_rows if r.get("tone") is not None]
        inst = {
            "day": day,
            "cluster": lab,
            "singleton": lab == -1,
            "noise_singleton": lab == -1,
            "groups": member_keys,
            "row_count": len(inst_rows),
            "count": len(inst_rows),
            "mean_tone": (sum(tones) / len(tones)) if tones else None,
            "centroid": centroid,
            "alias_onehot": alias_one_hot(inst_rows, tickers),
            "rows": inst_rows,
        }
        instances.append(inst)
    return instances


def instance_vector(inst):
    """The 424-dim vector: centroid(384) + count + mean tone + alias(38)."""
    vec = list(inst["centroid"]) + [float(inst["count"]),
                                    float(inst["mean_tone"] or 0.0)]
    vec.extend(float(b) for b in inst["alias_onehot"])
    if len(vec) != BAG_INSTANCE_DIM:
        raise ValueError("bag instance is %d dims, frozen shape is %d"
                         % (len(vec), BAG_INSTANCE_DIM))
    return vec


# --------------------------------------------------------------------------
# Section 3: the 12 binary signal columns
# --------------------------------------------------------------------------
def trailing_z(counts, day, trailing_days=TRAILING_DAYS):
    """Z-score of `day`'s count against its trailing baseline.

    SPEC-OPEN 6: "vs its trailing 30-day mean/std" does not say whether the
    current day sits inside its own baseline. This build excludes it. Returns
    None when the baseline is undefined (no history, or zero spread), which
    the count_spike rule then skips.
    """
    history = [counts.get(d, 0) for d in range(day - trailing_days, day)]
    if len(history) < 2:
        return None
    mu = sum(history) / float(len(history))
    var = sum((x - mu) ** 2 for x in history) / float(len(history) - 1)
    sd = math.sqrt(var)
    if sd == 0.0:
        return None
    return (counts.get(day, 0) - mu) / sd


def daily_counts(rows, key_fn, day_fn=day_key):
    counts = {}
    for row in rows:
        key = key_fn(row)
        if key is None:
            continue
        counts.setdefault(key, {}).setdefault(day_fn(row), 0)
        counts[key][day_fn(row)] += 1
    return counts


class GeoEvidenceUnresolved(ValueError):
    """A row's geo_core bit cannot be decided from the evidence it carries."""


_GEO_POS = ("1", "true")
_GEO_NEG = ("0", "false")


def row_geo_core(r):
    """1 confirmed core, 0 confirmed non-core, None unresolved.

    A carried flag (computed from the full location field) is authoritative
    when it parses, in both directions: a recognized negative also returns
    before the preview, because the capped geo list can still carry a
    core-name namesake (a U.S. Suez) that the producer already ruled out
    (F-1045f-1, ARCH-1045-1). Without a flag, a core name in the capped geo
    list still proves a hit, but its absence proves nothing: the list is
    capped at 5."""
    flag = r.get("geo_core")
    if flag is not None and not isinstance(flag, float):
        f = str(flag).strip().lower()
        if f in _GEO_POS:
            return 1
        if f in _GEO_NEG:
            return 0
    elif isinstance(flag, float) and flag in (0.0, 1.0):
        return int(flag)
    # A blank flag is explicitly "producer could not decide", and the preview
    # carries names only, no country codes: a substring hit ("Suez Township,
    # Illinois") must not certify core. Stay unresolved. A row with no flag
    # key at all keeps the older preview-hit behaviour.
    if isinstance(flag, str) and not flag.strip():
        return None
    for g in _as_list(r.get("geo")):
        gl = str(g).lower()
        if any(name in gl for name in CORE_GEO_NAMES):
            return 1
    return None


def instance_signals(inst, ctx):
    """The 12 frozen binary columns for one bag instance.

    ctx carries the day-level context the signals need:
      theme_family_z   {family: z}     daily theme-family volume z-score
      group_count_z    {(family, bucket): z}
      sector_exposure  {family: exposure}  from the design note's sector map
      theme_to_family  {theme token: family}
    """
    rows = inst["rows"]
    fams = []
    for r in rows:
        for f in row_families(r):
            if f not in fams:
                fams.append(f)
    # the dominant family is aggregated over every row in the instance, with
    # a deterministic tie rule (fewest rows loses, then family name)
    family_counts = {}
    for r in rows:
        fam = row_family(r)
        if fam:
            family_counts[fam] = family_counts.get(fam, 0) + 1
    if family_counts:
        best = max(family_counts.values())
        family = sorted(f for f, c in family_counts.items() if c == best)[0]
    else:
        family = None
    hot = inst["alias_onehot"]
    sig = {}
    sig["alias_present"] = 1 if any(hot) else 0

    exposure = ctx.get("sector_exposure", {}).get(family)
    sig["sector_flag"] = 1 if (exposure is not None and
                               exposure >= SECTOR_EXPOSURE_FLOOR) else 0

    z = ctx.get("theme_family_z", {}).get(family)
    sig["theme_spike"] = 1 if (z is not None and z > THEME_SPIKE_Z) else 0

    mt = inst["mean_tone"]
    sig["tone_negative"] = 1 if (mt is not None and mt <= -1.0) else 0
    sig["tone_positive"] = 1 if (mt is not None and mt >= 1.0) else 0

    # count_spike: MAX over the instance's member groups, undefined skipped,
    # all-undefined => not set (PR #853 clarification).
    defined = []
    for key in inst["groups"]:
        gz = ctx.get("group_count_z", {}).get(key)
        if gz is not None:
            defined.append(gz)
    sig["count_spike"] = 1 if (defined and max(defined) > COUNT_SPIKE_Z) else 0

    flagged = [r for r in rows if r.get("llm_anomaly")]
    sig["llm_anomaly"] = 1 if flagged else 0
    sev = [float(r.get("llm_severity") or 0) for r in flagged]
    sig["llm_severity_high"] = 1 if (sev and max(sev) >= LLM_SEVERITY_HIGH_MIN) else 0

    # geo_core is 1 on any confirmed positive and 0 only when EVERY member row
    # carries a confirmed negative. A legacy row has only the geo list capped
    # at 5, so a missing flag with no core name is unresolved, never a 0.
    states = [row_geo_core(r) for r in rows]
    if 1 in states:
        sig["geo_core"] = 1
    elif any(s is None for s in states):
        raise GeoEvidenceUnresolved(
            "instance_signals: %d of %d member rows have unresolved geo_core "
            "evidence (legacy row without a carried flag, geo list capped at "
            "5); replay the source day with the corrected filter or rebuild "
            "and re-finalize the archive so geo_core is carried"
            % (sum(1 for s in states if s is None), len(states)))
    else:
        sig["geo_core"] = 0

    sig["singleton"] = 1 if inst.get("singleton") else 0
    sig["large_instance"] = 1 if inst["count"] >= LARGE_INSTANCE_MIN else 0
    sig["multi_family"] = 1 if len(fams) >= MULTI_FAMILY_MIN else 0
    return [sig[c] for c in SIGNAL_COLUMNS]


# --------------------------------------------------------------------------
# Daily bag construction and walk-forward scaffolding
# --------------------------------------------------------------------------
def build_daily_instances(rows, tickers, embedder=None, text_fn=None,
                          theme_map=None, instance_day=None, lag_days=0,
                          url_seen=None, emb_seen=None):
    """One day of the feed: assign day -> dedup -> embed -> dedup -> group ->
    cluster -> instances.

    With `instance_day` set, a row enters the instance for the first day
    whose 15:00 EET availability cutoff it clears (see `availability_day`),
    shifted back by `lag_days`. The cutoff decides availability and the day
    decides the instance; they are not the same test (F-1045-3), so a row
    ingested after the cutoff on day D lands in day D+1's instance instead of
    being discarded, and a lagged run still produces instances.

    `url_seen` is the URL dedup history carried across daily builds; pass the
    same dict for every day of one run (F-1045-4). `emb_seen` is the same for
    the embedding dedup: a list of (ts, vector, norm) survivors from earlier
    builds, so a near-duplicate pair straddling midnight is compared
    (F-1045c-3).

    Both histories are staged and merged only after the instances are built:
    a build that raises (no embedder, a failing embedder) leaves the caller's
    history exactly as it was, so a retry of the same day is not silently
    emptied by hashes from the failed attempt (F-1045c-1, F-1045c-4).
    """
    if embedder is None:
        raise SpecOpen("build_daily_instances needs an embedder; see embed_text")
    # alias width is checked before any history is staged or committed, so a
    # bad universe cannot leave a short alias vector behind (F-1045 alias width)
    if len(tickers) != ALIAS_DIM:
        raise ValueError("build needs %d tickers (alias width %d), got %d"
                         % (ALIAS_DIM, ALIAS_DIM, len(tickers)))
    # a duplicated ticker would collapse two alias bits into one, so the
    # universe must be 38 distinct tickers (checked before any history write)
    _dups = sorted({t for t in tickers if list(tickers).count(t) > 1})
    if _dups:
        raise ValueError("build needs %d distinct tickers, duplicates: %s"
                         % (ALIAS_DIM, ", ".join(str(t) for t in _dups)))
    if instance_day is not None:
        rows = rows_for_instance_day(rows, instance_day, lag_days=lag_days)
        build_day = instance_day
    else:
        # no explicit day means no availability filter, so each row's day
        # must come from its own availability cutoff; rows that map to more
        # than one day cannot share one instance, and stamping them all with
        # the first row's day would file a row into a bag whose cutoff it
        # missed (F-1045f-2)
        days = sorted({availability_day(r, lag_days) for r in rows})
        if len(days) > 1:
            raise ValueError(
                "build_daily_instances without instance_day: rows map to "
                "availability days %s; pass instance_day so "
                "rows_for_instance_day can filter them" % days)
        build_day = days[0] if days else None
    if theme_map:
        rows = attach_theme_map(rows, theme_map)
    staged_url = StagedSeen(url_seen) if url_seen is not None else {}
    kept, stats_url = dedup_by_url(rows, seen=staged_url)
    staged_emb = list(emb_seen) if emb_seen is not None else None
    embedded = embed_rows(kept, text_fn or embed_text, embedder)
    kept2, stats_emb = dedup_by_embedding(embedded, history=staged_emb)
    groups, stats_group = group_rows(kept2)
    gvecs = group_vectors(groups)
    check_unit_norm(gvecs, "group centroid")  # before any history commit (F6)
    keys = list(gvecs.keys())
    labels = hdbscan_labels([gvecs[k] for k in keys])
    instances = build_instances(
        groups, gvecs, labels, tickers, day=build_day)
    check_unit_norm([i["centroid"] for i in instances], "instance centroid")
    stats = {"url_dedup": stats_url, "embedding_dedup": stats_emb,
             "grouping": stats_group,
             "clusters": len({l for l in labels if l != -1}),
             "singletons": sum(1 for i in instances if i["singleton"]),
             "instances": len(instances)}
    # the build succeeded: only now do the caller's histories learn about it
    if url_seen is not None:
        url_seen.update(staged_url)
    if emb_seen is not None and staged_emb is not None:
        emb_seen[:] = staged_emb
    return instances, stats


AVAILABILITY_CUTOFF_HOUR_EET = 15


def available_for_day(rows, day, lag_days=0,
                      cutoff_hour=AVAILABILITY_CUTOFF_HOUR_EET):
    """Rows whose GKG ingestion timestamp is inside the frozen availability
    cutoff: features for day T+1 use only rows ingested by 15:00 EET on T
    (EGX closes 14:30). `lag_days` shifts the cutoff back for the 0/1/2-day
    lag sensitivity the pre-registration requires before the lag is fixed.

    GDELT timestamps are UTC; EET is UTC+2.
    """
    limit = (day - lag_days) * 86400 + cutoff_hour * 3600
    out = []
    for row in rows:
        if _ts_seconds(row["date"]) + 2 * 3600 <= limit:
            out.append(row)
    return out


def availability_day(row, lag_days=0,
                     cutoff_hour=AVAILABILITY_CUTOFF_HOUR_EET):
    """The instance day a row belongs to: the first day whose 15:00 EET
    availability cutoff it clears, shifted back by `lag_days`.

    A row ingested at 10:00 UTC on day D is known at day D's cutoff and
    belongs to day D. A row ingested at 20:00 UTC on day D is not, and
    belongs to day D+1. Every row belongs to exactly one instance day, so no
    row is lost for missing its own day's cutoff and no lagged run is emptied
    by a cutoff that excludes a whole day (F-1045-3).
    """
    secs = _ts_seconds(row["date"])
    eet = secs + 2 * 3600  # GDELT timestamps are UTC; EET is UTC+2
    day = eet // 86400
    if eet % 86400 > cutoff_hour * 3600:
        day += 1
    return day + lag_days


def rows_for_instance_day(rows, day, lag_days=0,
                          cutoff_hour=AVAILABILITY_CUTOFF_HOUR_EET):
    """The rows whose availability day is `day`, in input order."""
    return [r for r in rows
            if availability_day(r, lag_days, cutoff_hour) == day]


def lookback_days(t, window=EVENT_WINDOW):
    """[t-5, t-1] as day keys."""
    hi, lo = window
    return list(range(t - hi, t - lo + 1))


def bag_for_cutoff(instances_by_day, t, window=EVENT_WINDOW):
    """The bag at cutoff t: every compressed instance in [t-5, t-1]."""
    bag = []
    for d in lookback_days(t, window):
        bag.extend(instances_by_day.get(d, []))
    return bag


def bag_label(*args, **kwargs):
    """Outcome fitting is gated. The task that built this module may not mine
    patterns or fit outcomes; the guard is on the full 2019-2026 archive."""
    raise OutcomeGateClosed(
        "bag_label: labels are gated on the full 2019-2026 GDELT archive "
        "(INS-MIL-BUILD-001 hard limit: build and tests only).")


def walk_forward(cutoffs, instances_by_day, signal_ctx_by_day=None,
                 window=EVENT_WINDOW):
    """Feature-side scaffolding only: one row per cutoff with its bag and the
    12-column signal matrix per instance. No label is computed here."""
    # materialize once: the geo preflight and the fold loop both iterate the
    # cutoffs, and a one-shot iterable must survive both passes (F-1045f-3)
    cutoffs = list(cutoffs)
    folds = []
    # refuse unresolved geo evidence before any row of the matrix is built,
    # but only for instances that fall in a used bag and only when
    # instance_signals would itself raise (no confirmed positive row)
    checked = set()
    for t in cutoffs:
        for inst in bag_for_cutoff(instances_by_day, t, window):
            if id(inst) in checked:
                continue
            checked.add(id(inst))
            states = [row_geo_core(r) for r in inst.get("rows", [])]
            if 1 not in states and any(s is None for s in states):
                raise GeoEvidenceUnresolved(
                    "walk_forward: day %s has rows with unresolved "
                    "geo_core evidence (legacy rows, geo list capped at "
                    "5); replay the source day with the corrected filter "
                    "or rebuild and re-finalize the archive"
                    % (inst.get("day"),))
    for t in cutoffs:
        bag = bag_for_cutoff(instances_by_day, t, window)
        features = []
        for inst in bag:
            # each instance carries its own day's context, never the cutoff's
            ctx = (signal_ctx_by_day or {}).get(inst["day"], {})
            features.append({
                "day": inst["day"],
                "cluster": inst["cluster"],
                "vector": instance_vector(inst),
                "signals": instance_signals(inst, ctx),
            })
        folds.append({"cutoff": t, "lookback": lookback_days(t, window),
                      "instance_count": len(bag), "instances": features})
    return folds


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    print(__doc__.strip().splitlines()[0])
    print("frozen: embed=%d-d alias=%d-d instance=%d-d hdbscan(mcs=%d,ms=%d,%s,%s)"
          % (EMBED_DIM, ALIAS_DIM, BAG_INSTANCE_DIM, HDBSCAN_MIN_CLUSTER_SIZE,
             HDBSCAN_MIN_SAMPLES, HDBSCAN_METRIC,
             HDBSCAN_CLUSTER_SELECTION_METHOD))
    print("open spec points: embed_text, alias_one_hot join, row_family, "
          "day_key, embedding-dedup survivor, trailing-z baseline")
    if "--json" in argv:
        print(json.dumps({
            "embed_dim": EMBED_DIM, "alias_dim": ALIAS_DIM,
            "instance_dim": BAG_INSTANCE_DIM,
            "signals": list(SIGNAL_COLUMNS),
            "event_window": list(EVENT_WINDOW),
        }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
