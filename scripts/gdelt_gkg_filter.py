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
directory AND a FRESH --state directory when both channels (--themes) are enabled: a
macro_config.json left in the old state stays bound to the old output and the filter refuses it
after writing the new company config, so give --state and --out together. For rebuilding only the
company channel in place (delete config.json + done.txt + absent.txt + absent_urls.txt +
transient.txt: the absence and transient checkpoints are NOT bound to the
configuration, so a stale absent.txt, or a stale (name, URL) binding in
absent_urls.txt, would exclude a basename a fresh master serves from
a new location before it is ever fetched), or also delete matches.jsonl to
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

Legacy migration (959ax ax-4): a state directory from before done_streams.txt existed lists completed
archives with no stream binding. The stream is read from the committed rows (matches.jsonl and, when
marked in the macro ledger, macro_matches.jsonl). One stream equal to the listing's: bound
automatically. One stream that differs: refused as a mismatch. No rows (a zero-match archive) or rows
naming several streams: the run exits with the gkg-filter-migration-refusal marker. To migrate, verify
which stream each archive was downloaded from, first remove any incomplete final record from
done_streams.txt (a trailing LF-less fragment of an interrupted append: drop it, preserving every
complete record), then append a "NAME STREAM" line for it and retry. Appending without that step
joins the fragment and the binding lookup then fails. When that cannot be verified, use a fresh
--state AND a fresh --out directory; the
refusal is kept, never guessed.

Only https://data.gdeltproject.org URLs are fetched (http master-list
entries are upgraded); files over 200 MB are refused. pyahocorasick and
pyarrow are optional speed/format dependencies of this backfill tool only
(not worker runtime; requirements.txt stays untouched). Without
pyahocorasick the prefilter falls back to one combined regex (about 25x
slower per file); without pyarrow --finalize writes CSV.
"""
import argparse, contextlib, csv, errno, glob, hashlib, io, json, os, re, shutil, sqlite3, stat, sys, tempfile, threading, time, zipfile
try:
    import fcntl
except ImportError:  # non-POSIX: no advisory lock available
    fcntl = None
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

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

# 959az2 F12: decompressed size cap for one archive member (a GKG member is well under this).
MAX_MEMBER_BYTES = 512 * 1024 * 1024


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

def url_name(url):
    """959aa N2: the archive name a URL identifies, from its parsed PATH (what
    fetch() requests), never from the text after the last slash of the whole
    string, which can be a fragment or query tail."""
    try:
        return urlsplit(url).path.rsplit("/", 1)[-1]
    except ValueError:
        # 959ac-1: the fallback strips the fragment and query too, so a URL
        # urlsplit rejects still identifies its archive name.
        return url.split("#", 1)[0].split("?", 1)[0].rsplit("/", 1)[-1]


def list_files(master_specs, start, end, skipped=None):
    """master_specs: [(path, stream)]. (url, stream) pairs sorted, filtered
    to 14-digit timestamp prefixes in [start, end]. An entry whose URL
    urlsplit() rejects is skipped, not fatal (959s F1): when `skipped` is a
    list its basename is appended there as a transient record; valid
    entries keep the http/https dedup."""
    files = []
    seen = {}   # (stream, basename) -> url: 959n F3 dedup / conflict check
    for path, stream in master_specs:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) != 3:
                    # 959w F1: a malformed line (e.g. size + URL, no
                    # checksum) naming an in-window archive is unresolved
                    # work, not silence. Blank, unrelated and out-of-window
                    # lines stay ignored.
                    if skipped is not None:
                        for tok in parts:
                            b = url_name(tok)   # 959ab A: a query suffix is not part of the name
                            t = b.split(".")[0]
                            if (b.endswith(".gkg.csv.zip") and t.isdigit()
                                    and len(t) == 14 and start <= t <= end):
                                skipped.append(b)
                                break
                    continue
                # 959y F1: field 2 of a well-formed record is the checksum. An
                # in-window archive token there means the record is malformed
                # (junk in field 3), so it is unresolved work, not silence.
                # 959aa N1: fields 1 AND 2 (size and checksum) are checked, so
                # [archiveURL, size, unrelatedPath] is caught as well.
                misplaced = None
                for tok in parts[:2]:
                    b2 = url_name(tok)   # 959ab A
                    t2 = b2.split(".")[0]
                    if (b2.endswith(".gkg.csv.zip") and t2.isdigit()
                            and len(t2) == 14 and start <= t2 <= end):
                        misplaced = b2
                        break
                if misplaced is not None:
                    if skipped is not None:
                        skipped.append(misplaced)
                    continue
                url = parts[2]
                base = url_name(url)
                if not base.endswith(".gkg.csv.zip"):
                    continue
                ts = base.split(".")[0]
                if ts.isdigit() and len(ts) == 14 and start <= ts <= end:
                    # 959aa N2: a fragment never reaches the server (Request
                    # drops it), so a URL carrying one can name one archive
                    # and be filed as another. It is unresolved work, not an
                    # entry; a plain URL for the same name stays valid.
                    if "#" in url:
                        if skipped is not None:
                            skipped.append(base)
                        continue
                    key = (stream, base)
                    # 959r F2: done.txt/absent.txt are keyed by basename
                    # only, so one basename in two streams would share a
                    # checkpoint key. Refuse before scheduling anything.
                    # 959t F1: register only after the URL parses, so an
                    # unparseable entry is skipped and never blocks a valid
                    # entry that shares its basename.
                    # 959p F9: compare EFFECTIVE urls, after the same
                    # http-to-https normalisation fetch() applies.
                    # 959u F1: apply fetch()'s host and scheme checks here,
                    # before the base_stream registration, so a foreign-host
                    # URL that fetch() would reject never claims a basename
                    # and cannot abort the run against a valid entry. A
                    # rejected entry counts as skipped (same as ValueError).
                    try:
                        parts = urlsplit(url)
                        scheme = parts.scheme
                        netloc = parts.netloc
                    except ValueError:
                        scheme = netloc = None
                    if netloc != ALLOWED_HOST or scheme not in ("http", "https"):
                        if skipped is not None:
                            skipped.append(base)
                        continue
                    # 959ay F2: the worker's basename-to-stream check (<ts>.translation.gkg.csv.zip is the
                    # translation stream, anything else english). An entry whose basename contradicts the
                    # selected stream (e.g. a translation archive under --master) is skipped, never
                    # registered under the wrong stream; correctly labelled entries stay valid.
                    if ("translation" if base.endswith(".translation.gkg.csv.zip") else "english") != stream:
                        if skipped is not None:
                            skipped.append(base)
                        continue
                    eff = eff_url(url)
                    if key in seen:
                        if seen[key] != eff:
                            # Same archive name, different URL: which bytes
                            # belong to the done marker is undecidable.
                            sys.exit(f"master listing names {base} twice with "
                                     f"different URLs ({stream}); refusing")
                        continue   # an exact duplicate entry is scheduled once
                    seen[key] = eff
                    files.append((url, stream))
    return sorted(files)

def _done_markers(text, terminated_only=False):
    """959ax ax-1: the ONE parser for both done ledgers (company and macro). Records are
    delimited by physical LF only (read with newline=""), each stripped, blanks dropped, so
    "N1\\rN2\\n" is one marker and LF and CRLF both stay valid. terminated_only drops a final
    fragment with no LF (an interrupted append), matching the worker's _gdelt_terminated_markers."""
    parts = text.split("\n")
    if terminated_only:
        parts = parts[:-1]
    return {r.strip() for r in parts if r.strip()}


_STD_URLOPEN = urlopen   # 959y F12: the real urlopen; tests replace the module name


class _ApprovedRedirects(HTTPRedirectHandler):
    """959y F12: follow a redirect only to HTTPS on the approved host."""
    def __init__(self, host):
        self.host = host
        self.hops = 0   # 959ax ax-5: redirects actually followed on this opener

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlsplit(newurl)
        if p.scheme != "https" or p.netloc != self.host:
            raise HTTPError(req.full_url, code, "redirect to a disallowed URL refused",
                            headers, fp)
        if url_name(newurl) != url_name(req.full_url):
            # 959ad-1: a redirect to a DIFFERENT archive on the approved host
            # would label its rows as the requested archive. A same-name
            # relocation is allowed. HTTPError with the 3xx code is a
            # transient failure to work(): never absent, never done.
            raise HTTPError(req.full_url, code,
                            "redirect to a different archive refused", headers, fp)
        self.hops += 1
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _urlopen_approved(req, host, timeout):
    """urlopen that validates every redirect hop against `host`. When the
    module-level urlopen name has been replaced (tests, the call seam), that
    function is called as before and the final URL it reports is checked."""
    if urlopen is _STD_URLOPEN:
        _h = _ApprovedRedirects(host)
        try:
            return build_opener(_h).open(req, timeout=timeout)
        except HTTPError as _e:
            # 959ax ax-5: an A -> B -> A chain ends on the listed URL, so the final
            # URL alone cannot show that a redirect happened: record it on the error.
            _e.redirected = _h.hops > 0
            raise
    r = urlopen(req, timeout=timeout)
    final = getattr(r, "geturl", None)
    if callable(final):
        try:
            fu = final()
        except Exception:
            fu = None
        if isinstance(fu, str):
            p = urlsplit(fu)
            if p.scheme != "https" or p.netloc != host:
                r.close()
                raise HTTPError(req.full_url, 0, "redirected to a disallowed URL", None, None)
            if url_name(fu) != url_name(req.full_url):   # 959ad-1: same archive name only
                r.close()
                raise HTTPError(req.full_url, 0, "redirected to a different archive", None, None)
    return r


# 959af-1: total wall-clock cap for ONE archive download, below the worker's
# 7200 s filter timeout. Past it the archive is a transient failure (not
# absent, not done) and is retried on the next run.
ARCHIVE_DEADLINE_S = 600


def fetch(url, timeout=90):
    parts = urlsplit(url)
    if parts.netloc != ALLOWED_HOST:
        raise ValueError(f"refusing non-GDELT host: {parts.netloc or url[:40]}")
    if parts.scheme not in ("http", "https"):
        raise ValueError(f"refusing non-HTTPS scheme: {parts.scheme}")
    url = eff_url(url)
    req = Request(url, headers={"User-Agent": "gdelt-gkg-filter/1.0 (research index)"})
    deadline = time.monotonic() + ARCHIVE_DEADLINE_S

    def _remaining():
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise TimeoutError(f"archive download exceeded the {ARCHIVE_DEADLINE_S}s deadline")
        return rem
    chunks, total = [], 0
    # 959ai-1: ONE deadline over connection setup (the open is bounded by the
    # time left), the redirects the approved opener follows (inside that open)
    # and every body read. Each read is a SINGLE bounded socket read (read1,
    # at most 64 KiB, not a buffered read(1 MiB) that can loop on the socket
    # while data keeps arriving), its socket timeout is cut to the time left,
    # and the deadline is checked after EVERY read including the final empty
    # one, so an EOF that arrives after the deadline is not accepted.
    try:
        _resp = _urlopen_approved(req, ALLOWED_HOST, min(timeout, _remaining()))
    except HTTPError as _he:
        # 959au au-1: a 404 that arrives after the archive deadline is not a verdict on the file
        # (the open's timeout is not a total deadline): retryable TimeoutError, error response closed.
        if _he.code == 404 and time.monotonic() >= deadline:
            try:
                _he.close()
            except Exception:
                pass
            raise TimeoutError(f"archive download exceeded the {ARCHIVE_DEADLINE_S}s deadline") from None
        raise
    with _resp as r:
        _one_read = getattr(r, "read1", None) or r.read
        while total <= MAX_FILE_BYTES:
            rem = _remaining()
            try:
                r.fp.raw._sock.settimeout(min(timeout, rem))   # best effort
            except AttributeError:
                pass
            c = _one_read(min(1 << 16, MAX_FILE_BYTES + 1 - total))
            _remaining()
            if not c:
                break
            chunks.append(c)
            total += len(c)
    data = b"".join(chunks)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"file over {MAX_FILE_BYTES} bytes")
    return data

def _ledger_has_marks(path):
    """959al-1: True when the done ledger exists and lists at least one file.
    A missing ledger is no marks; any other read error propagates (the caller's
    ck_setup makes it a retryable exit 75)."""
    # 959ao-1: only newline-terminated records count (the rule _has_marks() uses), so an
    # unterminated fragment, which tail repair removes, never blocks a fresh bind.
    try:
        with open(path, "rb") as f:
            data = f.read()
        return bool(data[:data.rfind(b"\n") + 1].split())
    except FileNotFoundError:
        return False


def reconcile_orphan_rows(path, done_names):
    """Rows are fsynced BEFORE the file's done marker, so a stop between the
    two leaves rows for a file that is not done; resume re-selects that file
    and would append them again. Drop every row whose `file` is not in
    done_names (atomic rewrite) so the replay writes them exactly once.
    Unparseable lines are kept. Returns the number of rows dropped."""
    def _is_orphan(raw):
        # 959r F3: records are read as bytes and decoded per record, so an
        # undecodable line is an unparseable line (kept), not an abort.
        try:
            nm = json.loads(raw.decode("utf-8")).get("file")
        except (ValueError, AttributeError):   # UnicodeDecodeError is a ValueError
            nm = None
        # 959t F2: only string identities absent from done_names are orphans;
        # non-string values (lists, dicts) are kept, never hashed.
        return isinstance(nm, str) and nm not in done_names

    # Pass 1: count orphans without retaining any line (bounded memory).
    # 959ah-1: the file is OPENED, not stat-guarded: only FileNotFoundError is
    # "no file" (zero orphans); any other I/O error propagates to the caller's
    # ck_setup, so a stat failure can never skip the cleanup and let a replay
    # duplicate the orphan rows.
    dropped = 0
    try:
        with open(path, "rb") as f:
            for line in f:
                if _is_orphan(line):
                    dropped += 1
    except FileNotFoundError:
        return 0
    if dropped:
        # Pass 2: stream the surviving rows to the temp file.
        tmp = path + ".tmp"
        with open(path, "rb") as f, open(tmp, "wb") as out:
            for line in f:
                if not _is_orphan(line):
                    out.write(line)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
        fsync_dir(os.path.dirname(os.path.abspath(path)))
    return dropped


def truncate_incomplete_tail(path):
    """Drop a trailing partial line (no final newline) left by a crash
    mid-append, so the next append does not glue onto it. Works on bytes:
    0x0A never occurs inside a UTF-8 multi-byte sequence, so cutting
    after the last newline is byte-safe. Returns the bytes removed. The
    removed record belongs to a file not yet marked done (matches are
    written before the done marker), so it is replayed on the next run."""
    # 959ap-body1: open the path directly and size it from the open descriptor.
    # Only FileNotFoundError means "missing"; any other I/O error (a transient
    # stat or open failure) propagates to ck_setup() before replay can append,
    # instead of an os.path.exists() False skipping the repair.
    try:
        f = open(path, "r+b")
    except FileNotFoundError:
        return 0
    with f:
        size = os.fstat(f.fileno()).st_size
        if size == 0:
            return 0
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


def fsync_dir(path):
    """fsync a directory so newly created entries survive an OS crash."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def makedirs_durable(path):
    """makedirs that also makes every directory it CREATED durable: each new
    directory is fsynced, and so is its parent (the parent holds the new
    entry). Ancestors that already existed are only synced as the parent of
    the first new one. Errors propagate."""
    path = os.path.abspath(path)
    created = []
    p = path
    while p and not os.path.isdir(p):
        created.append(p)
        nxt = os.path.dirname(p)
        if nxt == p:
            break
        p = nxt
    if created:
        # 959ae-1: confirm the parent that will hold the new entry can be
        # synced BEFORE creating anything. A denial then leaves no directory
        # behind, so a retry cannot find one and treat it as pre-provisioned
        # (created == []) and report success without a durable parent entry.
        fsync_dir(p)
    os.makedirs(path, exist_ok=True)
    for d in created:
        fsync_dir(d)
        fsync_dir(os.path.dirname(d))
    # 959p F8: a first attempt may have died after creating a multi-level
    # chain but before the higher entries were synced, and a retry finds
    # created == []. Creation of any ancestor is not confirmed durable, so
    # sync EVERY ancestor of the path up to the filesystem root (each holds
    # the entry naming the next level). Errors propagate.
    anc = os.path.dirname(path)
    while True:
        try:
            fsync_dir(anc)
        except PermissionError:
            # 959q M1: a search-only (read-denied) ancestor cannot be opened
            # for fsync; skip it. Weaker guarantee: that ancestor's entry
            # for the next level is not confirmed durable by this call.
            # The walk still continues to the root. Other errors propagate;
            # the direct parent is synced again below, outside this guard,
            # so a denial THERE is still a hard error.
            pass
        nxt = os.path.dirname(anc)
        if nxt == anc:
            break
        anc = nxt
    # 959n F1: a retry finds the directory already there (created == []) yet
    # the first attempt may have died before the entry naming it was synced.
    # Always sync the parent that holds its entry (the directory's own
    # contents are synced by the caller's fsync_dir(state/out)).
    try:
        fsync_dir(os.path.dirname(path))
    except PermissionError:
        # 959ad-2: a directory this job found already in place (created == [])
        # under a search-only parent cannot have that parent opened for fsync;
        # tolerate it as the ancestor walk does. When this job CREATED an
        # entry, its parent sync above is the confirmation and a failure
        # there is still hard; so is this one then.
        if created:
            raise


# Exit status for a retryable checkpoint I/O failure (EX_TEMPFAIL); every
# other sys.exit(<message>) is a deterministic configuration refusal (1).
CHECKPOINT_IO_EXIT = 75


def require_utf8_records(path):
    """959aw aw-1: ONE invalid-UTF-8 policy for resume and publication. The worker's staged
    copy is strict-decoded line by line (so is restore), which makes a complete record that
    is not UTF-8 unpublishable. Resume therefore refuses such a checkpoint BEFORE it fetches
    anything: it prints a diagnostic naming the file and the 1-based line and exits
    CHECKPOINT_IO_EXIT with safe=0 (the worker then quarantines the pair and restores the
    last published snapshot). Complete valid UTF-8 records that are not JSON keep their
    existing path (kept, never refused). A missing file is fine; other OSErrors propagate
    to the caller's ck_setup. Call it after the incomplete tail was truncated."""
    try:
        with open(path, "rb") as f:
            for n, raw in enumerate(f, 1):
                try:
                    raw.decode("utf-8")
                except UnicodeDecodeError:
                    print(f"gkg-filter-checkpoint-error safe=0 setup InvalidUtf8Record {os.path.basename(path)} line {n}",
                          flush=True)
                    sys.exit(CHECKPOINT_IO_EXIT)
    except FileNotFoundError:
        return


def _unreconciled_marker(path):
    return path + ".unreconciled"


def ledger_missing(path):
    """959de F-1074: True only when the ledger file does not exist (FileNotFoundError).
    A missing ledger reads as an empty set, but it is NOT evidence that every committed row
    is an orphan: callers must not reconcile rows against it (a present-empty ledger is
    still authoritative and reconciles as before).
    959df R244-02: also True when the ledger was missing on an earlier resume (the
    `.unreconciled` marker written by note_ledger_missing). The run that found it missing
    recreates the ledger by appending, so on the NEXT resume the file exists but only lists
    this run's marks; without the marker every retained row of another file would read as
    an orphan and be dropped."""
    try:
        os.stat(path)
    except FileNotFoundError:
        return True
    try:
        os.stat(_unreconciled_marker(path))
    except FileNotFoundError:
        return False
    return True


def note_ledger_missing(path, rows_path):
    """959df R244-02: called when ledger_missing(path) and BEFORE the ledger is recreated.
    If committed rows are retained beside the missing ledger, durably record the missing-ness
    in a sidecar marker (same state dir, so it travels with the checkpoint) so every later
    resume also skips reconciliation. Returns None; I/O errors propagate to ck_setup."""
    try:
        if os.path.getsize(rows_path) == 0:
            return
    except FileNotFoundError:
        return
    marker = _unreconciled_marker(path)
    with open(marker, "wb") as f:
        f.flush()
        os.fsync(f.fileno())
    fsync_dir(os.path.dirname(os.path.abspath(marker)))


def _geo_replay_marker(path):
    return path + ".geo_replay"


def note_geo_replay(path):
    """959 round2: record that the macro channel was reset by a geo-evidence upgrade, so a
    resume after a crash between that reset and the stale-row drop still replaces the old rows.
    The cleared ledger cannot carry this by itself: once it is recreated by appending, the
    ledger plus its `.unreconciled` sidecar read as an ORDINARY missing ledger (959de F-1074:
    preserve, never drop), and the rows of the archives about to be replayed would survive into
    finalize. I/O errors propagate to ck_setup, as for note_ledger_missing."""
    marker = _geo_replay_marker(path)
    with open(marker, "wb") as f:
        f.flush()
        os.fsync(f.fileno())
    fsync_dir(os.path.dirname(os.path.abspath(marker)))


def geo_replay_pending(path):
    """959 round2: True while a geo-evidence upgrade's replay is pending. Cleared by the run
    that sees every listed archive done or absent (see run_fetch); until then the drop only
    replaces the rows of the archives the run is about to replay, which is always safe."""
    try:
        os.stat(_geo_replay_marker(path))
    except FileNotFoundError:
        return False
    return True


def read_completion_ledger(path):
    """959ba F1: ONE bytes-based reader for BOTH completion ledgers (done.txt and
    macro_done.txt). Only the unterminated tail is dropped (an interrupted append, as
    truncate_incomplete_tail drops it); every complete LF/CRLF record is decoded. A
    complete record that is not UTF-8 is a checkpoint the worker's strict staged decode
    can never publish, and UnicodeDecodeError is a ValueError, so it used to escape
    ck_setup (OSError only) as a traceback: here it prints the ledger name with safe=0 and
    exits CHECKPOINT_IO_EXIT. Read-only; a missing ledger is empty."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return set()
    raw = raw[:raw.rfind(b"\n") + 1]   # complete records only
    for n, rec in enumerate(raw.split(b"\n")[:-1], 1):
        try:
            rec.decode("utf-8")
        except UnicodeDecodeError:
            print(f"gkg-filter-checkpoint-error safe=0 setup InvalidUtf8Record "
                  f"{os.path.basename(path)} line {n}", flush=True)
            sys.exit(CHECKPOINT_IO_EXIT)
    return _done_markers(raw.decode("utf-8"))


def read_retry_ledger(path):
    """959cc F2: one bytes-based reader for the RETRY ledgers (absent.txt,
    absent_urls.txt, transient.txt), with the same complete-record UTF-8 policy as
    read_completion_ledger: only complete (LF-terminated) records are read (an
    interrupted trailing append is dropped, as before), and a complete record that is
    not UTF-8 is a checkpoint failure - it prints the ledger name with safe=0 and exits
    CHECKPOINT_IO_EXIT instead of raising UnicodeDecodeError out of ck_setup (which
    catches OSError only). A missing ledger is empty."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return ""
    raw = raw[:raw.rfind(b"\n") + 1]   # complete records only
    for n, rec in enumerate(raw.split(b"\n")[:-1], 1):
        try:
            rec.decode("utf-8")
        except UnicodeDecodeError:
            print(f"gkg-filter-checkpoint-error safe=0 setup InvalidUtf8Record "
                  f"{os.path.basename(path)} line {n}", flush=True)
            sys.exit(CHECKPOINT_IO_EXIT)
    return raw.decode("utf-8")


@contextlib.contextmanager
def unsafe_reporting_executor(workers, phase_of):
    """959ba F2: an unsafe checkpoint must be reported BEFORE the pool's exit waits for
    in-flight archives. ThreadPoolExecutor.__exit__ drains first, so an OSError raised in
    the batch loop reached stdout only after the drain and a worker that killed the filter
    during the drain saw no record and published the run as a resumable "timeout". The
    record is printed as the exception leaves the body, and only then does the pool drain;
    the caller still exits CHECKPOINT_IO_EXIT with the same safe value."""
    ex = ThreadPoolExecutor(max_workers=workers)
    try:
        yield ex
    except OSError as e:
        print(f"gkg-filter-checkpoint-error safe={int(phase_of() == 'record')} "
              f"{type(e).__name__}", flush=True)
        ex._ck_reported = True
        raise
    finally:
        ex.shutdown(wait=True)


@contextlib.contextmanager
def ck_setup(opened=()):
    """Checkpoint creation, opening and the initial directory sync are
    retryable I/O: an OSError here exits CHECKPOINT_IO_EXIT with safe=0
    (the checkpoint is not authorised for publication) instead of escaping
    as exit 1. `opened` holds files already open, closed best-effort first.
    Deliberate configuration refusals are SystemExit messages and pass
    through unchanged."""
    try:
        yield
    except OSError as e:
        for f in list(opened):
            try:
                f.close()
            except OSError:
                pass
        print(f"gkg-filter-checkpoint-error safe=0 setup {type(e).__name__}", flush=True)
        sys.exit(CHECKPOINT_IO_EXIT)


def eff_url(url):
    """The URL fetch() actually requests (959z N2): ONE normalisation shared by
    fetch, the listing dedup and the absence lookup. urlsplit lowercases the
    scheme, so HTTP:// and Http:// are upgraded exactly like http://, and
    HTTPS:// is lowercased; a URL urlsplit rejects is returned unchanged."""
    try:
        sch = urlsplit(url).scheme
    except ValueError:
        return url
    if sch in ("http", "https") and url[:len(sch)].lower() == sch:
        return "https" + url[len(sch):]
    return url


def _write_config(path, cfg):
    """Atomic config publish: temp + fsync + replace (959ac-2 shares it with
    the first bind)."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _has_marks(path):
    """True when the checkpoint file exists and lists at least one name."""
    try:
        # 959as-1: read as BYTES (text mode would turn a lone CR into a newline and count a
        # partial record the tail repair removes). Same rule as _ledger_has_marks(): only
        # LF-terminated, nonblank records count; a complete CRLF record counts, a final CR
        # without LF does not.
        with open(path, "rb") as f:
            data = f.read()
        return bool(data[:data.rfind(b"\n") + 1].split())
    except FileNotFoundError:
        return False   # 959ab B: ONLY a missing file means "no marks"; any other OSError propagates


def _rebind_out(old, marks_path=None, label="state config"):
    """959y F2: a saved config written before --out was resolved names the
    lexical (abspath) form. Compare its out by realpath, so a config whose
    out resolves to the same directory is still compatible.
    959aa N3: that realpath comparison cannot tell a legacy binding THROUGH A
    SYMLINK (saved out is a link that now resolves to --out) from the same
    directory, and nothing checks that the done markers match the rows in
    the directory the link points at. When the saved out goes through a
    symlink and the checkpoint (`marks_path`) already lists completed files,
    the rebind is refused and needs an explicit migration. A canonical saved
    out (no symlink) and a checkpoint with no completed files resume as
    before."""
    if isinstance(old, dict) and isinstance(old.get("out"), str):
        o = old["out"]
        real = os.path.realpath(o)
        if real != os.path.normpath(o) and marks_path and _has_marks(marks_path):
            # 959av follow-up (f164): the same distinct marker as the legacy-stream refusal, so the worker
            # keeps the job open (checkpoint-migration-required) until the operator migrates.
            print("gkg-filter-migration-refusal", flush=True)
            sys.exit(f"{label} binds out through a symlink ({o} resolves to {real}) "
                     f"and the checkpoint has completed files whose rows cannot be "
                     f"verified in the rebound out dir; explicit migration required: "
                     f"verify that {real} holds the rows for every name in {marks_path} and "
                     f"rewrite the config's out to {real}, or use a fresh --out and a fresh --state")
        old = dict(old, out=real)
    return old


_PART_RE = re.compile(r"\.part[0-9]{4}\Z")


def part_files(path):
    """959df R244-03: the <path>.partNNNN siblings, sorted. glob.glob swallows a scandir OSError
    and yields nothing, so a directory that refuses enumeration read as "no parts" (and, with
    no whole file or manifest, as "no macro input"). Here only a missing directory is empty;
    any other enumeration error stops the run as retryable I/O, like _JoinedJsonl.exists's stat
    policy.
    959dh F1: a transient readdir failure is exit 75 with the checkpoint-error record (safe=0,
    no refusal marker), never a string refusal. The worker reads rc 1 plus the refusal marker as
    TERMINAL ('refused'), so a one-off EIO on the output directory retired the job instead of
    retrying it."""
    d, base = os.path.split(path)
    try:
        names = os.listdir(d or ".")
    except FileNotFoundError:
        return []
    except OSError as e:
        print(f"gkg-filter-checkpoint-error safe=0 setup {type(e).__name__} part_files "
              f"{os.path.basename(d or '.')}", flush=True)
        sys.exit(CHECKPOINT_IO_EXIT)
    return sorted(os.path.join(d, n) for n in names
                  if n.startswith(base) and _PART_RE.fullmatch(n[len(base):]))


def run_fetch(a):
    # 959x F1: resolve the state directory ONCE (symlinks and "..") so that
    # creation, sync and every checkpoint file use the same real directory.
    # makedirs_durable normalises lexically (abspath) while the OS resolves
    # symlinks, so the raw path could name two different directories.
    a.state = os.path.realpath(a.state)
    # 959y F2: the same for --out: creation, config binding and every JSONL
    # path use the one resolved directory.
    a.out = os.path.realpath(a.out)
    with ck_setup():
        makedirs_durable(a.state)
        makedirs_durable(a.out)
    # 959au au-3: a published --out holds <channel>.jsonl.partNNNN with no whole file. Refuse BEFORE any
    # config is written or any output opened (a later --finalize refuses whole file plus parts).
    for _nm in ("matches.jsonl",) + (("macro_matches.jsonl",) if getattr(a, "themes", None) else ()):
        _op = os.path.join(a.out, _nm)
        if not os.path.exists(_op) and part_files(_op):
            sys.exit(f"{a.out} has {_nm} part files but no whole {_nm}; reassemble the parts into "
                     f"{_nm} to resume a verified checkpoint, or use a fresh --out directory")
    # 959az2 F1: a parts manifest whose recorded parts are ALL missing must not resume: the output
    # would be opened and rebuilt as if fresh. Refuse before any output is opened.
    for _nm in ("matches.jsonl",) + (("macro_matches.jsonl",) if getattr(a, "themes", None) else ()):
        _op = os.path.join(a.out, _nm)
        if os.path.lexists(_op + ".parts.json") and not part_files(_op):
            sys.exit(f"{_op}.parts.json records parts but none of them exist; refusing to resume. "
                     f"Restore the parts or use a fresh --out directory")
    a.start = a.start.ljust(14, "0")
    a.end = a.end.ljust(14, "9")
    aliases_sha = hashlib.sha256(open(a.aliases, "rb").read()).hexdigest()
    config = {"aliases_sha256": aliases_sha, "start": a.start, "end": a.end,
              "out": a.out}
    config_path = os.path.join(a.state, "config.json")
    # 959ai-2: the config is OPENED, not stat-guarded: only FileNotFoundError is
    # "no config" (the fresh-bind branch); any other error is a retryable I/O
    # failure (ck_setup, exit 75). A stat error can no longer read as "no config"
    # and overwrite the saved binding while done.txt keeps the old marks.
    _raw = None
    with ck_setup():          # a read OSError is retryable (75), not a refusal
        try:
            with open(config_path, "rb") as _f:
                _raw = _f.read()
        except FileNotFoundError:
            _raw = None
    if _raw is not None:
        try:
            old = json.loads(_raw.decode("utf-8"))   # UnicodeDecodeError is a ValueError: refusal, not a traceback
        except ValueError as e:
            sys.exit(f"state config unreadable ({e}); rebind with a fresh --out "
                     f"directory AND a fresh --state (the other channel's config still names the old out dir), "
                     f"or rebuild only this channel in the existing out dir: delete {config_path}, done.txt, done.txt.unreconciled, absent.txt, absent_urls.txt, transient.txt and matches.jsonl")
        with ck_setup():   # 959ab B: a transient done.txt read failure is retryable (exit 75), not "no marks"
            rebound = _rebind_out(old, os.path.join(a.state, "done.txt"), "state config")
        if rebound != config:
            sys.exit(f"state config mismatch: {old} vs {config}; rebind with a "
                     f"fresh --out directory AND a fresh --state (the other channel's config still names the old out dir), "
                     f"or rebuild only this channel in the existing out dir (delete {config_path}, done.txt, done.txt.unreconciled, absent.txt, absent_urls.txt and transient.txt, "
                     f"and matches.jsonl)")
        if old.get("out") != config["out"]:
            # 959ac-2: a legacy binding through a symlink was accepted (no
            # completed files). Persist the canonical config now, so the next
            # run, after the first done marker, does not refuse the same
            # binding.
            with ck_setup():
                _write_config(config_path, config)
    else:
        probe = os.path.join(a.out, "matches.jsonl")
        if os.path.exists(probe) and os.path.getsize(probe) > 0:
            sys.exit(f"{probe} has rows from a previous configuration; use a "
                     f"fresh --out directory or delete it before rebinding")
        # 959al-1: an archive can produce zero matches and still earn a done
        # marker, so matches.jsonl alone does not prove the channel is fresh.
        # Completed archives in the done ledger refuse a fresh bind too, or old
        # markers would skip archives under the new configuration.
        _dprobe = os.path.join(a.state, "done.txt")
        with ck_setup():
            _has_done = _ledger_has_marks(_dprobe)
        if _has_done:
            sys.exit(f"{_dprobe} lists completed archives from a previous configuration; use a "
                     f"fresh --state directory or delete it before rebinding")
        # atomic publish: temp + fsync + replace, before any archive is done
        with ck_setup():
            _write_config(config_path, config)
    done_path = os.path.join(a.state, "done.txt")
    matches_path = os.path.join(a.out, "matches.jsonl")
    # absent.txt: files GDELT answered with HTTP 404 (permanent). Kept
    # apart from done.txt (never marks a file done) and written per file
    # with fsync as discovered, so a budget-killed run still records
    # them and a resumed run does not re-download them.
    absent_path = os.path.join(a.state, "absent.txt")
    # 959y F3: absent.txt stays names only; absent_urls.txt binds each absent
    # name to the effective URL that answered 404 ("name url" per line). A
    # name is suppressed only while the listing still names that same URL.
    absent_urls_path = os.path.join(a.state, "absent_urls.txt")
    # transient.txt: one line per TRANSIENT failure of a file (never absent,
    # never done). Persisted across runs so a later run scans files that
    # have not failed (or failed less often) before repeating the failures.
    transient_path = os.path.join(a.state, "transient.txt")
    # 959am-1: done_streams.txt binds each completed basename to its stream
    # ("name stream" per line), so a resume cannot skip an archive of another
    # stream that reuses the basename.
    streams_path = os.path.join(a.state, "done_streams.txt")
    for pth in (matches_path, done_path, absent_path, absent_urls_path, transient_path, streams_path):
        with ck_setup():
            cut = truncate_incomplete_tail(pth)
        if cut:
            print(f"truncated {cut} bytes of incomplete tail in {pth}", flush=True)
    # Checkpoint READS are retryable I/O too: an OSError here is exit 75
    # (safe=0, nothing published), never an exit-1 the worker could archive.
    done, absent, transient = set(), set(), {}
    absent_urls = set()   # (name, effective url) pairs
    with ck_setup():
        # 959ah-2: the done ledger is OPENED; only FileNotFoundError is an empty
        # ledger. A transient stat/open failure stops the run (ck_setup, exit 75)
        # before reconciliation, never reconciles against an empty done set.
        # 959ba F1: one bytes-based reader for both channels: a complete record that is
        # not UTF-8 is a checkpoint diagnostic (safe=0, exit 75), never a traceback.
        done = read_completion_ledger(done_path)
        # 959df R244-01: no os.path.exists guard (an EIO stat read as "no failures" and
        # re-consumed the retry budget). read_retry_ledger returns '' for FileNotFoundError;
        # any other OSError is retryable exit 75 via ck_setup, as for the done ledger.
        absent = set(read_retry_ledger(absent_path).split())
        for _ln in read_retry_ledger(absent_urls_path).splitlines():
            _p = _ln.split()
            if len(_p) == 2:
                absent_urls.add((_p[0], _p[1]))
        for nm in read_retry_ledger(transient_path).split():
            transient[nm] = transient.get(nm, 0) + 1
    with ck_setup():
        require_utf8_records(matches_path)   # 959aw aw-1
        if ledger_missing(done_path):
            # 959de F-1074: absent done ledger != empty ledger; keep the committed rows.
            print(f"done ledger {done_path} is absent: committed rows in {matches_path} preserved, not reconciled", flush=True)
            note_ledger_missing(done_path, matches_path)   # 959df R244-02
            n_orphan = 0
        else:
            n_orphan = reconcile_orphan_rows(matches_path, done)
    if n_orphan:
        print(f"reconciled {n_orphan} rows of files not marked done in {matches_path}", flush=True)
    macro = None
    macro_done = set()
    geo_upgraded = False
    macro_matches_path = os.path.join(a.out, "macro_matches.jsonl")
    md_path = os.path.join(a.state, "macro_done.txt")
    if getattr(a, "themes", None):
        theme2family, geo_countries, geo_names, feature_tokens, tsha = load_themes(a.themes)
        macro = (theme2family, geo_countries, geo_names, feature_tokens)
        mcfg = {"themes_sha256": tsha, "start": a.start, "end": a.end,
                "out": os.path.abspath(a.out),
                "geo_evidence_version": GEO_EVIDENCE_VERSION}
        geo_upgraded = False
        mcfg_path = os.path.join(a.state, "macro_config.json")
        _raw = None
        with ck_setup():   # 959ai-2: only FileNotFoundError is "no macro config"
            try:
                with open(mcfg_path, "rb") as _f:
                    _raw = _f.read()
            except FileNotFoundError:
                _raw = None
        if _raw is not None:
            try:
                oldm = json.loads(_raw.decode("utf-8"))   # UnicodeDecodeError is a ValueError: refusal, not a traceback
            except ValueError as e:
                sys.exit(f"macro state config unreadable ({e}); rebind with a fresh --out "
                         f"directory AND a fresh --state (the other channel's config still names the old out dir), "
                         f"or rebuild only this channel in the existing out dir: delete {mcfg_path}, macro_done.txt, macro_done.txt.unreconciled, absent.txt, absent_urls.txt, transient.txt and macro_matches.jsonl")
            with ck_setup():   # 959ab B
                rebound_m = _rebind_out(oldm, md_path, "macro state config")
            if rebound_m != mcfg:
                # a geo-evidence upgrade alone is not a rebind: it invalidates
                # every completed archive, so the resumed run regenerates the
                # completed macro inputs and the corrected replay replaces
                # the stale rows at finalize time (ARCH-1045-2). Clear the
                # done-list before republishing the config, so a crash
                # between the two just replays the upgrade on the next run.
                base_old = {k: v for k, v in rebound_m.items()
                            if k != "geo_evidence_version"}
                base_new = {k: v for k, v in mcfg.items()
                            if k != "geo_evidence_version"}
                if (base_old == base_new
                        and int(rebound_m.get("geo_evidence_version", 0))
                        < GEO_EVIDENCE_VERSION):
                    print("geo evidence v%s -> v%d: regenerating completed "
                          "macro inputs" % (rebound_m.get("geo_evidence_version", 0),
                                            GEO_EVIDENCE_VERSION), flush=True)
                    open(md_path, "w").close()
                    geo_upgraded = True
                    with ck_setup():
                        # the cleared ledger lists nothing: rows of archives
                        # this run does not replay are not orphans (959df)
                        note_ledger_missing(md_path, macro_matches_path)
                        # 959 round2: and record WHY it is unreconciled, so a resume after a
                        # crash before the drop below still replaces the stale macro rows.
                        note_geo_replay(md_path)
                        _write_config(mcfg_path, mcfg)
                else:
                    sys.exit(f"macro state config mismatch: {oldm} vs {mcfg}; rebind with a "
                             f"fresh --out directory AND a fresh --state (the other channel's config still names the old out dir), "
                             f"or rebuild only this channel in the existing out dir (delete {mcfg_path}, macro_done.txt, macro_done.txt.unreconciled, absent.txt, absent_urls.txt and transient.txt, "
                             f"and macro_matches.jsonl)")
            elif oldm.get("out") != mcfg["out"]:
                with ck_setup():   # 959ac-2: same write-back on the macro channel
                    _write_config(mcfg_path, mcfg)
        else:
            if os.path.exists(macro_matches_path) and os.path.getsize(macro_matches_path) > 0:
                sys.exit(f"{macro_matches_path} has rows from a previous configuration; use a "
                         f"fresh --out directory or delete it before rebinding")
            with ck_setup():   # 959al-1: the macro done ledger, same rule
                _m_has_done = _ledger_has_marks(md_path)
            if _m_has_done:
                sys.exit(f"{md_path} lists completed archives from a previous configuration; use a "
                         f"fresh --state directory or delete it before rebinding")
            with ck_setup():
                _write_config(mcfg_path, mcfg)
        for pth in (macro_matches_path, md_path):
            with ck_setup():
                cut = truncate_incomplete_tail(pth)
            if cut:
                print(f"truncated {cut} bytes of incomplete tail in {pth}", flush=True)
        with ck_setup():
            # 959ah-2: only FileNotFoundError is an empty ledger
            # 959ba F1: the same reader as the company channel (invalid UTF-8 -> exit 75)
            macro_done = read_completion_ledger(md_path)
            require_utf8_records(macro_matches_path)   # 959aw aw-1
            if ledger_missing(md_path):
                # 959de F-1074: absent macro ledger != empty ledger; keep the committed rows.
                print(f"macro done ledger {md_path} is absent: committed rows in {macro_matches_path} preserved, not reconciled", flush=True)
                note_ledger_missing(md_path, macro_matches_path)   # 959df R244-02
                n_orphan = 0
            else:
                n_orphan = reconcile_orphan_rows(macro_matches_path, macro_done)
        if n_orphan:
            print(f"reconciled {n_orphan} rows of files not marked done in {macro_matches_path}", flush=True)
    stream_bind = {}
    with ck_setup():
        # 959bb F-959-1: the stream-binding ledger is read as BYTES and decoded per complete
        # record, like the completion ledgers (read_completion_ledger). Opening it as text made a
        # record that is not UTF-8 raise UnicodeDecodeError - a ValueError, which ck_setup (OSError
        # only) does not catch - so a corrupt record escaped as a traceback with exit 1 instead of
        # the checkpoint diagnostic. Only an unterminated tail is dropped (an interrupted append).
        try:
            with open(streams_path, "rb") as _f:
                _raw_bind = _f.read()
        except FileNotFoundError:
            _raw_bind = b""
        _raw_bind = _raw_bind[:_raw_bind.rfind(b"\n") + 1]
        for _n, _rec in enumerate(_raw_bind.split(b"\n")[:-1], 1):
            try:
                _ln = _rec.decode("utf-8")
            except UnicodeDecodeError:
                print(f"gkg-filter-checkpoint-error safe=0 setup InvalidUtf8Record "
                      f"{os.path.basename(streams_path)} line {_n}", flush=True)
                sys.exit(CHECKPOINT_IO_EXIT)
            _p = _ln.split()
            if len(_p) == 2:
                if _p[1] not in ("english", "translation"):
                    # 959de F-1156: an unrecognised saved stream is invalid checkpoint data
                    # (safe=0, exit 75), not a stream mismatch that refuses a migration.
                    print(f"gkg-filter-checkpoint-error safe=0 setup InvalidStreamValue "
                          f"{os.path.basename(streams_path)} line {_n}", flush=True)
                    sys.exit(CHECKPOINT_IO_EXIT)
                stream_bind[_p[0]] = _p[1]
    extra_needles = ([norm(t) for t in macro[0]] + [norm(n) for n in macro[2]]) if macro else ()
    alias_items, block_map, require_map, prefilter = load_aliases(a.aliases, extra_needles=extra_needles)
    specs = []
    if a.master:
        specs.append((a.master, "english"))
    if a.master_translation:
        specs.append((a.master_translation, "translation"))
    files = []
    skipped_listing = []
    stream_conflicts, legacy_bind = [], {}
    legacy_cands, legacy_unbound = [], []
    # 959aq-2: the macro completion ledger is a stream-identity record even when this
    # run has no --themes (a company-only rebuild can leave it as the ONLY ledger that
    # marks an archive complete). Read it here, read-only, for the stream-conflict
    # check; it never makes this run skip an archive (macro processing stays off).
    macro_done_saved = set(macro_done)
    if macro is None:
        with ck_setup():
            # 959at at-1: only LF-terminated records count; a trailing fragment without a
            # newline is an interrupted append, not a completion mark. 959av av-1 / 959aw aw-4:
            # physical LF split, surrounding whitespace stripped ("N\r\n" is the mark "N").
            # 959ba F1: the shared bytes-based reader (unterminated tail dropped before
            # decoding; a complete non-UTF-8 record names the ledger, safe=0, exit 75).
            macro_done_saved = read_completion_ledger(md_path)
    for u, s in list_files(specs, a.start, a.end, skipped_listing):
        name = url_name(u)
        # 959y F3: both the basename AND the effective URL must still match;
        # a legacy name-only record (no url binding) is retried once.
        # 959as-2: the saved-stream check comes BEFORE the absence suppression, so a
        # translation-only listing of an archive completed in the english channel (with a
        # later absence record for the same URL) still refuses instead of being skipped.
        _absent_hit = name in absent and (name, eff_url(u)) in absent_urls
        if name in done or name in macro_done or name in macro_done_saved:
            _b = stream_bind.get(name)
            if _b is not None and _b != s:
                stream_conflicts.append(f"{name} (saved stream {_b}, listed {s})")
            elif _b is None:
                # legacy basename-only mark (no saved stream). 959au au-2: it is NOT bound to
                # whichever stream lists it now; the stream is established below from the
                # committed rows, and refused when no channel can establish it.
                # 959aw aw-2: this runs BEFORE the absence hint is applied (the hint no longer keeps a
                # completed archive out of legacy_cands): with done_streams.txt lost, an absence record
                # of a later attempt must not hide a conflicting or unestablished stream. An archive
                # whose committed rows establish the listed stream is still skipped by the hint below.
                legacy_cands.append((name, s))
        if _absent_hit:
            continue
        need_c = name not in done
        need_m = macro is not None and name not in macro_done
        if need_c or need_m:
            files.append((u, s, need_c, need_m))
    if legacy_cands:
        # 959au au-2: the stream of a legacy completed archive (done marker, no done_streams.txt
        # entry) is the one named by its COMMITTED rows (both channels' row files carry file and
        # stream). One stream: it must equal the listing's stream (a verified checkpoint resumes
        # under its own stream) or the archive is a conflict. Several streams, or none (an
        # archive with no match rows establishes nothing): not bound silently; the operator
        # migrates explicitly by adding a "NAME STREAM" line to done_streams.txt.
        _want = {n for n, _s in legacy_cands}
        _est = {}
        # 959av av-2: a row only counts when ITS channel's done ledger marks the archive:
        # company rows need the basename in done; macro rows need it in macro_done (themes on)
        # or macro_done_saved (themes off).
        _macro_ledger = macro_done if macro is not None else macro_done_saved
        for _rp, _ledger in ((matches_path, done), (macro_matches_path, _macro_ledger)):
            with ck_setup():   # 959ax ax-2: a failing reopen is the checkpoint diagnostic (exit 75), not a traceback
                try:
                    with open(_rp, "rb") as _rf:   # 959av av-3: binary; each record is decoded inside the try
                        for _ln in _rf:
                            try:
                                _rec = json.loads(_ln.decode("utf-8"))
                            except ValueError:     # includes UnicodeDecodeError
                                continue
                            # 959av av-4: the file identity must be a string before the set lookup
                            if (isinstance(_rec, dict) and isinstance(_rec.get("file"), str)
                                    and _rec["file"] in _want and _rec["file"] in _ledger
                                    and _rec.get("stream") in ("english", "translation")):   # 959dd F1: only recognised streams are evidence ('' or other strings are not)
                                _est.setdefault(_rec["file"], set()).add(_rec["stream"])
                except FileNotFoundError:
                    pass
        for _n, _s in legacy_cands:
            _st = _est.get(_n, set())
            if len(_st) == 1:
                _e = next(iter(_st))
                if _e == _s:
                    legacy_bind[_n] = _s
                else:
                    stream_conflicts.append(f"{_n} (stream {_e} from committed rows, listed {_s})")
            else:
                # 959ax ax-3: no stream, or SEVERAL streams, in committed rows establishes no single
                # stream: migration-required (the operator records one), not a verified-mismatch refusal.
                legacy_unbound.append(_n)
    if legacy_unbound:
        # 959ay F4: emitted whenever a migration is required, also together with a stream conflict
        # (the worker keeps the job open so the operator can migrate and retry); both are reported.
        # 959av av-11: a DISTINCT marker for the legacy-migration refusal, so the worker can keep the
        # job open for a retry after the operator migrates; every other string exit keeps only
        # the generic gkg-filter-refusal marker (terminal).
        print("gkg-filter-migration-refusal", flush=True)
        sys.exit("a completed archive has no saved stream in " + streams_path + " and its committed "
                 "rows do not establish one: " + ", ".join(legacy_unbound[:20])
                 + "; it is not bound to the listing's stream. Add a line \"NAME STREAM\" for each to "
                 "that file (explicit migration) or use a fresh --state AND a fresh --out directory."
                 + ((" Also, a completed archive is listed under a different stream than the one saved: "
                     + ", ".join(stream_conflicts[:20])) if stream_conflicts else ""))
    if stream_conflicts:
        sys.exit("a completed archive is listed under a different stream than the one "
                 "saved in " + streams_path + ": " + ", ".join(stream_conflicts[:20])
                 + "; refusing to skip it. Use a fresh --state AND a fresh --out directory per stream set (a new state cannot bind to rows already in the old --out).")
    if getattr(a, "offline", False) and (files or skipped_listing):
        # 959q F10: offline (fixture) mode has no local data source for an
        # archive entry; refuse instead of downloading from the GDELT host.
        # 959v F1: a malformed in-window listing entry is unfinished work
        # too, so it also refuses, and the reason names it.
        sys.exit(f"--offline: {len(files)} listed archive file(s) would need "
                 f"a download and {len(skipped_listing)} in-window listing "
                 f"entr{'y' if len(skipped_listing) == 1 else 'ies'} could "
                 f"not be resolved"
                 + (": " + ", ".join(skipped_listing[:20]) if skipped_listing else "")
                 + "; refusing")
    # Stable sort: fewest recorded transient failures first, listing order
    # inside a tier. Files never attempted (or never failed) run before
    # repeat failures, so a failing prefix cannot starve the rest.
    files.sort(key=lambda it: transient.get(url_name(it[0]), 0))
    if macro is not None and (geo_upgraded or geo_replay_pending(md_path)
                              or not ledger_missing(md_path)):
        # 959de F-1074: with the done ledger missing (or its .unreconciled
        # marker set) the committed rows are not evidence of orphans, so
        # nothing is dropped; a present ledger replaces as below.
        # Replace, never append to, the prior macro output of every archive
        # about to be (re)played: after a filter upgrade a row that no longer
        # qualifies would otherwise survive into finalize. The archives are
        # still absent from macro_done.txt until their replay lands, so a
        # crash after this rewrite just replays them again.
        replay = {u.rsplit("/", 1)[-1] for u, _s, _c, nm in files if nm}
        drop_stale_macro_rows(macro_matches_path, replay)
    t0, n_done, n_bytes, n_rows, n_mrows, n_malformed = time.monotonic(), 0, 0, 0, 0, 0
    n_unfinished, n_absent = len(skipped_listing), 0
    if skipped_listing:
        print(f"skipped {len(skipped_listing)} malformed listing entr"
              f"{'y' if len(skipped_listing) == 1 else 'ies'} (counted unfinished): "
              + ", ".join(skipped_listing[:20]), flush=True)
    print(f"todo={len(files)} done_prev={len(done)} macro_done_prev={len(macro_done)} "
          f"absent_prev={len(absent)} prefilter={prefilter.engine}", flush=True)

    redirected_404 = set()   # 959ax ax-5: listed urls whose 404 came after a followed redirect
    final_404 = {}   # 959aj-1: listed url -> the URL that actually answered 404

    def work(item):
        url, stream, need_c, need_m = item
        name = url_name(url)
        try:
            raw = fetch(url)
            z = zipfile.ZipFile(io.BytesIO(raw))
            # 959az2 F12: bounded per-operation memory. The declared member size is checked before anything is
            # decompressed (zipfile never yields more than the declared size), so up to --workers concurrent operations cannot each
            # hold an unbounded decompressed member. An oversized member is a failed (unfinished) file, not a done one.
            _info = z.getinfo(z.namelist()[0])
            if _info.file_size > MAX_MEMBER_BYTES:
                raise ValueError(f"zip member {_info.filename} declares {_info.file_size} bytes, over the {MAX_MEMBER_BYTES} byte limit")
            with member_budget(_info.file_size):   # 959bc A3: aggregate bound, not just per member
                with z.open(_info) as _m:      # zipfile bounds this read by the declared size checked above
                    blob = _m.read()
                # 959cc F3: the reservation is held for as long as the decompressed
                # member is in memory, THROUGH process_blob parsing; two large members
                # can no longer sum past the aggregate bound by parsing after the
                # with-block. The blob is released before the reservation ends, and a
                # failure still releases the reservation.
                try:
                    rows, mrows, bad = process_blob(name, stream, blob, alias_items, block_map,
                                                    require_map, prefilter, macro=macro,
                                                    do_company=need_c, do_macro=need_m)
                except Exception as _pe:
                    # 959df R244-12: drop the traceback (the process_blob frame, its blob
                    # parameter and decoded text) and the blob BEFORE the with-block releases
                    # the reservation, so a waiting operation admitted by the release never
                    # overlaps this failed member's memory. The outer handler still clears it
                    # for failures raised outside this block.
                    # (a bare `raise` re-raises the saved exc_info traceback on 3.10, so the
                    # exception is raised explicitly, carrying only this frame.)
                    blob = None
                    raise _pe.with_traceback(None)
                blob = None
        except Exception as e:
            # 959de F-1314: drop the traceback (it keeps the process_blob frame, its blob
            # parameter and the decoded text alive) before anything else runs; the budget
            # reservation was already released by the with-block, so no second member is
            # admitted while this member's memory is still reachable.
            e.__traceback__ = None
            blob = None
            # A listed file that GDELT answers with HTTP 404 is ABSENT
            # (permanent, e.g. a translation file it never served); any
            # other failure is transient or corrupt and stays unfinished.
            tag = "absent: " if isinstance(e, HTTPError) and e.code == 404 else ""
            if tag:
                try:
                    final_404[url] = eff_url(e.geturl() or url)
                except Exception:
                    final_404[url] = eff_url(url)
                if getattr(e, "redirected", False):
                    redirected_404.add(url)   # 959ax ax-5
            return name, stream, 0, None, None, 0, need_c, need_m, f"{tag}{type(e).__name__}: {e}"
        return name, stream, len(raw), rows, mrows, bad, need_c, need_m, None

    batch = max(a.workers * 4, 8)
    state_dir = os.path.dirname(os.path.abspath(done_path))
    opened = []

    def _open(path):
        f = open(path, "a", encoding="utf-8")
        opened.append(f)
        return f
    with ck_setup(opened):
        done_f = _open(done_path)
        absent_f = _open(absent_path)
        absent_u_f = _open(absent_urls_path)
        out_f = _open(matches_path)
        macro_f = _open(macro_matches_path) if macro else None
        mdone_f = _open(md_path) if macro else None
        transient_f = _open(transient_path)
        streams_f = _open(streams_path)
        for _n, _s in legacy_bind.items():
            streams_f.write(f"{_n} {_s}\n")
            stream_bind[_n] = _s
        streams_f.flush()
        os.fsync(streams_f.fileno())
        # New checkpoint files exist only once their directory entry is durable;
        # per-record fsync below persists contents only.
        fsync_dir(state_dir)
        if os.path.abspath(a.out) != state_dir:
            fsync_dir(os.path.abspath(a.out))
    ck_err = None
    ck_reported = False
    phase = "data"
    try:
      try:
        with unsafe_reporting_executor(a.workers, lambda: phase) as ex:
            i = 0
            while i < len(files):
                chunk = files[i:i + batch]
                # 959af-1: handle each archive as it COMPLETES, so a slow first
                # archive cannot hold back the checkpoints of finished ones.
                futs = {ex.submit(work, _x): _x for _x in chunk}

                def _completed():
                    for _fu in as_completed(futs):
                        # 959ag-1: pop the consumed entry so the row lists are
                        # released as each archive is handled; the listing entry
                        # stays paired with its result (404 records use its URL).
                        _li = futs.pop(_fu)
                        yield _li, _fu.result()
                for _it, (name, stream, nbytes, rows, mrows, bad, need_c, need_m, err) in _completed():
                    if err:
                        # NOT marked done either way: retried on the next run.
                        phase = "record"   # absent/transient records only
                        _eff = None
                        if err.startswith("absent: "):
                            _eff = final_404.pop(_it[0], None) or eff_url(_it[0])
                            _rd = _it[0] in redirected_404
                            redirected_404.discard(_it[0])
                            if _eff != eff_url(_it[0]) or _rd:
                                # 959am-9: a 404 reached through a redirect is a
                                # retryable ATTEMPT (unfinished, transient record
                                # for scheduling), never a permanent absence: the
                                # listed URL is checked again on every later run.
                                err = "redirected 404, retry: " + err[len("absent: "):]
                                _eff = None
                        if _eff is not None:
                            n_absent += 1
                            # 959aj-1: bind the absence to the URL that returned
                            # 404 (the redirect target), not the listed URL: a
                            # later run whose listed URL still redirects there
                            # finds no match here and retries once, never skipping
                            # a listed URL that now serves a working archive.
                            if (name, _eff) not in absent_urls:
                                # binding first: a crash between the two leaves
                                # a binding without the name, which suppresses nothing
                                absent_urls.add((name, _eff))
                                absent_u_f.write(f"{name} {_eff}\n")
                                absent_u_f.flush()
                                os.fsync(absent_u_f.fileno())
                            if name not in absent:
                                absent.add(name)
                                absent_f.write(name + "\n")
                                absent_f.flush()
                                os.fsync(absent_f.fileno())
                            print(f"absent {name}: {err[len('absent: '):]}", flush=True)
                        else:
                            n_unfinished += 1
                            transient_f.write(name + "\n")
                            transient_f.flush()
                            os.fsync(transient_f.fileno())
                            print(f"skip {name}: {err}", flush=True)
                        phase = "data"
                        continue
                    # 959ap-1: a binding is authoritative only once a channel has
                    # COMMITTED the archive (done marker). While neither channel has,
                    # the stream about to commit replaces a stale binding (a run that
                    # fsynced "N english" and stopped before any marker), so a later
                    # resume of this stream is not refused and the other stream cannot
                    # skip the archive on this stream's completion. Last line wins on read.
                    if name not in stream_bind or (stream_bind[name] != stream
                                                   and name not in done and name not in macro_done
                                                   and name not in macro_done_saved):
                        # binding first: a crash before the done mark leaves a
                        # binding without a mark, which skips nothing
                        stream_bind[name] = stream
                        streams_f.write(f"{name} {stream}\n")
                        streams_f.flush()
                        os.fsync(streams_f.fileno())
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
                el = time.monotonic() - t0
                rate = n_bytes / 1e6 / el if el else 0
                print(f"progress {n_done}/{len(files)} rows={n_rows} macro_rows={n_mrows} malformed={n_malformed} "
                      f"mb={n_bytes/1e6:.0f} rate={rate:.1f}MB/s elapsed={el:.0f}s", flush=True)
                if a.budget_seconds and el > a.budget_seconds and i < len(files):
                    print("budget exhausted; rerun to resume", flush=True)
                    break
      except OSError as e:
        # A checkpoint write/fsync failed. Never fall through to the
        # unfinished summary: that reads as a clean pass. A failed
        # absent/transient record loses only a skip hint (the file is
        # neither done nor absent, so it is retried): the checkpoint is
        # safe to reuse. A failed match/done write leaves its tail to the
        # next run's repair and is reported as NOT safe.
        ck_err = (phase == "record", e)
        ck_reported = getattr(ex, "_ck_reported", False)   # 959ba F2: already on stdout
    finally:
        # Attempt EVERY close: a failing close must not skip the others or
        # bypass the checkpoint exit. A close error on a match/done file
        # leaves that data uncertain (safe=0); on absent/transient only a
        # skip hint is at risk.
        data_close_err = hint_close_err = None
        for f, is_data in ((done_f, True), (out_f, True), (macro_f, True),
                           (mdone_f, True), (absent_f, False), (absent_u_f, False),
                           (transient_f, False), (streams_f, False)):
            if f is None:
                continue
            try:
                f.close()
            except OSError as e:
                if is_data:
                    data_close_err = data_close_err or e
                else:
                    hint_close_err = hint_close_err or e
    close_err = data_close_err or hint_close_err
    if close_err is not None and ck_err is None:
        ck_err = (True, close_err)
    if ck_err is not None:
        safe = ck_err[0] and data_close_err is None
        # 959ba F2: the same record may already be on stdout, printed before the drain;
        # a later close error can only lower `safe`, so it is reported again.
        if not ck_reported or data_close_err is not None:
            print(f"gkg-filter-checkpoint-error safe={int(safe)} {type(ck_err[1]).__name__}", flush=True)
        sys.exit(CHECKPOINT_IO_EXIT)
    print(f"chunk done: processed={n_done} remaining={len(files)-n_done} rows={n_rows} macro_rows={n_mrows}", flush=True)
    # Machine-readable: files that failed for a reason other than a
    # permanent HTTP 404 (unfinished) and files GDELT does not serve (absent).
    print(f"gkg-filter-status unfinished={n_unfinished} absent={n_absent}", flush=True)
    if n_unfinished == 0 and n_absent == 0 and geo_replay_pending(md_path):
        # 959 round2: the upgrade's replay is through (every listed archive is done or absent),
        # so the marker has done its work and the state dir stops carrying it. Best effort: a
        # failed removal only means a later resume drops the rows of the archives it replays,
        # which is safe, so it never fails the run.
        try:
            os.remove(_geo_replay_marker(md_path))
        except FileNotFoundError:
            pass
        except OSError as e:
            print(f"could not clear the geo-replay marker {_geo_replay_marker(md_path)} ({e})",
                  flush=True)

class _JoinedJsonl:
    """959am-7: read <path> as one byte stream, or, when only line-aligned parts
    (<path>.partNNNN, written by the worker when a file exceeds the repository size
    limit) exist, the parts in part-index order. Both a whole file and parts is
    ambiguous and refused. No file is modified."""

    def __init__(self, path):
        self.path = path
        self.parts = part_files(path)

    def exists(self):
        # 959cc F4: a present parts manifest is evidence of EXPECTED input even when the
        # parts and the whole file are both gone: validate() then refuses (recorded parts
        # missing) before either channel is written, instead of _precheck_finalize_macro
        # returning early and run_finalize leaving a stale macro export silently in place.
        # No file and no manifest stays the company-only case.
        # 959dd F2: only FileNotFoundError is absence. Any other access error (EIO on the manifest
        # stat, ...) is refused here, before any company artifact is written, instead of reading
        # as "no macro input" and leaving a stale macro export beside replaced company exports.
        def _present(q):
            try:
                os.stat(q)
                return True
            except FileNotFoundError:
                return False
            except OSError as e:
                sys.exit(f"cannot determine whether macro input {q} exists ({e}); refusing")
        return (_present(self.path) or bool(self.parts)
                or _present(self.path + ".parts.json"))

    def validate(self):
        """959ay F5: the layout checks alone (whole file and parts, part contiguity), so --finalize can
        refuse a bad input layout before it writes any artifact."""
        # 959dh F3: only FileNotFoundError is absence, the same strict policy exists() applies
        # through _present(). os.path.exists() swallowed every OSError, so an existing whole file
        # whose stat failed (EIO) read as absent and a parts-only layout validated and exported
        # over it.
        try:
            os.stat(self.path)
            _whole = True
        except FileNotFoundError:
            _whole = False
        except OSError as e:
            sys.exit(f"cannot determine whether {self.path} exists ({e}); refusing")
        if self.parts and _whole:
            sys.exit(f"both {self.path} and its parts are present; refusing")
        # 959aq-3: the worker numbers parts consecutively from zero; a missing index
        # would export a normal-looking file without those rows, so refuse the gap.
        if self.parts:
            idx = [int(q[-4:]) for q in self.parts]
            if idx != list(range(len(idx))):
                sys.exit(f"parts of {self.path} are not contiguous from part0000 "
                         f"(found {', '.join('%04d' % i for i in idx)}); refusing")
        # 959az F11: the worker records the expected part count and digests in <path>.parts.json;
        # a lost or altered part (including the last one) is refused. No manifest: legacy, unchecked.
        mp = self.path + ".parts.json"
        self._digests = None   # 959ba F3: no manifest (legacy) means nothing to re-check on the stream
        # 959az2 F2: open the manifest directly; only FileNotFoundError means "no manifest" (legacy).
        # Any other I/O error is refused (an exists() probe turned it into "no manifest").
        _mf = None
        try:
            _mf = open(mp)
        except FileNotFoundError:
            _mf = None
        except OSError as e:
            sys.exit(f"parts manifest {mp} is unreadable ({e}); refusing")
        if _mf is not None:
            import hashlib
            try:
                with _mf as f:
                    m = json.load(f)
                count, digs = m["count"], m["sha256"]
                ok = (isinstance(count, int) and not isinstance(count, bool) and count >= 1
                      and isinstance(digs, list) and len(digs) == count
                      and all(isinstance(d, str) for d in digs))
            except (OSError, ValueError, KeyError, TypeError):
                ok = False
            if not ok:
                sys.exit(f"parts manifest {mp} is invalid; refusing")
            if len(self.parts) != count:
                sys.exit(f"{self.path} has {len(self.parts)} of {count} recorded parts; refusing")
            for q, d in zip(self.parts, digs):
                h = hashlib.sha256()
                with open(q, "rb") as f:
                    for blk in iter(lambda: f.read(1 << 20), b""):
                        h.update(blk)
                if h.hexdigest() != d:
                    sys.exit(f"{q} differs from its recorded digest; refusing")
            # 959ba F3: bound to the stream __iter__ exports (validate() hashes and closes
            # each part, __iter__ reopens them; the digest is re-checked over the streamed bytes).
            self._digests = list(digs)

    def __enter__(self):
        self.validate()
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        if not self.parts:
            with open(self.path, "rb") as f:   # FileNotFoundError as before
                yield from f
            return
        # 959ba F3: hash each part over the SAME bytes being streamed and refuse publication
        # on a mismatch, so --finalize can never export bytes the manifest never covered.
        digs = getattr(self, "_digests", None)
        for _i, q in enumerate(self.parts):
            h = hashlib.sha256() if digs is not None else None
            with open(q, "rb") as f:
                for line in f:
                    if h is not None:
                        h.update(line)
                    yield line
            if h is not None and (_i >= len(digs) or h.hexdigest() != digs[_i]):
                sys.exit(f"{q} differs from its recorded digest; refusing")


# 959bc A3: the declared-size check bounds ONE archive operation; this bounds the AGGREGATE.
# Every accepted member is read whole, so the pool's total decompressed bytes are capped here,
# independently of how many workers run.
MEMBER_BUDGET_BYTES = 512 * 1024 * 1024
# 959cc F5: ONE Condition, created at module load. The lazy first-use create raced two
# workers onto two Conditions (the second replaced the first, so a waiter on the first
# was never woken), and threading is already imported at module level.
_MEMBER_BUDGET = threading.Condition()
_MEMBER_HELD = [0]


@contextlib.contextmanager
def member_budget(nbytes):
    """959bc A3: hold `nbytes` of the aggregate member budget while a member is in memory.

    A member larger than the whole budget is admitted alone (nothing else can be holding bytes
    when it starts), so one oversized archive still runs instead of deadlocking. The release
    always runs, including on an exception, so a failed member cannot leak budget."""
    n = max(0, min(int(nbytes), MEMBER_BUDGET_BYTES))
    cond = _MEMBER_BUDGET   # the single module-load instance, bound locally and used
                            # for locking, waiting and notifications alike
    with cond:
        while _MEMBER_HELD[0] and _MEMBER_HELD[0] + n > MEMBER_BUDGET_BYTES:
            cond.wait()
        _MEMBER_HELD[0] += n
    try:
        yield
    finally:
        with cond:
            _MEMBER_HELD[0] -= n
            cond.notify_all()


def _dup_rank(r):
    """959ar ar-1: stable ordering of duplicate rows (canonical JSON text)."""
    return json.dumps(r, sort_keys=True, ensure_ascii=True)


_COMPANY_KEYS = ("gkg_record_id", "url", "date", "stream", "source", "tickers",
                 "matched_org_entries", "reason", "tone", "positive", "negative",
                 "word_count", "themes")
_MACRO_KEYS = ("gkg_record_id", "url", "date", "stream", "source", "themes", "families",
               "features", "geo", "tone", "positive", "negative", "word_count", "theme_families")


def _is_str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


_COMPANY_STR = ("gkg_record_id", "url", "date", "stream", "source", "reason", "themes",
                "tone", "positive", "negative", "word_count")
_COMPANY_LIST = ("tickers", "matched_org_entries")
_MACRO_STR = ("gkg_record_id", "url", "date", "stream", "source",
              "tone", "positive", "negative", "word_count")
_MACRO_LIST = ("themes", "families", "features", "geo")


def _utf8_ok(v):
    """959dd F3: every string (also inside lists and map keys/values) must encode as strict UTF-8;
    an escaped unpaired surrogate would otherwise stop the CSV writer instead of counting corrupt."""
    if isinstance(v, str):
        try:
            v.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return True
    if isinstance(v, (list, tuple)):
        return all(_utf8_ok(x) for x in v)
    if isinstance(v, dict):
        return all(_utf8_ok(k) and _utf8_ok(x) for k, x in v.items())
    return True


def _record_ok(r, keys):
    """959aq-4: a complete line can be valid JSON that is not a record (null, a list):
    it counts as corrupt like an interrupted append, so one such line cannot stop the export.
    959at at-3: the fields the dedup key, the sort, the exports and the summaries use
    must also have their production types (strings, lists of strings, the macro
    theme_families string map, the optional matched_by_ticker map of string lists),
    so one record with e.g. "url": [] is counted as corrupt instead of raising later."""
    if not (isinstance(r, dict) and all(k in r for k in keys)):
        return False
    if keys is _COMPANY_KEYS:
        strs, lists = _COMPANY_STR, _COMPANY_LIST
    else:
        strs, lists = _MACRO_STR, _MACRO_LIST
    if not all(isinstance(r[k], str) for k in strs):
        return False
    if not _utf8_ok(r):   # 959dd F3
        return False
    if not all(_is_str_list(r[k]) for k in lists):
        return False
    if keys is _COMPANY_KEYS:
        m = r.get("matched_by_ticker", {})
        return isinstance(m, dict) and all(isinstance(k, str) and _is_str_list(v)
                                           for k, v in m.items())
    tf = r.get("theme_families")
    return isinstance(tf, dict) and all(isinstance(k, str) and isinstance(v, str)
                                        for k, v in tf.items())


def _precheck_finalize_macro(path):
    """959bb F-959-2: verify the macro export input BEFORE any artifact is replaced.

    959ay F5 validated the macro layout up front, but the macro stream was still opened only
    after the company artifacts had been written, and opening it is where a part whose bytes
    changed since validate() is refused (959ba F3 re-hashes the streamed bytes) - so --finalize
    could replace the company exports and then exit on a macro digest mismatch, leaving a
    half-exported directory. The stream is consumed once here (digest binding enforced) so a
    refusal lands before the first write. The macro read in the export is unchanged, so a
    corrupt line keeps the same skip-and-count policy it has there."""
    j = _JoinedJsonl(path)
    if not j.exists():
        return
    # 959de N-1731: __enter__ validates (digest-checked over the streamed bytes); no second pass.
    with j as f:
        for _raw in f:
            pass


def _joined_lines(dirs, name):
    """Yield every line of `name` across the shard out dirs, one file at a
    time (INS-GDELT-SPLIT-001).

    A sharded run publishes one out dir per shard; --finalize merges them by
    feeding each shard's file through the same dedupe, so the union is what
    the export sees and a row present in two shards is written once. A shard
    without the file contributes nothing.
    """
    for d in dirs:
        j = _JoinedJsonl(os.path.join(d, name))
        if not j.exists():
            continue
        with j as f:
            for line in f:
                yield line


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
    # 959ay F5 / 959bb F-959-2 (ported onto main's streaming finalize): the
    # macro input (layout and streamed bytes) is verified before any artifact
    # is written or replaced.
    # INS-GDELT-SPLIT-001: the primary out dir plus any shard dirs given with
    # --extra-out. Every input below is read across this list, so a sharded
    # run finalizes into ONE export with the same dedupe as a single-dir run.
    src_dirs = [a.out] + [d for d in (getattr(a, "extra_out", None) or []) if d]
    # Round 2: refuse BEFORE the first write. A finalize whose PRIMARY dir has
    # no matches.jsonl (nor parts) would write an empty export over a good one,
    # and a shard the caller named explicitly but which is not there is a
    # caller error, not an empty contribution - a silent skip there publishes a
    # partial export that looks complete.
    if not _JoinedJsonl(os.path.join(a.out, "matches.jsonl")).exists():
        sys.exit("finalize: the primary out dir %s has no matches.jsonl (or parts); "
                 "refusing to write an empty export" % a.out)
    for _d in src_dirs[1:]:
        if not os.path.isdir(_d):
            sys.exit("finalize: --extra-out %s is not a directory; refusing to "
                     "finalize over a missing shard" % _d)
    for _d in src_dirs:
        _precheck_finalize_macro(os.path.join(_d, "macro_matches.jsonl"))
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
        for raw_line in _joined_lines(src_dirs, "matches.jsonl"):
                try:
                    # decode per line: a split multi-byte char in an
                    # interrupted append must not stop the whole export
                    line = raw_line.decode("utf-8")
                    r = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    n_corrupt += 1  # interrupted append; skip, do not block
                    continue
                if not _record_ok(r, _COMPANY_KEYS):   # 959aq-4 / 959at at-3
                    n_corrupt += 1
                    continue
                cur = db.execute("INSERT OR IGNORE INTO rows VALUES (?,?,?,?)",
                                 (r["gkg_record_id"], r["url"], r["date"], line))
                if cur.rowcount == 0:
                    # 959ar ar-1: the duplicate winner is a function of the
                    # row content alone (smallest canonical JSON), never of
                    # the order the archives were checkpointed in.
                    old = db.execute("SELECT payload FROM rows WHERE rid = ? "
                                     "AND url = ?", (r["gkg_record_id"], r["url"])).fetchone()[0]
                    if _dup_rank(r) < _dup_rank(json.loads(old)):
                        db.execute("UPDATE rows SET payload = ?, date = ? "
                                   "WHERE rid = ? AND url = ?",
                                   (line, r["date"], r["gkg_record_id"], r["url"]))
        # alias counts and the eg-only tally come from the final (deduped)
        # rows, so a replaced duplicate is counted once.
        for (pl,) in db.execute("SELECT payload FROM rows"):
            r = json.loads(pl)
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
        have_macro = any(_JoinedJsonl(os.path.join(_d, "macro_matches.jsonl")).exists()
                         for _d in src_dirs)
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
            if True:   # one merged stream across the shard dirs
                for raw_line in _joined_lines(src_dirs, "macro_matches.jsonl"):
                    try:
                        line = raw_line.decode("utf-8")
                        r = json.loads(line)
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        m_corrupt += 1  # interrupted append; skip, do not block
                        continue
                    if not _record_ok(r, _MACRO_KEYS):
                        m_corrupt += 1
                        continue
                    cur = db.execute("INSERT OR IGNORE INTO mrows VALUES (?,?,?,?)",
                                     (r["gkg_record_id"], r["url"], r["date"], line))
                    if cur.rowcount == 0:
                        # main (#1045): a corrected replay (carries geo_core)
                        # replaces a stale first copy captured before geo_core
                        # existed. The theme summary is built from the final
                        # rows below, so a replaced row is counted once.
                        # Round 2: the winner is order-INDEPENDENT for every
                        # pair, geo_core included. Two rows that both carry
                        # geo_core used to leave the first-arriving one in place
                        # (the UPDATE's WHERE excluded the stored row), so the
                        # export depended on shard order.
                        old = db.execute("SELECT payload FROM mrows WHERE rid = ? "
                                         "AND url = ?", (r["gkg_record_id"], r["url"])).fetchone()[0]
                        oldr = json.loads(old)
                        if "geo_core" in r and "geo_core" not in oldr:
                            replace = True
                        elif ("geo_core" in r) == ("geo_core" in oldr):
                            replace = _dup_rank(r) < _dup_rank(oldr)
                        else:
                            replace = False
                        if replace:
                            db.execute("UPDATE mrows SET payload = ?, date = ? "
                                       "WHERE rid = ? AND url = ?",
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
    p.add_argument("--extra-out", action="append", default=[], metavar="DIR",
                   help="another shard's out dir for the same job window; "
                        "--finalize merges every shard dir with --out and "
                        "dedupes on (gkg_record_id, url)")
    p.add_argument("--offline", action="store_true",
                   help="never download: refuse when any listed file is still to do")
    a = p.parse_args()
    if a.finalize:
        run_finalize(a)
    else:
        if not a.master and not a.master_translation:
            if a.offline:
                # 959ah-3: the named offline refusal (a marked SystemExit the
                # worker classifies), not the argparse exit 2.
                sys.exit("--offline: no --master or --master-translation listing was given, "
                         "so there is nothing to read and downloads are not allowed; refusing")
            p.error("fetch mode needs --master and/or --master-translation")
        run_fetch(a)

if __name__ == "__main__":
    try:
        main()
    except SystemExit as _e:
        # 959o F4: a DELIBERATE refusal (sys.exit with a message string) carries
        # an explicit stdout marker so the worker can tell it from a crash,
        # a signal exit or an argparse error, which are all retryable.
        if isinstance(_e.code, str):
            print("gkg-filter-refusal", flush=True)
        raise
