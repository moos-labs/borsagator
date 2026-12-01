#!/usr/bin/env python3
"""GDELT GKG 2.0 streaming filter (INS-DATA-002 item 2 / G3).

Builds an entity-tagged article INDEX for the EGX33 universe from the free
GDELT bulk files. No key, no signup. GKG gives URL + metadata only, never
article text; this script never fetches article text. No verdicts.

Pipeline (Muhammad's GO, Moos Slack 1795726615.743939, 2026-11-26):
  masterfilelist -> parallel HTTPS fetch -> unzip in memory -> filter rows
  on the alias table (evaluation/gdelt_alias_table.csv) plus Egyptian
  outlet domains -> matched rows appended as JSON lines.

Layout: every GKG 2.x file in the archive, English AND translation, has 27
columns with identical positions (Moos review on #815: verified on
2024-05-15 09:00 both streams and the first 2015-02-18 file): record id 0,
date 1, SourceCollectionIdentifier 2, SourceCommonName 3,
DocumentIdentifier 4, Themes 7, V2EnhancedOrganizations 14, V2Tone 15.
Lines with any other column count are malformed: skipped and counted per
file, never parsed with a guessed layout.

Restart-safe by file name: STATE/done.txt records every fully processed
GKG file; reruns skip it. Matches are appended (fsync) BEFORE the done
marker, so a crash reprocesses at most one file; --finalize dedupes on
(gkg_record_id, url) and skips any truncated/corrupted line an interrupted
append can leave, counting them. STATE/config.json binds the state dir to
the alias table hash, date range and out dir; it is written atomically
(temp file, fsync, os.replace) before any archive is recorded done. A
mismatch or unreadable config refuses to run: rebind with a FRESH --out
directory (delete config.json + done.txt), or also delete matches.jsonl to
reuse the out dir -- a fresh bind never inherits prior matches, and an
unchanged config keeps them so normal restarts keep working.

Rows kept when EITHER:
  - a V2Organizations entry matches a ticker alias (word-boundary,
    case/punctuation-insensitive), no per-ticker block pattern matches,
    and - when the alias carries require_patterns in the alias table - at
    least one require pattern also matches the same entry (reason "alias"
    or "both"), OR
  - SourceCommonName is an Egyptian outlet domain (reason "eg_domain";
    candidates for a later alias-free pass, kept with no ticker).

Alias-table hygiene after the 2024-05 pilot (six false-hit patterns in
docs/gdelt-gkg-pilot-2024-05.md): require_patterns is a per-ALIAS context
gate - the alias only matches entries that also contain one of its
patterns (EFIH "e-Finance"/"eFinance" and MTIE "MM Group" require
"egypt"; OCDI "SODIC" requires "egypt|development"). PHDC and CIRA carry
block patterns (squash-club phrases, "Cira Center/Centre"). SAUD is
restricted to the Egypt aliases ("Al Baraka Bank Egypt", "Al Baraka
Egypt"); the bare "Al Baraka Bank" alias is dropped.

Fetch mode:
  gdelt_gkg_filter.py --aliases evaluation/gdelt_alias_table.csv \
      --start 20240501000000 --end 20240531235959 \
      --master state/masterfilelist.txt \
      --master-translation state/masterfilelist-translation.txt \
      --state state --out out --workers 6 [--budget-seconds 100]

Finalize mode:
  gdelt_gkg_filter.py --finalize --out out
      -> out/published/matches.parquet (if pyarrow installed) else .csv,
         out/published/alias_hit_summary.csv (rows per ticker x matched org
         entry, paired per ticker so multi-issuer rows never cross-pair;
         column 4 ticker_distinct_days is the ticker's distinct day count, the
         same value on every entry row of that ticker)
      with macro rows present also -> out/published/macro_matches.parquet
         (or .csv) and out/published/macro_theme_summary.csv (theme, family,
         rows, distinct_days)
      out/published is a SYMLINK to one generation directory
      (published.gen-<ns>-<rand>/). --finalize builds a complete new
      generation and switches the link with ONE os.replace, so both pairs
      switch together and a reader that resolved the link once never sees new
      matches beside an old summary. A failed build keeps the old generation
      and leaves no partial one. Generations are never pruned automatically:
      publish_core.prune_generations(<out>/published, keep) is an explicit
      operator step, never while a reader holds an older generation.
      Readers: resolve the link ONCE (publish_core.resolve_dir) and open every
      file beneath the returned path.
  Streams input and output with bounded memory (INS-FIX-1049, issue #1049):
  dedupe, sort and the summary aggregates run in a temporary SQLite db
  (page cache capped, temp b-trees on disk) instead of in-memory lists,
  so RSS does not grow with shard size (measured peak about 229 MB on a
  multi-GiB shard); parquet is written in row-group
  batches, never from a whole-table list.

Macro channel (INS-MACRO-NEWS-001, opt-in via --themes
  evaluation/gdelt_macro_themes.csv): a second, independent capture
  channel for MENA macro research. Rows are captured when a GKG line
  carries at least one configured V1Themes token (exact token match; the
  lookup lists only tokens verified to exist in GDELT theme output, with
  usage counts) AND at least one MENA geo signal from V2EnhancedLocations
  (FIPS10-4 country code in field 3, e.g. EG Egypt / MU Oman / WE West
  Bank / GZ Gaza, or an exact name rule such as suez). EPU_POLICY and
  WB_696_PUBLIC_SECTOR_MANAGEMENT are kind=feature tokens: recorded on
  captured rows as count features, never row filters. Broad buckets like
  GENERAL_HEALTH are excluded by omission from the lookup.
  Macro rows go to out/macro_matches.jsonl (slim schema: file, stream,
  gkg_record_id, date, source, url, themes, families, theme_families,
  features, geo[:5], tone, positive, negative, word_count), never into
  matches.jsonl. State is independent too: STATE/macro_done.txt and
  STATE/macro_config.json (same atomic bind + refuse-on-mismatch semantics
  as config.json; a fresh bind refuses a non-empty macro_matches.jsonl).
  done.txt and matches.jsonl are byte-identical whether or not --themes is
  passed.
  Shard pickup with no progress lost: git pull the merged branch, restart
  the same command plus --themes evaluation/gdelt_macro_themes.csv. The
  company channel resumes from done.txt untouched; macro_done.txt starts
  empty, so files already processed before the restart are reprocessed
  once, macro-only (downloaded once, company rows not rewritten), until
  macro_done.txt catches up; from then on both channels run in the same
  pass.

Only https://data.gdeltproject.org URLs are fetched (http master-list
entries are upgraded); files over 200 MB are refused. pyahocorasick and
pyarrow are optional speed/format dependencies of this backfill tool only
(not worker runtime; requirements.txt stays untouched). Without
pyahocorasick the prefilter falls back to one combined regex (about 25x
slower per file); without pyarrow --finalize writes CSV.
"""
import argparse, csv, errno, hashlib, io, json, os, re, shutil, sqlite3, stat, sys, tempfile, time, zipfile
try:
    import fcntl
except ImportError:  # non-POSIX: no advisory lock available
    fcntl = None
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

# publish_core sits beside this file. Running by path (python scripts/x.py) puts this directory on sys.path, but
# runpy.run_path and an import from another working directory do not, so put it there explicitly.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import publish_core as PC  # noqa: E402

# 27-column GKG 2.x layout, both streams (see module docstring).
C_ID, C_DATE, C_SOURCE, C_URL, C_THEMES, C_LOCS, C_ORGS, C_TONE = 0, 1, 3, 4, 7, 10, 14, 15
N_COLS = 27

ALLOWED_HOST = "data.gdeltproject.org"
MAX_FILE_BYTES = 200 * 1000 * 1000

EG_DOMAINS = {
    "ahram.org.eg", "almasryalyoum.com", "youm7.com", "masrawy.com",
    "shorouknews.com", "elwatannews.com", "dostor.org", "elfagr.org",
    "vetogate.com", "alwafd.org", "akhbarelyom.com", "albawabhnews.com",
    "almalnews.com", "amwalalghad.com", "egypttoday.com",
    "dailynewsegypt.com", "enterprise.press", "arabfinance.com",
    "mubasher.info", "egyptindependent.com", "egx.com.eg", "elbalad.news",
    "cairo24.com", "almesryoon.com", "misr365.com", "elwatan.org",
}

# translate-based normalization: every non-alphanumeric codepoint -> space
# (one-time table build, then ~3x faster than a regex sub per line).
_NORM_TABLE = {i: 32 for i in range(0x110000) if not chr(i).isalnum()}

def norm(s):
    return " ".join(s.lower().translate(_NORM_TABLE).split())

def _make_prefilter(needles):
    """Line prefilter. Fast path: pyahocorasick over the NORMALIZED line
    (pip install pyahocorasick; the 4 TB full run wants it). Fallback: one
    combined regex over the normalized line. Needles are normalized aliases
    plus normalized Egyptian outlet domains."""
    try:
        import ahocorasick

        automaton = ahocorasick.Automaton()
        for i, n in enumerate(needles):
            automaton.add_word(n, i)
        automaton.make_automaton()

        def hit(norm_line):
            return any(True for _ in automaton.iter(norm_line))

        hit.engine = "ahocorasick"
        return hit
    except ImportError:
        pat = re.compile("|".join(sorted((re.escape(n) for n in needles),
                                         key=len, reverse=True)))

        def hit(norm_line):
            return pat.search(norm_line) is not None

        hit.engine = "regex"
        return hit

def load_aliases(path, extra_needles=()):
    """Return (alias_items, block_map, require_map, prefilter). alias_items:
    list of (normalized alias, tickers) sorted longest first. require_map is
    keyed by normalized alias (not ticker): a context gate on that alias,
    e.g. the generic short aliases, never on full-name aliases. extra_needles
    are added to the line prefilter (macro theme capture)."""
    alias_map, block_map, require_map = {}, {}, {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            a = norm(r["alias"])
            if not a:
                continue
            alias_map.setdefault(a, set()).add(r["ticker"])
            if r["block_patterns"]:
                block_map.setdefault(r["ticker"], set()).update(
                    norm(b) for b in r["block_patterns"].split("|") if b.strip())
            req = r.get("require_patterns") or ""
            if req:
                require_map.setdefault(a, set()).update(
                    norm(b) for b in req.split("|") if b.strip())
    needles = sorted(alias_map) + sorted(norm(d) for d in EG_DOMAINS)
    needles += sorted(extra_needles)
    prefilter = _make_prefilter(needles)
    alias_items = sorted(alias_map.items(), key=lambda kv: -len(kv[0]))
    return alias_items, block_map, require_map, prefilter

def load_themes(path):
    """Macro theme lookup (evaluation/gdelt_macro_themes.csv). Returns
    (theme_to_family, geo_countries, geo_names, feature_tokens, sha256 of
    the file). kind=theme rows are exact V1Themes tokens that capture a
    row; kind=feature rows are exact tokens counted on captured rows but
    never capturing one themselves (EPU_POLICY, WB_696_PUBLIC_SECTOR_MANAGEMENT);
    kind=geo rows are 'country:<FIPS code>' matched on V2EnhancedLocations
    field 3 or 'name:<substring>' matched on the lowercased location full
    name. A row is captured only when BOTH a theme and a geo rule match
    (Egypt/Suez/MENA scope, per the INS-MACRO-NEWS-001 design)."""
    theme2family, geo_countries, geo_names, features = {}, set(), set(), set()
    with open(path, newline="", encoding="utf-8") as f:
        raw = f.read()
    sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    for r in csv.DictReader(io.StringIO(raw)):
        kind, val = (r.get("kind") or "").strip(), (r.get("value") or "").strip()
        if not val:
            continue
        if kind == "theme":
            theme2family[val] = (r.get("family") or "").strip()
        elif kind == "feature":
            features.add(val)
        elif kind == "geo" and val.startswith("country:"):
            geo_countries.add(val.split(":", 1)[1].strip())
        elif kind == "geo" and val.startswith("name:"):
            geo_names.add(val.split(":", 1)[1].strip().lower())
    return theme2family, geo_countries, geo_names, features, sha

CORE_GEO_NAMES = ("egypt", "suez", "red sea")  # mirrors ins_macro_news_mil

# Bump when the geo evidence a captured macro row carries changes (the
# geo_core rules or the exported geo list). The macro checkpoint identity
# (macro_config.json) carries it, so an upgrade regenerates completed macro
# inputs on resume instead of finalizing stale or blank geo evidence
# (ARCH-1045-2).
GEO_EVIDENCE_VERSION = 1


def match_macro(themes_field, locs_field, theme2family, geo_countries,
                geo_names, feature_tokens=frozenset()):
    """Capture a row for the macro channel: at least one exact V1Themes token
    in the lookup AND at least one V2EnhancedLocations entry matching the geo
    rules. Returns (matched {theme: family}, sorted families, geo hits,
    feature hits) or None. Theme matching is exact-token, never substring;
    geo hits are kept as location names (capped) for review. Feature tokens
    (EPU_POLICY, WB_696_PUBLIC_SECTOR_MANAGEMENT) are counted on captured
    rows but never capture a row by themselves."""
    matched = {}
    feats = []
    for tok in themes_field.split(";"):
        tok = tok.strip()
        fam = theme2family.get(tok)
        if fam is not None:
            matched[tok] = fam
        elif tok in feature_tokens:
            feats.append(tok)
    if not matched:
        return None
    geo_hits = []
    geo_core = 0  # from the FULL location field, not the capped geo list
    for ent in locs_field.split(";"):
        parts = ent.split("#")
        if len(parts) < 3:
            continue
        fullname, cc = parts[1], parts[2]
        # the name arm only applies where the country code is Egypt or absent
        # (water bodies carry none); "Egypt, Arkansas" (US) is not core
        # GDELT writes XX for a recognized water body with no country
        # ("Suez Canal#XX"), so XX counts as missing country evidence here.
        # A real foreign code (US "Suez Township") stays rejected.
        if cc == "EG" or (cc.strip() in ("", "XX") and any(
                n in fullname.lower() for n in CORE_GEO_NAMES)):
            geo_core = 1
        if cc in geo_countries:
            geo_hits.append(fullname or cc)
        elif any(n in fullname.lower() for n in geo_names):
            # a core name carrying a non-Egypt country code is a namesake the
            # geo_core arm already rejected; exporting it would let a
            # name-only consumer override the carried negative (ARCH-1045-1).
            # Water bodies carry no country code (GDELT writes XX) and stay.
            cc_s = cc.strip()
            if cc_s in ("", "XX", "EG") or not any(
                    n in fullname.lower() for n in CORE_GEO_NAMES):
                geo_hits.append(fullname)
    if not geo_hits:
        return None
    return (matched, sorted(set(matched.values())), geo_hits[:5], feats,
            geo_core)

def match_orgs(org_field, alias_items, block_map, require_map):
    """Match V2Organizations entries ('Name,charoffset';'-separated) against
    aliases. Returns {ticker: set(matched raw entry names)} so multi-issuer
    rows never cross-pair a ticker with another ticker's entry. An alias
    with require_patterns matches an entry only when one of its patterns
    also appears in the entry; a require-fail falls through to shorter
    aliases, a successful match (even fully blocked) stops at the longest."""
    by_ticker = {}
    for ent in org_field.split(";"):
        name = ent.rsplit(",", 1)[0] if "," in ent else ent
        n = " " + norm(name) + " "
        if len(n) <= 2:
            continue
        for a, ts in alias_items:
            if " " + a + " " in n:
                reqs = require_map.get(a, ())
                if reqs and not any(" " + q + " " in n for q in reqs):
                    continue  # context-gated alias; try shorter ones
                ok = ts - {t for t in ts
                           if any(" " + b + " " in n for b in block_map.get(t, ()))}
                for t in ok:
                    by_ticker.setdefault(t, set()).add(name.strip())
                break  # most specific (longest) alias wins for this entry
    return by_ticker

def is_eg_domain(source):
    s = source.lower().strip()
    return any(s == d or s.endswith("." + d) for d in EG_DOMAINS)

def parse_tone(field):
    p = field.split(",")
    return (p + [""] * 7)[:7]

def process_blob(name, stream, blob, alias_items, block_map, require_map, prefilter,
                 macro=None, do_company=True, do_macro=False):
    """Returns (rows, macro_rows, n_malformed). Lines with != 27 columns are
    skipped, never parsed with a guessed layout. macro is the load_themes()
    triple; do_company/do_macro select the channels computed for THIS file
    (a file already in done.txt still gets macro-only processing until it
    lands in macro_done.txt)."""
    out, macro_out = [], []
    n_malformed = 0
    text = blob.decode("utf-8", errors="replace")
    for line in text.split("\n"):
        if not line or not prefilter(norm(line)):
            continue
        cols = line.split("\t")
        if len(cols) != N_COLS:
            n_malformed += 1
            continue
        src = cols[C_SOURCE]
        if do_company:
            eg = is_eg_domain(src)
            by_ticker = match_orgs(cols[C_ORGS], alias_items, block_map, require_map)
            if by_ticker or eg:
                reason = ("both" if eg else "alias") if by_ticker else "eg_domain"
                tone = parse_tone(cols[C_TONE])
                entries = sorted({e for es in by_ticker.values() for e in es})
                out.append({
                    "file": name, "stream": stream, "gkg_record_id": cols[C_ID],
                    "date": cols[C_DATE], "source": src, "url": cols[C_URL],
                    "tickers": sorted(by_ticker),
                    "matched_by_ticker": {t: sorted(es) for t, es in sorted(by_ticker.items())},
                    "matched_org_entries": entries,
                    "reason": reason, "tone": tone[0], "positive": tone[1],
                    "negative": tone[2], "word_count": tone[6],
                    "themes": cols[C_THEMES][:500],
                })
        if do_macro and macro is not None:
            theme2family, geo_countries, geo_names, feature_tokens = macro
            mm = match_macro(cols[C_THEMES], cols[C_LOCS],
                             theme2family, geo_countries, geo_names,
                             feature_tokens)
            if mm is not None:
                matched, families, geo_hits, feats, geo_core = mm
                tone = parse_tone(cols[C_TONE])
                macro_out.append({
                    "file": name, "stream": stream, "gkg_record_id": cols[C_ID],
                    "date": cols[C_DATE], "source": src, "url": cols[C_URL],
                    "themes": sorted(matched), "families": families,
                    "theme_families": matched, "features": feats,
                    "geo": geo_hits, "geo_core": geo_core,
                    "tone": tone[0], "positive": tone[1],
                    "negative": tone[2], "word_count": tone[6],
                })
    return out, macro_out, n_malformed

def list_files(master_specs, start, end):
    """master_specs: [(path, stream)]. (url, stream) pairs sorted, filtered
    to 14-digit timestamp prefixes in [start, end]."""
    files = []
    for path, stream in master_specs:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) != 3:
                    continue
                url = parts[2]
                base = url.rsplit("/", 1)[-1]
                if not base.endswith(".gkg.csv.zip"):
                    continue
                ts = base.split(".")[0]
                if ts.isdigit() and len(ts) == 14 and start <= ts <= end:
                    files.append((url, stream))
    return sorted(files)

def fetch(url, timeout=90):
    parts = urlsplit(url)
    if parts.netloc != ALLOWED_HOST:
        raise ValueError(f"refusing non-GDELT host: {parts.netloc or url[:40]}")
    if parts.scheme == "http":
        url = "https" + url[len("http"):]
    elif parts.scheme != "https":
        raise ValueError(f"refusing non-HTTPS scheme: {parts.scheme}")
    req = Request(url, headers={"User-Agent": "gdelt-gkg-filter/1.0 (research index)"})
    with urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"file over {MAX_FILE_BYTES} bytes")
    return data

def truncate_incomplete_tail(path):
    """Drop a trailing partial line (no final newline) left by a crash
    mid-append, so the next append does not glue onto it. Works on bytes:
    0x0A never occurs inside a UTF-8 multi-byte sequence, so cutting
    after the last newline is byte-safe. Returns the bytes removed. The
    removed record belongs to a file not yet marked done (matches are
    written before the done marker), so it is replayed on the next run."""
    if not os.path.exists(path):
        return 0
    size = os.path.getsize(path)
    if size == 0:
        return 0
    with open(path, "r+b") as f:
        f.seek(size - 1)
        if f.read(1) == b"\n":
            return 0
        pos, cut = size, 0
        while pos > 0:
            step = min(65536, pos)
            pos -= step
            f.seek(pos)
            i = f.read(step).rfind(b"\n")
            if i >= 0:
                cut = pos + i + 1
                break
        f.truncate(cut)
        f.flush()
        os.fsync(f.fileno())
    return size - cut


def drop_stale_macro_rows(path, archives):
    """Atomically rewrite macro_matches.jsonl without the rows captured from
    the given archive names. Rows without a file key and unparsable lines are
    kept untouched. Returns the number of rows removed."""
    if not archives or not os.path.exists(path) or os.path.getsize(path) == 0:
        return 0
    removed = 0
    tmp = path + ".tmp"
    with open(path, "rb") as src, open(tmp, "wb") as dst:
        for raw_line in src:
            try:
                r = json.loads(raw_line.decode("utf-8"))
                stale = r.get("file") in archives
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                stale = False
            if stale:
                removed += 1
            else:
                dst.write(raw_line)
        dst.flush()
        os.fsync(dst.fileno())
    if removed:
        os.replace(tmp, path)
    else:
        os.remove(tmp)
    return removed


def run_fetch(a):
    os.makedirs(a.state, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    a.start = a.start.ljust(14, "0")
    a.end = a.end.ljust(14, "9")
    aliases_sha = hashlib.sha256(open(a.aliases, "rb").read()).hexdigest()
    config = {"aliases_sha256": aliases_sha, "start": a.start, "end": a.end,
              "out": os.path.abspath(a.out)}
    config_path = os.path.join(a.state, "config.json")
    if os.path.exists(config_path):
        try:
            old = json.load(open(config_path))
        except (json.JSONDecodeError, OSError) as e:
            sys.exit(f"state config unreadable ({e}); rebind with a fresh --out "
                     f"directory: delete {config_path} and done.txt")
        if old != config:
            sys.exit(f"state config mismatch: {old} vs {config}; rebind with a "
                     f"fresh --out directory (delete {config_path} and done.txt), "
                     f"or delete matches.jsonl as well to reuse the out dir")
    else:
        probe = os.path.join(a.out, "matches.jsonl")
        if os.path.exists(probe) and os.path.getsize(probe) > 0:
            sys.exit(f"{probe} has rows from a previous configuration; use a "
                     f"fresh --out directory or delete it before rebinding")
        # atomic publish: temp + fsync + replace, before any archive is done
        tmp = config_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(config, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, config_path)
    done_path = os.path.join(a.state, "done.txt")
    matches_path = os.path.join(a.out, "matches.jsonl")
    for pth in (matches_path, done_path):
        cut = truncate_incomplete_tail(pth)
        if cut:
            print(f"truncated {cut} bytes of incomplete tail in {pth}", flush=True)
    done = set()
    if os.path.exists(done_path):
        done = set(open(done_path, encoding="utf-8").read().split())
    macro = None
    macro_done = set()
    macro_matches_path = os.path.join(a.out, "macro_matches.jsonl")
    md_path = os.path.join(a.state, "macro_done.txt")
    if getattr(a, "themes", None):
        theme2family, geo_countries, geo_names, feature_tokens, tsha = load_themes(a.themes)
        macro = (theme2family, geo_countries, geo_names, feature_tokens)
        mcfg = {"themes_sha256": tsha, "start": a.start, "end": a.end,
                "out": os.path.abspath(a.out),
                "geo_evidence_version": GEO_EVIDENCE_VERSION}
        mcfg_path = os.path.join(a.state, "macro_config.json")
        if os.path.exists(mcfg_path):
            try:
                oldm = json.load(open(mcfg_path))
            except (json.JSONDecodeError, OSError) as e:
                sys.exit(f"macro state config unreadable ({e}); rebind with a fresh --out "
                         f"directory: delete {mcfg_path} and macro_done.txt")
            if oldm != mcfg:
                # a geo-evidence upgrade alone is not a rebind: it invalidates
                # every completed archive, so the resumed run regenerates the
                # completed macro inputs and the corrected replay replaces
                # the stale rows at finalize time (ARCH-1045-2). Clear the
                # done-list before republishing the config, so a crash
                # between the two just replays the upgrade on the next run.
                base_old = {k: v for k, v in oldm.items()
                            if k != "geo_evidence_version"}
                base_new = {k: v for k, v in mcfg.items()
                            if k != "geo_evidence_version"}
                if (base_old == base_new
                        and int(oldm.get("geo_evidence_version", 0))
                        < GEO_EVIDENCE_VERSION):
                    print("geo evidence v%s -> v%d: regenerating completed "
                          "macro inputs" % (oldm.get("geo_evidence_version", 0),
                                            GEO_EVIDENCE_VERSION), flush=True)
                    open(md_path, "w").close()
                    tmp = mcfg_path + ".tmp"
                    with open(tmp, "w") as f:
                        json.dump(mcfg, f, indent=1)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, mcfg_path)
                else:
                    sys.exit(f"macro state config mismatch: {oldm} vs {mcfg}; rebind with a "
                             f"fresh --out directory (delete {mcfg_path} and macro_done.txt), "
                             f"or delete macro_matches.jsonl as well to reuse the out dir")
        else:
            if os.path.exists(macro_matches_path) and os.path.getsize(macro_matches_path) > 0:
                sys.exit(f"{macro_matches_path} has rows from a previous configuration; use a "
                         f"fresh --out directory or delete it before rebinding")
            tmp = mcfg_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(mcfg, f, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, mcfg_path)
        for pth in (macro_matches_path, md_path):
            cut = truncate_incomplete_tail(pth)
            if cut:
                print(f"truncated {cut} bytes of incomplete tail in {pth}", flush=True)
        if os.path.exists(md_path):
            macro_done = set(open(md_path, encoding="utf-8").read().split())
    extra_needles = ([norm(t) for t in macro[0]] + [norm(n) for n in macro[2]]) if macro else ()
    alias_items, block_map, require_map, prefilter = load_aliases(a.aliases, extra_needles=extra_needles)
    specs = []
    if a.master:
        specs.append((a.master, "english"))
    if a.master_translation:
        specs.append((a.master_translation, "translation"))
    files = []
    for u, s in list_files(specs, a.start, a.end):
        name = u.rsplit("/", 1)[-1]
        need_c = name not in done
        need_m = macro is not None and name not in macro_done
        if need_c or need_m:
            files.append((u, s, need_c, need_m))
    if macro is not None:
        # Replace, never append to, the prior macro output of every archive
        # about to be (re)played: after a filter upgrade a row that no longer
        # qualifies would otherwise survive into finalize. The archives are
        # still absent from macro_done.txt until their replay lands, so a
        # crash after this rewrite just replays them again.
        replay = {u.rsplit("/", 1)[-1] for u, _s, _c, nm in files if nm}
        drop_stale_macro_rows(macro_matches_path, replay)
    t0, n_done, n_bytes, n_rows, n_mrows, n_malformed = time.time(), 0, 0, 0, 0, 0
    print(f"todo={len(files)} done_prev={len(done)} macro_done_prev={len(macro_done)} "
          f"prefilter={prefilter.engine}", flush=True)

    def work(item):
        url, stream, need_c, need_m = item
        name = url.rsplit("/", 1)[-1]
        try:
            raw = fetch(url)
            z = zipfile.ZipFile(io.BytesIO(raw))
            blob = z.read(z.namelist()[0])
        except Exception as e:
            return name, stream, 0, None, None, 0, need_c, need_m, f"{type(e).__name__}: {e}"
        rows, mrows, bad = process_blob(name, stream, blob, alias_items, block_map,
                                        require_map, prefilter, macro=macro,
                                        do_company=need_c, do_macro=need_m)
        return name, stream, len(raw), rows, mrows, bad, need_c, need_m, None

    batch = max(a.workers * 4, 8)
    done_f = open(done_path, "a", encoding="utf-8")
    out_f = open(matches_path, "a", encoding="utf-8")
    macro_f = open(macro_matches_path, "a", encoding="utf-8") if macro else None
    mdone_f = open(md_path, "a", encoding="utf-8") if macro else None
    try:
        with ThreadPoolExecutor(max_workers=a.workers) as ex:
            i = 0
            while i < len(files):
                chunk = files[i:i + batch]
                for name, stream, nbytes, rows, mrows, bad, need_c, need_m, err in ex.map(work, chunk):
                    if err:
                        print(f"skip {name}: {err}", flush=True)
                        continue  # NOT marked done: retried on the next run
                    if need_c:
                        for r in rows:
                            out_f.write(json.dumps(r, ensure_ascii=False) + "\n")
                        out_f.flush()
                        os.fsync(out_f.fileno())
                        done_f.write(name + "\n")
                        done_f.flush()
                        os.fsync(done_f.fileno())
                    if need_m:
                        for r in mrows:
                            macro_f.write(json.dumps(r, ensure_ascii=False) + "\n")
                        macro_f.flush()
                        os.fsync(macro_f.fileno())
                        mdone_f.write(name + "\n")
                        mdone_f.flush()
                        os.fsync(mdone_f.fileno())
                    n_done += 1
                    n_bytes += nbytes
                    n_rows += len(rows)
                    n_mrows += len(mrows)
                    n_malformed += bad
                i += batch
                el = time.time() - t0
                rate = n_bytes / 1e6 / el if el else 0
                print(f"progress {n_done}/{len(files)} rows={n_rows} macro_rows={n_mrows} malformed={n_malformed} "
                      f"mb={n_bytes/1e6:.0f} rate={rate:.1f}MB/s elapsed={el:.0f}s", flush=True)
                if a.budget_seconds and el > a.budget_seconds:
                    print("budget exhausted; rerun to resume", flush=True)
                    break
    finally:
        done_f.close()
        out_f.close()
        if macro_f:
            macro_f.close()
        if mdone_f:
            mdone_f.close()
    print(f"chunk done: processed={n_done} remaining={len(files)-n_done} rows={n_rows} macro_rows={n_mrows}", flush=True)

def _finalize_db(out, sweep=True):
    """Temp SQLite db for streaming finalize: dedupe, sort and aggregates
    live here so RSS stays bounded on multi-GiB shards (INS-FIX-1049).

    sweep=True deletes every scratch DB in out left by an earlier SIGKILLed
    finalize. That is only safe while the caller holds the finalize lock;
    without mutual exclusion a scratch DB may belong to a live peer, so the
    caller passes sweep=False (INS-FIX-1049f A2)."""
    if sweep:
        try:
            for name in os.listdir(out):
                if name.startswith(".finalize-") and name.endswith(".db"):
                    try:
                        os.unlink(os.path.join(out, name))
                    except OSError:
                        pass
        except OSError:
            pass
    fd, dbpath = tempfile.mkstemp(prefix=".finalize-", suffix=".db", dir=out)
    os.close(fd)
    db = None
    try:
        db = sqlite3.connect(dbpath, isolation_level=None)  # explicit BEGIN
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        db.execute("PRAGMA temp_store=FILE")     # sort b-trees spill to disk
        db.execute("PRAGMA cache_size=-16000")   # cap page cache at ~16 MB
    except BaseException:
        # init failed: the caller never gets dbpath, so remove it here
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        try:
            os.unlink(dbpath)
        except OSError:
            pass
        raise
    return db, dbpath


# Row-group sizing for the Parquet output (INS-FIX-1049f F1). ParquetWriter
# keeps the metadata of every row group in memory until close, so the number
# of row groups is what grows with shard size. Each group is built from one
# in-memory batch, so group size is also capped to keep the batch bounded.
MIN_GROUP_ROWS = 2000
MAX_GROUP_ROWS = 100000
MAX_ROW_GROUPS = 2000


def _row_group_rows(total):
    """Rows per row group: at least MIN_GROUP_ROWS, grown so that `total`
    rows need at most MAX_ROW_GROUPS groups, never above MAX_GROUP_ROWS."""
    want = -(-total // MAX_ROW_GROUPS) if total > 0 else 1
    return min(MAX_GROUP_ROWS, max(MIN_GROUP_ROWS, want))


# ------------------------------------------------------------- publishing
# Every published report set is ONE directory generation, switched by ONE
# symlink replace (publish_core.publish_dir): <out>/published ->
# <out>/published.gen-<ns>-<rand>/. A reader calls
# publish_core.resolve_dir(<out>/published) ONCE and opens every file beneath
# the returned path, so it never reads new matches beside an old summary.
# The core keeps the group of the replaced generation and fails closed when it
# cannot; the owner is not transferred and no ACL is copied. Generations are
# never pruned automatically (prune_generations is an explicit operator step).
PUBLISHED_DIR = "published"
PARQUET_MAGIC = b"PAR1"


def _published_link(out):
    return os.path.join(out, PUBLISHED_DIR)


def _rows_ext():
    """The matches file extension this environment writes: parquet with
    pyarrow, else csv."""
    try:
        import pyarrow  # noqa: F401
        import pyarrow.parquet  # noqa: F401
        return ".parquet"
    except ImportError:
        return ".csv"


def _expected_names(have_macro):
    """Every file this run publishes. The generation validator checks the
    WHOLE set, so a restart covers every matches format the environment can
    write (parquet or csv), not only the name one branch of the code knew."""
    ext = _rows_ext()
    names = ["matches" + ext, "alias_hit_summary.csv"]
    if have_macro:
        names += ["macro_matches" + ext, "macro_theme_summary.csv"]
    return names


def _live_generation_modes(out):
    """{name: mode} of the files in the generation that is live now, so a
    republished report keeps the mode it had (a restricted report stays
    restricted). No live generation yet -> {}."""
    try:
        live = PC.resolve_dir(_published_link(out))
    except PC.PublishError:
        return {}
    modes = {}
    for name in os.listdir(live):
        p = os.path.join(live, name)
        if os.path.isfile(p) and not os.path.islink(p):
            modes[name] = stat.S_IMODE(os.stat(p).st_mode)
    return modes


def _write_rows_into(db, table, gen, base, cols, flatten):
    """Stream deduped rows ordered by (date, gkg_record_id, url) into
    <gen>/<base>.parquet or, without pyarrow, <gen>/<base>.csv.
    Parquet row groups are capped by _row_group_rows(), so the metadata
    ParquetWriter retains until close stays near MAX_ROW_GROUPS entries (it
    grows by one entry per MAX_GROUP_ROWS rows beyond MAX_ROW_GROUPS *
    MAX_GROUP_ROWS rows); RSS is otherwise independent of shard size.
    The generation directory is new, so the file is created O_EXCL: nothing is
    staged beside a live report and nothing has to be renamed away on failure.
    Returns the file name."""
    total = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    cur = db.execute(f"SELECT payload FROM {table} ORDER BY date, rid, url")
    have_pa = _rows_ext() == ".parquet"
    wrote = base + (".parquet" if have_pa else ".csv")
    dest = os.path.join(gen, wrote)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    if have_pa:
        import pyarrow as pa
        import pyarrow.parquet as pq
        group_rows = _row_group_rows(total)
        schema = pa.schema([(c, pa.string()) for c in cols])
        with os.fdopen(fd, "wb") as sink, \
                pq.ParquetWriter(sink, schema) as writer:
            batch = []
            for (payload,) in cur:
                batch.append(flatten(json.loads(payload)))
                if len(batch) >= group_rows:  # one row group, never the table
                    writer.write_table(pa.Table.from_pylist(batch, schema=schema),
                                       row_group_size=group_rows)
                    batch.clear()
            if batch:
                writer.write_table(pa.Table.from_pylist(batch, schema=schema),
                                   row_group_size=group_rows)
    else:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for (payload,) in cur:
                w.writerow(flatten(json.loads(payload)))
    return wrote


def _generation_validator(expected):
    """validate(gen) for publish_dir: every expected file exists, is a regular
    file (never a symlink), is not empty and carries its format's header, so a
    generation that switched is complete for every matches format this
    environment writes."""
    def validate(gen):
        for name in expected:
            p = os.path.join(gen, name)
            try:
                st = os.lstat(p)
            except FileNotFoundError:
                raise RuntimeError("generation is missing %s" % name)
            if not stat.S_ISREG(st.st_mode):
                raise RuntimeError("%s is not a regular file" % name)
            if st.st_size == 0:
                raise RuntimeError("%s is empty" % name)
            if name.endswith(".parquet"):
                with open(p, "rb") as f:
                    if f.read(4) != PARQUET_MAGIC:
                        raise RuntimeError("%s is not a parquet file" % name)
            elif name.endswith(".csv"):
                with open(p, "rb") as f:
                    if b"," not in f.readline():
                        raise RuntimeError("%s has no csv header" % name)
        return True
    return validate


def _drop_staged(paths):
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass


def _finalize_lock(out):
    """Exclusive non-blocking advisory lock on the output dir, held by the
    returned fd until closed (INS-FIX-1049e). A second finalizer fails fast
    instead of sweeping the first one's scratch db. Opened read-only: flock
    LOCK_EX needs no write access, and a second operator in the group-writable
    directory could not open a 0644 lock file read-write (INS-FIX-1049m B)."""
    fd = os.open(os.path.join(out, ".finalize.lock"), os.O_RDONLY | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise RuntimeError("another --finalize is running on " + out)
    return fd


def run_finalize(a):
    lock_fd = _finalize_lock(a.out)
    locked = fcntl is not None
    if not locked:
        print("warning: fcntl unavailable, --finalize has no mutual exclusion on "
              + a.out + "; scratch and stage sweeps are skipped and an existing "
              "staging file aborts the run", file=sys.stderr, flush=True)
    try:
        _run_finalize_locked(a, locked)
    finally:
        os.close(lock_fd)  # releases the flock


def _run_finalize_locked(a, locked=True):
    db, dbpath = _finalize_db(a.out, sweep=locked)
    try:
        db.execute("BEGIN")
        db.execute("CREATE TABLE rows (rid TEXT NOT NULL, url TEXT NOT NULL, "
                   "date TEXT NOT NULL, payload TEXT NOT NULL, "
                   "PRIMARY KEY (rid, url)) WITHOUT ROWID")
        db.execute("CREATE TABLE alias (t TEXT NOT NULL, e TEXT NOT NULL, "
                   "d TEXT NOT NULL)")
        n_rows = n_corrupt = eg_only = 0
        alias_batch = []
        with open(os.path.join(a.out, "matches.jsonl"), "rb") as f:
            for raw_line in f:
                try:
                    # decode per line: a split multi-byte char in an
                    # interrupted append must not stop the whole export
                    line = raw_line.decode("utf-8")
                    r = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    n_corrupt += 1  # interrupted append; skip, do not block
                    continue
                cur = db.execute("INSERT OR IGNORE INTO rows VALUES (?,?,?,?)",
                                 (r["gkg_record_id"], r["url"], r["date"], line))
                if cur.rowcount == 0:
                    continue  # duplicate (gkg_record_id, url)
                n_rows += 1
                if r["reason"] == "eg_domain":
                    eg_only += 1
                d = r["date"][:8]
                for t in r["tickers"]:
                    entries = r.get("matched_by_ticker", {}).get(t) or r["matched_org_entries"]
                    for e in entries:
                        alias_batch.append((t, e, d))
                if len(alias_batch) >= 10000:
                    db.executemany("INSERT INTO alias VALUES (?,?,?)", alias_batch)
                    alias_batch.clear()
        if alias_batch:
            db.executemany("INSERT INTO alias VALUES (?,?,?)", alias_batch)
        db.execute("COMMIT")
        cols = ["gkg_record_id", "date", "stream", "source", "url", "tickers",
                "matched_org_entries", "reason", "tone", "positive", "negative",
                "word_count", "themes"]
        # Per ticker x matched org entry, paired per ticker (no cross-pairing).
        # Column 4 is the TICKER's distinct day count -- len(days[t]) before
        # the streaming rewrite -- repeated on every entry row of that ticker,
        # NOT the (ticker, entry) pair's own count (INS-FIX-1049b).
        db.execute("CREATE TABLE alias_ticker AS "
                   "SELECT t, COUNT(DISTINCT d) AS nd FROM alias GROUP BY t")
        mpath = os.path.join(a.out, "macro_matches.jsonl")
        have_macro = os.path.exists(mpath)
        n_mrows = m_corrupt = 0
        mcols = ["gkg_record_id", "date", "stream", "source", "url", "themes",
                 "families", "features", "geo", "geo_core", "tone", "positive",
                 "negative", "word_count"]
        if have_macro:
            db.execute("BEGIN")
            db.execute("CREATE TABLE mrows (rid TEXT NOT NULL, url TEXT NOT NULL, "
                       "date TEXT NOT NULL, payload TEXT NOT NULL, "
                       "PRIMARY KEY (rid, url)) WITHOUT ROWID")
            db.execute("CREATE TABLE mtheme (t TEXT NOT NULL, fam TEXT NOT NULL, "
                       "d TEXT NOT NULL)")
            mbatch = []
            with open(mpath, "rb") as f:
                for raw_line in f:
                    try:
                        line = raw_line.decode("utf-8")
                        r = json.loads(line)
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        m_corrupt += 1  # interrupted append; skip, do not block
                        continue
                    cur = db.execute("INSERT OR IGNORE INTO mrows VALUES (?,?,?,?)",
                                     (r["gkg_record_id"], r["url"], r["date"], line))
                    if cur.rowcount == 0:
                        # main (#1045): a corrected replay (carries geo_core)
                        # replaces a stale first copy captured before geo_core
                        # existed. The theme summary is built from the final
                        # rows below, so a replaced row is counted once.
                        if "geo_core" in r:
                            db.execute("UPDATE mrows SET payload = ?, date = ? "
                                       "WHERE rid = ? AND url = ? "
                                       "AND payload NOT LIKE '%\"geo_core\"%'",
                                       (line, r["date"], r["gkg_record_id"], r["url"]))
                        continue
                    n_mrows += 1
            for (mline,) in db.execute("SELECT payload FROM mrows"):
                mr = json.loads(mline)
                d = mr["date"][:8]
                for t, f2 in mr["theme_families"].items():
                    mbatch.append((t, f2, d))
                if len(mbatch) >= 10000:
                    db.executemany("INSERT INTO mtheme VALUES (?,?,?)", mbatch)
                    mbatch.clear()
            if mbatch:
                db.executemany("INSERT INTO mtheme VALUES (?,?,?)", mbatch)
            db.execute("COMMIT")

        def flatten_rows(r):
            return {
                "gkg_record_id": r["gkg_record_id"], "date": r["date"], "stream": r["stream"],
                "source": r["source"], "url": r["url"], "tickers": ";".join(r["tickers"]),
                "matched_org_entries": ";".join(r["matched_org_entries"]), "reason": r["reason"],
                "tone": r["tone"], "positive": r["positive"], "negative": r["negative"],
                "word_count": r["word_count"], "themes": r["themes"],
            }

        def flatten_macro(r):
            return {
                "gkg_record_id": r["gkg_record_id"], "date": r["date"], "stream": r["stream"],
                "source": r["source"], "url": r["url"], "themes": ";".join(r["themes"]),
                "families": ";".join(r["families"]), "features": ";".join(r["features"]),
                "geo": ";".join(r["geo"]),
                "geo_core": (str(int(r["geo_core"])) if r.get("geo_core") is not None else ""),
                "tone": r["tone"], "positive": r["positive"], "negative": r["negative"],
                "word_count": r["word_count"],
            }

        modes = _live_generation_modes(a.out)
        info = {}

        def build(gen):
            wrote = _write_rows_into(db, "rows", gen, "matches", cols, flatten_rows)
            with open(os.path.join(gen, "alias_hit_summary.csv"), "w",
                      newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["ticker", "org_entry", "rows", "ticker_distinct_days"])
                for t, e, n, nd in db.execute(
                        "SELECT a.t, a.e, COUNT(*), k.nd FROM alias a "
                        "JOIN alias_ticker k ON k.t = a.t "
                        "GROUP BY a.t, a.e ORDER BY COUNT(*) DESC, a.t, a.e"):
                    w.writerow([t, e, n, nd])
            if have_macro:
                mwrote = _write_rows_into(db, "mrows", gen, "macro_matches",
                                          mcols, flatten_macro)
                with open(os.path.join(gen, "macro_theme_summary.csv"), "w",
                          newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    w.writerow(["theme", "family", "rows", "distinct_days"])
                    for t, fam, n, nd in db.execute(
                            "SELECT t, MIN(fam), COUNT(*), COUNT(DISTINCT d) FROM mtheme "
                            "GROUP BY t ORDER BY COUNT(*) DESC, t"):
                        w.writerow([t, fam, n, nd])
                info["mwrote"] = mwrote
            # a republished report keeps the mode it had: never wider
            for name in _expected_names(have_macro):
                if name in modes:
                    os.chmod(os.path.join(gen, name), modes[name])
            info["wrote"] = wrote

        # Both pairs switch together: one symlink replace publishes the set.
        PC.publish_dir(_published_link(a.out), build,
                       validate=_generation_validator(_expected_names(have_macro)),
                       policy="closed")
        print(f"rows={n_rows} alias_rows={n_rows-eg_only} eg_domain_only={eg_only} "
              f"corrupt_lines_skipped={n_corrupt} -> "
              f"{PUBLISHED_DIR}/{info['wrote']} + alias_hit_summary.csv")
        if have_macro:
            print(f"macro_rows={n_mrows} corrupt_lines_skipped={m_corrupt} -> "
                  f"{PUBLISHED_DIR}/{info['mwrote']} + macro_theme_summary.csv")
    finally:
        db.close()
        # Legacy debris only: this build publishes whole generations and
        # creates no stage files. A .finalize-stage-* left by a pre-migration
        # run is dropped, and only while we hold the finalize lock (otherwise
        # it may belong to a live peer). .finalize-bak-* files and their
        # markers are NEVER touched: any that exist may be the only copy of a
        # pre-migration report, and no restart check reads them any more.
        if locked:
            try:
                names = os.listdir(a.out)
            except OSError:
                names = []
            _drop_staged([os.path.join(a.out, n) for n in names
                          if n.startswith(".finalize-stage-")])
        try:
            os.unlink(dbpath)
        except OSError:
            pass


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--aliases", default="evaluation/gdelt_alias_table.csv")
    p.add_argument("--themes", help="macro theme lookup CSV (evaluation/gdelt_macro_themes.csv); "
                   "enables the parallel macro channel (macro_matches.jsonl + macro_done.txt)",
                   default=None)
    p.add_argument("--master")
    p.add_argument("--master-translation")
    p.add_argument("--start", default="20150218235900")  # first GKG 2.0 file
    p.add_argument("--end", default="99999999999999")
    p.add_argument("--state", default="state")
    p.add_argument("--out", default="out")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--budget-seconds", type=float, default=0)
    p.add_argument("--finalize", action="store_true")
    a = p.parse_args()
    if a.finalize:
        run_finalize(a)
    else:
        if not a.master and not a.master_translation:
            p.error("fetch mode needs --master and/or --master-translation")
        run_fetch(a)

if __name__ == "__main__":
    main()
