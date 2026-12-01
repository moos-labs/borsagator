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
      -> out/matches.parquet (if pyarrow installed) else out/matches.csv,
         out/alias_hit_summary.csv (rows per ticker x matched org entry,
         paired per ticker so multi-issuer rows never cross-pair; column 4
         ticker_distinct_days is the ticker's distinct day count, the same
         value on every entry row of that ticker)
      with macro rows present also -> out/macro_matches.parquet (or .csv)
         and out/macro_theme_summary.csv (theme, family, rows, distinct_days)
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


_ACL_XATTR = "system.posix_acl_access"
# Only these mean "no ACL here" (ENODATA: none set; ENOTSUP/EOPNOTSUPP: the
# filesystem has no ACLs). Any other errno is a real failure (INS-FIX-1049m D).
_NO_ACL_ERRNOS = frozenset(
    getattr(errno, n) for n in ("ENODATA", "ENOTSUP", "EOPNOTSUPP")
    if hasattr(errno, n))


def _preserve_access(path, ref):
    """Give `path` (a stage this run created) the group and, where the
    platform supports it, the access ACL of the report `ref` it will replace,
    so the published file never widens the reader group to the process or a
    setgid-directory group (INS-FIX-1051 A2). The owner is not transferred
    (only root can); this is the documented gap. If the group cannot be set
    and the report is group-accessible, or an ACL exists that cannot be
    copied, raise so nothing is published."""
    st = os.stat(ref)
    if hasattr(os, "chown"):
        try:
            os.chown(path, -1, st.st_gid)
        except OSError as e:
            if stat.S_IMODE(st.st_mode) & 0o070:
                raise RuntimeError(
                    "cannot give %s the group of the report it replaces (%s): "
                    "%r; publishing would change who can read it"
                    % (path, ref, e)) from e
    if hasattr(os, "getxattr"):
        try:
            acl = os.getxattr(ref, _ACL_XATTR)
        except OSError as e:
            if e.errno not in _NO_ACL_ERRNOS:
                # a permission or I/O error says nothing about the ACL: fail
                # closed rather than publish with different access
                # (INS-FIX-1049m D)
                raise
            acl = None  # no ACL, or the filesystem has none
        if acl:
            try:
                os.setxattr(path, _ACL_XATTR, acl)
            except OSError as e:
                raise RuntimeError(
                    "cannot copy the ACL of %s to %s: %r" % (ref, path, e)) from e
        else:
            # The report has no access ACL: strip any named entries the file
            # inherited from a directory default ACL, or it keeps readers the
            # old report never had (INS-FIX-1051 F1, ARCH-1).
            try:
                os.removexattr(path, _ACL_XATTR)
            except OSError as e:
                if e.errno not in _NO_ACL_ERRNOS:
                    raise  # could not strip an inherited ACL: fail closed


def _open_stage(path, stale_ok):
    """Create a staging file exclusively and without following symlinks
    (INS-FIX-1049f A1). stale_ok (finalize lock held, so any existing file is
    debris from a crashed run): unlink it first; unlinking a planted symlink
    removes the link, never its target. Without the lock the file may belong
    to a live peer, so an existing path is an error."""
    if stale_ok:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    # The stage never gets wider than the report it replaces: create it
    # private, then set the report's mode before any data is written
    # (INS-FIX-1051 F2). A failed mode change aborts; nothing is published.
    final = os.path.join(os.path.dirname(path),
                         os.path.basename(path)[len(".finalize-stage-"):])
    try:
        mode = stat.S_IMODE(os.stat(final).st_mode)
    except FileNotFoundError:
        mode = None
    try:
        fd = os.open(path, flags, 0o600 if mode is not None else 0o644)
    except FileExistsError:
        raise RuntimeError("staging path already exists: " + path)
    if mode is not None:
        try:
            _preserve_access(path, final)
            if hasattr(os, "fchmod"):
                os.fchmod(fd, mode)
            else:
                os.chmod(path, mode)
        except BaseException:
            os.close(fd)
            _drop_staged([path])
            raise
    return fd


def _copy_private(src, dst):
    """Copy src to dst with dst created 0600 first, so a restricted report's
    backup is never readable by others while copying; the source's mode and
    times are applied afterwards (INS-FIX-1051 F4), then its group and ACL
    (a hard link would keep all three, so the copy fallback must too:
    INS-FIX-1051 F3). Raises FileNotFoundError if src is missing, before dst
    exists."""
    with open(src, "rb") as fin:
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            with os.fdopen(fd, "wb") as fout:
                shutil.copyfileobj(fin, fout)
            # group and ACL first, while dst is still 0600, so it is never
            # group-readable by a directory-inherited group; the source mode
            # comes last (INS-FIX-1049m C)
            _preserve_access(dst, src)
            shutil.copystat(src, dst)
        except BaseException:
            _drop_staged([dst])
            raise


def _finalize_write_rows(db, table, out, base, cols, flatten, stale_ok=True, track=None):
    """Stream deduped rows ordered by (date, gkg_record_id, url) into
    <base>.parquet or, without pyarrow, <base>.csv.
    Parquet row groups are capped by _row_group_rows(), so the metadata
    ParquetWriter retains until close stays near MAX_ROW_GROUPS entries (it
    grows by one entry per MAX_GROUP_ROWS rows beyond MAX_ROW_GROUPS *
    MAX_GROUP_ROWS rows); RSS is otherwise independent of shard size.
    Writes a STAGED temp file (.finalize-stage-<name>), created O_EXCL and
    O_NOFOLLOW; the caller publishes it with _publish_staged after the paired
    summary is staged too (INS-FIX-1049f). The staged path is appended to
    `track` as soon as it exists so the caller can clean it up after a
    failure. Returns (final_name, staged_path)."""
    total = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    cur = db.execute(f"SELECT payload FROM {table} ORDER BY date, rid, url")
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
        have_pa = True
    except ImportError:
        have_pa = False
    if have_pa:
        group_rows = _row_group_rows(total)
        wrote = base + ".parquet"
        staged = os.path.join(out, ".finalize-stage-" + wrote)
        schema = pa.schema([(c, pa.string()) for c in cols])
        fd = _open_stage(staged, stale_ok)
        if track is not None:
            track.append(staged)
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
        wrote = base + ".csv"
        staged = os.path.join(out, ".finalize-stage-" + wrote)
        fd = _open_stage(staged, stale_ok)
        if track is not None:
            track.append(staged)
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for (payload,) in cur:
                w.writerow(flatten(json.loads(payload)))
    return wrote, staged


# Backups kept because the restore of their final failed: they are the only
# recovery path for that file, so no sweep may delete them (INS-FIX-1049h).
_RETAINED_BACKUPS = set()
_RETAINED_SUFFIX = ".retained"


def _is_retained(path):
    """A kept backup is recorded both in memory and by a marker file next to
    it, so a later process keeps it too (INS-FIX-1051 F3)."""
    if path.endswith(_RETAINED_SUFFIX):
        return True  # the marker itself
    return path in _RETAINED_BACKUPS or os.path.lexists(path + _RETAINED_SUFFIX)


def _write_marker(bak):
    """Create the retained marker next to `bak`. A failure is raised: a
    marker that only exists in memory would not protect the backup from a
    later process (INS-FIX-1051)."""
    fd = os.open(bak + _RETAINED_SUFFIX, os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(fd)


def _mark_retained(bak):
    _RETAINED_BACKUPS.add(bak)  # protects this process even if the write fails
    _write_marker(bak)


# Marker next to a final's backup path, written right after that final was
# replaced by the new generation. It records only that THIS final switched: a
# kill mid-switch (matches switched, summary still old) leaves it too, not only
# a kill during cleanup. Whether both finals hold the new generation is decided
# by reading the markers of the whole pair, never one final's marker alone
# (INS-FIX-1049l F1). Also written when the final had no earlier version.
_SWITCHED_SUFFIX = ".switched"
# Suffix of the private temp a backup is copied through before it is renamed
# to the recovery pathname (INS-FIX-1051 F2).
_COPYING_SUFFIX = ".copying"


def _publish_staged(out, pairs):
    """Publish a (staged, final) set as one unit: matches and summary
    together, only after every file for the stream was written. Each existing
    final is first hard-linked (copied if links fail) to a backup; if any
    replace fails, every final already switched is restored from its backup
    (or removed if it did not exist before), so a failure never leaves new
    matches beside an old summary (INS-FIX-1049f F2). A final is recorded in
    `switched` BEFORE its rename, so a KeyboardInterrupt at any point still
    restores a consistent pair (restoring an unswitched final just rewrites
    its own backup). The staged file takes the mode of the report it
    replaces. If a restore itself fails the backup is KEPT (never deleted by
    this function or the finalize sweep) and the raised error names it and
    the affected final. Every backup is marked retained before it is created,
    so a SIGKILL mid-switch leaves marked backups that no later run deletes or
    overwrites; a later publish refuses until they are resolved by hand (this
    refuse-on-leftover rule stands even when no report was replaced yet:
    fail closed, INS-FIX-1051 ARCH-2). A copied backup is written to a private
    temp and renamed to the recovery pathname only after the copy closed and
    its metadata is set, so the recovery pathname never holds an incomplete
    report beside its retained marker (F2). Each switched final gets a
    .switched marker. One marker alone proves only that final switched: a kill
    mid-switch leaves it too, not only a kill during cleanup. A later run
    directs removal only when EVERY final of the pair is marked switched (both
    hold the new generation); in any other state it directs restoring the pair
    and keeps the old-generation backups (INS-FIX-1049l F1). The staged file also takes the group and
    ACL of the report (owner is not transferred)."""
    backups = []   # (final_path, backup_path or None)
    switched = []
    # A backup that exists now was left by an earlier run that did not finish
    # (SIGKILL, failed restore, or an older version that did not mark it): it
    # may be the only copy of the previous generation, so never overwrite or
    # delete it, marked or not (INS-FIX-1051 A1). Which instruction is safe
    # depends on the state of BOTH finals (INS-FIX-1049l F1).
    leftovers = [f for _, f in pairs
                 if os.path.lexists(os.path.join(out, ".finalize-bak-" + f))]
    if leftovers:
        baks = {f: os.path.join(out, ".finalize-bak-" + f) for _, f in pairs}
        new_gen = [f for _, f in pairs
                   if os.path.lexists(baks[f] + _SWITCHED_SUFFIX)]
        if len(new_gen) == len(pairs):
            raise RuntimeError(
                "recovery backups %s exist and every report in the pair is "
                "marked switched: both already hold the new generation (an "
                "earlier publish was killed during cleanup), so restoring "
                "would revert it; remove the backups and their %s/%s markers, "
                "do not restore them"
                % (", ".join(baks[f] for f in leftovers), _RETAINED_SUFFIX,
                   _SWITCHED_SUFFIX))
        raise RuntimeError(
            "recovery backup(s) from an earlier unfinished publish exist: %s; "
            "the pair may hold a mix of generations (switched: %s; not "
            "switched: %s). Restore the pair (move each backup over its "
            "report; delete a report that has a switched marker but no backup, "
            "it is new) before removing anything, and do not remove any "
            "backup while a report may still be the old generation; only then "
            "delete the backups and their %s/%s markers, and finalize again"
            % (", ".join(baks[f] for f in leftovers),
               ", ".join(new_gen) or "none",
               ", ".join(f for _, f in pairs if f not in new_gen) or "none",
               _RETAINED_SUFFIX, _SWITCHED_SUFFIX))
    for _, final in pairs:
        kept = os.path.join(out, ".finalize-bak-" + final)
        # Orphan markers and a stale copy temp protect nothing (a kill before
        # the temp was renamed leaves the live final as the only copy): drop.
        _drop_staged([kept + _RETAINED_SUFFIX, kept + _SWITCHED_SUFFIX,
                      kept + _COPYING_SUFFIX])
    try:
        for staged, final in pairs:
            fpath = os.path.join(out, final)
            bak = os.path.join(out, ".finalize-bak-" + final)
            # Marked retained BEFORE the backup exists, so a kill at any
            # later point leaves a protected backup, never an unmarked one.
            _write_marker(bak)
            try:
                try:
                    os.link(fpath, bak)
                except OSError:
                    tmp = bak + _COPYING_SUFFIX
                    _copy_private(fpath, tmp)
                    os.replace(tmp, bak)
                backups.append((fpath, bak))
            except FileNotFoundError:
                _drop_staged([bak + _RETAINED_SUFFIX])
                backups.append((fpath, None))
            except BaseException:
                _drop_staged([bak + _RETAINED_SUFFIX, bak + _COPYING_SUFFIX])
                raise
        for staged, final in pairs:
            fpath = os.path.join(out, final)
            try:  # keep a mode-restricted report restricted
                want = stat.S_IMODE(os.stat(fpath).st_mode)
            except FileNotFoundError:
                want = None
            if want is not None:  # a failure aborts and rolls back
                _preserve_access(staged, fpath)
                os.chmod(staged, want)
            switched.append(fpath)  # record first: the rename may land
            os.replace(staged, fpath)  # before an interrupt is delivered
            # the final now holds the new generation; marker kept even when
            # there was no earlier version, so the pair state stays readable
            fd = os.open(os.path.join(out, ".finalize-bak-" + final)
                         + _SWITCHED_SUFFIX, os.O_WRONLY | os.O_CREAT, 0o600)
            os.close(fd)
    except BaseException as exc:
        failed = []
        for i, (fpath, bak) in enumerate(backups):
            if fpath not in switched:
                continue
            try:
                if bak is not None:
                    # Drop the switched marker BEFORE the restore: a kill after
                    # the restore must never leave an old-generation final
                    # marked switched with no backup, which a later run reads
                    # as "new, delete it" (INS-FIX-1049m A). A kill between
                    # the two leaves the backup and an unmarked final, which
                    # the restore instruction handles.
                    try:
                        os.unlink(bak + _SWITCHED_SUFFIX)
                    except FileNotFoundError:
                        pass
                    os.replace(bak, fpath)
                else:
                    os.unlink(fpath)
            except FileNotFoundError:
                if bak is not None:
                    failed.append((fpath, bak, "backup missing"))
            except OSError as e:
                failed.append((fpath, bak, repr(e)))
            except BaseException as e:
                # An interrupt mid-rollback (KeyboardInterrupt, SystemExit)
                # bypasses the OSError handlers above; this restore may not
                # have landed and later switched finals stay unrestored. Keep
                # every backup that can still recover one; only a completed
                # publish or a finished restore makes a backup deletable
                # (INS-FIX-1051 F5).
                if bak is not None and os.path.lexists(bak):
                    failed.append((fpath, bak, "restore interrupted (%r)" % (e,)))
                for f2, b2 in backups[i + 1:]:
                    if f2 in switched and b2 is not None and os.path.lexists(b2):
                        failed.append((f2, b2, "rollback interrupted before "
                                               "its restore"))
                break
        # A newly created final (no earlier version) has no backup, so the
        # loop above records nothing when rollback was interrupted before
        # removing it: report every such file still present (INS-FIX-1049l F2).
        named = {f for f, _, _ in failed}
        for fpath, bak in backups:
            if (bak is None and fpath in switched and fpath not in named
                    and os.path.lexists(fpath)):
                failed.append((fpath, None, "new file still present; remove it"))
        if failed:
            for _, bak, _ in failed:
                if bak is not None:
                    try:
                        _mark_retained(bak)
                    except OSError:
                        pass  # marker was written at creation; memory set holds
            raise RuntimeError(
                "finalize publish failed (%r) and restore also failed; output "
                "may be a mixed pair. Recovery copies kept: %s" % (
                    exc, "; ".join(
                        ("%s -> %s (%s)" % (f, b, why)) if b is not None
                        else ("%s (%s)" % (f, why))
                        for f, b, why in failed))) from exc
        raise
    finally:
        done = [b for _, b in backups
                if b is not None and b not in _RETAINED_BACKUPS]
        # markers of a final with no earlier version go too (no backup file)
        nobak = [os.path.join(out, ".finalize-bak-" + os.path.basename(f))
                 for f, b in backups if b is None]
        _drop_staged(done + [b + s for b in done + nobak
                             for s in (_RETAINED_SUFFIX, _SWITCHED_SUFFIX,
                                       _COPYING_SUFFIX)])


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
    staged_all = []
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
        wrote, m_staged = _finalize_write_rows(db, "rows", a.out, "matches", cols, lambda r: {
            "gkg_record_id": r["gkg_record_id"], "date": r["date"], "stream": r["stream"],
            "source": r["source"], "url": r["url"], "tickers": ";".join(r["tickers"]),
            "matched_org_entries": ";".join(r["matched_org_entries"]), "reason": r["reason"],
            "tone": r["tone"], "positive": r["positive"], "negative": r["negative"],
            "word_count": r["word_count"], "themes": r["themes"],
        }, stale_ok=locked, track=staged_all)
        # Per ticker x matched org entry, paired per ticker (no cross-pairing).
        # Column 4 is the TICKER's distinct day count -- len(days[t]) before
        # the streaming rewrite -- repeated on every entry row of that ticker,
        # NOT the (ticker, entry) pair's own count (INS-FIX-1049b).
        db.execute("CREATE TABLE alias_ticker AS "
                   "SELECT t, COUNT(DISTINCT d) AS nd FROM alias GROUP BY t")
        a_staged = os.path.join(a.out, ".finalize-stage-alias_hit_summary.csv")
        with os.fdopen(_open_stage(a_staged, locked), "w", newline="", encoding="utf-8") as f:
            staged_all.append(a_staged)
            w = csv.writer(f)
            w.writerow(["ticker", "org_entry", "rows", "ticker_distinct_days"])
            for t, e, n, nd in db.execute(
                    "SELECT a.t, a.e, COUNT(*), k.nd FROM alias a "
                    "JOIN alias_ticker k ON k.t = a.t "
                    "GROUP BY a.t, a.e ORDER BY COUNT(*) DESC, a.t, a.e"):
                w.writerow([t, e, n, nd])
        _publish_staged(a.out, [(m_staged, wrote), (a_staged, "alias_hit_summary.csv")])
        staged_all.clear()  # published: renamed away, no longer ours to drop
        print(f"rows={n_rows} alias_rows={n_rows-eg_only} eg_domain_only={eg_only} "
              f"corrupt_lines_skipped={n_corrupt} -> {wrote} + alias_hit_summary.csv")
        mpath = os.path.join(a.out, "macro_matches.jsonl")
        if os.path.exists(mpath):
            db.execute("BEGIN")
            db.execute("CREATE TABLE mrows (rid TEXT NOT NULL, url TEXT NOT NULL, "
                       "date TEXT NOT NULL, payload TEXT NOT NULL, "
                       "PRIMARY KEY (rid, url)) WITHOUT ROWID")
            db.execute("CREATE TABLE mtheme (t TEXT NOT NULL, fam TEXT NOT NULL, "
                       "d TEXT NOT NULL)")
            n_mrows = m_corrupt = 0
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
            mcols = ["gkg_record_id", "date", "stream", "source", "url", "themes",
                     "families", "features", "geo", "geo_core", "tone", "positive", "negative", "word_count"]
            mwrote, mm_staged = _finalize_write_rows(db, "mrows", a.out, "macro_matches", mcols, lambda r: {
                "gkg_record_id": r["gkg_record_id"], "date": r["date"], "stream": r["stream"],
                "source": r["source"], "url": r["url"], "themes": ";".join(r["themes"]),
                "families": ";".join(r["families"]), "features": ";".join(r["features"]),
                "geo": ";".join(r["geo"]),
                "geo_core": (str(int(r["geo_core"])) if r.get("geo_core") is not None else ""),
                "tone": r["tone"], "positive": r["positive"], "negative": r["negative"],
                "word_count": r["word_count"],
            }, stale_ok=locked, track=staged_all)
            t_staged = os.path.join(a.out, ".finalize-stage-macro_theme_summary.csv")
            with os.fdopen(_open_stage(t_staged, locked), "w", newline="", encoding="utf-8") as f:
                staged_all.append(t_staged)
                w = csv.writer(f)
                w.writerow(["theme", "family", "rows", "distinct_days"])
                for t, fam, n, nd in db.execute(
                        "SELECT t, MIN(fam), COUNT(*), COUNT(DISTINCT d) FROM mtheme "
                        "GROUP BY t ORDER BY COUNT(*) DESC, t"):
                    w.writerow([t, fam, n, nd])
            _publish_staged(a.out, [(mm_staged, mwrote), (t_staged, "macro_theme_summary.csv")])
            staged_all.clear()
            print(f"macro_rows={n_mrows} corrupt_lines_skipped={m_corrupt} -> "
                  f"{mwrote} + macro_theme_summary.csv")
    finally:
        db.close()
        # leftovers only (published files were replaced away); also catches a
        # stage whose write failed mid-way. Only when we hold the finalize lock.
        # Each step is guarded so a failure in one never skips the next or
        # masks the error that got us here (INS-FIX-1049f F3).
        # Our own stages (created O_EXCL by this run and still unpublished)
        # are dropped even without the lock, so a failed unlocked run does
        # not block the next one (INS-FIX-1051 F7).
        _drop_staged(staged_all)
        if locked:  # without the lock a peer may own the rest of these paths
            try:
                names = os.listdir(a.out)
            except OSError:
                names = []
            _drop_staged([os.path.join(a.out, n) for n in names
                          if n.startswith(".finalize-stage-")])
            # .finalize-bak-* (and markers) are never swept: any that exist
            # may be the only copy of the previous generation (A1)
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
