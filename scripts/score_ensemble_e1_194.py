#!/usr/bin/env python3
"""E1 ensemble of challengers (INS-IMPROVE-194, design in docs/ensemble_of_challengers_193_design.md).
Stdlib only. Descriptive, counts first, no verdict word below the loop bar's 10 cluster minimum.

E1 = edge-wise equal-weight mean of lo and hi over four components, weight 1/4 each on every
horizon, nothing fitted:
  P  symmetric Parkinson-60, centre 0, half = half_park of the 185 file (k = frozen v2 k)
  A  asymmetric Parkinson-60, centre 0, edges -half_down / +half_up (184 file)
  H  hybrid: stored QRF q50 centre, half_park (185 file)
  S  shift + asymmetric: stored centre (QRF q50 + fixed range-location shift), half_down / half_up
     (188 file; 187 variant A is the same band)
Modes:
  score     cells 91-102 ONLY. Reads the committed per-row edges of the three score files above
            (no regeneration, no new QRF centre). E1, the four leave-one-out arms, each
            component and frozen v2 are scored on the same rows. 5000 reps, seed 20261125,
            cutoff-clustered bootstrap. The run itself is a follow-up, not part of the PR that adds this file.
  describe  cells 48-90, P and A ONLY (the QRF centres of H and S do not exist there): the arm is the
            mean of P and A, labelled PARTIAL. It is not the E1 ensemble.
  fit       refused: E2 is held, and a fit would be allowed on cells 1-47 only.
Refuses reps other than 5000, a seed other than 20261125, a score outside cells 91-102, a describe
outside 48-90 and any fit. A score-mode input whose sha256 is not the registered one for its
component in docs/ensemble_e1_194_input_registry.json is refused (1009c). A row is scored only when all four component files carry it and agree on
real, is_naive, is_v2 and the stored component Winkler score; every other row is listed.
Keep rule: benchmarks/loop_bar.py logic (see keep_rule). Fewer than 10 cutoff clusters on any
horizon gives COUNTS ONLY.
"""
import argparse
import hashlib
import errno
import json
import math
import re
import os
import stat
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
import score_asymmetric_band_91plus as AS  # noqa: E402

S, R, A, bs, ens_mod = AS.S, AS.R, AS.A, AS.bs, AS.ens_mod
HORIZONS, SEED, REPS = S.HORIZONS, S.SEED, S.REPS
SCORE_CELLS = (91, 102)
DESCRIBE_CELLS = (48, 90)
FIT_CELLS = (1, 47)
MIN_CLUSTERS = 10
COMPONENTS = ("P", "A", "H", "S")
DOCS = os.path.join(ROOT, "docs")
ASYM_JSON = os.path.join(DOCS, "asymmetric_band_91plus", "score_asym_91_102.json")
HYBRID_JSON = os.path.join(DOCS, "hybrid_qrf_parkinson_91plus", "score_hybrid_qrf_park_91_102.json")
SHIFT_JSON = os.path.join(DOCS, "shift_plus_asymmetric_91plus", "score_shift_asym_91_102.json")
REGISTRY_JSON = os.path.join(DOCS, "ensemble_e1_194_input_registry.json")
TOL = 1e-9
# 1009b F2: the committed rows carry no cell number, so the cell range cannot be read off a row. The check that
# can be made is on the date: the 91-102 rows are post-freeze, so a row whose as_of is not a valid date on or
# after the freeze day (benchmarks/score_shrinkage_challenger.py FREEZE) is not scored. Design choice, mine.
FIRST_SCORE_AS_OF = "2025-08-15"


def key(r):
    return (r["ticker"], str(r["as_of"])[:10], r["horizon"])


def read_input(path):
    """1009d F2: read an input file once. The bytes returned here are the bytes that are hashed,
    parsed and reported, so a path swapped between the registry check and the parse cannot be
    scored as a registered input (1009c hashed, 1009b F2 fingerprinted and the parse each
    re-opened the path: three reads of the same file)."""
    with open(path, "rb") as f:
        return f.read()


def read_input_ident(path):
    """1053 m2: like read_input, plus the (st_dev, st_ino) of the file actually read (fstat on the open
    descriptor, so it is the identity of the bytes returned). -> (bytes, (dev, ino))."""
    with open(path, "rb") as f:
        st = os.fstat(f.fileno())
        return f.read(), (st.st_dev, st.st_ino)


def identity_of(path, b):
    """1009b F2: identity of an input for the report: path as given, byte size, sha256 of the bytes."""
    return {"path": path, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()}


def rows_from_bytes(b):
    """-> (rows by key, the file's own top-level 'excluded' records). 1009a 1: the records are
    carried, not dropped; they are NOT scoring validation failures."""
    d = json.loads(b.decode("utf-8"))
    ex = d.get("excluded") if isinstance(d, dict) else None
    return {key(r): r for r in d["rows"]}, [str(x) for x in (ex if isinstance(ex, list) else [])]


def load_rows(path):
    """-> (rows by key, excluded records): one read of the path, parsed from those bytes."""
    return rows_from_bytes(read_input(path))


def _load_registry():
    """1009c (b): component role -> registered sha256, from the committed registry JSON. A missing
    or unreadable registry registers nothing, so score mode then refuses every input."""
    try:
        with open(REGISTRY_JSON, encoding="utf-8") as f:
            return {k: str(v["sha256"]) for k, v in json.load(f)["inputs"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


SCORE_INPUT_REGISTRY = _load_registry()


def refuse_unregistered_inputs(digests):
    """1009c (b): refuse a score-mode input whose sha256 is not the registered one for its component.
    The inputs were already fingerprinted in the report (1009b F2), which made a substitution
    auditable; this prevents it: a mutually consistent post-freeze replacement dataset is refused.
    1009d F2: `digests` maps role -> (path, sha256) for the bytes main() read once and will parse,
    so this check and the scored rows cannot come from different reads of the same path."""
    for role in ("asym", "hybrid", "shift"):
        path, digest = digests[role]
        registered = SCORE_INPUT_REGISTRY.get(role)
        if registered is None:
            return "refusing: no sha256 is registered for the %s input (registry %s)" % (role, REGISTRY_JSON)
        if digest != registered:
            return ("refusing: %s input %s sha256=%s is not the registered sha256=%s (registry %s)"
                    % (role, path, digest, registered, REGISTRY_JSON))
    return None


def merge_excluded(*lists):
    """The component files' 'excluded' records, deduplicated across the files (first-seen order)."""
    seen, out = set(), []
    for lst in lists:
        for x in lst:
            if x not in seen:
                seen.add(x)
                out.append(x)
    return out


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def component_edges(a_row, h_row, s_row):
    """{component: (lo, hi)} in pp from the committed per-row fields. A missing or null centre is
    an error (1009a 8): it is never defaulted to 0.0; an explicit 0.0 is a valid centre."""
    c_h = h_row.get("centre")
    if not _num(c_h):
        raise ValueError("H centre missing")
    if not _num(s_row.get("centre")):
        raise ValueError("S centre missing")
    return {"P": (-h_row["half_park"], h_row["half_park"]),
            "A": (-a_row["half_down"], a_row["half_up"]),
            "H": (c_h - h_row["half_park"], c_h + h_row["half_park"]),
            "S": (s_row["centre"] - s_row["half_down"], s_row["centre"] + s_row["half_up"])}


def mean_edges(edges, names):
    """Equal-weight edge-wise mean of lo and hi over `names`."""
    lo = sum(edges[n][0] for n in names) / len(names)
    hi = sum(edges[n][1] for n in names) / len(names)
    return lo, hi


def arm_pair(base, lo, hi):
    """A scored pair for one arm: the comparators' fields of `base`, the arm's own edges."""
    return {"ticker": base["ticker"], "as_of": base["as_of"], "horizon": base["horizon"],
            "real": base["real"], "is_naive": base["is_naive"], "is_v2": base["is_v2"],
            "in_v2": base["in_v2"], "lo": lo, "hi": hi,
            "is_ch": bs.winkler_is(base["real"], lo, hi), "in_ch": lo <= base["real"] <= hi}


def build_score_rows(a_rows, h_rows, s_rows):
    """-> (list of per-row dicts with edges and base fields, notes). Rows missing from a
    component file, or on which the files disagree, are listed and not scored."""
    keys = sorted(set(a_rows) | set(h_rows) | set(s_rows))
    out, notes = [], []
    for k in keys:
        tag = "%s %s %s" % k
        if not (k in a_rows and k in h_rows and k in s_rows):
            have = [n for n, d in (("A", a_rows), ("H/P", h_rows), ("S", s_rows)) if k in d]
            notes.append("not scored, missing from a component file (present in %s): %s" % (",".join(have), tag))
            continue
        ar, hr, sr = a_rows[k], h_rows[k], s_rows[k]
        if not (re.match(r"^\d{4}-\d{2}-\d{2}$", k[1]) and k[1] >= FIRST_SCORE_AS_OF):
            notes.append("not scored, as_of %s is not a valid date on or after %s (outside the 91-102 scoring rows): %s" % (
                k[1], FIRST_SCORE_AS_OF, tag))
            continue
        # 1009b F1: every edge field must be present and finite before component_edges reads it
        badf = [("%s.%s" % (n, f)) for n, r_, fs in (("A", ar, ("half_down", "half_up")), ("H", hr, ("half_park",)),
                                                      ("S", sr, ("half_down", "half_up")))
                for f in fs if not _num(r_.get(f))]
        if badf:
            notes.append("not scored, edge field missing, null or non-finite (%s): %s" % (", ".join(badf), tag))
            continue
        bad = [f for f in ("real", "is_naive", "is_v2")
               if not (abs(ar[f] - hr[f]) <= TOL and abs(ar[f] - sr[f]) <= TOL)]
        if bad:
            notes.append("not scored, component files disagree on %s: %s" % ("/".join(bad), tag))
            continue
        nocen = [n for n, r_ in (("H", hr), ("S", sr)) if not _num(r_.get("centre"))]
        if nocen:
            notes.append("not scored, %s centre missing or null: %s" % ("/".join(nocen), tag))
            continue
        edges = component_edges(ar, hr, sr)
        stored = {"A": ar.get("is_ch"), "H": hr.get("is_ch"), "S": sr.get("is_ch")}
        nostored = [n for n, v in stored.items() if not _num(v)]
        if nostored:
            notes.append("not scored, stored Winkler score missing or null for %s: %s" % ("/".join(nostored), tag))
            continue
        mism = [n for n, v in stored.items()
                if abs(bs.winkler_is(ar["real"], *edges[n]) - v) > 1e-6]
        if mism:
            notes.append("not scored, stored Winkler score differs from the edges for %s: %s" % ("/".join(mism), tag))
            continue
        out.append({"base": ar, "edges": edges})
    return out, notes


def arms_from_rows(rows, components=COMPONENTS):
    """{arm name: pairs}. Arms: E1, one leave-one-out arm per component (only with more than two
    components), each component. Frozen v2 is carried in every pair as the comparator."""
    arms = {"E1": []}
    for c in components:
        arms[c] = []
        if len(components) > 2:
            arms["E1-" + c] = []
    for r in rows:
        e = r["edges"]
        arms["E1"].append(arm_pair(r["base"], *mean_edges(e, components)))
        for c in components:
            arms[c].append(arm_pair(r["base"], *e[c]))
            if len(components) > 2:
                arms["E1-" + c].append(arm_pair(r["base"], *mean_edges(e, [x for x in components if x != c])))
    return arms


def component_mean_rs(arms, h, components=COMPONENTS):
    vals = [A.range_skill([p for p in arms[c] if p["horizon"] == h], "ch") for c in components]
    return None if any(v is None for v in vals) else sum(vals) / len(vals)


def keep_rule(res):
    """benchmarks/loop_bar.py logic on this scorer's result shape: every horizon needs at least
    MIN_CLUSTERS cutoff clusters, else COUNTS ONLY (no KEEP, no REJECT). With enough clusters:
    RangeSkill CI lower bound > 0 AND coverage CI overlaps [0.75, 0.85] (R.coverage_ci_ok) on
    every horizon."""
    short = [h for h in HORIZONS if res[h]["cutoffs"] < MIN_CLUSTERS]
    if short:
        return "COUNTS ONLY", ["%s has %d cutoff clusters, need %d" % (h, res[h]["cutoffs"], MIN_CLUSTERS)
                               for h in short]
    bad = []
    for h in HORIZONS:
        c = res[h]
        lo = c["rs_qrf_ci_cutoff"][0] if c["rs_qrf_ci_cutoff"] else None
        if lo is None or not lo > 0:
            bad.append("%s RangeSkill CI lower bound %s is not > 0" % (h, lo))
        if not R.coverage_ci_ok(c["cov_qrf_ci_cutoff"]):
            bad.append("%s coverage CI %s does not overlap [0.75, 0.85] within the width limit" % (h, c["cov_qrf_ci_cutoff"]))
    return ("REJECT" if bad else "KEEP"), bad


def f3(v):
    return "n/a" if v is None else "%.3f" % v


def report(arms, res, label, reps, seed, partial=False):
    for name in arms:
        r = res[name]
        print("ARM %s%s" % (name, " (PARTIAL: P and A only, not the E1 ensemble)" if partial and name == "E1" else ""))
        for h in HORIZONS:
            c = r[h]
            print("  %s: n=%d, %d cutoffs, %d tickers" % (h, c["n"], c["cutoffs"], c["tickers"]))
            print("    arm: coverage %s CI cutoff [%s, %s] RangeSkill %s CI cutoff [%s, %s]" % (
                f3(c["cov_qrf"]), f3(c["cov_qrf_ci_cutoff"][0]), f3(c["cov_qrf_ci_cutoff"][1]),
                f3(c["rs_qrf"]), f3(c["rs_qrf_ci_cutoff"][0]), f3(c["rs_qrf_ci_cutoff"][1])))
            print("    frozen v2: coverage %s RangeSkill %s" % (f3(c["cov_v2"]), f3(c["rs_v2"])))
            print("    arm minus v2 RangeSkill: %s CI cutoff [%s, %s]" % (
                f3(c["delta"]), f3(c["delta_ci_cutoff"][0]), f3(c["delta_ci_cutoff"][1])))


def run_arms(arms, reps, seed):
    return {name: S.evaluate(pairs, reps, seed) for name, pairs in arms.items()}


def json_target_refusal(a):
    """1009e: --json may not name any input or the registry. Compared by realpath so a symlink or a
    relative spelling of the same file is caught. Runs before anything is read or written."""
    if not a.json:
        return None
    protected = [REGISTRY_JSON, ASYM_JSON, HYBRID_JSON, SHIFT_JSON, a.asym_json, a.hybrid_json, a.shift_json]
    # 1053 F2: main resolves a.json once, before this check, and write_json_atomic writes that same path.
    target = a.json   # already the resolved path (main); not resolved again
    if any(os.path.realpath(p) == target for p in protected):
        return "refusing: --json would overwrite an input or the registry (%s)" % a.json
    # 1053 F1: describe reads capture contents, so a target equal to or beneath any capture root is refused too
    # (covers the root, digest/ensemble.json, manifest.json and realised.json under it).
    for c in (a.captures or []):
        root = os.path.realpath(c)
        if target == root or target.startswith(root.rstrip(os.sep) + os.sep):
            return "refusing: --json would land inside a capture root (%s)" % a.json
        # 1053g F1: a capture file may be a symlink to a file outside the root, and describe reads through it
        # (shutil.copy and plain open follow symlinks). Compare the target with each capture file's realpath.
        # 1009h F1: price.csv too - describe reads every selected capture's price.csv via plain open()
        # (benchmarks/replay_band_candidates.py price_reference), so a symlinked price.csv target is an input.
        for dp, _dn, fns in os.walk(root):
            if "realised.json" not in fns:
                continue
            # 1053h F1: also the capture CSVs describe reads: pandas-ta/talib indicators (read_ohlc) and
            # kronos forecast (score_capture), each opened through symlinks.
            for rel in ("realised.json", "manifest.json", "price.csv", os.path.join("digest", "ensemble.json"),
                        os.path.join("collected", "pandas-ta", "indicators.csv"),
                        os.path.join("collected", "talib", "indicators.csv"),
                        os.path.join("collected", "kronos", "forecast.csv")):
                if os.path.realpath(os.path.join(dp, rel)) == target:
                    return "refusing: --json would overwrite an input or the registry (%s)" % a.json
    return None


_ACL_XATTR = "system.posix_acl_access"
# errors that establish there is no access ACL, or that the filesystem has none (1053n G1)
_ACL_ABSENT = frozenset(getattr(errno, n) for n in ("ENODATA", "ENOTSUP", "EOPNOTSUPP") if hasattr(errno, n))


def _read_report_acl(dfd, base, st):
    """Open the existing report (no symlink following, relative to dfd), check it is still the file `st` was taken
    from, and return its access ACL bytes, or None when it has none or the filesystem has no ACLs. Any other
    failure raises."""
    try:
        rfd = os.open(base, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0), dir_fd=dfd)
    except OSError as e:
        raise OSError("cannot inspect the ACL of the existing report (%s); nothing published" % e)
    try:
        if not os.path.samestat(os.fstat(rfd), st):
            raise OSError("report file changed during the write; nothing published")
        try:
            return os.getxattr(rfd, _ACL_XATTR) or None
        except OSError as e:
            if e.errno in _ACL_ABSENT:
                return None
            raise
    finally:
        os.close(rfd)


def _preserve_access(fd, dfd, base, st):
    """Give the staged file (descriptor fd) the access of the report it replaces, as _preserve_access does on
    #1051: owner and group (`st` is the report's stat taken before the rewrite), its access ACL (copied when it
    has one, else any ACL inherited from a directory default is stripped), then its mode. Any step that cannot
    be applied when it would change who can read the report raises, so nothing is published."""
    acl = None   # 1101: bound on every path, including where os.getxattr is absent
    cur = os.fstat(fd)
    if (cur.st_uid, cur.st_gid) != (st.st_uid, st.st_gid):
        os.fchown(fd, st.st_uid, st.st_gid)
    if hasattr(os, "getxattr"):
        # An existing report whose ACL cannot be inspected must not be replaced: stripping and re-applying the
        # mode could change who can read it. Opening or identifying it failing aborts the publish.
        acl = _read_report_acl(dfd, base, st)
        if acl:
            os.setxattr(fd, _ACL_XATTR, acl)  # failure aborts the publish
        else:
            try:
                os.removexattr(fd, _ACL_XATTR)
            except OSError as e:
                # 1053n G1: only errors that establish "no ACL here" or "no ACL support" are ignored. Any other
                # failure could leave an inherited directory-default entry on the staged file, which the final
                # fchmod would then make effective, so it aborts the publish.
                if e.errno not in _ACL_ABSENT:
                    raise
    os.fchmod(fd, st.st_mode & 0o7777)  # last: chown/ACL writes can change the mode bits
    return acl


def canonical_json_path(raw):
    """1053 F1: validate the path as the user spelled it, then return its canonical destination, or
    (None, message). realpath alone strips a trailing separator, so `report.json/` would silently name the
    regular file report.json. Rejected: an empty path, a trailing separator, a leaf of . or .., and any
    intermediate component that is missing or does not resolve to a directory. The leaf itself may be absent."""
    seps = tuple(x for x in (os.sep, os.altsep) if x)
    if not raw or raw.endswith(seps):
        return None, "refusing: --json must name a file, not a directory path (%s)" % raw
    parent, leaf = os.path.split(raw)
    if leaf in ("", ".", ".."):
        return None, "refusing: --json must name a file, not a directory path (%s)" % raw
    try:
        rparent = os.path.realpath(parent or ".", strict=True)
    except (OSError, RuntimeError):
        return None, "refusing: --json has a missing or invalid directory component (%s)" % raw
    if not os.path.isdir(rparent):
        return None, "refusing: --json has a path component that is not a directory (%s)" % raw
    # the leaf may be a symlink (resolved, as before) or absent
    canon = os.path.realpath(os.path.join(rparent, leaf))
    # 1053 m1: a leaf that is a symlink may resolve into a directory that does not exist (dangling target with a
    # missing parent). The canonical destination's own parent must exist and be a directory.
    if not os.path.isdir(os.path.dirname(canon) or "."):
        return None, "refusing: --json resolves to a path whose directory is missing or not a directory (%s)" % raw
    try:
        st = os.lstat(canon)
    except FileNotFoundError:
        return canon, None
    except OSError:
        return None, "refusing: --json cannot be inspected (%s)" % raw
    if not stat.S_ISREG(st.st_mode):
        # 1053 F3: pipes, devices, sockets and directories are never replaced; refused before any work runs
        return None, "refusing: --json names an existing non-regular file (pipe, device or directory); only regular files and new paths are supported (%s)" % raw
    return canon, None


def write_json_atomic(path, obj, recheck=None):
    """1009e: serialise to a temp file in the target directory, then rename over the target, so a failed or
    interrupted write keeps the previous report and leaves no partial file.
    1053 F1-F4 (TOCTOU): every step runs against one directory descriptor opened here, never by pathname.
    The descriptor must name the same directory the path names right now (samestat), the temp file is created
    O_EXCL|O_NOFOLLOW under it, mode/ownership are applied to the still-open descriptor (fchmod/fchown), and
    immediately before the rename `recheck` (the registry/input refusal on a freshly re-resolved path) runs;
    a renamed ancestor therefore aborts the publish instead of redirecting it. The previous report's mode and
    ownership are copied onto the temp file; if they cannot be applied the publish FAILS (no report is replaced)."""
    dirpath, base = os.path.split(path)
    dirpath = dirpath or "."
    dfd = os.open(dirpath, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    tmp = None
    wfd = None
    try:
        if not os.path.samestat(os.fstat(dfd), os.stat(dirpath)):
            raise OSError("report directory changed during the write; nothing published")
        # 1053 F2/F3: atomic replacement is for absent destinations and regular files only. A named pipe,
        # device, socket, symlink or directory is refused before anything is staged or written, and is left intact.
        try:
            dst = os.stat(base, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            dst = None
        if dst is not None:
            if not stat.S_ISREG(dst.st_mode):
                raise OSError("refusing: --json names an existing non-regular file (pipe, device, symlink or "
                              "directory); only regular files and new paths are supported (%s)" % path)
            # write-access check with the filesystem enforcing permissions: a descriptor opened for writing,
            # no truncation (no O_TRUNC), no symlink following, relative to dfd. Failure aborts before publish.
            wfd = os.open(base, os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
                          dir_fd=dfd)
            wst = os.fstat(wfd)
            if not stat.S_ISREG(wst.st_mode) or not os.path.samestat(wst, dst):
                raise OSError("report file changed during the write; nothing published")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        for _ in range(100):
            name = ".report-%s.tmp" % os.urandom(6).hex()
            try:
                fd = os.open(name, flags, 0o600, dir_fd=dfd)
                tmp = name
                break
            except FileExistsError:
                continue
        else:
            raise OSError("could not create a staging file")
        saved_acl = None
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=1, allow_nan=False)
            fh.flush()
            if dst is not None:
                # held descriptors, not pathnames; a failure here aborts the publish
                saved_acl = _preserve_access(fh.fileno(), dfd, base, dst)
            else:
                # 1053 M1: a NEW report is 0644 (invariant 3), not the staging file's 0600. Explicit fchmod,
                # so the umask does not change it.
                os.fchmod(fh.fileno(), 0o644)
        if recheck is not None:
            msg = recheck(dfd)
            if msg:
                raise OSError(msg)
        # the destination must still be the file the write check ran against (or still absent)
        try:
            now = os.stat(base, dir_fd=dfd, follow_symlinks=False)
        except FileNotFoundError:
            now = None
        if (now is None) != (dst is None) or (now is not None and not os.path.samestat(now, dst)):
            raise OSError("report file changed during the write; nothing published")
        if dst is not None:
            # 1053n G2: samestat compares device+inode only. The staged file carries the access snapshotted before
            # staging, so the report's mode, owner, group and ACL must still equal that snapshot; a change made
            # meanwhile (e.g. 0640 -> 0600) aborts instead of being reverted by the publication.
            if (now.st_mode, now.st_uid, now.st_gid) != (dst.st_mode, dst.st_uid, dst.st_gid):
                raise OSError("report mode or ownership changed during the write; nothing published")
            if hasattr(os, "getxattr") and _read_report_acl(dfd, base, dst) != saved_acl:
                raise OSError("report ACL changed during the write; nothing published")
        os.rename(tmp, base, src_dir_fd=dfd, dst_dir_fd=dfd)
        tmp = None
    finally:
        if wfd is not None:
            os.close(wfd)
        if tmp is not None:
            try:
                os.unlink(tmp, dir_fd=dfd)
            except OSError:
                pass
        os.close(dfd)


def _publish_recheck(a, protected_ids=()):
    """Re-resolve and re-check the target right before publication (1053 F1/F2). 1053 m2: `protected_ids` are the
    (st_dev, st_ino) of each protected input file as read; a destination that is one of those files by identity
    (a hard link, which no realpath comparison catches) is refused before publication."""
    def check(dfd):
        if protected_ids:
            try:
                dst = os.stat(os.path.basename(a.json), dir_fd=dfd, follow_symlinks=False)
            except FileNotFoundError:
                dst = None
            if dst is not None and (dst.st_dev, dst.st_ino) in protected_ids:
                return "refusing: --json is the same file as an input or the registry (%s); nothing published" % a.json
        if os.path.realpath(a.json) != a.json:
            return "refusing: --json path changed during the write; nothing published"
        if not os.path.samestat(os.fstat(dfd), os.stat(os.path.dirname(a.json) or ".")):
            return "refusing: --json directory changed during the write; nothing published"
        return json_target_refusal(a)
    return check


def refuse_args(a):
    msg = json_target_refusal(a)
    if msg:
        return msg
    if a.mode == "fit":
        if not (FIT_CELLS[0] <= a.min_cell <= a.max_cell <= FIT_CELLS[1]):
            return "refusing: a fit covers cells %d-%d only" % FIT_CELLS
        return "refusing: E2 is held, there is no fit mode for E1 (nothing is fitted)"
    lo, hi = SCORE_CELLS if a.mode == "score" else DESCRIBE_CELLS
    if not (lo <= a.min_cell <= a.max_cell <= hi):
        return "refusing: %s covers cells %d-%d only" % (a.mode, lo, hi)
    if a.mode == "score" and (a.min_cell, a.max_cell) != SCORE_CELLS:
        # 1009a 3: score mode reads whole committed files; a narrower range would be a label only
        return "refusing: score covers cells %d-%d exactly, not %d-%d" % (SCORE_CELLS + (a.min_cell, a.max_cell))
    if a.reps != REPS or a.seed != SEED:
        return "refusing: --reps %d and --seed %d are registered" % (REPS, SEED)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=("score", "describe", "fit"))
    ap.add_argument("--captures", nargs="+", default=None, help="describe only")
    ap.add_argument("--asym-json", default=ASYM_JSON)
    ap.add_argument("--hybrid-json", default=HYBRID_JSON)
    ap.add_argument("--shift-json", default=SHIFT_JSON)
    ap.add_argument("--min-cell", type=int, default=None)
    ap.add_argument("--max-cell", type=int, default=None)
    ap.add_argument("--reps", type=int, default=REPS)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    default = {"score": SCORE_CELLS, "describe": DESCRIBE_CELLS, "fit": FIT_CELLS}[a.mode]
    a.min_cell = default[0] if a.min_cell is None else a.min_cell
    a.max_cell = default[1] if a.max_cell is None else a.max_cell
    if a.json is not None:
        # 1053 F1: validate the spelling first; 1053 F2: then resolve once, refusal and write share this path
        a.json, jmsg = canonical_json_path(a.json)
        if jmsg:
            print(jmsg)
            return 2
    msg = refuse_args(a)
    if msg:
        print(msg)
        return 2
    protected_ids = set()
    if a.mode == "score":
        # 1009d F2: one read per input. The sha256 refused by the registry check and printed in the
        # report is the sha256 of the bytes that are parsed, so the check cannot pass on bytes other
        # than the ones scored.
        # 1053 m2: the identity of each protected file is taken as it is read (the registry by stat just before
        # it is consulted); write_json_atomic refuses a destination with the same identity.
        _read = [(role, path) + read_input_ident(path) for role, path in
                 (("asym", a.asym_json), ("hybrid", a.hybrid_json), ("shift", a.shift_json))]
        src = [(role, path, b) for role, path, b, _ident in _read]
        protected_ids = {ident for _r, _p, _b, ident in _read}
        try:
            _rs = os.stat(REGISTRY_JSON)
            protected_ids.add((_rs.st_dev, _rs.st_ino))
        except OSError:
            pass
        inputs = [identity_of(path, b) for _, path, b in src]
        msg = refuse_unregistered_inputs({role: (path, i["sha256"])
                                         for (role, path, _), i in zip(src, inputs)})
        if msg:
            print(msg)
            return 2
        (ra_, ea_), (rh_, eh_), (rs_, es_) = [rows_from_bytes(b) for _, _, b in src]
        rows, notes = build_score_rows(ra_, rh_, rs_)
        upstream = merge_excluded(ea_, eh_, es_)
        repairs = []
        comps, partial = COMPONENTS, False
    else:
        if not a.captures:
            print("refusing: describe needs --captures")
            return 2
        rejects = []
        caps = [c for c in A.find_captures(a.captures, a.min_cell, a.max_cell, rejects=rejects)
                if A.cell_number(c) is not None and a.min_cell <= A.cell_number(c) <= a.max_cell]
        rows, notes, repairs = build_partial_rows(caps)
        notes = notes + ["excluded: %s" % x for x in rejects]   # 1009a 4a, separate from the cell filter
        upstream = []
        inputs = []
        comps, partial = ("P", "A"), True
    arms = arms_from_rows(rows, comps)
    print("COUNTS (printed before any statistic), %s cells %d-%d%s" % (
        a.mode, a.min_cell, a.max_cell, ", PARTIAL describe: P and A only" if partial else ""))
    print("rows scored=%d, not scored=%d" % (len(rows), len(notes)))
    print("excluded upstream (listed by the component files, not scoring failures)=%d, repaired and still scored=%d" % (
        len(upstream), len(repairs)))
    for h in HORIZONS:
        hp = [r for r in arms["E1"] if r["horizon"] == h]
        print("%s: rows=%d cutoff clusters=%d tickers=%d (the loop bar needs %d clusters per horizon)" % (
            h, len(hp), len({p["as_of"] for p in hp}), len({p["ticker"] for p in hp}), MIN_CLUSTERS))
    print("INPUT FILES (score mode: the three committed component files)")
    for i_ in inputs:
        print("  %s bytes=%d sha256=%s" % (i_["path"], i_["bytes"], i_["sha256"]))
    print("NOT SCORED (every one listed, before any statistic)")
    print("\n".join(notes))
    print("EXCLUDED UPSTREAM (the component files' own records, every one listed)")
    print("\n".join(upstream))
    print("REPAIRED AND STILL SCORED (not exclusions)")
    print("\n".join(repairs))
    res = run_arms(arms, a.reps, a.seed)
    print("%s, %d reps seed %d, cutoff-clustered bootstrap, DESCRIPTIVE ONLY" % (
        "E1 equal-weight edge mean of P/A/H/S" if not partial else "PARTIAL mean of P and A", a.reps, a.seed))
    report(arms, res, a.mode, a.reps, a.seed, partial)
    gap = {}
    print("CONVEXITY GAP per horizon: RangeSkill(%s) minus mean RangeSkill of its components" % ("E1" if not partial else "P/A mean"))
    for h in HORIZONS:
        m = component_mean_rs(arms, h, comps)
        e = res["E1"][h]["rs_qrf"]
        gap[h] = None if m is None or e is None else e - m
        print("  %s: ensemble %s, component mean %s, gap %s" % (h, f3(e), f3(m), f3(gap[h])))
    verdict, reasons = keep_rule(res["E1"])
    if partial:
        print("LOOP BAR: COUNTS ONLY; partial describe is not scored against the bar")
    elif verdict == "COUNTS ONLY":
        print("LOOP BAR: COUNTS ONLY%s" % "".join("; " + r for r in reasons))
    else:
        print("LOOP BAR: %s%s" % (verdict, "".join("; " + r for r in reasons)))
    if a.json is not None:
        write_json_atomic(a.json, recheck=_publish_recheck(a, protected_ids), obj={"descriptive": True, "mode": a.mode, "partial": partial, "components": list(comps),
                       "inputs": inputs, "not_scored": notes, "excluded_upstream": upstream, "repaired_still_scored": repairs, "results": res, "convexity_gap": gap,
                       "loop_bar": [verdict if not partial else "COUNTS ONLY", reasons],
                       "rows": {n: p for n, p in arms.items()}})
    return 0


def build_partial_rows(caps):
    """48-90 describe: P and A edges from the capture's own bars (no QRF centre needed)."""
    rows, gaps, sig = AS.build(caps)
    want = {key(r) for r in rows}
    # 1009a 6: a realised-window repair (R.RebuildNote) keeps the capture scored; it is reported
    # apart from the genuine exclusions and is not counted as not scored.
    out = []
    repairs = [str(g) for g in gaps if isinstance(g, R.RebuildNote)]
    notes = ["excluded: %s" % g for g in gaps if not isinstance(g, R.RebuildNote)]
    pairs, dropped = AS.asym_pairs(rows, {(t, a, h) for t, a, h in want}, sig)
    notes += dropped
    by = {key(p): p for p in pairs}
    for r in rows:
        p = by.get(key(r))
        if p is None:
            continue
        s = sig[AS.row_key(r)]   # 1009a F7: sig is keyed by the capture identity (cell, cutoff, TICKER)
        k = ens_mod.V2_BAND_K[r["horizon"]]
        hp = R.half_pct(s[0], r["horizon"], k, r["mult"])
        out.append({"base": p, "edges": {"P": (-hp, hp), "A": (-p["half_down"], p["half_up"])}})
    return out, notes, repairs


if __name__ == "__main__":
    sys.exit(main())
