#!/usr/bin/env python3
"""Shared atomic publish core (INS-CORE-BUILD, issue #1088). Stdlib only.

publish_file(path, content, *, validate, policy, mode=None, guard=None)
    temp in the same directory (O_EXCL, random name) -> write -> validate(tmp) -> fsync file -> ONE os.replace
    -> fsync directory.
publish_dir(link_path, build_fn, *, validate, policy)
    builds <link>.gen-<ts>-<rand>/, validate(dir), fsync, then ONE os.replace of a symlink onto link_path.
    Pair outputs publish as one generation. Generations are never pruned automatically.
resolve_dir(link_path)
    a reader calls this ONCE and opens everything below the returned path (pinned to one generation).
prune_generations(link_path, keep)   explicit, manual; never called by publish_dir.
remove_stale_temps(path)             removes only this core's own stale temp names for that target.
capture_tree_guard(...)              the #1053 target refusal, including the capture-tree symlink walk.

policy is required, no default: "closed" raises PublishError and keeps the old state; "open" logs to stderr and
returns False (never raises PublishError). Either way a failed publish leaves the old version and no partial file.
Mode: a replaced file keeps its permission bits, a new file is 0644, never wider. Group: the group of the replaced
file is retained; if it cannot be retained while the group's permission bits grant access, the publish fails closed
(aborts, old kept). Owner and ACL are not preserved. No create-only operation, no multi-file transaction in v1.
"""
import errno
import os
import re
import shutil
import stat
import sys
import time

_hook = None  # tests only: called with the step name before each filesystem step
NEW_MODE = 0o644
_POLICIES = ("closed", "open")


class PublishError(Exception):
    pass


def _step(name):
    if _hook is not None:
        _hook(name)


def _gid_of(st):
    return st.st_gid


def _rand():
    return os.urandom(6).hex()


def _check_policy(policy):
    if policy not in _POLICIES:
        raise ValueError("policy must be 'closed' or 'open', got %r" % (policy,))


def _fail(policy, msg, exc=None):
    if policy == "closed":
        raise PublishError(msg) from exc
    print("publish_core: %s" % msg, file=sys.stderr)
    return False


def _fsync_dir(dirpath):
    fd = os.open(dirpath, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _retain_group(fd_or_path, old_st, is_fd):
    """Retain the old group. Fail closed (PublishError) when it cannot be retained while group bits grant access."""
    gid = _gid_of(old_st)
    try:
        cur = os.fstat(fd_or_path).st_gid if is_fd else os.lstat(fd_or_path).st_gid
        if cur == gid:
            return
        _step("fchown")
        if is_fd:
            os.fchown(fd_or_path, -1, gid)
        else:
            os.lchown(fd_or_path, -1, gid)
    except OSError as e:
        if stat.S_IMODE(old_st.st_mode) & 0o070:
            raise PublishError("cannot retain group %d while its permissions grant access (%s); "
                               "nothing published" % (gid, e)) from e


def _own_temp_re(base):
    return re.compile(r"^\.%s\.tmp-[0-9a-f]{12}$" % re.escape(base))


def remove_stale_temps(path):
    """Remove stale temp files this core made for `path` (pattern .<name>.tmp-<12 hex>); nothing else."""
    d, base = os.path.split(os.path.abspath(path))
    rx = _own_temp_re(base)
    n = 0
    for name in os.listdir(d):
        if rx.match(name):
            try:
                os.unlink(os.path.join(d, name))
                n += 1
            except OSError:
                pass
    return n


def capture_tree_guard(inputs=(), roots=(), marker=None, rels=()):
    """Return guard(target_realpath) -> refusal message or None. Refuses a target that equals an input (by
    realpath), equals or lies beneath a capture root, or equals the realpath of any `rels` file under a
    directory holding `marker` in a capture root (a capture file may be a symlink to a file outside the root,
    and readers open through symlinks). This is the #1053 json_target_refusal walk, kept in the core."""
    inputs = [os.path.realpath(p) for p in inputs if p]
    roots = [os.path.realpath(r) for r in roots if r]

    def guard(target):
        target = os.path.realpath(target)
        if any(target == p for p in inputs):
            return "refusing: target would overwrite an input (%s)" % target
        for root in roots:
            if target == root or target.startswith(root.rstrip(os.sep) + os.sep):
                return "refusing: target would land inside a capture root (%s)" % target
            for dp, _dn, fns in os.walk(root):
                if marker is not None and marker not in fns:
                    continue
                for rel in rels:
                    if os.path.realpath(os.path.join(dp, rel)) == target:
                        return "refusing: target would overwrite a capture input (%s)" % target
        return None
    return guard


def _run_guard(guard, path):
    if guard is None:
        return
    msg = guard(os.path.realpath(path))
    if msg:
        raise PublishError(msg)


def publish_file(path, content, *, validate, policy, mode=None, guard=None):
    """Atomically publish `content` (bytes, str, or a callable taking a binary file object) at `path`.
    Returns True, or False under policy="open" after a logged failure; policy="closed" raises PublishError."""
    _check_policy(policy)
    if mode is not None and (mode & ~NEW_MODE):
        raise ValueError("mode %o is wider than %o" % (mode, NEW_MODE))
    path = os.path.abspath(path)
    d, base = os.path.split(path)
    tmp = None
    try:
        _run_guard(guard, path)
        try:
            old = os.lstat(path)
        except FileNotFoundError:
            old = None
        if old is not None and not stat.S_ISREG(old.st_mode):
            raise PublishError("refusing: %s exists and is not a regular file" % path)
        want = stat.S_IMODE(old.st_mode) if old is not None else (NEW_MODE if mode is None else mode)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        for _ in range(100):
            cand = os.path.join(d, ".%s.tmp-%s" % (base, _rand()))
            try:
                _step("open")
                fd = os.open(cand, flags, 0o600)
                tmp = cand
                break
            except FileExistsError:
                continue
        else:
            raise PublishError("could not create a staging file in %s" % d)
        with os.fdopen(fd, "wb") as fh:
            _step("write")
            if callable(content):
                try:
                    content(fh)
                except Exception as e:  # a raising writer is a failed publish, like a raising validator
                    raise PublishError("content writer raised %s: %s" % (type(e).__name__, e)) from e
            else:
                fh.write(content.encode("utf-8") if isinstance(content, str) else content)
            fh.flush()
            _step("fchmod")
            os.fchmod(fh.fileno(), want)
            if old is not None:
                _retain_group(fh.fileno(), old, True)
            _step("fsync_file")
            os.fsync(fh.fileno())
        if validate is not None:
            _step("validate")
            try:
                ok = validate(tmp)
            except Exception as e:  # a validator that raises is a failed validation
                raise PublishError("validation raised %s: %s" % (type(e).__name__, e)) from e
            if ok is False:
                raise PublishError("validation failed; old version kept")
        _run_guard(guard, path)  # recheck right before the rename
        _step("replace")
        os.replace(tmp, path)
        tmp = None
        _step("fsync_dir")
        _fsync_dir(d)
        return True
    except PublishError as e:
        return _fail(policy, str(e), e)
    except OSError as e:
        return _fail(policy, "publish of %s failed: %s" % (path, e), e)
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


_GEN_RE = r"^%s\.gen-[0-9]{19}-[0-9a-f]{12}$"


def _gen_dirs(link_path):
    d, base = os.path.split(os.path.abspath(link_path))
    rx = re.compile(_GEN_RE % re.escape(base))
    return d, sorted(n for n in os.listdir(d) if rx.match(n))


def resolve_dir(link_path):
    """Resolve the published directory ONCE; open everything beneath the returned path."""
    real = os.path.realpath(link_path)
    if not os.path.isdir(real):
        raise PublishError("%s does not resolve to a directory" % link_path)
    return real


def _fsync_tree(root):
    for dp, dn, fns in os.walk(root):
        for n in fns:
            p = os.path.join(dp, n)
            if os.path.islink(p):
                continue
            fd = os.open(p, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        _fsync_dir(dp)


def publish_dir(link_path, build_fn, *, validate, policy):
    """Build a new generation directory, validate it, then switch `link_path` (a symlink) to it with one
    os.replace. Readers that called resolve_dir keep reading the generation they resolved. Returns True/False
    like publish_file. A real directory at link_path is refused (no live conversion in this build)."""
    _check_policy(policy)
    link_path = os.path.abspath(link_path)
    d, base = os.path.split(link_path)
    gen = None
    lnk = None
    try:
        try:
            cur = os.lstat(link_path)
        except FileNotFoundError:
            cur = None
        if cur is not None and not stat.S_ISLNK(cur.st_mode):
            raise PublishError("refusing: %s exists and is not a symlink; this build does not convert it" % link_path)
        old_gen = os.path.realpath(link_path) if cur is not None else None
        name = "%s.gen-%s-%s" % (base, "%019d" % time.time_ns(), _rand())
        gen = os.path.join(d, name)
        _step("mkdir")
        os.mkdir(gen, 0o755)
        _step("build")
        try:
            build_fn(gen)
        except Exception as e:  # a raising builder is a failed publish, like a raising validator
            raise PublishError("build_fn raised %s: %s" % (type(e).__name__, e)) from e
        if old_gen is not None and os.path.isdir(old_gen):
            old_st = os.stat(old_gen)
            _retain_group(gen, old_st, False)
            for dp, dn, fns in os.walk(gen):
                for n in dn + fns:
                    _retain_group(os.path.join(dp, n), old_st, False)
        _step("fsync_gen")
        _fsync_tree(gen)
        if validate is not None:
            _step("validate")
            try:
                ok = validate(gen)
            except Exception as e:
                raise PublishError("validation raised %s: %s" % (type(e).__name__, e)) from e
            if ok is False:
                raise PublishError("validation failed; old generation kept")
        lnk = os.path.join(d, ".%s.lnk-%s" % (base, _rand()))
        _step("symlink")
        os.symlink(name, lnk)
        _step("replace")
        os.replace(lnk, link_path)
        lnk = None
        gen = None
        _step("fsync_dir")
        _fsync_dir(d)
        return True
    except PublishError as e:
        return _fail(policy, str(e), e)
    except OSError as e:
        return _fail(policy, "publish of %s failed: %s" % (link_path, e), e)
    finally:
        if lnk is not None:
            try:
                os.unlink(lnk)
            except OSError:
                pass
        if gen is not None:
            shutil.rmtree(gen, ignore_errors=True)


def prune_generations(link_path, keep):
    """Manual, explicit cleanup. Removes only this core's own generation directories (pattern
    <name>.gen-<ts>-<rand>) older than the live one and beyond the newest `keep`. Never removes the live
    generation or anything newer than it, and never touches other names. Returns the removed names."""
    if keep < 1:
        raise ValueError("keep must be at least 1")
    d, names = _gen_dirs(link_path)
    try:
        live = os.path.basename(os.path.realpath(link_path))
    except OSError:
        return []
    if live not in names:
        return []
    older = [n for n in names if n < live]
    newer_or_live = [n for n in names if n >= live]
    drop = older[:max(0, len(older) - max(0, keep - 1))] if keep - 1 < len(older) else []
    removed = []
    for n in drop:
        shutil.rmtree(os.path.join(d, n), ignore_errors=True)
        removed.append(n)
    assert live in newer_or_live
    return removed
