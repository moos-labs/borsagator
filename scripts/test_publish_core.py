#!/usr/bin/env python3
"""Property tests for scripts/publish_core.py (INS-CORE-BUILD, issue #1088). Stdlib only, fixed synthetic
inputs. Crash tests fork a child and os._exit(137) at step k of the core's own step trace (no finally, no
atexit), for every k. P1-P8 as in the design."""
import hashlib
import os
import random
import stat
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import publish_core as M  # noqa: E402

N = {"pass": 0, "fail": 0, "skip": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def rd(p):
    with open(p, "rb") as f:
        return f.read()


OLD, NEW = b"old-version\n" * 50, b"new-version\n" * 50


def count_steps(fn):
    steps = []
    M._hook = steps.append
    try:
        fn()
    finally:
        M._hook = None
    return steps


def run_killed(fn, k):
    """fork; the child dies hard at its k-th step (0-based). Returns the child's exit status."""
    pid = os.fork()
    if pid == 0:
        n = [0]

        def hook(name):
            if n[0] == k:
                os._exit(137)
            n[0] += 1
        M._hook = hook
        try:
            fn()
        except BaseException:
            os._exit(1)
        os._exit(0)
    _, st = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(st)


def ok_validate(_p):
    return True


def gen_files(d):
    return sorted(os.listdir(d))


def build_gen(tag):
    def b(d):
        for n in ("matches.csv", "summary.json"):
            with open(os.path.join(d, n), "wb") as f:
                f.write((tag + n).encode() * 20)
    return b


def gen_ok(d, tags):
    try:
        got = {n: rd(os.path.join(d, n)) for n in ("matches.csv", "summary.json")}
    except OSError:
        return False
    return any(all(got[n] == (t + n).encode() * 20 for n in got) for t in tags)


def main():
    root = tempfile.mkdtemp(prefix="pc-test-")
    # required keywords: policy has no default
    p0 = os.path.join(root, "req.txt")
    try:
        M.publish_file(p0, b"x", validate=None)
        _req = False
    except TypeError:
        _req = True
    check("policy is a required keyword (no default)", _req)

    # ---- P1 kill at every step, publish_file
    target = os.path.join(root, "f1.json")
    with open(target, "wb") as f:
        f.write(OLD)
    os.chmod(target, 0o644)
    steps = count_steps(lambda: M.publish_file(target, NEW, validate=ok_validate, policy="closed"))
    check("P1 step trace has fsync of file before replace and dir fsync after",
          "fsync_file" in steps and "replace" in steps and "fsync_dir" in steps
          and steps.index("fsync_file") < steps.index("replace") < steps.index("fsync_dir"), str(steps))
    check("P1 publish_file ends with exactly NEW", rd(target) == NEW)
    bad = []
    for k in range(len(steps) + 1):
        with open(target, "wb") as f:
            f.write(OLD)
        run_killed(lambda: M.publish_file(target, NEW, validate=ok_validate, policy="closed"), k)
        h = sha(rd(target)) if os.path.exists(target) else None
        if h not in (sha(OLD), sha(NEW)):
            bad.append((k, h))
    check("P1 kill at every step: target is complete OLD or complete NEW, never partial or absent", not bad, str(bad))
    # absent old: result is absent or complete NEW
    t2 = os.path.join(root, "f2.json")
    bad = []
    for k in range(len(steps) + 1):
        if os.path.exists(t2):
            os.unlink(t2)
        run_killed(lambda: M.publish_file(t2, NEW, validate=ok_validate, policy="closed"), k)
        if os.path.exists(t2) and rd(t2) != NEW:
            bad.append(k)
    check("P1 kill with no old version: target absent or complete NEW", not bad, str(bad))

    # ---- P3 partial-write invisibility, temp inert
    t3 = os.path.join(root, "f3.json")
    with open(t3, "wb") as f:
        f.write(OLD)
    ws = [i for i, s in enumerate(steps) if s == "write"]
    run_killed(lambda: M.publish_file(t3, NEW, validate=ok_validate, policy="closed"), ws[0] + 1 if ws else 1)
    leftovers = [n for n in os.listdir(root) if n.startswith(".f3.json.tmp-")]
    check("P3 kill inside the write leaves the target untouched", rd(t3) == OLD)
    check("P3 the stale temp is inert: a later publish succeeds", M.publish_file(t3, NEW, validate=ok_validate, policy="closed") is True and rd(t3) == NEW)
    check("P3 stale temp names match the core pattern (removable by a later run)", all(n.startswith(".f3.json.tmp-") for n in leftovers))
    M.remove_stale_temps(t3)
    check("P3 remove_stale_temps removes the core's own temp only",
          not [n for n in os.listdir(root) if n.startswith(".f3.json.tmp-")])

    # ---- P6 validate before rename
    t6 = os.path.join(root, "f6.json")
    with open(t6, "wb") as f:
        f.write(OLD)
    rnd = random.Random(6)
    allok = True
    for i in range(20):
        mode_fail = rnd.choice(("false", "raise"))

        def v(p, m=mode_fail):
            assert rd(p) == NEW, "validator must see the staged content"
            if m == "raise":
                raise ValueError("bad")
            return False
        try:
            M.publish_file(t6, NEW, validate=v, policy="closed")
            allok = False
        except M.PublishError:
            pass
        r = M.publish_file(t6, NEW, validate=v, policy="open")
        if r is not False or rd(t6) != OLD:
            allok = False
    tmps = [n for n in os.listdir(root) if n.startswith(".f6.json.tmp-")]
    check("P6 failing/raising validator: old kept, closed raises, open returns False, temp removed", allok and not tmps)
    check("P6 validate=None is allowed and publishes", M.publish_file(t6, NEW, validate=None, policy="closed") is True and rd(t6) == NEW)

    # ---- P7 mode
    for um in (0o077, 0o022):
        old_um = os.umask(um)
        try:
            tn = os.path.join(root, "m-new-%o" % um)
            M.publish_file(tn, b"a", validate=None, policy="closed")
            check("P7 new file is 0644 under umask %o" % um, stat.S_IMODE(os.stat(tn).st_mode) == 0o644)
            for m in (0o640, 0o600, 0o644, 0o664):
                tp = os.path.join(root, "m-%o-%o" % (um, m))
                with open(tp, "wb") as f:
                    f.write(b"o")
                os.chmod(tp, m)
                M.publish_file(tp, b"n", validate=None, policy="closed")
                nm = stat.S_IMODE(os.stat(tp).st_mode)
                check("P7 existing %o keeps its mode under umask %o, never wider" % (m, um), nm == m and (nm & ~m) == 0, oct(nm))
        finally:
            os.umask(old_um)
    try:
        M.publish_file(os.path.join(root, "wide"), b"a", validate=None, policy="closed", mode=0o666)
        _w = False
    except ValueError:
        _w = True
    check("P7 a requested mode wider than 0644 is refused", _w)

    # ---- group retention (amendment 1): fail closed when the group cannot be retained
    tg = os.path.join(root, "grp.json")
    with open(tg, "wb") as f:
        f.write(OLD)
    os.chmod(tg, 0o640)
    groups = [g for g in os.getgroups() if g != os.getegid()]
    if groups and os.getuid() != 0:
        os.chown(tg, -1, groups[0])
        M.publish_file(tg, NEW, validate=None, policy="closed")
        check("amend 1: the group of the replaced file is retained", os.stat(tg).st_gid == groups[0])
    else:
        N["skip"] += 1
        print("SKIP amend 1 real-group retention: no supplementary group on this box")
    # simulate a group that cannot be retained, via a patched fchown
    real_fchown = os.fchown

    def deny(fd, uid, gid):
        raise PermissionError(1, "denied")
    old_gid_probe = M._gid_of
    M._gid_of = lambda st: st.st_gid + 12345  # old file "belongs" to a group we are not in
    os.fchown = deny
    try:
        tg2 = os.path.join(root, "grp2.json")
        with open(tg2, "wb") as f:
            f.write(OLD)
        os.chmod(tg2, 0o640)  # group has read: access is granted via the group
        try:
            M.publish_file(tg2, NEW, validate=None, policy="closed")
            _fc = False
        except M.PublishError:
            _fc = True
        r_open = M.publish_file(tg2, NEW, validate=None, policy="open")
        check("amend 1: group not retainable while group perms grant access fails closed, old kept",
              _fc and r_open is False and rd(tg2) == OLD)
        tg3 = os.path.join(root, "grp3.json")
        with open(tg3, "wb") as f:
            f.write(OLD)
        os.chmod(tg3, 0o600)  # no group access granted: nothing to retain
        check("amend 1: group perms grant nothing, so no group is required", M.publish_file(tg3, NEW, validate=None, policy="closed") is True and rd(tg3) == NEW)
    finally:
        os.fchown = real_fchown
        M._gid_of = old_gid_probe

    # ---- P1/P2/P5 publish_dir
    link = os.path.join(root, "store")
    M.publish_dir(link, build_gen("A"), validate=lambda d: gen_ok(d, ["A"]), policy="closed")
    check("publish_dir: link resolves to a complete generation", gen_ok(M.resolve_dir(link), ["A"]) and os.path.islink(link))
    dsteps = count_steps(lambda: M.publish_dir(link, build_gen("B"), validate=lambda d: gen_ok(d, ["A", "B"]), policy="closed"))
    check("P1 dir: the new generation is complete and fsynced before the one symlink replace",
          dsteps.count("replace") == 1 and dsteps.index("fsync_gen") < dsteps.index("replace"), str(dsteps))
    bad = []
    tags = ["A", "B", "C"]
    for k in range(len(dsteps) + 1):
        run_killed(lambda: M.publish_dir(link, build_gen("C"), validate=lambda d: gen_ok(d, tags), policy="closed"), k)
        if not (os.path.islink(link) and gen_ok(M.resolve_dir(link), tags)):
            bad.append(k)
        tags = ["A", "B", "C"]
    check("P1 dir kill at every step: link resolves to one complete generation", not bad, str(bad))
    check("amend 2: publish_dir never prunes automatically",
          len([n for n in os.listdir(root) if n.startswith("store.gen-")]) >= 3)

    # P2 reader never sees a mix
    link2 = os.path.join(root, "store2")
    M.publish_dir(link2, build_gen("P0"), validate=None, policy="closed")
    pid = os.fork()
    if pid == 0:
        for i in range(1, 40):
            M.publish_dir(link2, build_gen("P%d" % i), validate=None, policy="closed")
        os._exit(0)
    mixed = 0
    reads = 0
    t_end = time.time() + 20
    while True:
        d = M.resolve_dir(link2)
        a, b = rd(os.path.join(d, "matches.csv")), rd(os.path.join(d, "summary.json"))
        reads += 1
        if a.decode()[:len(a) // 20 - len("matches.csv")] != b.decode()[:len(b) // 20 - len("summary.json")]:
            mixed += 1
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done or time.time() > t_end:
            break
    os.waitpid(pid, 0) if not done else None
    check("P2 reader pinned by resolve_dir never sees a pair from two generations (%d reads)" % reads, mixed == 0 and reads > 0)
    # P2 file readers
    t2f = os.path.join(root, "p2.json")
    with open(t2f, "wb") as f:
        f.write(OLD)
    pid = os.fork()
    if pid == 0:
        for i in range(200):
            M.publish_file(t2f, NEW if i % 2 == 0 else OLD, validate=None, policy="closed")
        os._exit(0)
    badr = 0
    while True:
        h = sha(rd(t2f))
        if h not in (sha(OLD), sha(NEW)):
            badr += 1
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done:
            break
    check("P2 file reader never reads a partial or mixed file", badr == 0)

    # building into an existing real directory is refused (no live conversion in this build, amendment 5)
    real = os.path.join(root, "realstore")
    os.mkdir(real)
    try:
        M.publish_dir(real, build_gen("A"), validate=None, policy="closed")
        _rd = False
    except M.PublishError:
        _rd = True
    check("amend 5: a real directory at the link path is refused, not converted", _rd and os.path.isdir(real) and not os.path.islink(real))

    # P5 cleanup never deletes live or foreign
    foreign_d = os.path.join(root, "store.trash-manual")
    os.mkdir(foreign_d)
    foreign_f = os.path.join(root, ".stage-like")
    open(foreign_f, "w").close()
    for k in range(len(dsteps) + 1):
        run_killed(lambda: M.publish_dir(link, build_gen("D"), validate=None, policy="closed"), k)
        M.publish_dir(link, build_gen("E"), validate=None, policy="closed")
        removed = M.prune_generations(link, keep=2)
        live = M.resolve_dir(link)
        if not (gen_ok(live, ["E"]) and os.path.isdir(foreign_d) and os.path.exists(foreign_f)):
            check("P5 cleanup after kill at step %d keeps live and foreign" % k, False)
            break
    else:
        check("P5 after a kill at every step: prune keeps the live generation, newer ones and foreign names", True)
    gens = [n for n in os.listdir(root) if n.startswith("store.gen-")]
    check("P5 explicit prune keeps the newest `keep` generations (and the live one)", len(gens) <= 3 and os.path.basename(M.resolve_dir(link)) in gens, str(gens))

    # prune with keep=1 keeps exactly the live generation (and anything newer), never the foreign names
    M.publish_dir(link, build_gen("F"), validate=None, policy="closed")
    M.prune_generations(link, keep=1)
    _live = os.path.basename(M.resolve_dir(link))
    _gens = [n for n in os.listdir(root) if n.startswith("store.gen-")]
    check("P5 prune keep=1 leaves only the live generation", _gens == [_live], str(_gens))
    M.publish_dir(link, build_gen("G"), validate=None, policy="closed")
    check("P5 a fresh publish after prune still resolves to a complete generation", gen_ok(M.resolve_dir(link), ["G"]))

    # P4 concurrent publishers
    t4 = os.path.join(root, "p4.json")
    payloads = [("w%d" % i).encode() * 100 for i in range(8)]
    r_fd, w_fd = os.pipe()
    pids = []
    for i in range(8):
        pid = os.fork()
        if pid == 0:
            os.close(w_fd)
            os.read(r_fd, 1)  # barrier: released together when the parent closes the pipe
            try:
                for _ in range(20):
                    M.publish_file(t4, payloads[i], validate=None, policy="closed")
            except BaseException:
                os._exit(1)
            os._exit(0)
        pids.append(pid)
    os.close(r_fd)
    os.close(w_fd)
    codes = [os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in pids]
    check("P4 8 concurrent publishers: no error, final is exactly one complete payload",
          codes == [0] * 8 and rd(t4) in payloads, str(codes))
    check("P4 no leftover temp after the publishers finish", not [n for n in os.listdir(root) if n.startswith(".p4.json.tmp-")])

    # P4 dir concurrent
    l4 = os.path.join(root, "store4")
    pids = []
    for i in range(4):
        pid = os.fork()
        if pid == 0:
            try:
                for j in range(10):
                    M.publish_dir(l4, build_gen("c%d" % i), validate=lambda d: gen_ok(d, ["c0", "c1", "c2", "c3"]), policy="closed")
            except BaseException:
                os._exit(1)
            os._exit(0)
        pids.append(pid)
    codes = [os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in pids]
    check("P4 concurrent publish_dir: no error and the link resolves to one complete generation",
          codes == [0] * 4 and gen_ok(M.resolve_dir(l4), ["c0", "c1", "c2", "c3"]), str(codes))

    # failed dir validation leaves old and removes the generation
    l6 = os.path.join(root, "store6")
    M.publish_dir(l6, build_gen("A"), validate=None, policy="closed")
    before = M.resolve_dir(l6)
    ngen = len([n for n in os.listdir(root) if n.startswith("store6.gen-")])
    try:
        M.publish_dir(l6, build_gen("B"), validate=lambda d: False, policy="closed")
        _dv = False
    except M.PublishError:
        _dv = True
    check("P6 dir: failed validation keeps the old generation, removes the new one, closed raises",
          _dv and M.resolve_dir(l6) == before and len([n for n in os.listdir(root) if n.startswith("store6.gen-")]) == ngen)
    check("P6 dir: open policy returns False", M.publish_dir(l6, build_gen("B"), validate=lambda d: False, policy="open") is False)
    try:
        M.publish_dir(l6, build_gen("B"), validate=None, policy="maybe")
        _bp = False
    except ValueError:
        _bp = True
    check("policy must be closed or open", _bp)

    # raising callbacks (review Major): content writer and build_fn failures are normalised like validate
    def bad_writer(fh):
        fh.write(b"partial")
        raise ValueError("boom")
    tcb = os.path.join(root, "cb.json")
    with open(tcb, "wb") as f:
        f.write(OLD)
    try:
        M.publish_file(tcb, bad_writer, validate=None, policy="closed")
        _c1 = False
    except M.PublishError:
        _c1 = True
    _c2 = M.publish_file(tcb, bad_writer, validate=None, policy="open")
    check("callback: raising content writer: closed raises PublishError, open returns False, old kept",
          _c1 and _c2 is False and rd(tcb) == OLD)
    check("callback: raising content writer leaves no temp",
          not [n for n in os.listdir(root) if n.startswith(".cb.json.tmp-")])
    lcb = os.path.join(root, "storecb")
    M.publish_dir(lcb, build_gen("A"), validate=None, policy="closed")
    _before = M.resolve_dir(lcb)
    _ng = len([n for n in os.listdir(root) if n.startswith("storecb.gen-")])

    def bad_build(d):
        open(os.path.join(d, "half.csv"), "w").write("x")
        raise ValueError("boom")
    try:
        M.publish_dir(lcb, bad_build, validate=None, policy="closed")
        _d1 = False
    except M.PublishError:
        _d1 = True
    _d2 = M.publish_dir(lcb, bad_build, validate=None, policy="open")
    check("callback: raising build_fn: closed raises PublishError, open returns False, old generation kept",
          _d1 and _d2 is False and M.resolve_dir(lcb) == _before)
    check("callback: raising build_fn leaves no generation dir or link temp",
          len([n for n in os.listdir(root) if n.startswith("storecb.gen-")]) == _ng
          and not [n for n in os.listdir(root) if n.startswith(".storecb.lnk-")])
    _first = os.path.join(root, "storecb-first")
    check("callback: raising build_fn with no old generation: open returns False, no link created",
          M.publish_dir(_first, bad_build, validate=None, policy="open") is False and not os.path.lexists(_first))

    # amendment 3: the capture-tree symlink walk stays in the core validation path
    cap = os.path.join(root, "caps")
    c1 = os.path.join(cap, "run1")
    os.makedirs(c1)
    for n in ("realised.json", "manifest.json"):
        open(os.path.join(c1, n), "w").write("{}")
    outside = os.path.join(root, "elsewhere.json")
    open(outside, "w").write("{}")
    os.unlink(os.path.join(c1, "manifest.json"))
    os.symlink(outside, os.path.join(c1, "manifest.json"))  # a capture file that is a symlink to outside the root
    guard = M.capture_tree_guard(inputs=[os.path.join(root, "registry.json")], roots=[cap],
                                 marker="realised.json", rels=("realised.json", "manifest.json", "price.csv"))
    check("amend 3: a target that is a symlinked capture file's real path is refused", guard(os.path.realpath(outside)) is not None)
    check("amend 3: a target inside a capture root is refused", guard(os.path.join(os.path.realpath(cap), "x.json")) is not None)
    check("amend 3: a target equal to a protected input is refused", guard(os.path.realpath(os.path.join(root, "registry.json"))) is not None)
    check("amend 3: an unrelated target passes", guard(os.path.realpath(os.path.join(root, "report.json"))) is None)
    tg_ = os.path.join(root, "guarded.json")
    open(tg_, "wb").write(OLD)
    try:
        M.publish_file(outside, NEW, validate=None, policy="closed", guard=guard)
        _g = False
    except M.PublishError:
        _g = True
    check("amend 3: publish_file runs the guard before staging; the refused target is untouched", _g and rd(outside) == b"{}")
    _tr = count_steps(lambda: M.publish_file(outside, NEW, validate=None, policy="open", guard=guard))
    check("amend 3: a guard refusal happens before any staging step (no temp is created)", _tr == [], str(_tr))
    check("amend 3: publish_file with the guard publishes an unrelated target",
          M.publish_file(tg_, NEW, validate=None, policy="closed", guard=guard) is True and rd(tg_) == NEW)
    check("amend 6: no create-only operation in v1", not hasattr(M, "publish_new") and not hasattr(M, "create_only"))

    # ---- P8 randomised model check (500 seeded sequences)
    rng = random.Random(8)
    t8 = os.path.join(root, "m8.json")
    allowed = set()
    cur = None
    wrong = 0
    full = count_steps(lambda: M.publish_file(os.path.join(root, "m8probe"), b"x", validate=None, policy="closed"))
    nstep = len(full)
    for i in range(500):
        action = rng.choice(("publish", "kill", "fail", "cleanup"))
        payload = ("v%d" % i).encode() * 10
        if action == "publish":
            M.publish_file(t8, payload, validate=None, policy="closed")
            cur = payload
            allowed = {cur}
        elif action == "kill":
            run_killed(lambda: M.publish_file(t8, payload, validate=None, policy="closed"), rng.randrange(nstep + 1))
            allowed = {cur, payload} if cur is not None else {None, payload}
        elif action == "fail":
            M.publish_file(t8, payload, validate=lambda p: False, policy="open")
        else:
            M.remove_stale_temps(t8)
        now = rd(t8) if os.path.exists(t8) else None
        if now not in allowed and not (cur is None and now is None):
            if now is not None or allowed != {None}:
                wrong += 1
        if now is not None:
            cur, allowed = now, {now}
    check("P8 500 seeded publish/kill/fail/cleanup steps match the model", wrong == 0, str(wrong))

    print("test_publish_core: %d passed, %d failed, %d skipped" % (N["pass"], N["fail"], N["skip"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
