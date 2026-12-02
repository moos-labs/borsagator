#!/usr/bin/env python3
"""Tests for gdelt-fetch job type."""
import inspect
import json
import os
import re
import shlex
import sys
import tempfile
import time
from pathlib import Path


def _git_isolated(fn):
    """959az2 F5: a test that runs git is wrapped in _isolated_git_env, so it is isolated when it is
    called directly as well as under main()."""
    import functools
    @functools.wraps(fn)
    def w(*a, **k):
        with _isolated_git_env():
            return fn(*a, **k)
    return w


sys.path.insert(0, str(Path(__file__).resolve().parent))
import _test_tmp
_TMP = _test_tmp.mkdtemp(prefix="gator-gdelt-test-")

_HERE = Path(os.path.abspath(__file__)).parent
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_REPO / "scripts"))

# 959ak-b ak-1: load an ISOLATED worker module bound to the temporary root. A
# plain `import worker` returns an already-imported module (another test in the
# same process) whose ROOT/CODE were fixed from the old GATOR_ROOT, and this file
# would then write fixtures under that module's code dir and _ensure_remote()
# could delete its ROOT/archive-push. Nothing is written until the paths are
# confirmed inside the test temp dir.
import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("worker_gdelt_fetch_isolated", str(_HERE / "worker.py"))
worker = _ilu.module_from_spec(_spec)
sys.modules["worker_gdelt_fetch_isolated"] = worker
# 959an-2: GATOR_ROOT is set only while the isolated module binds ROOT/BUS/OUT, and is
# restored afterwards (also when the import fails), so a worker imported later by another
# test in the same process does not bind this suite's temporary directory.
_prev_root = os.environ.get("GATOR_ROOT")
os.environ["GATOR_ROOT"] = str(_TMP)
try:
    _spec.loader.exec_module(worker)
finally:
    if _prev_root is None:
        os.environ.pop("GATOR_ROOT", None)
    else:
        os.environ["GATOR_ROOT"] = _prev_root
_tmp_real = os.path.realpath(str(_TMP))
for _p in (worker.ROOT, worker.CODE, worker.OUT, worker.JOB_STATE):
    if os.path.commonpath([os.path.realpath(str(_p)), _tmp_real]) != _tmp_real:
        raise SystemExit("refusing to run: worker path %s is outside the test temp dir %s" % (_p, _tmp_real))
# Minimal release checkout: scripts + evaluation CSVs
_code = worker.CODE
(_code / "scripts").mkdir(parents=True, exist_ok=True)
(_code / "evaluation").mkdir(parents=True, exist_ok=True)
import shutil as _sh
_sh.copyfile(_REPO / "scripts" / "gdelt_gkg_filter.py", _code / "scripts" / "gdelt_gkg_filter.py")
_sh.copyfile(_REPO / "scripts" / "publish_core.py", _code / "scripts" / "publish_core.py")   # main INS-FIX-1049: the filter imports it
for f in ("gdelt_alias_table.csv","gdelt_macro_themes.csv"):
    _sh.copyfile(_REPO / "evaluation" / f, _code / "evaluation" / f)

(_code / "registry").mkdir(parents=True, exist_ok=True)
_sh.copyfile(_REPO / "registry" / "tools.json", _code / "registry" / "tools.json")

PASSED = 0
def _stream_body(req, body):
    """959p F4: the translation listing carries translation-stream entries."""
    if "translation" in getattr(req, "full_url", "") and isinstance(body, bytes):
        return body.replace(b".gkg.csv.zip", b".translation.gkg.csv.zip")
    return body


def check(name, cond, detail=""):
    global PASSED
    assert cond, "%s %s" % (name, detail)
    PASSED += 1
    print("pass: %s" % name)

def test_parse_ok():
    plan = worker.parse_gdelt_fetch_job(
        "gdelt-fetch --start 20240501000000 --end 20240531235959")
    check("parse: full live job", plan is not None and plan["start"]=="20240501000000"
          and plan["end"]=="20240531235959" and plan["mode"]=="live"
          and plan["workers"]==6 and plan["budget_seconds"]==0)

def test_parse_fixtures():
    plan = worker.parse_gdelt_fetch_job(
        "gdelt-fetch --start 20240501000000 --end 20240531235959 --mode fixtures")
    check("parse: fixtures mode", plan is not None and plan["mode"]=="fixtures")

def test_parse_rejects_non_ascii_digits():
    arabic = "\u0662\u0660\u0662\u0664\u0660\u0665\u0660\u0661\u0660\u0660\u0660\u0660\u0660\u0660"
    check("parse: 14 non-ASCII digits are digits for str.isdigit (premise)", arabic.isdigit() and len(arabic) == 14)
    check("parse: non-ASCII --start rejected", worker.parse_gdelt_fetch_job("gdelt-fetch --start %s --end 20240531235959" % arabic) is None)
    # 959aq-6: ONLY the last digit of --start is non-ASCII and the end is a later day, so the
    # ordering check passes and only the ASCII-digit check can refuse it.
    last_only = "2024050100000" + "\u0660"
    check("959aq-6: a start whose last digit is non-ASCII (ordering fine) is rejected",
          len(last_only) == 14 and last_only.isdigit() and last_only < "20240531235959"
          and worker.parse_gdelt_fetch_job("gdelt-fetch --start %s --end 20240531235959" % last_only) is None)
    check("parse: non-ASCII --end rejected", worker.parse_gdelt_fetch_job("gdelt-fetch --start 20240501000000 --end %s" % arabic) is None)
    check("parse: ASCII still accepted", worker.parse_gdelt_fetch_job("gdelt-fetch --start 20240501000000 --end 20240531235959") is not None)

def test_filter_launch_env_is_denylist_filtered():
    _fixtures_env()
    job = {"id": "env-1", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    orig = worker.sh_group
    seen = {}
    def fake(cmd, cwd=None, env=None, timeout=3600):
        seen["env"] = env
        return _Res(0, "chunk done\n")
    # The archive lookup runs before the filter: create the local bare
    # remote (and its checkout) FIRST, so this test passes when run alone
    # instead of trying to clone the sentinel host and stopping with
    # archive-check-failed before `fake` is called.
    _ensure_remote()
    prev_url = os.environ.get("GATOR_BUS_URL")
    os.environ["GATOR_BUS_URL"] = "https://example.invalid/bus"
    worker.sh_group = fake
    try:
        wd = worker.OUT / "t959-env"; wd.mkdir(parents=True, exist_ok=True)
        worker.run_gdelt_fetch(job, wd)
    finally:
        worker.sh_group = orig
        if prev_url is None:
            os.environ.pop("GATOR_BUS_URL", None)
        else:
            os.environ["GATOR_BUS_URL"] = prev_url
    e = seen.get("env")
    check("filter launch passes an explicit env", isinstance(e, dict) and "PATH" in e)
    check("filter launch env carries no denied key", e is not None and not (set(e) & worker.ENV_DENY_FOR_TOOLS))
    check("GATOR_BUS_URL is among the denied keys (premise)", "GATOR_BUS_URL" in worker.ENV_DENY_FOR_TOOLS)

def _wprog(jid, until):
    pth = worker._gdelt_progress_path(jid)
    pth.parent.mkdir(parents=True, exist_ok=True)
    pth.write_text(json.dumps({"total": 1, "stalls": 0, "deferred_until": until}, allow_nan=True))

def test_deferred_unparseable_deadline():
    jid = "defer-bad"
    for bad in ("soon", [1], {"a": 1}, None, "", float("nan")):
        _wprog(jid, bad)
        check("deferred_until=%r does not raise and means not deferred" % (bad,), worker._gdelt_deferred(jid) is False)
    _wprog(jid, time.time() + 1000)
    check("a valid future deadline still defers", worker._gdelt_deferred(jid) is True)

def _rel(d):
    return "worker-runs/%s/%s" % (d.parent.name, d.name)

def _local_state(wd, text, binding=None, matches=True, config=True):
    st = wd / "gdelt-state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "done.txt").write_text(text)
    if matches:
        # 959af-7: a usable local checkpoint is the done marker AND a matches
        # file (zero bytes is valid), so the fixture now carries both.
        (wd / "gdelt-out").mkdir(parents=True, exist_ok=True)
        (wd / "gdelt-out" / "matches.jsonl").touch()
    if config:
        # 959ai-5/9: the channel config is part of a usable local checkpoint (the
        # fast path requires it), so the fixture carries a compatible one.
        (st / "config.json").write_text(json.dumps({
            "aliases_sha256": worker._gdelt_input_digests()["config.json"][1],
            "start": "20240501000000", "end": "20240501000000",
            "out": str(wd / "gdelt-out")}))
    if binding is not None:
        (st / worker.GDELT_BINDING).write_text(json.dumps({"run": binding}))

@_git_isolated
def test_restore_checks_recorded_mode():
    _fixtures_env()
    live = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode live"
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    _make_archive_run("2026-11-27", "100000", "x", "mode-pred", "FIXTURE-STATE\n", mode="fixtures")
    called = []
    _http, _restore = _block_urlopen()
    try:
        res, seen = _run_capture({"id": "mode-succ", "job": live + " --resume-from mode-pred"}, worker.OUT / "t959-mode1",
                                 lambda c: called.append(c) or _Res())
    finally:
        _restore()
    check("959ap-2: the live mode-mismatch case made no HTTP request", _http == [], str(_http))
    check("live job with a fixtures predecessor: named outcome, nothing restored, no filter run",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and not called and not (worker.OUT / "t959-mode1" / "gdelt-state" / "done.txt").exists())
    check("mismatch is written to the run log", "resume-mode-mismatch" in (worker.OUT / "t959-mode1" / "gdelt" / "gdelt-fetch.log").read_text())
    res, seen = _run_capture({"id": "mode-succ2", "job": fix + " --resume-from mode-pred"}, worker.OUT / "t959-mode2", lambda c: _Res())
    check("same-mode predecessor still restores", seen["state_text"] == "FIXTURE-STATE\n")
    _make_archive_run("2026-11-27", "100000", "x", "legacy-pred", "LEGACY\n", mode=None)
    res, seen = _run_capture({"id": "legacy-succ", "job": fix + " --resume-from legacy-pred"}, worker.OUT / "t959-mode3", lambda c: _Res())
    check("a predecessor with no recorded mode is rejected for --resume-from", res == {"gdelt-fetch": "resume-mode-mismatch"})
    _make_archive_run("2026-11-27", "100000", "x", "legacy-own", "LEGACY-OWN\n", mode=None)
    res, seen = _run_capture({"id": "legacy-own", "job": fix}, worker.OUT / "t959-mode4", lambda c: _Res())
    check("the job's own legacy run (same plan) still resumes", seen["state_text"] == "LEGACY-OWN\n")
    _make_archive_run("2026-11-27", "100000", "x", "own-cross", "X\n", mode="live")
    res, seen = _run_capture({"id": "own-cross", "job": fix}, worker.OUT / "t959-mode5", lambda c: _Res())
    check("a same-id run recorded in another mode is rejected too", res == {"gdelt-fetch": "resume-mode-mismatch"})

@_git_isolated
def test_restore_is_staged_and_atomic():
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    d = _make_archive_run("2026-11-27", "100000", "x", "stage-1", "PUB\n", matches=b'{"ok": 1}\n\xff\xfe\n')   # 959aj-3: corruption = non-UTF-8 (a malformed JSON line is kept)
    wd = worker.OUT / "t959-stage"
    _local_state(wd, "LOCAL\n", binding="worker-runs/older/run", config=False)
    (wd / "gdelt-out").mkdir(parents=True, exist_ok=True)
    (wd / "gdelt-out" / "matches.jsonl").write_text('{"local": 1}\n')
    res, seen = _run_capture({"id": "stage-1", "job": fix}, wd, lambda c: _Res())
    check("a restore that fails validation stops the run (unknown resume state) and leaves the previous done.txt",
          res == {"gdelt-fetch": "archive-check-failed"} and "cmd" not in seen
          and (wd / "gdelt-state" / "done.txt").read_text() == "LOCAL\n")
    check("and the previous matches", (wd / "gdelt-out" / "matches.jsonl").read_text() == '{"local": 1}\n')
    check("and no partial restore files or scratch directories", not [p for p in wd.iterdir() if p.name.startswith(".gdelt-restore")]
          and not (wd / "gdelt-state" / "config.json").exists())
    d2 = _make_archive_run("2026-11-28", "100000", "x", "stage-2", "PUB2\n", matches='{"ok": 1}\n', macro='{"m": 1}\n')
    wd2 = worker.OUT / "t959-stage2"
    res, seen = _run_capture({"id": "stage-2", "job": fix}, wd2, lambda c: _Res())
    check("a valid restore commits state, matches and the binding together",
          seen["state_text"] == "PUB2\n" and (wd2 / "gdelt-out" / "matches.jsonl").read_text() == '{"ok": 1}\n'
          and (wd2 / "gdelt-out" / "macro_matches.jsonl").exists()
          and json.loads((wd2 / "gdelt-state" / worker.GDELT_BINDING).read_text())["run"] == _rel(d2))

@_git_isolated
def test_new_claim_checks_the_published_snapshot():
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    a = _make_archive_run("2026-11-26", "100000", "x", "snap-1", "SNAP-A\n")
    b = _make_archive_run("2026-11-27", "100000", "x", "snap-1", "SNAP-B\n")
    job = {"id": "snap-1", "job": fix}
    wd = worker.OUT / "t959-snap1"; _local_state(wd, "LOCAL\n", binding=_rel(b))
    res, seen = _run_capture(job, wd, lambda c: _Res())
    check("local checkpoint bound to the latest published run keeps the fast path", seen["state_text"] == "LOCAL\n")
    wd = worker.OUT / "t959-snap2"; _local_state(wd, "LOCAL\n", binding=_rel(a))
    res, seen = _run_capture(job, wd, lambda c: _Res())
    check("another worker advanced the job: the latest snapshot is restored over the stale local one", seen["state_text"] == "SNAP-B\n")
    wd = worker.OUT / "t959-snap3"; _local_state(wd, "LOCAL\n")
    res, seen = _run_capture(job, wd, lambda c: _Res())
    check("an unbound local checkpoint is replaced by the latest published snapshot", seen["state_text"] == "SNAP-B\n")
    wd = worker.OUT / "t959-snap4"; _local_state(wd, "LOCAL\n")
    res, seen = _run_capture({"id": "never-published", "job": fix}, wd, lambda c: _Res())
    check("nothing published: the local checkpoint stays", seen["state_text"] == "LOCAL\n")

def _mk(jid, matches=None, mode="fixtures", **kw):
    return _make_archive_run("2026-11-27", "100000", "x", jid, kw.pop("done", "PUB\n"), matches=matches, mode=mode, **kw)

W999 = ("20240501000000", "20240501235959")
FIXJOB = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"

def test_959i_restore_tail_and_records():
    _fixtures_env()
    # 1: interrupted tail on the published checkpoint is repaired on the staged copy
    _mk("i-tail", matches='{"ok": 1}\n{"partial": "no newline')
    wd = worker.OUT / "t959i-tail"
    res, seen = _run_capture({"id": "i-tail", "job": FIXJOB}, wd, lambda c: _Res())
    check("an interrupted JSONL tail no longer rejects the snapshot", seen["state_text"] == "PUB\n")
    check("the partial record is cut, complete rows kept", (wd / "gdelt-out" / "matches.jsonl").read_text() == '{"ok": 1}\n')
    f = Path(_test_tmp.mkdtemp()) / "m.jsonl"
    f.write_bytes(b'{"a": 1}\n{"a": "\xd8')
    cut = worker._truncate_tail_bytes(f)
    check("a tail cut inside a UTF-8 character is removed byte-safely", f.read_bytes() == b'{"a": 1}\n' and cut == 8)
    _mk("i-bad", matches='{"ok": 1}\nnot json\n{"ok": 2}\n')
    wd = worker.OUT / "t959i-bad"; _local_state(wd, "LOCAL\n")
    res, seen = _run_capture({"id": "i-bad", "job": FIXJOB}, wd, lambda c: _Res())
    # 959aj-3: ONE contract with the reconcile test (a complete malformed line is KEPT
    # by the staged reconcile): the restore keeps it too, so a published run restores.
    check("959aj-3: a complete malformed record is kept and the snapshot restores (same rule as the staged reconcile)",
          res != {"gdelt-fetch": "archive-check-failed"} and "cmd" in seen
          and (wd / "gdelt-out" / "matches.jsonl").read_text() == '{"ok": 1}\nnot json\n{"ok": 2}\n'
          and (wd / "gdelt-state" / "done.txt").read_text() == "PUB\n", str((res, list(seen))))
    # 2: U+2028 inside a valid record
    _mk("i-u2028", matches='{"t": "a\u2028b"}\n{"t": "c"}\n')
    wd = worker.OUT / "t959i-u2028"
    res, seen = _run_capture({"id": "i-u2028", "job": FIXJOB}, wd, lambda c: _Res())
    check("a valid record containing U+2028 is not split and the snapshot restores", seen["state_text"] == "PUB\n")
    # 959ay F7: the restored matches.jsonl is byte-identical to the two input rows; U+2028 stays row content
    # (encoded E2 80 A8), not a record break, and neither row is dropped
    _exp = '{"t": "a\u2028b"}\n{"t": "c"}\n'.encode("utf-8")
    _got = (wd / "gdelt-out" / "matches.jsonl").read_bytes()
    check("959ay F7: the restored matches.jsonl bytes equal both input rows, U+2028 preserved inside the first row",
          _got == _exp and b"\xe2\x80\xa8" in _got and _got.count(b"\n") == 2, repr(_got))

def test_959i_swap_order_and_rollback():
    _fixtures_env()
    _mk("i-swap", matches='{"ok": 1}\n')
    arch = worker.ROOT / "archive-push"
    # 3: output installed before state; failure on the state install rolls back
    wd = worker.OUT / "t959i-swap"; _local_state(wd, "LOCAL\n", binding="worker-runs/older/run")
    (wd / "gdelt-out").mkdir(parents=True, exist_ok=True); (wd / "gdelt-out" / "matches.jsonl").write_text('{"local": 1}\n')
    real, order = os.rename, []
    def spy(src, dst, *a, **k):
        order.append((Path(src).name, Path(dst).name)); return real(src, dst, *a, **k)
    os.rename = spy
    try:
        worker._gdelt_restore_remote(arch, "i-swap", wd / "gdelt-state", wd / "gdelt-out", mode="fixtures")
    finally:
        os.rename = real
    installs = [t for t in order if t[1] in ("gdelt-out", "gdelt-state")]
    check("the new output is installed before the new state", [t[1] for t in installs][-2:] == ["gdelt-out", "gdelt-state"])
    wd = worker.OUT / "t959i-swap2"; _local_state(wd, "LOCAL\n", binding="worker-runs/older/run")
    (wd / "gdelt-out").mkdir(parents=True, exist_ok=True); (wd / "gdelt-out" / "matches.jsonl").write_text('{"local": 1}\n')
    def fail_state(src, dst, *a, **k):
        if Path(src).name == "state" and Path(dst).name == "gdelt-state":
            raise OSError("boom")
        return real(src, dst, *a, **k)
    os.rename = fail_state
    try:
        try:
            worker._gdelt_restore_remote(arch, "i-swap", wd / "gdelt-state", wd / "gdelt-out", mode="fixtures")
            raised = False
        except OSError:
            raised = True
    finally:
        os.rename = real
    check("a failure installing the state rolls back to the previous state AND output",
          raised and (wd / "gdelt-state" / "done.txt").read_text() == "LOCAL\n"
          and (wd / "gdelt-out" / "matches.jsonl").read_text() == '{"local": 1}\n'
          and not [p for p in wd.iterdir() if p.name.startswith(".gdelt-restore")])
    # 4: rollback itself fails: backups are preserved and the run stops
    wd = worker.OUT / "t959i-swap3"; _local_state(wd, "LOCAL\n", binding="worker-runs/older/run")
    (wd / "gdelt-out").mkdir(parents=True, exist_ok=True); (wd / "gdelt-out" / "matches.jsonl").write_text('{"local": 1}\n')
    def fail_both(src, dst, *a, **k):
        if (Path(src).name == "state" and Path(dst).name == "gdelt-state") or Path(src).name == "prev-out":
            raise OSError("boom")
        return real(src, dst, *a, **k)
    os.rename = fail_both
    called = []
    try:
        res, seen = _run_capture({"id": "i-swap", "job": FIXJOB}, wd, lambda c: called.append(c) or _Res())
    finally:
        os.rename = real
    left = [p for p in wd.iterdir() if p.name.startswith(".gdelt-restore")]
    # 1141: an unconfirmed rollback no longer fast-fails: the local pair is
    # quarantined (evidence) and the run continues as a clean fresh start.
    check("rollback failure: self-heal re-initialises the pair and the run continues",
          res != {"gdelt-fetch": "restore-rollback-failed"} and bool(called)
          and (wd / ".gdelt-selfheal.json").exists(), str(res))
    check("rollback failure: the failed staging is cleared by the preflight",
          not left, str(left))

def test_959i_dirs_lookup_predecessor():
    _fixtures_env()
    # 5
    base = Path(_test_tmp.mkdtemp()); synced = []
    o = worker._fsync_dir; worker._fsync_dir = lambda p: synced.append(str(p))
    try:
        worker._makedirs_durable(base / "a" / "b" / "state")
    finally:
        worker._fsync_dir = o
    exp = [str(base / "a" / "b" / "state"), str(base / "a" / "b"), str(base / "a")]
    check("worker-created directories and their parents are fsynced", all(e in synced for e in exp + [str(base)]))
    # 6: the archive checkout must exist BEFORE the failure is injected, so the
    # runner reaches the lookup and calls bad_fetch (no GATOR_BUS_URL needed)
    _ensure_remote()
    o_sh = worker.sh
    bad_calls = []
    def bad_fetch(cmd, *a, **k):
        if " fetch origin" in cmd:
            bad_calls.append(cmd)
            return _Res(1, "")
        return o_sh(cmd, *a, **k)
    worker.sh = bad_fetch
    called = []
    try:
        res, seen = _run_capture({"id": "i-look", "job": FIXJOB}, worker.OUT / "t959i-look", lambda c: called.append(c) or _Res())
    finally:
        worker.sh = o_sh
    check("a failed archive check is a named outcome and nothing runs", res == {"gdelt-fetch": "archive-check-failed"} and not called)
    check("the injected fetch failure was actually exercised", bad_calls)
    o_pub, o_md, o_run = worker.publish, worker._mark_done, worker.run_gdelt_fetch
    pubs = []
    worker.publish = lambda job, wd, m: pubs.append(1) or "sha"
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: True
    worker.run_gdelt_fetch = lambda job, wd: {"gdelt-fetch": "archive-check-failed"}
    try:
        r = worker._execute({"id": "i-look2", "job": FIXJOB})
    finally:
        worker.publish, worker._mark_done, worker.run_gdelt_fetch = o_pub, o_md, o_run
    check("archive-check-failed publishes nothing and releases the claim", not pubs and r == "incomplete")
    # 7
    called = []
    res, seen = _run_capture({"id": "i-pred", "job": FIXJOB + " --resume-from no-such-pred"}, worker.OUT / "t959i-pred", lambda c: called.append(c) or _Res())
    check("a missing explicit predecessor is a named outcome, no fresh backfill",
          res == {"gdelt-fetch": "resume-predecessor-missing"} and not called)
    ran = []
    res, seen = _run_capture({"id": "i-pred2", "job": FIXJOB}, worker.OUT / "t959i-pred2", lambda c: ran.append(c) or _Res())
    check("without --resume-from a fresh start runs the filter and is ok", res == {"gdelt-fetch": "ok"} and len(ran) == 1)

def test_959i_deferred_and_stall_and_intent():
    jid = "i-def"
    pth = worker._gdelt_progress_path(jid); pth.parent.mkdir(parents=True, exist_ok=True)
    for raw in ('{"total": 1, "stalls": 0, "deferred_until": 1' + "0" * 400 + '}', '{"total": 1, "stalls": 0, "deferred_until": Infinity}',
                '{"total": 1, "stalls": 0, "deferred_until": -Infinity}', '{"total": 1, "stalls": 0, "deferred_until": NaN}'):
        pth.write_text(raw)
        try:
            v = worker._gdelt_deferred(jid)
            ok = v is False
        except Exception:
            ok = False
        check("deferred_until %s does not raise or defer" % raw[-24:], ok)
    pth.write_text(json.dumps({"total": 1, "stalls": 0, "deferred_until": time.time() + 1000}))
    check("a finite future deadline still defers", worker._gdelt_deferred(jid) is True)
    # 10: first-time transient failures are progress, repeats are not
    j2 = "i-stall"; worker._gdelt_progress_clear(j2)
    _progress_run(j2, 0, transient=3)
    for t, name in ((6, "new transient files"), (9, "more new transient files")):
        worker._intent_path(j2).unlink(missing_ok=True)
        _progress_run(j2, 0, transient=t)
        check("%s count as advancement" % name, worker._gdelt_progress_read(j2)["stalls"] == 0)
    for i in range(worker.GDELT_STALL_LIMIT):
        worker._intent_path(j2).unlink(missing_ok=True)
        _progress_run(j2, 0, transient=9)
    check("repeat failures of the same files stall and defer", worker._gdelt_deferred(j2))
    # 9: intent cleanup retried without rerunning the fetch
    j3 = "i-intent"; ip = worker._intent_path(j3); ip.parent.mkdir(parents=True, exist_ok=True); ip.write_text("x")
    # 959o F6: the claim this host holds carries an attempt id, which the cleanup marker records
    _cl3 = worker.BUS / "queue" / "claims" / (j3 + ".json"); _cl3.parent.mkdir(parents=True, exist_ok=True)
    _cl3.write_text(json.dumps({"worker": "h", "attempt": "att-i3"}))
    real_unlink = Path.unlink
    def failing(self, *a, **k):
        if self == ip:
            raise OSError("ro")
        return real_unlink(self, *a, **k)
    Path.unlink = failing
    try:
        released = worker._gdelt_release_intent(j3, "sha9")
        marker = worker._gdelt_cleanup_marker(j3).exists()
    finally:
        Path.unlink = real_unlink
    check("failed intent cleanup is reported and recorded with the verified publication", released is False and marker and ip.exists())
    rc_calls = []
    o_rc = worker._release_claim
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: rc_calls.append((jid, only_own, expect_attempt)) or True
    try:
        pending = worker._done_or_pending(j3)
    finally:
        worker._release_claim = o_rc
    check("once storage recovers the retry removes intent and marker without rerunning the fetch",
          not ip.exists() and not worker._gdelt_cleanup_marker(j3).exists() and pending is False)
    check("the replayed cleanup then releases only this host's claim, bound to its attempt id", rc_calls == [(j3, True, "att-i3")], str(rc_calls))
    # 959o F6: a marker WITHOUT a nonempty-string attempt id releases no claim, whatever the claim holds
    for _nm, _att in (("missing", "__absent__"), ("null", None), ("empty", ""), ("non-string", 7)):
        jb = "i-intent-noatt-%s" % _nm; ipb = worker._intent_path(jb); ipb.parent.mkdir(parents=True, exist_ok=True)
        ipb.write_text(json.dumps({"job": "A", "started": "t1"}))
        mk = {"intent": worker._gdelt_intent_identity(jb)}
        check("959p F7: the stored digest is the real intent identity (premise)", isinstance(mk["intent"], str) and mk["intent"] != ipb.read_text())
        if _att != "__absent__":
            mk["claim_attempt"] = _att
        mpb = worker._gdelt_cleanup_marker(jb); mpb.parent.mkdir(parents=True, exist_ok=True); mpb.write_text(json.dumps(mk))
        calls = []
        worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: calls.append((jid, expect_attempt)) or True
        try:
            worker._done_or_pending(jb)
        finally:
            worker._release_claim = o_rc
        check("959o F6: intent-cleanup replay with %s claim_attempt releases NO claim and drops the marker" % _nm,
              calls == [] and not mpb.exists() and not ipb.exists(), str(calls))
    # execute-level: a failed cleanup does not release the claim
    # No pre-written intent: _execute creates it, the unlink of THAT intent fails.
    j4 = "i-intent2"; ip4 = worker._intent_path(j4)
    ip4.unlink(missing_ok=True); worker._gdelt_cleanup_marker(j4).unlink(missing_ok=True)
    attempts, pubs4 = [], []
    def failing4(self, *a, **k):
        if self == ip4:
            attempts.append(1)
            raise OSError("ro")
        return real_unlink(self, *a, **k)
    Path.unlink = failing4
    try:
        r = _progress_run(j4, 5, pubs=pubs4)
    finally:
        Path.unlink = real_unlink
    check("the run was published and the intent cleanup was attempted before the return value is judged",
          pubs4 == [j4] and len(attempts) >= 1 and ip4.exists())
    check("an incomplete published run with a stuck intent does not report itself resumable", r is None)
    ip4.unlink(missing_ok=True); worker._gdelt_cleanup_marker(j4).unlink(missing_ok=True)

def test_parse_rejects():
    for bad in ["", "gdelt-fetch", "gdelt-fetch --start 20240501000000",
                "gdelt-fetch --end 20240531235959",
                "gdelt-fetch --start 20240501000000 --end 20240501000000 --foo bar",
                "gdelt-fetch --start 202405010000 --end 20240531235959",
                "gdelt-fetch --start 20240531235959 --end 20240501000000"]:
        check("parse: rejects %r" % bad, worker.parse_gdelt_fetch_job(bad) is None)
    check("parse: non-string", worker.parse_gdelt_fetch_job(None) is None)

import contextlib as _ctx

def _make_no_clone_spy(o_sh, cmds):
    """959ab C: a clone command is recorded and answered with a failed result
    WITHOUT running the real shell (a clone must never really clone); every
    other command passes through. The context manager's final assertion still
    fails the test when any clone was attempted."""
    def spy(cmd, *a, **k):
        cmds.append(cmd)
        if "git clone" in cmd:
            return _Res(128, "", "git clone blocked by the test spy")
        return o_sh(cmd, *a, **k)
    return spy

@_ctx.contextmanager
def _no_bus_url_no_clone():
    """959o F2: run_gdelt_fetch clones ROOT/archive-push from GATOR_BUS_URL when
    that checkout is absent. Clear the URL for the run and fail the test if any
    `git clone` is attempted, so it can never clone a developer's real archive."""
    prev, o_sh, cmds = os.environ.pop("GATOR_BUS_URL", None), worker.sh, []
    spy = _make_no_clone_spy(o_sh, cmds)
    worker.sh = spy
    try:
        yield cmds
    finally:
        worker.sh = o_sh
        if prev is not None:
            os.environ["GATOR_BUS_URL"] = prev
    check("959o F2: no git clone was attempted (GATOR_BUS_URL cleared)", not any("git clone" in c for c in cmds), str(cmds))

def test_fixtures_run():
    # build fixture master lists — real 3-field format '<size> <md5> <url>'
    # with a timestamp OUTSIDE the job's start/end range, so list_files
    # legitimately selects 0 files with NO network fetch (plumbing-only check).
    fx = Path(_test_tmp.mkdtemp())
    (fx / "masterfilelist.txt").write_text(
        "12345 d41d8cd98f00b204e9800998ecf8427e "
        "https://data.gdeltproject.org/gdeltv2/20240601000000.gkg.csv.zip\n")
    (fx / "masterfilelist-translation.txt").write_text("")
    os.environ["GDELT_FIXTURE_MASTER_DIR"] = str(fx)
    job = {"id": "test-gdelt-1", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    wd = worker.OUT / "test-gdelt-run"
    wd.mkdir(parents=True, exist_ok=True)
    with _no_bus_url_no_clone():
        res = worker.run_gdelt_fetch(job, wd)
    check("run: returns ok", res == {"gdelt-fetch": "ok"})
    # manifest fields sidecar
    gf = wd / "gdelt" / "gdelt_fetch.json"
    check("run: sidecar exists", gf.exists())
    data = json.loads(gf.read_text())
    check("run: sidecar mode fixtures", data.get("mode") == "fixtures")
    check("run: sidecar files_done 0", data.get("files_done") == 0)
    check("run: sidecar matches 0", data.get("matches") == 0)

def test_bad_job():
    job = {"id": "test-gdelt-bad", "job": "gdelt-fetch --garbage"}
    wd = worker.OUT / "test-gdelt-bad"
    wd.mkdir(parents=True, exist_ok=True)
    res = worker.run_gdelt_fetch(job, wd)
    check("bad job: returns bad-job", res == {"gdelt-fetch": "bad-job"})

def test_live_argv_no_duplicate():
    # No-network proof that the live-mode argv builds the filter command
    # with the script path exactly once and --master/--master-translation
    # exactly once each. sh is monkeypatched (the filter never runs), and
    # urlopen is monkeypatched to serve the two master lists from memory.
    orig_sh, orig_urlopen = worker.sh_group, worker.urlopen
    captured = {}
    class _FakeResult:
        returncode = 0
        stdout = ""
        stderr = ""
    def fake_sh(cmd, cwd=None, env=None, timeout=3600):
        captured["cmd"] = cmd
        return _FakeResult()
    class _FakeResp:
        def __init__(self, data):
            import io; self._f = io.BytesIO(data)
        def read(self, n=-1): return self._f.read(n)
        def __enter__(self): return self
        def __exit__(self, *a): return False
    master_bytes = (b"100 d41d8cd98f00b204e9800998ecf8427e "
                    b"https://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"
                    b"200 d41d8cd98f00b204e9800998ecf8427e "
                    b"https://data.gdeltproject.org/gdeltv2/20240502000000.gkg.csv.zip\n")
    worker.sh_group = fake_sh
    worker.urlopen = lambda req, timeout=300: _FakeResp(_stream_body(req, master_bytes))
    try:
        job = {"id": "test-gdelt-live-argv",
               "job": "gdelt-fetch --start 20240501000000 --end 20240531235959"}
        wd = worker.OUT / "test-gdelt-live-argv"
        wd.mkdir(parents=True, exist_ok=True)
        with _no_bus_url_no_clone():
            res = worker.run_gdelt_fetch(job, wd)
        check("live argv: returns ok", res == {"gdelt-fetch": "ok"})
        cmd_str = captured.get("cmd", "")
        tokens = shlex.split(cmd_str)
        script_name = str(worker.CODE / "scripts" / "gdelt_gkg_filter.py")
        check("live argv: script path exactly once", tokens.count(script_name) == 1)
        check("live argv: --master exactly once", tokens.count("--master") == 1)
        check("live argv: --master-translation exactly once",
              tokens.count("--master-translation") == 1)
    finally:
        worker.sh_group = orig_sh
        worker.urlopen = orig_urlopen

# ---- INS-FIX-959 additions --------------------------------------------
import subprocess as _sp

class _Res:
    def __init__(self, rc=0, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err

def _tok(cmd, flag):
    t = shlex.split(cmd)
    return t[t.index(flag) + 1]

_REMOTE = {}
# 959aq-7/8: isolate every Git process of this suite (the test's own and worker.publish's):
# no signing, no inherited repository-selection or index variables, no user/system config.
import contextlib as _ctxlib


@_ctxlib.contextmanager
def _isolated_git_env():
    """959at at-6: the Git isolation is applied for the duration of THIS suite's execution
    only and the inherited environment is restored afterwards, so importing the module (or a
    later test in the same process that sets its own GIT_CONFIG_GLOBAL) is unaffected."""
    saved = {k: v for k, v in os.environ.items() if k.startswith("GIT_")}
    for _k in [k for k in os.environ if k.startswith("GIT_") and k not in ("GIT_TERMINAL_PROMPT",)]:
        del os.environ[_k]
    os.environ.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
                       "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "commit.gpgSign",
                       "GIT_CONFIG_VALUE_0": "false"})
    try:
        yield
    finally:
        for _k in [k for k in os.environ if k.startswith("GIT_")]:
            del os.environ[_k]
        os.environ.update(saved)


# 959aq-13: most tests here stub worker.sh with canned answers for unrelated git commands, so the
# worktree-ownership guard is neutral for them; test_959aq_13 below exercises the REAL function.
_real_own_worktree = worker._archive_is_own_worktree
worker._archive_is_own_worktree = lambda arch: True


# 959ar ar-2: the bus checkouts are disposable repositories of their own. A test that reaches
# push_bus (git add -A in BUS) can then never discover, stage or commit in an enclosing developer
# checkout when the temp root happens to sit inside one.
def _disposable_checkout(d):
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    r = _sp.run(["git", "init", "-q", str(d)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


with _isolated_git_env():
    _disposable_checkout(worker.BUS)
    _disposable_checkout(worker.BUS_PUB)


def _git(*a, cwd=None):
    r = _sp.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, (a, r.stderr)
    return r.stdout

def _seed_archive(bare, seed):
    """959ax ax-8: the seed repo's init/add/commit/push run under the isolated Git environment, so
    inherited GIT_* overrides cannot redirect them even when _ensure_remote() is called outside the suite wrapper."""
    with _isolated_git_env():
        _git("init", "-b", "archive", str(seed))
        (seed / "README").write_text("archive\n")
        _git("add", "-A", cwd=seed); _git("commit", "-m", "seed", cwd=seed)
        _git("push", str(bare), "archive:archive", cwd=seed)


def _ensure_remote():
    """ROOT/archive-push is a clone of a bare remote whose branch is 'archive'."""
    if _REMOTE:
        return
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-remote-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "archive", str(bare))
    _seed_archive(bare, seed)
    arch = worker.ROOT / "archive-push"
    if arch.exists():
        _sh.rmtree(arch)
    _git("clone", "--branch", "archive", str(bare), str(arch))
    _REMOTE.update(bare=bare, arch=arch)

def _make_archive_run(date, hms, slug_tail, jobid, done_lines, with_state=True,
                      published=True, matches=None, macro=None, config=None,
                      extra_state=None, mode="fixtures", window=None, macro_config=True, omit_out=False, no_matches=False, manifest=None):
    """Create worker-runs/DATE/HMS__slug__jobid in the local checkout.
    published=True commits and pushes it to the remote archive branch;
    published=False leaves it as local residue (a failed publish)."""
    _ensure_remote()
    if window is None:
        # 959n F8: restore refuses a checkpoint that does not establish the
        # job window; default to the FIXJOB window (a legacy run with no
        # sidecar gets it through a bound config instead).
        window = ("20240501000000", "20240501000000")
        c0 = (config or {}).get("config.json") or {}
        if "start" in c0 and "end" in c0:
            window = (c0["start"], c0["end"])   # the checkpoint's own bounds
    # 959u F3: restore requires a window-bound config.json (the sidecar
    # window no longer substitutes for it), so a helper run carries one.
    if config is None:
        config = {"config.json": {"start": window[0], "end": window[1]}}
    if macro and macro_config and "config.json" in config and "macro_config.json" not in config:
        # macro rows carry their own config, bound like the main one
        # 959y F10: the real macro_config carries themes_sha256 only (no aliases digest)
        config = dict(config, **{"macro_config.json": {k: v for k, v in config["config.json"].items()
                                                       if k != "aliases_sha256"}})
    # 959w F6: restore compares the aliases/themes digests, so a helper run
    # carries the current ones unless a test supplies its own value.
    dg = worker._gdelt_input_digests()
    config = {k: (dict(v, **{dg[k][0]: v.get(dg[k][0], dg[k][1])})
                  if isinstance(v, dict) and k in dg else v)
              for k, v in config.items()}
    # 959x F0: restore requires the filter's full config shape, `out` included
    # (the predecessor's absolute out path, rebound on restore).
    if not omit_out:
        config = {k: (dict(v, out=v.get("out", "/predecessor/out"))
                      if isinstance(v, dict) else v)
                  for k, v in config.items()}
    d = worker.ROOT / "archive-push" / "worker-runs" / date / ("%s__%s__%s" % (hms, slug_tail, jobid))
    (d / "gdelt").mkdir(parents=True, exist_ok=True)
    if with_state:
        (d / "gdelt-state").mkdir(parents=True, exist_ok=True)
        (d / "gdelt-state" / "done.txt").write_text(done_lines)
        if config is not None:
            for k, v in config.items():
                (d / "gdelt-state" / k).write_text(json.dumps(v))
        for k, v in (extra_state or {}).items():
            (d / "gdelt-state" / k).write_text(v)
    if matches is None and not no_matches and with_state and done_lines.split():
        # 959ac-11: a checkpoint with done names carries its matches file (an
        # empty one is a legitimate zero-row channel); no_matches=True builds
        # the invalid shape on purpose.
        matches = ""
    if matches is not None:
        (d / "gdelt" / "matches.jsonl").write_bytes(matches if isinstance(matches, bytes) else matches.encode())
    if macro is not None:
        (d / "gdelt" / "macro_matches.jsonl").write_text(macro)
    (d / "gdelt" / "keep").write_text("x")
    if manifest is not None:   # 959ad-9: the published run's manifest.json
        (d / "manifest.json").write_text(json.dumps(manifest))
    if mode is not None:   # the sidecar every real run writes; None = a legacy run without it
        side = {"mode": mode}
        if window is not None:
            side["start"], side["end"] = window
        (d / "gdelt" / "gdelt_fetch.json").write_text(json.dumps(side))
    if published:
        arch = worker.ROOT / "archive-push"
        _git("add", "-A", str(d), cwd=arch)
        _git("commit", "-m", "run " + d.name, cwd=arch)
        _git("push", "origin", "HEAD:archive", cwd=arch)
    return d

def _run_capture(job, wd, runner, archive="local"):
    """Run run_gdelt_fetch with sh_group replaced by `runner(cmd)`.
    959x F3: the runner also reaches the archive through plain `sh` (git
    clone / fetch before the filter runs). archive="local" (default) gives
    the run a local bare-remote archive checkout and stubs `sh` so that no
    command naming a network URL (git clone of GATOR_BUS_URL, https/http
    remotes) ever executes; blocked commands are listed in seen["blocked"]
    and answered with a failed result. archive=None is the explicit opt-out
    for tests that exercise a missing archive with their own `sh` stub."""
    orig = worker.sh_group
    orig_sh = worker.sh
    seen = {"blocked": []}
    if archive == "local":
        _ensure_remote()
        def guarded_sh(cmd, *a, **k):
            if re.search(r"https?://|git clone", cmd):
                seen["blocked"].append(cmd)
                return _Res(128, "", "network blocked in test")
            return orig_sh(cmd, *a, **k)
        worker.sh = guarded_sh
    def fake(cmd, cwd=None, env=None, timeout=3600):
        seen["cmd"] = cmd
        seen["env"] = env
        seen["state_done"] = (Path(_tok(cmd, "--state")) / "done.txt")
        seen["state_text"] = seen["state_done"].read_text() if seen["state_done"].exists() else None
        return runner(cmd)
    worker.sh_group = fake
    try:
        wd.mkdir(parents=True, exist_ok=True)
        res = worker.run_gdelt_fetch(job, wd)
    finally:
        worker.sh_group = orig
        worker.sh = orig_sh
    return res, seen

def _bound_config(wd, macro=False, start="20240501000000", end="20240501000000", state=None, out=None):
    """959ap-3: the config.json (and macro_config.json) the filter bound for this window and
    these inputs, so a fixture with completed archives is a reusable checkpoint."""
    d = worker._gdelt_input_digests()
    # 959aw aw-6: a caller that runs under its own --state / --out passes them, so the config lands in
    # THAT checkpoint (default: the workdir's gdelt-state and gdelt-out, as before)
    st = Path(state) if state is not None else Path(wd) / "gdelt-state"
    outp = str(out) if out is not None else str(Path(wd) / "gdelt-out")
    st.mkdir(parents=True, exist_ok=True)
    (st / "config.json").write_text(json.dumps({
        "aliases_sha256": d["config.json"][1], "start": start, "end": end, "out": outp}))
    if macro:
        (st / "macro_config.json").write_text(json.dumps({
            "themes_sha256": d["macro_config.json"][1], "start": start, "end": end, "out": outp}))


def _block_urlopen():
    """959ap-2: replace the master-list opener with a stub that RECORDS and refuses any
    request. _run_capture isolates git and the filter but not worker.urlopen, so a
    regressed guard would otherwise reach the live GDELT host. Returns (calls, restore)."""
    calls = []
    orig = worker.urlopen
    def refuse(*a, **k):
        calls.append(a[0] if a else None)
        raise OSError("live HTTP blocked by the test")
    worker.urlopen = refuse
    def restore():
        worker.urlopen = orig
    return calls, restore


FX = None
def _fixtures_env():
    fx = Path(_test_tmp.mkdtemp())
    (fx / "masterfilelist.txt").write_text("")
    (fx / "masterfilelist-translation.txt").write_text("")
    os.environ["GDELT_FIXTURE_MASTER_DIR"] = str(fx)

def test_parse_resume_key():
    base = "gdelt-fetch --start 20240501000000 --end 20240531235959 "
    p = worker.parse_gdelt_fetch_job(base + "--resume-from job-12_ab.3")
    check("parse: resume-from accepted", p is not None and p["resume_from"] == "job-12_ab.3")
    check("parse: resume-from default None", worker.parse_gdelt_fetch_job(base)["resume_from"] is None)
    for bad in ("--resume-from", "--resume-from ../x", "--resume-from a/b", "--resume-from -x",
                "--resume-from a;b", "--resume-from " + "a" * 129):
        check("parse: rejects %r" % bad, worker.parse_gdelt_fetch_job(base + bad) is None)

@_git_isolated
def test_restore_from_dated_dirs():
    _fixtures_env()
    jid = "restore-own-1"
    # slug ends in the last job argument, as publish() builds it
    _make_archive_run("2026-11-26", "100000", "gdelt-fetch-start-20240501000000-end-20240531235959", jid, "OLD\n")
    _make_archive_run("2026-11-27", "090000", "gdelt-fetch-start-20240501000000-end-20240531235959", jid, "NEW\n")
    _make_archive_run("2026-11-27", "090000", "x", "restore-other", "OTHER\n")
    _make_archive_run("2026-11-28", "090000", "x", jid, "", with_state=False)  # newest run without state is skipped
    job = {"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    res, seen = _run_capture(job, worker.OUT / "t959-restore", lambda c: _Res())
    check("restore: dated dirs found, latest run with state used", seen["state_text"] == "NEW\n")
    check("restore: other job id not restored", "OTHER" not in (seen["state_text"] or ""))
    # a name that merely ends with the id text is not a match
    _make_archive_run("2026-11-29", "090000", "x", "zz" + jid, "SUFFIX\n")
    res, seen = _run_capture(job, worker.OUT / "t959-restore2", lambda c: _Res())
    check("restore: only the exact __<jobid> suffix matches", seen["state_text"] == "NEW\n")

@_git_isolated
def test_resume_key_predecessor_and_requeue():
    _fixtures_env()
    _make_archive_run("2026-11-26", "100000", "x", "pred-A", "PRED-OLD\n")
    _make_archive_run("2026-11-27", "100000", "x", "pred-A", "PRED-NEW\n")
    _make_archive_run("2026-11-28", "100000", "x", "succ-B", "OWN\n")
    job = {"id": "succ-B", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures --resume-from pred-A"}
    res, seen = _run_capture(job, worker.OUT / "t959-pred", lambda c: _Res())
    check("same-id retry restores its OWN published run over the predecessor", seen["state_text"] == "OWN\n")
    jobc = {"id": "succ-C", "job": job["job"]}
    res, seen = _run_capture(jobc, worker.OUT / "t959-predc", lambda c: _Res())
    check("no own published run: falls back to the predecessor's latest run", seen["state_text"] == "PRED-NEW\n")
    job2 = {"id": "succ-B", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    res, seen = _run_capture(job2, worker.OUT / "t959-requeue", lambda c: _Res())
    check("same-id re-queue resumes from its own published partial run", seen["state_text"] == "OWN\n")
    # no prior state anywhere: starts fresh
    job3 = {"id": "never-ran", "job": job2["job"]}
    res, seen = _run_capture(job3, worker.OUT / "t959-fresh", lambda c: _Res())
    check("no predecessor: fresh state", seen["state_text"] is None)

def test_budget_run_not_queue_done_and_complete_is_done():
    _fixtures_env()
    _ensure_remote()   # 959z N4: local archive availability, so the publish stub is reached standalone
    done_calls, pub_calls, rets = [], [], {}
    o_pub, o_md, o_run = worker.publish, worker._mark_done, worker.run_gdelt_fetch
    worker.publish = lambda job, wd, m: pub_calls.append(job["id"]) or "sha123"
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: done_calls.append(job["id"]) or True
    try:
        for status, jid in (("budget-exhausted", "q-budget"), ("timeout", "q-timeout"), ("ok", "q-ok"), ("refused", "q-exit"),
                            ("unfinished", "q-unf"), ("master-download-failed", "q-mdf")):
            worker.run_gdelt_fetch = lambda job, wd, st=status: {"gdelt-fetch": st}
            job = {"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
            rets[jid] = worker._execute(job)
        check("budget-limited run archived", "q-budget" in pub_calls and "q-timeout" in pub_calls)
        check("budget-limited run NOT marked queue-done", "q-budget" not in done_calls)
        check("timed-out run NOT marked queue-done", "q-timeout" not in done_calls)
        check("incomplete statuses signal execute() to release the claim",
              all(rets[j] == "incomplete" for j in ("q-budget", "q-timeout", "q-unf", "q-mdf")))
        check("finished and failed-exit runs do not signal a release", rets["q-ok"] is None and rets["q-exit"] is None)
        check("unfinished run NOT marked queue-done", "q-unf" not in done_calls)
        check("master-download-failed (transient) NOT marked queue-done", "q-mdf" not in done_calls)
        check("completed fetch is marked done", "q-ok" in done_calls)
        check("failed-exit run keeps the old done-after-publish behaviour", "q-exit" in done_calls)
        check("incomplete run releases its intent so a same-id re-queue is admitted",
              not worker._intent_path("q-budget").exists() and not worker._intent_path("q-timeout").exists())
        check("no intent leaked for a pending-free job", not worker._done_or_pending("q-budget"))
    finally:
        worker.publish, worker._mark_done, worker.run_gdelt_fetch = o_pub, o_md, o_run

def test_budget_status_from_filter_output():
    _fixtures_env()
    job = {"id": "bud-1", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures --budget-seconds 5"}
    res, _ = _run_capture(job, worker.OUT / "t959-bud", lambda c: _Res(0, "x\nbudget exhausted; rerun to resume\n"))
    check("budget exhausted output gives status budget-exhausted", res == {"gdelt-fetch": "budget-exhausted"})
    data = json.loads((worker.OUT / "t959-bud" / "gdelt" / "gdelt_fetch.json").read_text())
    check("sidecar carries the status", data["status"] == "budget-exhausted")

def test_master_lists_excluded_from_publish_copy():
    class _FR:
        def __init__(self, d):
            import io; self._f = io.BytesIO(d)
        def read(self, n=-1): return self._f.read(n)
        def __enter__(self): return self
        def __exit__(self, *a): return False
    _ensure_remote()   # 959r F4: the archive remote exists before the first run
    o_url = worker.urlopen
    worker.urlopen = lambda req, timeout=300: _FR(_stream_body(req, b"1 d41d8cd98f00b204e9800998ecf8427e https://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"))
    try:
        job = {"id": "master-1", "job": "gdelt-fetch --start 20240501000000 --end 20240531235959"}
        wd = worker.OUT / "t959-master"
        res, seen = _run_capture(job, wd, lambda c: _Res())
        mpath = Path(_tok(seen["cmd"], "--master"))
        check("master list not under workdir", not any("masterfilelist" in str(p) for p in wd.rglob("*")))
        check("master list path is outside workdir", wd not in mpath.parents)
        check("master temp dir removed after a successful run", not mpath.exists() and not mpath.parent.exists())
        def boom(req, timeout=300):
            raise OSError("down")
        worker.urlopen = boom
        wd2 = worker.OUT / "t959-master-fail"
        wd2.mkdir(parents=True, exist_ok=True)
        # 959ab E: capture the master dir THIS call allocates (no global tempdir snapshot)
        allocated, o_mk = [], tempfile.mkdtemp
        def rec_mk(*a, **k):
            d = o_mk(*a, **k)
            if k.get("prefix") == "gdelt-master-":
                allocated.append(Path(d))
            return d
        tempfile.mkdtemp = rec_mk
        try:
            res = worker.run_gdelt_fetch({"id": "master-2", "job": job["job"]}, wd2)
        finally:
            tempfile.mkdtemp = o_mk
        check("download failure status", res == {"gdelt-fetch": "master-download-failed"})
        check("no master list under workdir on the failure path", not any("masterfilelist" in str(p) for p in wd2.rglob("*")))
        check("959ab E: this call allocated exactly one master dir", len(allocated) == 1, str(allocated))
        check("no leaked master temp dir on the failure path (the dir this call allocated is gone)",
              len(allocated) == 1 and not allocated[0].exists(), str(allocated))
    finally:
        worker.urlopen = o_url

def test_timeout_archives_partial_output():
    _fixtures_env()
    job = {"id": "to-1", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    def runner(cmd):
        out = Path(_tok(cmd, "--out"))
        (out / "matches.jsonl").write_text('{"a": 1}\n{"a": 2}\n')
        (Path(_tok(cmd, "--state")) / "config.json").write_text(json.dumps({"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501000000", "out": _tok(cmd, "--out")}))
        (Path(_tok(cmd, "--state")) / "done.txt").write_text("f1\nf2\nf3\n")
        raise _sp.TimeoutExpired(cmd, 7200, output=b"partial-out", stderr="partial-err")
    wd = worker.OUT / "t959-timeout"
    res, _ = _run_capture(job, wd, runner)
    check("timeout: named status", res == {"gdelt-fetch": "timeout"})
    check("timeout: partial matches copied", (wd / "gdelt" / "matches.jsonl").read_text() == '{"a": 1}\n{"a": 2}\n')
    data = json.loads((wd / "gdelt" / "gdelt_fetch.json").read_text())
    check("timeout: sidecar written with counts and status",
          data["status"] == "timeout" and data["files_done"] == 3 and data["matches"] == 2)
    check("timeout: state summary written", (wd / "gdelt" / "gdelt-state-summary.json").exists())
    log = (wd / "gdelt" / "gdelt-fetch.log").read_text()
    check("timeout: log names the status and carries the output tail", "status=timeout" in log and "partial-out" in log and "partial-err" in log)
    check("timeout: group-kill helper is the one used", "sh_group" in worker.run_gdelt_fetch.__globals__
          and "sh_group(" in Path(worker.__file__).read_text().split("def _run_gdelt_fetch", 1)[1].split("(d) Copy", 1)[0])

def test_nonzero_exit_log_tail_bounded():
    _fixtures_env()
    job = {"id": "tail-1", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    big = "A" * 6000 + "TAILMARK"
    res, _ = _run_capture(job, worker.OUT / "t959-tail", lambda c: _Res(3, big, "ERRMARK"))
    check("nonzero exit status is the retryable unexpected-exit", res == {"gdelt-fetch": "unexpected-exit-3"})
    log = (worker.OUT / "t959-tail" / "gdelt" / "gdelt-fetch.log").read_text()
    tail = log.split("--- filter output tail (max 4000 chars) ---\n", 1)[1].rstrip("\n")
    check("log tail contains the end of stdout+stderr", tail.endswith("ERRMARK") and "TAILMARK" in tail)
    check("log tail is bounded to 4000 chars", len(tail) == 4000)
    ok_wd = worker.OUT / "t959-tail-ok"
    res, _ = _run_capture(job, ok_wd, lambda c: _Res(0, big, ""))
    check("successful run has no output tail in the log", "filter output tail" not in (ok_wd / "gdelt" / "gdelt-fetch.log").read_text())

@_git_isolated
def test_restore_ignores_unpublished_local_residue():
    _fixtures_env()
    jid = "resid-1"
    _make_archive_run("2026-11-26", "100000", "x", jid, "PUBLISHED\n")
    _make_archive_run("2026-11-27", "100000", "x", jid, "RESIDUE\n", published=False)
    job = {"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    res, seen = _run_capture(job, worker.OUT / "t959-resid", lambda c: _Res())
    check("restore ignores unpublished local residue (newer, local only)", seen["state_text"] == "PUBLISHED\n")
    # a locally committed but never pushed run is residue too
    arch = worker.ROOT / "archive-push"
    # 959at at-7: the shared checkout's tip is saved BEFORE the local commit and restored in a
    # finally, after the restore attempt has had the chance to observe the unpublished commit,
    # so a failing assertion cannot leave "local only" to be pushed by a later test's
    # _make_archive_run() (HEAD:archive).
    saved_tip = _git("rev-parse", "HEAD", cwd=arch).strip()
    try:
        d = _make_archive_run("2026-11-28", "100000", "x", jid, "COMMITTED-NOT-PUSHED\n", published=False)
        _git("add", "-A", str(d), cwd=arch); _git("commit", "-m", "local only", cwd=arch)
        res, seen = _run_capture(job, worker.OUT / "t959-resid2", lambda c: _Res())
        restore_ok = seen["state_text"] == "PUBLISHED\n"
    finally:
        _git("reset", "--hard", saved_tip, cwd=arch)
    check("restore ignores a local commit that was never pushed", restore_ok)
    # 959al-3: the unpublished commit is dropped so it cannot ride along with the next
    # _make_archive_run() push of HEAD:archive (the checkout is shared across tests).
    check("959al-3: the unpublished local commit is gone from the shared archive checkout",
          _git("log", "-1", "--format=%s", cwd=arch).strip() != "local only"
          and _git("rev-parse", "HEAD", cwd=arch).strip() == saved_tip)
    # a job whose only run is residue starts fresh
    _make_archive_run("2026-11-28", "110000", "x", "resid-only", "R\n", published=False)
    res, seen = _run_capture({"id": "resid-only", "job": job["job"]}, worker.OUT / "t959-resid3", lambda c: _Res())
    check("only-residue job starts fresh", seen["state_text"] is None)

@_git_isolated
def test_restore_brings_back_predecessor_matches():
    _fixtures_env()
    jid = "matches-1"
    # 959m F4: real config hashes (what the filter computes), f1 done in BOTH channels,
    # and the REAL filter is run against the restored checkpoint.
    import hashlib
    ash = hashlib.sha256((worker.CODE / "evaluation" / "gdelt_alias_table.csv").read_bytes()).hexdigest()
    tsh = hashlib.sha256((worker.CODE / "evaluation" / "gdelt_macro_themes.csv").read_bytes()).hexdigest()
    cfg = {"config.json": {"aliases_sha256": ash, "start": "20240501000000", "end": "20240501235959", "out": "/old/place/gdelt-out"},
           "macro_config.json": {"themes_sha256": tsh, "start": "20240501000000", "end": "20240501235959", "out": "/old/place/gdelt-out"}}
    co_old = '{"file": "f1", "company": "OLD"}\n'
    ma_old = '{"file": "f1", "theme": "OLDMACRO"}\n'
    _make_archive_run("2026-11-27", "100000", "x", jid, "f1\n", matches=co_old, macro=ma_old, config=cfg, extra_state={"macro_done.txt": "f1\n"},
                      window=("20240501000000", "20240501235959"))
    # 959ac-4: a DIFFERENT job id with an explicit --resume-from, so the
    # predecessor path (not the job's own published run) is what restores.
    job = {"id": jid + "-succ", "job": "gdelt-fetch --start 20240501000000 --end 20240501235959 --mode fixtures --resume-from " + jid}
    real_sh = worker.sh_group
    real_out = {}
    def runner(cmd):
        out = Path(_tok(cmd, "--out"))
        # the real filter first: it validates the restored config hashes and reconciles orphan rows
        # 959n F4: the production launch env (sh_group refuses GATOR_BUS_URL).
        real_out["bus_url_in_parent_env"] = "GATOR_BUS_URL" in os.environ
        r = real_sh(cmd, cwd=str(worker.CODE), timeout=90,
                    env={k: v for k, v in os.environ.items()
                         if k not in worker.ENV_DENY_FOR_TOOLS})
        real_out["rc"] = r.returncode
        real_out["co"] = (out / "matches.jsonl").read_text() if (out / "matches.jsonl").exists() else None
        real_out["ma"] = (out / "macro_matches.jsonl").read_text() if (out / "macro_matches.jsonl").exists() else None
        with open(out / "matches.jsonl", "a") as f:
            f.write('{"file": "f2", "company": "NEW"}\n')
        with open(out / "macro_matches.jsonl", "a") as f:
            f.write('{"file": "f2", "theme": "NEWMACRO"}\n')
        # 959ag-10: the new f2 rows carry their completion markers, as the filter writes them
        for _dn in ("done.txt", "macro_done.txt"):
            with open(Path(_tok(cmd, "--state")) / _dn, "a") as f:
                f.write("f2\n")
        return _Res()
    wd = worker.OUT / "t959-matches"
    _prev_bus = os.environ.get("GATOR_BUS_URL")
    os.environ["GATOR_BUS_URL"] = "https://example.invalid/bus"
    try:
        res, seen = _run_capture(job, wd, runner)
    finally:
        if _prev_bus is None:
            os.environ.pop("GATOR_BUS_URL", None)
        else:
            os.environ["GATOR_BUS_URL"] = _prev_bus
    check("959p F6: the env the worker passes to the subprocess excludes GATOR_BUS_URL (set in the parent)",
          isinstance(seen.get("env"), dict) and "GATOR_BUS_URL" not in seen["env"], str(sorted((seen.get("env") or {}))[:5]))
    check("959n F4 (carried nit): the parent env carried GATOR_BUS_URL and the launch env still excluded it",
          real_out.get("bus_url_in_parent_env") is True and real_out.get("rc") == 0, str(real_out))
    check("959m F4: the real filter accepted the restored checkpoint and kept both old rows", real_out.get("rc") == 0
          and real_out.get("co") == co_old and real_out.get("ma") == ma_old, str(real_out))
    pub = (wd / "gdelt" / "matches.jsonl").read_text()
    pubm = (wd / "gdelt" / "macro_matches.jsonl").read_text()
    check("published company matches include the predecessor's for done files", pub == co_old + '{"file": "f2", "company": "NEW"}\n')
    check("published macro matches include the predecessor's for done files", pubm == ma_old + '{"file": "f2", "theme": "NEWMACRO"}\n')
    out_abs = os.path.abspath(str(wd / "gdelt-out"))
    c1 = json.loads((wd / "gdelt-state" / "config.json").read_text())
    c2 = json.loads((wd / "gdelt-state" / "macro_config.json").read_text())
    check("restored config re-pointed at this out dir", c1["out"] == out_abs and c2["out"] == out_abs)
    check("restored config keeps its hash and window", c1["aliases_sha256"] == ash and c1["end"] == "20240501235959" and c2["themes_sha256"] == tsh)
    check("matches restored with the state, summary counts them", json.loads((wd / "gdelt" / "gdelt-state-summary.json").read_text())["matches"] == 2)
    # no predecessor: no matches appear from nowhere
    wd2 = worker.OUT / "t959-matches-fresh"
    res, seen = _run_capture({"id": "matches-none", "job": job["job"].split(" --resume-from")[0]}, wd2, lambda c: _Res())
    check("fresh run restores no matches", not (wd2 / "gdelt-out" / "matches.jsonl").exists())

@_git_isolated
def test_restore_brings_back_absent_state():
    _fixtures_env()
    jid = "absent-1"
    ab = "20240501001500.gkg.csv.zip\n20240501003000.gkg.csv.zip\n"
    _make_archive_run("2026-11-27", "100000", "x", jid, "f1\n", extra_state={"absent.txt": ab}, window=W999)
    job = {"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959 --mode fixtures"}
    res, seen = _run_capture(job, worker.OUT / "t959-absent", lambda c: _Res())
    got = worker.OUT / "t959-absent" / "gdelt-state" / "absent.txt"
    check("absent.txt restored with the predecessor's state", got.exists() and got.read_text() == ab)
    check("done.txt still restored", seen["state_text"] == "f1\n")
    # a predecessor without absent.txt restores none (no file appears from nowhere)
    _make_archive_run("2026-11-27", "110000", "x", "absent-2", "f1\n", window=W999)
    res, seen = _run_capture({"id": "absent-2", "job": job["job"]}, worker.OUT / "t959-absent2", lambda c: _Res())
    check("no absent.txt invented when the predecessor had none",
          not (worker.OUT / "t959-absent2" / "gdelt-state" / "absent.txt").exists())

@_git_isolated
def test_master_download_failed_publishes_restored_matches():
    _fixtures_env()
    jid = "mdf-1"
    cfg = {"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501235959", "out": "/old/out"}}
    _make_archive_run("2026-11-27", "100000", "x", jid, "f1\n", matches='{"file": "f1", "company": "OLD"}\n',
                      macro='{"file": "f1", "theme": "OLDMACRO"}\n', config=cfg, mode="live")
    def boom(req, timeout=300):
        raise OSError("network down")
    o_url = worker.urlopen
    worker.urlopen = boom
    try:
        job = {"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}
        wd = worker.OUT / "t959-mdf"
        wd.mkdir(parents=True, exist_ok=True)
        res = worker.run_gdelt_fetch(job, wd)
    finally:
        worker.urlopen = o_url
    check("master download failure keeps its failure status", res == {"gdelt-fetch": "master-download-failed"})
    check("master-download-failed is incomplete (not queue-done)", "master-download-failed" in worker.GDELT_INCOMPLETE)
    check("restored company matches published on the failure path",
          (wd / "gdelt" / "matches.jsonl").read_text() == '{"file": "f1", "company": "OLD"}\n')
    # 959ag-10 / 959df R244-08: this fixture has no macro_done.txt. A MISSING ledger is unknown, not
    # an empty one, so the worker does not reconcile (the filter's ledger_missing guard): the
    # committed macro row is kept in the published copy. (A PRESENT ledger that omits the file
    # still drops it: see test_959df_worker_findings.)
    check("959df R244-08: a missing macro_done.txt is unknown, the restored macro row is kept (not reconciled)",
          (wd / "gdelt" / "macro_matches.jsonl").read_text() == '{"file": "f1", "theme": "OLDMACRO"}\n')

def test_unfinished_status_from_filter_output():
    _fixtures_env()
    job = {"id": "unf-1", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    res, _ = _run_capture(job, worker.OUT / "t959-unf", lambda c: _Res(0, "skip a.zip: URLError: x\ngkg-filter-status unfinished=2 absent=0\n"))
    check("unfinished files give status unfinished", res == {"gdelt-fetch": "unfinished"})
    job2 = {"id": "unf-2", "job": job["job"]}
    res, _ = _run_capture(job2, worker.OUT / "t959-abs", lambda c: _Res(0, "absent b.zip: HTTP Error 404\ngkg-filter-status unfinished=0 absent=3\n"))
    check("absent (404) files alone stay ok", res == {"gdelt-fetch": "ok"})
    res, _ = _run_capture({"id": "unf-4", "job": job["job"]}, worker.OUT / "t959-two", lambda c: _Res(0, "gkg-filter-status unfinished=0 absent=0\nx\ngkg-filter-status unfinished=4 absent=1\n"))
    check("the LAST status line is the one used", res == {"gdelt-fetch": "unfinished"})
    res, _ = _run_capture({"id": "unf-3", "job": job["job"]}, worker.OUT / "t959-old", lambda c: _Res(0, "chunk done\n"))
    check("older filter without a status line stays ok", res == {"gdelt-fetch": "ok"})
    log = (worker.OUT / "t959-unf" / "gdelt" / "gdelt-fetch.log").read_text()
    check("unfinished run keeps the skip diagnostics in the log", "skip a.zip: URLError" in log)

@_git_isolated
def test_959af_9_release_uses_admitted_attempt():
    """The immediate release removes only the claim this run was admitted with."""
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-bus9-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "queue", str(bare))
    _git("init", "-b", "queue", str(seed))
    (seed / "queue" / "claims").mkdir(parents=True)
    me = os.uname().nodename
    claims = {"own-1": {"worker": me, "attempt": "A1"},         # admitted attempt, still current
              "repl-1": {"worker": me, "attempt": "A1"},        # replaced on origin before release
              "noatt-1": {"worker": me}}                        # admitted claim has no attempt id
    for jid, rec in claims.items():
        (seed / "queue" / "claims" / (jid + ".json")).write_text(json.dumps(rec))
    _git("add", "-A", cwd=seed); _git("commit", "-m", "seed", cwd=seed)
    _git("push", str(bare), "queue:queue", cwd=seed)
    bus = base / "bus"
    _git("clone", "--branch", "queue", str(bare), str(bus))
    _git("config", "user.name", "t", cwd=bus); _git("config", "user.email", "t@example.invalid", cwd=bus)
    o_bus, o_exec, o_sec = worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS
    worker.BUS = bus
    worker.CLAIM_REFRESH_SECONDS = 3600
    def fake_exec(job):
        if job["id"] == "repl-1":
            # a replacement claim lands on origin AFTER this run was admitted
            _git("pull", "--no-rebase", "--no-edit", str(bare), "queue", cwd=seed)
            (seed / "queue" / "claims" / "repl-1.json").write_text(json.dumps({"worker": me, "attempt": "A2"}))
            _git("add", "-A", cwd=seed); _git("commit", "-m", "replacement", cwd=seed)
            _git("push", str(bare), "queue:queue", cwd=seed)
        return "incomplete"
    worker._execute = fake_exec
    try:
        for jid in ("own-1", "repl-1", "noatt-1"):
            worker.execute({"id": jid, "job": "gdelt-fetch"})
    finally:
        worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS = o_bus, o_exec, o_sec
    ls = _git("ls-tree", "-r", "--name-only", "queue", cwd=bare)
    check("959af-9: the claim of the admitted attempt is released", "queue/claims/own-1.json" not in ls)
    check("959af-9: a replacement claim (another attempt) already on origin is not deleted", "queue/claims/repl-1.json" in ls)
    check("959af-9: an admitted claim with no attempt id is left to stale reclaim", "queue/claims/noatt-1.json" in ls)


@_git_isolated
def test_959ar_ap13_replacement_injected_at_first_push_boundary():
    """A replacement claim lands on origin exactly at the release's first push: it survives,
    while the admitted claim of a job with no replacement is removed (control)."""
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-bus-ap13-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "queue", str(bare))
    _git("init", "-b", "queue", str(seed))
    (seed / "queue" / "claims").mkdir(parents=True)
    me = os.uname().nodename
    for jid in ("repl-1", "own-1"):
        (seed / "queue" / "claims" / (jid + ".json")).write_text(json.dumps({"worker": me, "attempt": "A1"}))
    _git("add", "-A", cwd=seed); _git("commit", "-m", "seed", cwd=seed)
    _git("push", str(bare), "queue:queue", cwd=seed)
    bus = base / "bus"
    _git("clone", "--branch", "queue", str(bare), str(bus))
    _git("config", "user.name", "t", cwd=bus); _git("config", "user.email", "t@example.invalid", cwd=bus)
    o_bus, o_exec, o_sec, o_push = worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus
    worker.BUS, worker.CLAIM_REFRESH_SECONDS = bus, 3600
    worker._execute = lambda job: "incomplete"
    state = {"inject": None, "done": False, "attempted": False}
    def boundary_push(msg):
        if state["inject"] and not state["attempted"]:
            state["attempted"] = True
            _git("pull", "--no-rebase", "--no-edit", str(bare), "queue", cwd=seed)
            (seed / "queue" / "claims" / (state["inject"] + ".json")).write_text(json.dumps({"worker": me, "attempt": "A2"}))
            _git("add", "-A", cwd=seed); _git("commit", "-m", "replacement", cwd=seed)
            _git("push", str(bare), "queue:queue", cwd=seed)
            state["done"] = True   # 959at at-8: recorded only after the replacement push completed
        return o_push(msg)
    worker.push_bus = boundary_push
    try:
        state["inject"] = "repl-1"
        worker.execute({"id": "repl-1", "job": "gdelt-fetch"})
        # 959at at-8: immediately after the repl-1 execution read the claim on the remote: the
        # surviving record must be attempt A2 (a path-exists check alone would also pass if the
        # replacement setup raised and the old A1 claim were still there).
        try:
            repl_claim = json.loads(_git("show", "queue:queue/claims/repl-1.json", cwd=bare))
        except Exception as _e:
            repl_claim = {"error": repr(_e)}
        state["inject"] = None
        worker.execute({"id": "own-1", "job": "gdelt-fetch"})
    finally:
        worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus = o_bus, o_exec, o_sec, o_push
    ls = _git("ls-tree", "-r", "--name-only", "queue", cwd=bare)
    check("959ar ap-13: the injection fired at the first push boundary", state["done"])
    check("959ar ap-13: queue/claims/repl-1.json (replacement) survives", "queue/claims/repl-1.json" in ls, ls)
    check("959at at-8: the surviving repl-1 claim on the remote belongs to attempt A2, not A1",
          repl_claim.get("attempt") == "A2", str(repl_claim))
    check("959ar ap-13: the admitted claim without a replacement is removed", "queue/claims/own-1.json" not in ls, ls)


@_git_isolated
def test_959af_6_7_8_10():
    _fixtures_env()
    # 6: a trailing "#/" leaves the text after the last slash empty; the parsed
    # basename still names a GKG archive, so the fragment is refused.
    win = ("20240501000000", "20240501235959")
    def val(lines):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_text(lines)
        try:
            return worker._validate_master_file(tf, "m", None, win)
        except ValueError as e:
            return str(e)
    U = "http://data.gdeltproject.org/gdeltv2/"
    A = "20240501000000.gkg.csv.zip"
    r = val("1 a %s%s#/\n" % (U, A))
    check("959af-6: a trailing '#/' on an in-window GKG entry is refused", isinstance(r, str) and "fragment" in r, str(r))
    r = val("1 a %s%s#frag\n" % (U, A))
    check("959af-6: a plain '#frag' is still refused", isinstance(r, str) and "fragment" in r, str(r))
    check("959af-6: the same URL without a fragment is valid", val("1 a %s%s\n" % (U, A)) == 1)
    # 7: done marker without a matches file is not a local checkpoint
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    a_ = _make_archive_run("2026-11-26", "100000", "x", "p7-1", "SNAP-A\n")
    b_ = _make_archive_run("2026-11-27", "100000", "x", "p7-1", "SNAP-B\n")
    job = {"id": "p7-1", "job": fix}
    wd = worker.OUT / "t959af-7a"; _local_state(wd, "LOCAL\n", binding=_rel(b_), matches=False)
    res, seen = _run_capture(job, wd, lambda c: _Res())
    check("959af-7: done marker with no matches.jsonl is not reused locally; the published snapshot is restored",
          seen["state_text"] == "SNAP-B\n", str(seen["state_text"]))
    wd = worker.OUT / "t959af-7b"; _local_state(wd, "LOCAL\n", binding=_rel(b_), matches=True)
    res, seen = _run_capture(job, wd, lambda c: _Res())
    check("959af-7: a zero-byte matches.jsonl with the marker is a valid local checkpoint", seen["state_text"] == "LOCAL\n", str(seen["state_text"]))
    # 8: the master-download-failed branch publishes a trimmed copy, the local file keeps its tail
    jid = "p8-mdf"
    _make_archive_run("2026-11-27", "110000", "x", jid, "f0\n", matches='{"c": 1}\n', mode="live",
                      config={"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501235959", "out": "/o"}})
    def boom(req, timeout=300):
        raise OSError("down")
    o_url = worker.urlopen; worker.urlopen = boom
    try:
        wd = worker.OUT / "t959af-8"; wd.mkdir(parents=True, exist_ok=True)
        # the restore happens inside the run; afterwards add a partial tail locally and rerun with it as the checkpoint
        res = worker.run_gdelt_fetch({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}, wd)
        loc = wd / "gdelt-out" / "matches.jsonl"
        with open(loc, "ab") as fh:
            fh.write(b'{"par')
        res = worker.run_gdelt_fetch({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}, wd)
    finally:
        worker.urlopen = o_url
    pub = (wd / "gdelt" / "matches.jsonl").read_bytes()
    check("959af-8: master-download-failed publishes complete records only (partial tail trimmed from the copy)",
          res == {"gdelt-fetch": "master-download-failed"} and pub == b'{"c": 1}\n', repr((res, pub)))
    check("959af-8: the local checkpoint file keeps its tail for the filter's recovery", loc.read_bytes().endswith(b'{"par'), repr(loc.read_bytes()))
    # 10: a non-GDELT job's workdir mkdir failure is re-raised; a gdelt-fetch one keeps the retryable path
    o_mk = Path.mkdir
    def pmk(self, *a, **k):
        if "t959af-10" in str(self):
            raise OSError("no space")
        return o_mk(self, *a, **k)
    o_begin, o_out = worker._begin_execution, worker.OUT
    worker._begin_execution = lambda job: True
    Path.mkdir = pmk
    err = None
    try:
        try:
            worker._execute_body({"id": "t959af-10", "job": "unknown-job-kind"})
        except OSError as e:
            err = e
    finally:
        Path.mkdir = o_mk
        worker._begin_execution = o_begin
    check("959af-10: a non-GDELT job's workdir OSError is re-raised for the cycle logger", err is not None and "no space" in str(err), str(err))


@_git_isolated
def test_execute_releases_bus_claim_for_incomplete_run():
    """execute() level: an incomplete run stops the refresh thread and the
    bus claim is gone from origin/queue; a finished run keeps its claim."""
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-bus-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "queue", str(bare))
    _git("init", "-b", "queue", str(seed))
    (seed / "queue" / "claims").mkdir(parents=True)
    for jid in ("inc-1", "fin-1"):
        # 959af-9: the release is own-claim + attempt bound, so the fixture
        # claim names this host and an attempt.
        (seed / "queue" / "claims" / (jid + ".json")).write_text(json.dumps({"worker": os.uname().nodename, "attempt": "A-" + jid}))
    _git("add", "-A", cwd=seed); _git("commit", "-m", "seed", cwd=seed)
    _git("push", str(bare), "queue:queue", cwd=seed)
    bus = base / "bus"
    _git("clone", "--branch", "queue", str(bare), str(bus))
    _git("config", "user.name", "t", cwd=bus); _git("config", "user.email", "t@example.invalid", cwd=bus)
    o_bus, o_exec, o_sec = worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS
    import threading
    worker.BUS = bus
    worker.CLAIM_REFRESH_SECONDS = 3600
    seen = {}
    def _refresh_threads():
        return [t for t in threading.enumerate() if getattr(t, "_target", None) is not None
                and t._target.__name__ == "refresh" and t.is_alive()]
    def fake_exec(job):
        seen.setdefault("running", {})[job["id"]] = list(_refresh_threads())
        seen["refresh_threads_running"] = sum(1 for t in threading.enumerate() if t.daemon and t.is_alive())
        return "incomplete" if job["id"] == "inc-1" else None
    worker._execute = fake_exec
    try:
        worker.execute({"id": "inc-1", "job": "gdelt-fetch"})
        # checked immediately after the incomplete execution returns, before the finished one starts
        inc_threads = seen["running"]["inc-1"]
        inc_stopped = bool(inc_threads) and all(not t.is_alive() for t in inc_threads)
        worker.execute({"id": "fin-1", "job": "gdelt-fetch"})
    finally:
        worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS = o_bus, o_exec, o_sec
    ls = _git("ls-tree", "-r", "--name-only", "queue", cwd=bare)
    check("incomplete run's bus claim removed from origin/queue", "queue/claims/inc-1.json" not in ls)
    check("finished run keeps the existing completion path (claim untouched here)", "queue/claims/fin-1.json" in ls)
    check("incomplete run's own refresh thread was captured and stopped right after it returned", inc_stopped)
    check("the refresh thread was running while the job executed", seen["refresh_threads_running"] >= 1)

@_git_isolated
def test_1158_incomplete_release_names_the_status():
    """Issue #1158 F9-C follow-up: an incomplete run's bus claim release names
    WHY the attempt ended. The message used to be the same bare
    "incomplete run" for every cause, so a claim/release bounce on the queue
    said nothing about what refused the job."""
    # (1) the helper records the status and returns the outcome word.
    check("1158: _incomplete records the status and returns the outcome word",
          worker._incomplete({"id": "st-1"}, "disk-preflight-failed") == "incomplete"
          and worker._INCOMPLETE_STATUS.get("st-1") == "disk-preflight-failed",
          str(worker._INCOMPLETE_STATUS))
    worker._INCOMPLETE_STATUS.pop("st-1", None)
    check("1158: a non-dict job or a non-string status records nothing and still returns the outcome",
          worker._incomplete(None, "x") == "incomplete"
          and worker._incomplete({"id": "st-2"}, 17) == "incomplete"
          and worker._INCOMPLETE_STATUS.get("st-2") is None,
          str(worker._INCOMPLETE_STATUS))
    worker._INCOMPLETE_STATUS.pop("st-2", None)
    # (2) execute() carries it into the release commit on the bus.
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-bus-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "queue", str(bare))
    _git("init", "-b", "queue", str(seed))
    (seed / "queue" / "claims").mkdir(parents=True)
    for jid in ("inc-2", "inc-3"):
        (seed / "queue" / "claims" / (jid + ".json")).write_text(
            json.dumps({"worker": os.uname().nodename, "attempt": "A-" + jid}))
    _git("add", "-A", cwd=seed); _git("commit", "-m", "seed", cwd=seed)
    _git("push", str(bare), "queue:queue", cwd=seed)
    bus = base / "bus"
    _git("clone", "--branch", "queue", str(bare), str(bus))
    _git("config", "user.name", "t", cwd=bus); _git("config", "user.email", "t@example.invalid", cwd=bus)
    o_bus, o_exec, o_sec = worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS
    worker.BUS, worker.CLAIM_REFRESH_SECONDS = bus, 3600

    def fake_exec(job):
        if job["id"] == "inc-2":
            return worker._incomplete(job, "disk-preflight-failed")
        return "incomplete"          # no recorded status: the old message stays
    worker._execute = fake_exec
    try:
        worker.execute({"id": "inc-2", "job": "gdelt-fetch"})
        # read the release commit now: the second execution adds a newer one
        s2 = _git("log", "-1", "--format=%s", "queue", cwd=bare).strip()
        worker.execute({"id": "inc-3", "job": "gdelt-fetch"})
    finally:
        worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS = o_bus, o_exec, o_sec
    check("1158: the release commit names the status",
          s2 == "release claim inc-2 (incomplete run: disk-preflight-failed)", s2)
    subjects = _git("log", "--format=%s", "-3", "queue", cwd=bare).splitlines()
    check("1158: an attempt with no recorded status keeps the old message",
          "release claim inc-3 (incomplete run)" in subjects, str(subjects))
    check("1158: the status entry is consumed by the release, not left behind",
          "inc-2" not in worker._INCOMPLETE_STATUS, str(worker._INCOMPLETE_STATUS))


def test_959v_timeout_publishable_only_when_window_bound():
    _fixtures_env()
    _ensure_remote()   # 959w F2: the archive lookup must not reach a developer's archive
    base = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    def make(cfg, macro=None, with_out=True, rows=("matches.jsonl",)):
        def runner(cmd):
            out = Path(_tok(cmd, "--out"))
            for _fn in rows:
                (out / _fn).write_text('{"a": 1}\n')
            st = Path(_tok(cmd, "--state"))
            # 959ad-3: a macro-only run completes a MACRO file (macro_done.txt),
            # never a company done.txt with no matches.jsonl.
            (st / ("macro_done.txt" if tuple(rows) == ("macro_matches.jsonl",) else "done.txt")).write_text("f1\n")
            # 959z N5: a positive timeout checkpoint carries a complete channel
            # config, `out` included, or the next worker cannot restore it.
            def full(c):
                return dict(c, out=str(out)) if (with_out and isinstance(c, dict) and "start" in c) else c
            if cfg is not None:
                (st / "config.json").write_text(cfg if isinstance(cfg, str) else json.dumps(full(cfg)))
            if macro is not None:
                (st / "macro_config.json").write_text(json.dumps(full(macro)))
            raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
        return runner
    _dg = worker._gdelt_input_digests()
    _a, _t = {_dg["config.json"][0]: _dg["config.json"][1]}, {_dg["macro_config.json"][0]: _dg["macro_config.json"][1]}
    cases = [("bound", dict(_a, start="20240501000000", end="20240501000000"), "timeout"),
             ("no config", None, "timeout-unbound"),
             ("unreadable config", "{not json", "timeout-unbound"),
             ("config without window", {"x": 1}, "timeout-unbound"),
             ("other window", dict(_a, start="20240601000000", end="20240601000000"), "timeout-unbound")]
    okc = dict(_a, start="20240501000000", end="20240501000000")
    badc = dict(_t, start="20240601000000", end="20240601000000")
    okm = dict(_t, start="20240501000000", end="20240501000000")
    # 959aa N4: the old case "macro config only, bound -> timeout" wrote matches.jsonl rows with no config.json,
    # which restore refuses (959u F3); it is now timeout-unbound. The macro-only timeout that IS restorable carries
    # macro_matches.jsonl rows only.
    macro_cases = [("macro config only, bound, macro rows only", None, okm, "timeout", ("macro_matches.jsonl",)),
                   ("macro config only, bound, but matches.jsonl rows", None, okm, "timeout-unbound", ("matches.jsonl",)),
                   ("bound config + other-window macro config", okc, badc, "timeout-unbound", ("matches.jsonl",))]
    for i, (label, cfg, want) in enumerate(cases):
        res, _ = _run_capture({"id": "v-f7-%d" % i, "job": base}, worker.OUT / ("t959v-f7-%d" % i), make(cfg))
        check("959v F7: timeout with %s -> %s" % (label, want), res == {"gdelt-fetch": want}, str(res))
    for j, (label, cfg, macro, want, rws) in enumerate(macro_cases):
        res, _ = _run_capture({"id": "v-f7m-%d" % j, "job": base}, worker.OUT / ("t959v-f7m-%d" % j), make(cfg, macro, rows=rws))
        check("959v F7: timeout with %s -> %s" % (label, want), res == {"gdelt-fetch": want}, str(res))
        if j == 0:
            # 959ad-3 / 959ag-4: PUBLISH this run's workdir to the local archive
            # and restore THAT run, so the test fails if publish() stops copying
            # macro_matches.jsonl into gdelt/.
            _wd = worker.OUT / ("t959v-f7m-%d" % j)
            _stf = {f.name: f.read_text() for f in (_wd / "gdelt-state").iterdir() if f.is_file()}
            _of = {f.name: f.read_text() for f in (_wd / "gdelt-out").iterdir() if f.is_file()}
            _wn = ("20240501000000", "20240501000000")
            _pj = {"id": "v-f7m-%d" % j, "job": base}
            _psha = worker.publish(_pj, _wd, {"job": base})
            check("959ag-4: the macro-only timeout run was published", bool(_psha), str(_psha))
            _rd = worker.OUT / "t959ad-3-restore"; _rd.mkdir(parents=True, exist_ok=True)
            try:
                _rv = worker._gdelt_restore_remote(worker.ROOT / "archive-push", "v-f7m-%d" % j, _rd / "st", _rd / "out",
                                                   mode="fixtures", window=_wn, digests=_dg); _re = None
            except worker.GdeltRestoreMismatch as e:
                _rv, _re = None, str(e)
            check("959ad-3: the macro-only timeout checkpoint is accepted by restore (a real restore result)",
                  _re is None and _rv is not None, str((_re, _rv)))
            _mt, _md = _rd / "out" / "macro_matches.jsonl", _rd / "st" / "macro_done.txt"
            check("959ad-3: the restored output has macro_done.txt and macro_matches.jsonl with the produced bytes",
                  _mt.is_file() and _md.is_file() and _mt.read_text() == _of.get("macro_matches.jsonl")
                  and _md.read_text() == _stf.get("macro_done.txt"),
                  str((_mt.is_file(), _md.is_file(), _of.get("macro_matches.jsonl"), _stf.get("macro_done.txt"))))
    # 959w F2: with a bus URL set and no archive checkout, the run must not clone
    prev_url = os.environ.get("GATOR_BUS_URL")
    os.environ["GATOR_BUS_URL"] = "/nonexistent/developer-archive.git"
    o_sh2, cl = worker.sh, []
    def spy2(cmd, *a, **k):
        cl.append(cmd)
        return o_sh2(cmd, *a, **k)
    worker.sh = spy2
    try:
        res, _seen_f2 = _run_capture({"id": "w-f2", "job": base}, worker.OUT / "t959w-f2", make(okc))
    finally:
        worker.sh = o_sh2
        if prev_url is None:
            os.environ.pop("GATOR_BUS_URL", None)
        else:
            os.environ["GATOR_BUS_URL"] = prev_url
    # 959am-5: an existing-checkout control: the checkout exists before the call, so a
    # clone attempt (even one _run_capture blocks before spy2 records it) is a failure.
    check("959w F2: the timeout case runs against the local archive stub: no clone, status timeout",
          res == {"gdelt-fetch": "timeout"} and not any("git clone" in c for c in cl)
          and _seen_f2["blocked"] == [], str((res, [c for c in cl if "clone" in c], _seen_f2["blocked"])))
    check("959v F7: timeout-unbound is a no-publish status and not incomplete-archived",
          worker._gdelt_no_publish("timeout-unbound") and "timeout-unbound" not in worker.GDELT_INCOMPLETE)

def test_959am_local_pair_and_progress_idempotence():
    import shutil
    _fixtures_env()
    base = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # am-8: a local-only checkpoint (no published snapshot for this job id) whose
    # done ledger lists an archive but whose matches file is missing must not run the filter
    ran = []
    def runner(cmd):
        ran.append(cmd)
        return _Res()
    wd = worker.OUT / "t959am-8"
    shutil.rmtree(wd, ignore_errors=True)
    (wd / "gdelt-state").mkdir(parents=True); (wd / "gdelt-out").mkdir(parents=True)
    (wd / "gdelt-state" / "done.txt").write_text("a.gkg.csv.zip\n")
    _bound_config(wd)
    res, _s = _run_capture({"id": "am-8", "job": base}, wd, runner)
    check("959am-8: done marks without a matches file stop before the filter, nothing published",
          res == {"gdelt-fetch": "local-pair-incomplete"} and ran == [] and worker._gdelt_no_publish(res["gdelt-fetch"]), str((res, ran)))
    (wd / "gdelt-out" / "matches.jsonl").write_text("")   # a present zero-byte file is a complete pair
    res, _s = _run_capture({"id": "am-8", "job": base}, wd, runner)
    check("959am-8: a complete pair with a zero-byte matches file is reused and the filter runs",
          res != {"gdelt-fetch": "local-pair-incomplete"} and len(ran) == 1, str((res, ran)))
    # 959ap-3: the SAME zero-byte fixture WITHOUT a bound config is not reusable: the real filter
    # refuses to bind a new config over a completion ledger, so dispatch must stop before launch
    # with a retryable no-publish result (both channels), while a fresh channel is untouched.
    for chan, ledger, ofile, jid in (("company", "done.txt", "matches.jsonl", "ap3c"),
                                     ("macro", "macro_done.txt", "macro_matches.jsonl", "ap3m")):
        wd3 = worker.OUT / ("t959ap3-" + chan)
        shutil.rmtree(wd3, ignore_errors=True)
        (wd3 / "gdelt-state").mkdir(parents=True); (wd3 / "gdelt-out").mkdir(parents=True)
        (wd3 / "gdelt-state" / ledger).write_text("a.gkg.csv.zip\n")
        (wd3 / "gdelt-out" / ofile).write_text("")
        ran[:] = []
        res, _s = _run_capture({"id": jid, "job": base}, wd3, runner)
        # 1141: a ledger with no bound config is quarantined (ledger kept as
        # evidence) and the run continues on a clean state, so the filter
        # launches against an EMPTY ledger rather than refusing the pair.
        check("959ap-3 (%s): completed archives with no bound config are quarantined, then the filter runs" % chan,
              len(ran) == 1 and (wd3 / ".gdelt-selfheal.json").exists(), str((res, ran)))
    wd4 = worker.OUT / "t959ap3-fresh"
    shutil.rmtree(wd4, ignore_errors=True)
    (wd4 / "gdelt-state").mkdir(parents=True); (wd4 / "gdelt-out").mkdir(parents=True)
    (wd4 / "gdelt-state" / "done.txt").write_text("")   # a fresh channel: empty ledger, no config
    ran[:] = []
    res, _s = _run_capture({"id": "ap3f", "job": base}, wd4, runner)
    check("959ap-3: a fresh channel with no completed archives is not rejected (filter runs)",
          len(ran) == 1 and not worker._gdelt_no_publish(res.get("gdelt-fetch")), str((res, ran)))
    wd2 = worker.OUT / "t959am-8m"
    shutil.rmtree(wd2, ignore_errors=True)
    (wd2 / "gdelt-state").mkdir(parents=True); (wd2 / "gdelt-out").mkdir(parents=True)
    (wd2 / "gdelt-state" / "macro_done.txt").write_text("a.gkg.csv.zip\n")
    _bound_config(wd2, macro=True)
    ran[:] = []
    res, _s = _run_capture({"id": "am-8m", "job": base}, wd2, runner)
    check("959am-8: macro_done.txt without macro_matches.jsonl is an incomplete pair too",
          res == {"gdelt-fetch": "local-pair-incomplete"} and ran == [], str((res, ran)))
    # am-10: progress is idempotent by publication id
    jid = "am-10"
    worker._gdelt_progress_clear(jid)
    r1 = worker._gdelt_note_incomplete(jid, 124, pub_id="P1")
    r2 = worker._gdelt_note_incomplete(jid, 124, pub_id="P1")
    check("959am-10: the same publication replayed counts no stall", r1["stalls"] == 0 and r2["stalls"] == 0, str((r1, r2)))
    r3 = worker._gdelt_note_incomplete(jid, 124, pub_id="P2")
    check("959am-10: a distinct later publication with no progress is a stall", r3["stalls"] == 1, str(r3))
    r4 = worker._gdelt_note_incomplete(jid, 124, pub_id="P2")
    check("959am-10: replaying that one adds nothing", r4["stalls"] == 1, str(r4))
    worker._gdelt_progress_clear(jid)


def test_timeout_with_truncated_utf8_record():
    _fixtures_env()
    job = {"id": "to-utf8", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    def runner(cmd):
        out = Path(_tok(cmd, "--out"))
        (out / "matches.jsonl").write_bytes(b'{"a": 1}\n{"a": "\xd8')   # cut inside a 2-byte character
        (out / "macro_matches.jsonl").write_bytes(b'{"m": "\xe2\x82')   # cut inside a 3-byte character
        (Path(_tok(cmd, "--state")) / "config.json").write_text(json.dumps({"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501000000", "out": _tok(cmd, "--out")}))
        # 959aa N4: macro rows need their own macro_config.json to be publishable (restorable)
        _dgm = worker._gdelt_input_digests()["macro_config.json"]
        (Path(_tok(cmd, "--state")) / "macro_config.json").write_text(json.dumps({_dgm[0]: _dgm[1], "start": "20240501000000", "end": "20240501000000", "out": _tok(cmd, "--out")}))
        raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
    wd = worker.OUT / "t959-utf8"
    res, _ = _run_capture(job, wd, runner)
    check("truncated multibyte record does not stop the timeout status", res == {"gdelt-fetch": "timeout"})
    data = json.loads((wd / "gdelt" / "gdelt_fetch.json").read_text())
    # 959ae-9: this used to expect 2 and 1 (counting the unterminated tail), which
    # encoded the bug. Only complete records are published and counted now.
    check("959ae-9: only complete records are counted (1 company record, 0 macro)", data["matches"] == 1 and data["macro_matches"] == 0, str(data))
    check("959ae-9: the published copies carry no partial tail, complete records preserved",
          (wd / "gdelt" / "matches.jsonl").read_bytes() == b'{"a": 1}\n'
          and (wd / "gdelt" / "macro_matches.jsonl").read_bytes() == b"")
    check("959ae-9: the local checkpoint keeps its tail for the filter's own recovery",
          (wd / "gdelt-out" / "matches.jsonl").read_bytes() == b'{"a": 1}\n{"a": "\xd8')

_PUB_SEQ = [0]


def _progress_run(jid, files_done, status="budget-exhausted", absent=None, transient=None, pubs=None, mark_done=None):
    """One incomplete run through _execute with the fetch and publish stubbed."""
    _fixtures_env()
    _ensure_remote()   # 959z N4: without archive availability _execute skips publish() and the stub
    o_pub, o_md, o_run = worker.publish, worker._mark_done, worker.run_gdelt_fetch
    def fake_run(job, wd):
        g = Path(wd) / "gdelt"; g.mkdir(parents=True, exist_ok=True)
        side = {"files_done": files_done, "macro_files_done": 0}
        if absent is not None:
            side["absent_files"] = absent
        if transient is not None:
            side["transient_files"] = transient
        (g / "gdelt_fetch.json").write_text(json.dumps(side))
        return {"gdelt-fetch": status}
    _PUB_SEQ[0] += 1
    _sha = "sha-%d" % _PUB_SEQ[0]   # 959am-10: each stubbed publication is a DISTINCT publication
    worker.publish = lambda job, wd, m: (pubs.append(jid) if pubs is not None else None) or _sha
    # A caller-owned spy stays ACTIVE during the run (a wrong _mark_done call
    # must be visible to it); the default stays a no-op.
    worker._mark_done = mark_done if mark_done is not None else (lambda job, sha, extra=None, attempt=None, recover=False: True)
    worker.run_gdelt_fetch = fake_run
    try:
        job = {"id": jid, "job": "gdelt-fetch --start 20200101000000 --end 20200131235959 --mode fixtures"}
        return worker._execute(job)
    finally:
        worker.publish, worker._mark_done, worker.run_gdelt_fetch = o_pub, o_md, o_run

def test_stuck_incomplete_job_yields_the_lane():
    jid = "stuck-1"
    worker._gdelt_progress_clear(jid)
    _progress_run(jid, 5)                      # first run: 5 files, progress
    check("first incomplete run with progress is not deferred", not worker._gdelt_deferred(jid))
    for i in range(worker.GDELT_STALL_LIMIT - 1):
        worker._intent_path(jid).unlink(missing_ok=True)
        _progress_run(jid, 5)
        check("stall %d below the limit: not yet deferred" % (i + 1), not worker._gdelt_deferred(jid))
    worker._intent_path(jid).unlink(missing_ok=True)
    _progress_run(jid, 5)
    check("after GDELT_STALL_LIMIT stalls the job is deferred", worker._gdelt_deferred(jid))
    rec = worker._gdelt_progress_read(jid)
    check("deferral lasts GDELT_DEFER_SECONDS",
          abs(rec["deferred_until"] - (time.time() + worker.GDELT_DEFER_SECONDS)) < 60)
    check("deferral expires", not worker._gdelt_deferred(jid, now_ts=time.time() + worker.GDELT_DEFER_SECONDS + 5))
    check("a later job is not deferred", not worker._gdelt_deferred("other-job"))
    src = Path(worker.__file__).read_text()
    m = src[src.index("def main():"):]
    check("main() skips a deferred job after the supersede handling and before claiming",
          m.index("_superseded_slot(") < m.index("if _gdelt_deferred(job_id):") < m.index("if not claimed(job_id):"))
    check("supersede handling for guard/watchdog slots is still present",
          '"ledger-guard"' in m and "_mark_superseded(" in m)
    worker._gdelt_progress_clear(jid)

def test_progressing_incomplete_job_resumes_and_is_not_demoted():
    jid = "prog-1"
    worker._gdelt_progress_clear(jid)
    total = 0
    for n in range(8):                          # 8 budget-limited runs, +71 files each
        worker._intent_path(jid).unlink(missing_ok=True)
        total += 71
        r = _progress_run(jid, total)
        check("progressing run %d signals a resume release" % (n + 1), r == "incomplete")
        check("progressing run %d is not deferred" % (n + 1), not worker._gdelt_deferred(jid))
    check("stalls stay at zero while progressing", worker._gdelt_progress_read(jid)["stalls"] == 0)
    # a stall run then a progress run resets the counter
    for _ in range(worker.GDELT_STALL_LIMIT - 1):
        worker._intent_path(jid).unlink(missing_ok=True); _progress_run(jid, total)
    worker._intent_path(jid).unlink(missing_ok=True); _progress_run(jid, total + 71)
    check("a run that advances resets the stalls", worker._gdelt_progress_read(jid)["stalls"] == 0 and not worker._gdelt_deferred(jid))
    # restore flow unchanged: own id first (covered by the restore tests); a completed job clears its record
    worker._intent_path(jid).unlink(missing_ok=True)
    _progress_run(jid, total + 142, status="ok")
    check("a completed run clears the progress record", worker._gdelt_progress_read(jid) is None)

def test_progress_total_never_decreases():
    jid = "mono-1"
    worker._gdelt_progress_clear(jid)
    worker._gdelt_note_incomplete(jid, 100)
    _r100 = worker._gdelt_progress_read(jid)
    check("first 100-file run recorded as progress",
          _r100["total"] == 100 and _r100["stalls"] == 0 and _r100["deferred_until"] == 0
          and _r100["written_at"] > 0 and "sha" in _r100, str(_r100))
    r = worker._gdelt_note_incomplete(jid, 0)          # e.g. a failure path reporting 0
    check("a lower total does not lower the stored total", r["total"] == 100)
    check("a lower total counts as a stall", r["stalls"] == 1)
    r = worker._gdelt_note_incomplete(jid, 100)        # repeat of the same 100
    check("a repeated 100-file total after the 0 run is a stall, not progress", r["stalls"] == 2 and r["total"] == 100)
    r = worker._gdelt_note_incomplete(jid, 100)
    check("repeated stalls reach the limit and defer", r["stalls"] == 3 and r["deferred_until"] > time.time())
    worker._gdelt_progress_clear(jid)
    worker._gdelt_note_incomplete(jid, 100)
    worker._gdelt_note_incomplete(jid, 100)
    r = worker._gdelt_note_incomplete(jid, 120)
    check("a genuinely higher total (120) resets stalls to 0 and raises the total", r["stalls"] == 0 and r["total"] == 120)
    worker._gdelt_progress_clear(jid)

@_git_isolated
def test_download_failure_reports_restored_progress():
    _fixtures_env()
    jid = "mdf-prog"
    done = "".join("f%d\n" % i for i in range(100))
    mdone = "".join("m%d\n" % i for i in range(7))
    d = _make_archive_run("2026-11-27", "100000", "x", jid, done,
                          matches='{"c": 1}\n{"c": 2}\n', macro='{"m": 1}\n',
                          config={"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501235959", "out": "/o"}}, mode="live")
    (d / "gdelt-state" / "macro_done.txt").write_text(mdone)
    _git("add", "-A", str(d), cwd=worker.ROOT / "archive-push"); _git("commit", "-m", "macro done", cwd=worker.ROOT / "archive-push")
    _git("push", "origin", "HEAD:archive", cwd=worker.ROOT / "archive-push")
    def boom(req, timeout=300):
        raise OSError("down")
    o_url = worker.urlopen; worker.urlopen = boom
    try:
        wd = worker.OUT / "t959-mdfprog"; wd.mkdir(parents=True, exist_ok=True)
        res = worker.run_gdelt_fetch({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}, wd)
    finally:
        worker.urlopen = o_url
    data = json.loads((wd / "gdelt" / "gdelt_fetch.json").read_text())
    check("download failure keeps its status", res == {"gdelt-fetch": "master-download-failed"})
    check("download failure reports the restored files_done and macro_files_done, not 0",
          data["files_done"] == 100 and data["macro_files_done"] == 7)
    check("download failure reports the restored match counts", data["matches"] == 2 and data["macro_matches"] == 1)
    # end to end: a 100-file run, then this failure, then the same 100-file run is a stall, not progress
    j2 = "mono-e2e"
    worker._gdelt_progress_clear(j2)
    _progress_run(j2, 107)
    worker._intent_path(j2).unlink(missing_ok=True)
    _progress_run(j2, data["files_done"] + data["macro_files_done"], status="master-download-failed")
    worker._intent_path(j2).unlink(missing_ok=True)
    _progress_run(j2, 107)
    check("after a failure run reporting restored progress, the unchanged run is stall 2", worker._gdelt_progress_read(j2)["stalls"] == 2)
    worker._gdelt_progress_clear(j2)

def test_absent_counts_as_progress():
    jid = "abs-prog"
    worker._gdelt_progress_clear(jid)
    _progress_run(jid, 10, absent=0)
    # budget-limited all-404 runs: done and macro_done unchanged, absent grows
    for n in range(worker.GDELT_STALL_LIMIT + 1):
        worker._intent_path(jid).unlink(missing_ok=True)
        _progress_run(jid, 10, absent=40 * (n + 1))
        check("all-404 run %d (absent grows) is progress, not a stall" % (n + 1),
              worker._gdelt_progress_read(jid)["stalls"] == 0 and not worker._gdelt_deferred(jid))
    top = worker._gdelt_progress_read(jid)["total"]
    check("stored total counts done + macro_done + absent", top == 10 + 40 * (worker.GDELT_STALL_LIMIT + 1))
    # a run with no new done, macro_done or absent is still a stall
    worker._intent_path(jid).unlink(missing_ok=True)
    _progress_run(jid, 10, absent=40 * (worker.GDELT_STALL_LIMIT + 1))
    check("a run with nothing new is a stall", worker._gdelt_progress_read(jid)["stalls"] == 1)
    # older sidecar without absent_files still works (counts as 0)
    worker._intent_path(jid).unlink(missing_ok=True)
    _progress_run(jid, 10)
    check("sidecar without absent_files reads as 0 and never lowers the stored total",
          worker._gdelt_progress_read(jid)["total"] == top and worker._gdelt_progress_read(jid)["stalls"] == 2)
    for _ in range(worker.GDELT_STALL_LIMIT):
        worker._intent_path(jid).unlink(missing_ok=True)
        _progress_run(jid, 10, absent=top - 10)
    check("repeated no-new runs defer after the stall limit", worker._gdelt_deferred(jid))
    worker._gdelt_progress_clear(jid)

@_git_isolated
def test_sidecar_reports_absent_both_paths():
    _fixtures_env()
    jid = "abs-side"
    done = "".join("f%d\n" % i for i in range(5))
    d = _make_archive_run("2026-11-27", "110000", "x", jid, done,
                          matches='{"c": 1}\n', macro='{"m": 1}\n',
                          config={"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501235959", "out": "/o"}},
                          extra_state={"absent.txt": "a1\na2\n\na3\n"}, mode="live")
    def boom(req, timeout=300):
        raise OSError("down")
    o_url = worker.urlopen; worker.urlopen = boom
    try:
        wd = worker.OUT / "t959-abs-mdf"; wd.mkdir(parents=True, exist_ok=True)
        res = worker.run_gdelt_fetch({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}, wd)
    finally:
        worker.urlopen = o_url
    data = json.loads((wd / "gdelt" / "gdelt_fetch.json").read_text())
    check("master-download-failed path reports the restored absent count (blank lines ignored)",
          res == {"gdelt-fetch": "master-download-failed"} and data["absent_files"] == 3)
    # normal path: filter stub persists absent identities in the state dir
    job = {"id": "abs-norm", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    def runner(cmd):
        st = Path(_tok(cmd, "--state"))
        st.mkdir(parents=True, exist_ok=True)
        (st / "absent.txt").write_text("n1\nn2\n")
        class P:
            returncode = 0; stdout = "gkg-filter-status unfinished=0 absent=2\n"; stderr = ""
        return P()
    wd2 = worker.OUT / "t959-abs-norm"
    res2, _ = _run_capture(job, wd2, runner)
    data2 = json.loads((wd2 / "gdelt" / "gdelt_fetch.json").read_text())
    check("normal path sidecar reports absent_files", data2.get("absent_files") == 2)

@_git_isolated
def test_959au_6_landed_cleanup_keeps_a_recovery_record():
    _fixtures_env()
    win = ("20240501000000", "20240501235959")
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    jid = "au-6"
    worker._gdelt_progress_clear(jid)
    o_pub, o_run, o_md, o_po = worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._gdelt_persist_claim_obligation
    ran = []
    worker.publish = lambda job, wd, m: None
    worker.run_gdelt_fetch = lambda job, wd: ran.append(1) or {"gdelt-fetch": "ok"}
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: True
    try:
        cp = worker._gdelt_candidate_path(jid); cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "unfinished",
                                  "mode": "fixtures", "publication_id": "pid-au6",
                                  "intent": "earlier-attempt-identity", "claim_attempt": "earlier"}))
        _make_archive_run("2026-11-27", "150100", "x", jid, "f1\n", matches="", window=win,
                          manifest={"publication_id": "pid-au6", "tools": {"gdelt-fetch": "unfinished"},
                                    "gdelt_fetch": {"files_done": 5, "macro_files_done": 2, "absent_files": 1, "transient_files": 1}})
        worker._gdelt_persist_claim_obligation = lambda j, c: False     # the obligation write fails
        r1 = worker._execute({"id": jid, "job": fix})
        pp = worker._gdelt_prepub_path(jid)
        rec1 = worker._gdelt_progress_read(jid) or {}
        pre = json.loads(pp.read_text()) if pp.exists() else {}
        check("959au au-6: a failed obligation write returns None, nothing re-acquired", r1 is None and not ran, str((r1, ran)))
        check("959au au-6: the landed candidate is KEPT (cleanup is replayable)", cp.exists())
        check("959au au-6: a recovery record bound to the current intent exists",
              pp.exists() and pre.get("intent") == worker._gdelt_intent_identity(jid) and worker._intent_path(jid).exists(), str(pre))
        check("959aw aw-8: the recovery record stores the verified landed total with the publication id",
              pre.get("landed_pub") == "pid-au6" and pre.get("landed_total") == 9, str(pre))
        check("959au au-6: progress counted once under the landed publication id (total 9, no stall)",
              rec1.get("total") == 9 and rec1.get("stalls") == 0 and rec1.get("last_pub") == "pid-au6", str(rec1))
        # storage recovers: the replay completes, counts no second stall and removes both records
        worker._gdelt_persist_claim_obligation = o_po
        r2 = worker._execute({"id": jid, "job": fix})
        rec2 = worker._gdelt_progress_read(jid) or {}
        check("959au au-6: the replay returns incomplete, clears the candidate and the recovery record, releases the intent",
              r2 == "incomplete" and not cp.exists() and not pp.exists() and not worker._intent_path(jid).exists(), str((r2, cp.exists(), pp.exists())))
        check("959au au-6: the replay counted no second stall", rec2.get("total") == 9 and rec2.get("stalls") == 0, str(rec2))
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._gdelt_persist_claim_obligation = o_pub, o_run, o_md, o_po


def test_959aw_recovery_claim_total_and_durable_progress():
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    jobs = ("aw3a", "aw3b", "aw8a", "aw8b", "aw9a")
    def setup(jid, claim, landed_pub=None, landed_total=None, unsafe=False):
        worker._intent_path(jid).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._intent_path(jid), json.dumps({"job": fix, "started": "x"}))
        d = worker.OUT / jid / "gdelt-state"; d.mkdir(parents=True, exist_ok=True)
        f_ = d / "done.txt"; f_.write_text("f1\n")
        od = worker.OUT / jid / "gdelt-out"; od.mkdir(parents=True, exist_ok=True)
        t = time.time() - 3600
        os.utime(f_, (t, t)); os.utime(d, (t, t)); os.utime(od, (t, t))
        worker._gdelt_candidate_clear(jid); worker._gdelt_progress_clear(jid)
        worker._local_claim_attempt = lambda j: claim
        worker._gdelt_prepub_mark(jid, landed_pub=landed_pub, landed_total=landed_total)
        if unsafe:
            worker._gdelt_prepub_mark_unsafe(jid)
        worker._local_claim_attempt = o_lca
    o_rc, o_lca = worker._release_claim, worker._local_claim_attempt
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: True
    try:
        # aw-3: the quarantine record carries the PRODUCING claim, not the one held at recovery time
        for jid, claim, want in (("aw3a", "claimA", "claimA"), ("aw3b", None, None)):
            setup(jid, claim, unsafe=True)
            worker._local_claim_attempt = lambda j: "claimB"      # a later attempt holds the job now
            try:
                r = worker._gdelt_recover_prepub(jid)
            finally:
                worker._local_claim_attempt = o_lca
            qrec = worker.JOB_STATE / "gdelt-quarantine" / ("%s.pending.json" % jid)
            got = json.loads(qrec.read_text()) if qrec.exists() else None
            check("959aw aw-3: %s the recovered quarantine record names the producing claim (%r), never the claim held now" % (jid, want),
                  got is not None and got.get("claim_attempt") == want, str((r, got)))
            qrec.unlink(missing_ok=True)
        # aw-8: recovery stores the verified total with the publication id; the later replay is a no-op
        setup("aw8a", "c", landed_pub="pidA", landed_total=124)
        r = worker._gdelt_recover_prepub("aw8a")
        rec = worker._gdelt_progress_read("aw8a") or {}
        check("959aw aw-8: recovery stored total 124 under the publication id, no spurious stall",
              r == ("recovered",) and rec.get("total") == 124 and rec.get("last_pub") == "pidA" and rec.get("stalls") == 0, str((r, rec)))
        rep = worker._gdelt_note_incomplete("aw8a", 124, pub_id="pidA")
        check("959aw aw-8: the replay after 124 was saved is a no-op", rep == rec, str((rep, rec)))
        # total not recorded: progress is not written with a bogus 0 under the publication id
        setup("aw8b", "c", landed_pub="pidB")
        r = worker._gdelt_recover_prepub("aw8b")
        rec = worker._gdelt_progress_read("aw8b")
        check("959aw aw-8: with no recorded total recovery does not store a 0 under the publication id, so the replay can store the real total",
              r == ("recovered",) and not rec, str((r, rec)))
        rep = worker._gdelt_note_incomplete("aw8b", 124, pub_id="pidB")
        check("959aw aw-8: the later replay stores 124", rep and rep.get("total") == 124 and rep.get("stalls") == 0, str(rep))
        # aw-9: the progress record is fsynced (file and parent dir) and a failed write is reported as None
        worker._gdelt_progress_clear("aw9a")
        wrote = []
        o_wr = worker._write_receipt
        def spy(path, text):
            wrote.append(Path(path).name)
            return o_wr(path, text)
        worker._write_receipt = spy
        try:
            rec = worker._gdelt_note_incomplete("aw9a", 5, pub_id="p9")
        finally:
            worker._write_receipt = o_wr
        check("959aw aw-9: the progress record is written through the fsyncing receipt writer",
              rec is not None and wrote == [worker._gdelt_progress_path("aw9a").name], str((rec, wrote)))
        syncs = []
        o_fd, o_fs = worker._fsync_dir, os.fsync
        worker._fsync_dir = lambda d: syncs.append(str(d)) or o_fd(d)
        try:
            worker._gdelt_progress_clear("aw9a")
            worker._gdelt_note_incomplete("aw9a", 6, pub_id="p9b")
        finally:
            worker._fsync_dir = o_fd
        check("959aw aw-9: the progress directory is fsynced", str(worker._gdelt_progress_path("aw9a").parent) in syncs, str(syncs))
        def failing(path, text):
            raise OSError("disk full")
        worker._write_receipt = failing
        try:
            rec = worker._gdelt_note_incomplete("aw9a", 7, pub_id="p9c")
        finally:
            worker._write_receipt = o_wr
        check("959aw aw-9: a failed progress write returns None", rec is None, str(rec))
    finally:
        worker._release_claim, worker._local_claim_attempt = o_rc, o_lca
        for j in jobs:
            worker._intent_path(j).unlink(missing_ok=True)
            worker._gdelt_prepub_clear(j)
            worker._gdelt_candidate_clear(j)
            worker._gdelt_progress_clear(j)
            worker._gdelt_writer_path(j).unlink(missing_ok=True)


def test_959au_7_failed_publication_counts_one_stall():
    _fixtures_env()
    _ensure_remote()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    o_pub, o_run, o_md, o_po, o_pr = (worker.publish, worker.run_gdelt_fetch, worker._mark_done,
                                      worker._gdelt_persist_claim_obligation, worker._gdelt_candidate_probe)
    def run_stub(job, wd):
        st = Path(wd) / "gdelt-state"; st.mkdir(parents=True, exist_ok=True)
        (st / "done.txt").write_text("f1\n")
        return {"gdelt-fetch": "ok"}
    worker.publish = lambda job, wd, m: None        # the push fails
    worker.run_gdelt_fetch = run_stub
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: True
    try:
        # A: the obligation write fails, so the intent is kept; admission later verifies absence.
        jid = "au7a"; worker._gdelt_progress_clear(jid); worker._gdelt_note_incomplete(jid, 0)   # one prior stall
        worker._gdelt_persist_claim_obligation = lambda j, c: False
        r1 = worker._execute({"id": jid, "job": fix})
        s1 = (worker._gdelt_progress_read(jid) or {}).get("stalls")
        check("959au au-7: a failed push whose intent could not be released counts NO stall yet (still 1)", r1 is None and s1 == 1, str((r1, s1)))
        worker._gdelt_persist_claim_obligation = o_po
        worker._gdelt_candidate_probe = lambda j: ("absent",)
        worker._gdelt_reconcile_at_admission(jid)
        s2 = (worker._gdelt_progress_read(jid) or {}).get("stalls")
        check("959au au-7: admission verifying absence counts the failed publication once (2, not 3)", s2 == 2, str(s2))
        worker._gdelt_reconcile_at_admission(jid)
        check("959au au-7: a replay of that reconciliation counts no more", (worker._gdelt_progress_read(jid) or {}).get("stalls") == 2)
        # B: the intent is released at once: counted exactly once there
        worker._gdelt_candidate_probe = o_pr
        jid = "au7b"; worker._gdelt_progress_clear(jid); worker._gdelt_note_incomplete(jid, 0)
        r3 = worker._execute({"id": jid, "job": fix})
        s3 = (worker._gdelt_progress_read(jid) or {}).get("stalls")
        check("959au au-7: a failed push whose intent is released counts one stall (2)", r3 == "incomplete" and s3 == 2, str((r3, s3)))
        check("959au au-7: that stall is NOT keyed by the publication id (a later verified landed progress for it must still count)",
              "last_pub" not in (worker._gdelt_progress_read(jid) or {}), str(worker._gdelt_progress_read(jid)))
    finally:
        (worker.publish, worker.run_gdelt_fetch, worker._mark_done,
         worker._gdelt_persist_claim_obligation, worker._gdelt_candidate_probe) = o_pub, o_run, o_md, o_po, o_pr


@_git_isolated
def test_959ax_8_seed_is_git_env_isolated():
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-seed-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "archive", str(bare))
    hostile = base / "not-a-repo"
    saved = os.environ.get("GIT_DIR")
    os.environ["GIT_DIR"] = str(hostile)
    try:
        _seed_archive(bare, seed)
        restored = os.environ.get("GIT_DIR") == str(hostile)
    finally:
        if saved is None:
            os.environ.pop("GIT_DIR", None)
        else:
            os.environ["GIT_DIR"] = saved
    r = _sp.run(["git", "--git-dir", str(bare), "log", "--format=%s", "archive"], capture_output=True, text=True)
    check("959ax ax-8: the seed commit reaches the bare remote despite a hostile inherited GIT_DIR",
          r.returncode == 0 and r.stdout.split() == ["seed"] and not hostile.exists(), r.stdout + r.stderr)
    check("959ax ax-8: the caller's environment is restored afterwards", restored)


@_git_isolated
def test_959ax_worker_durability_and_probe():
    """959ax ax-10 (matching last_pub fsyncs the progress dir), ax-11 (a malformed or null done_sha256 is
    unknown, a well-formed non-matching one stays absent), ax-12 (a failed progress write keeps intent and
    candidate in both admission branches)."""
    _fixtures_env()
    _ensure_remote()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # ax-10
    jid = "ax10"
    worker._gdelt_progress_clear(jid)
    rec = worker._gdelt_note_incomplete(jid, 124, pub_id="P10")
    syncs = []
    o_fd = worker._fsync_dir
    worker._fsync_dir = lambda d: syncs.append(str(d))
    try:
        rep = worker._gdelt_note_incomplete(jid, 124, pub_id="P10")
    finally:
        worker._fsync_dir = o_fd
    check("959ax ax-10: a matching last_pub returns the stored record after syncing the progress directory",
          rep == rec and syncs == [str(worker._gdelt_progress_path(jid).parent)], str((rep, syncs)))
    def bad_sync(d):
        raise OSError("EIO")
    worker._fsync_dir = bad_sync
    try:
        rep2 = worker._gdelt_note_incomplete(jid, 124, pub_id="P10")
    finally:
        worker._fsync_dir = o_fd
    check("959ax ax-10: a failed directory sync in the matching branch returns None", rep2 is None, str(rep2))
    worker._gdelt_progress_clear(jid)
    # ax-11
    W = ("20240501000000", "20240501000000")
    jid = "ax11"
    _make_archive_run("2026-11-28", "100100", "x", jid, "f1\n", matches="", window=W,
                      manifest={"publication_id": "pid-ax11", "tools": {"gdelt-fetch": "ok"}})
    cp = worker._gdelt_candidate_path(jid)
    cp.parent.mkdir(parents=True, exist_ok=True)
    good = worker._gdelt_done_digest(b"f1\n")
    def probe_with(digest, **kw):
        d = {"done_sha256": digest, "status": "ok", "mode": "fixtures", "publication_id": "pid-ax11"}
        d.update(kw)
        cp.write_text(json.dumps(d))
        return worker._gdelt_candidate_probe(jid)
    try:
        r_ok = probe_with(good)
        check("959ax ax-11 control: a well-formed matching digest is landed", r_ok[0] == "landed", str(r_ok))
        for label, dg in (("null", None), ("short", "x"), ("63 hex", "0" * 63), ("uppercase", good.upper()), ("non-hex", "g" * 64), ("number", 7)):
            r_ = probe_with(dg)
            check("959ax ax-11: a %s done_sha256 is unknown, not absent" % label, r_ == ("unknown",), str(r_))
        d_ = json.loads(cp.read_text()); d_.pop("done_sha256"); cp.write_text(json.dumps(d_))
        r_ = worker._gdelt_candidate_probe(jid)
        check("959ax ax-11: a record with no done_sha256 key is unknown", r_ == ("unknown",), str(r_))
        r_ = probe_with("0" * 64)
        check("959ax ax-11: a well-formed digest that does not match stays absent", r_ == ("absent",), str(r_))
    finally:
        cp.unlink(missing_ok=True)
    # ax-12: admission, both branches, with the progress write failing then succeeding
    o_pub, o_run, o_md, o_po, o_pr, o_note = (worker.publish, worker.run_gdelt_fetch, worker._mark_done,
                                              worker._gdelt_persist_claim_obligation, worker._gdelt_candidate_probe,
                                              worker._gdelt_note_incomplete)
    def run_stub(job, wd):
        st = Path(wd) / "gdelt-state"; st.mkdir(parents=True, exist_ok=True)
        (st / "done.txt").write_text("f1\n")
        return {"gdelt-fetch": "ok"}
    worker.publish = lambda job, wd, m: None
    worker.run_gdelt_fetch = run_stub
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: True
    try:
        for branch, probe in (("verified-absent", ("absent",)),
                              ("landed-incomplete", ("landed", "unfinished", "t" * 40, 124, "pid-ax12"))):
            jid = "ax12" + branch[:3]
            worker._gdelt_progress_clear(jid)
            worker._gdelt_persist_claim_obligation = lambda j, c: False     # the push fails, intent and candidate stay
            worker._execute({"id": jid, "job": fix})
            worker._gdelt_persist_claim_obligation = o_po
            check("959ax ax-12 setup (%s): intent and candidate are on disk" % branch,
                  worker._intent_path(jid).exists() and worker._gdelt_candidate_path(jid).exists())
            worker._gdelt_candidate_probe = lambda j, _p=probe: _p
            worker._gdelt_note_incomplete = lambda *a, **k: None            # the progress write fails
            try:
                r_ = worker._gdelt_reconcile_at_admission(jid)
            finally:
                worker._gdelt_note_incomplete = o_note
            check("959ax ax-12: %s: a failed progress write returns unknown" % branch, r_ == ("unknown",), str(r_))
            check("959ax ax-12: %s: the intent and the candidate are kept" % branch,
                  worker._intent_path(jid).exists() and worker._gdelt_candidate_path(jid).exists())
            r2_ = worker._gdelt_reconcile_at_admission(jid)
            check("959ax ax-12: %s: once the write works the same reconciliation completes and cleans up" % branch,
                  r2_ == probe and not worker._gdelt_candidate_path(jid).exists(), str(r2_))
            # 959ay F8: healthy replay removes the intent too and lets the job through admission; this is checked
            # BEFORE any fixture cleanup (the unlink below is cleanup only)
            check("959ay F8: %s: the healthy replay removed the intent" % branch, not worker._intent_path(jid).exists())
            check("959ay F8: %s: the healthy replay leaves admission open (_done_or_pending falsy)" % branch,
                  not worker._done_or_pending(jid), str(worker._done_or_pending(jid)))
            # 959ay F9: the landed verdict records the verified total 124 with no stall; verified-absent records
            # total 0 and one stall (either field alone no longer satisfies the branch)
            _pg = worker._gdelt_progress_read(jid) or {}
            _want = (124, 0) if probe[0] == "landed" else (0, 1)
            check("959ay F9: %s: the recorded progress is total=%d stalls=%d" % (branch, _want[0], _want[1]),
                  (_pg.get("total"), _pg.get("stalls")) == _want, str(_pg))
            worker._intent_path(jid).unlink(missing_ok=True)   # cleanup only
            worker._gdelt_progress_clear(jid)
    finally:
        (worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._gdelt_persist_claim_obligation,
         worker._gdelt_candidate_probe, worker._gdelt_note_incomplete) = o_pub, o_run, o_md, o_po, o_pr, o_note


def test_959au_4_spawn_point_receipt():
    marker = Path(_test_tmp.mkdtemp()) / "ran.txt"
    cmd = "echo x > %s" % marker
    rec = Path(_test_tmp.mkdtemp()) / "w.json"
    # 959av av-6: a Popen spy; the normal launch is the positive control (spy sees it), the failure case requires zero calls
    popen_calls = []
    real_popen = worker.subprocess.Popen
    def spy_popen(*a, **k):
        popen_calls.append(a)
        return real_popen(*a, **k)
    worker.subprocess.Popen = spy_popen
    # normal: the pre-spawn record is replaced by the pgid record
    worker._GROUP_RECORD.path = str(rec)
    try:
        worker.sh_group("true")
    finally:
        worker._GROUP_RECORD.path = None
        worker.subprocess.Popen = real_popen
    check("959av av-6: positive control, a normal launch goes through the Popen spy exactly once", len(popen_calls) == 1, str(popen_calls))
    got = json.loads(rec.read_text())
    check("959au au-4: a normal run leaves the pgid record", isinstance(got.get("pgid"), int) and got["pgid"] > 1 and "spawning" not in got, str(got))
    # the pre-spawn write fails: nothing is launched, OSError (the caller's setup-io-failed)
    o_wr = worker._write_receipt
    def fail(path, text):
        raise OSError("disk")
    worker._write_receipt = fail
    worker._GROUP_RECORD.path = str(rec)
    popen_calls.clear()
    worker.subprocess.Popen = spy_popen
    try:
        try:
            worker.sh_group(cmd); raised = False
        except OSError:
            raised = True
    finally:
        worker._write_receipt = o_wr; worker._GROUP_RECORD.path = None
        worker.subprocess.Popen = real_popen
    check("959au au-4: a failed pre-spawn record raises OSError and the command never ran", raised and not marker.exists())
    check("959av av-6: a failed pre-spawn record means Popen was called ZERO times (not merely a marker not yet written)", popen_calls == [], str(popen_calls))
    # the post-spawn write fails: the pre-spawn record stays and reads as UNKNOWN (alive), not as never launched
    jid = "au4-unknown"
    wp = worker._gdelt_writer_path(jid); wp.parent.mkdir(parents=True, exist_ok=True)
    wp.unlink(missing_ok=True)
    n = [0]
    def second_fails(path, text):
        n[0] += 1
        if n[0] >= 2:
            raise OSError("disk")
        return o_wr(path, text)
    worker._write_receipt = second_fails
    worker._GROUP_RECORD.path = str(wp)
    try:
        worker.sh_group("true")
    finally:
        worker._write_receipt = o_wr; worker._GROUP_RECORD.path = None
    got = json.loads(wp.read_text())
    check("959au au-4: after a failed post-spawn write the record says spawning with no pgid", got.get("pgid") is None and got.get("spawning") is True, str(got))
    # 959av av-13 (existing check changed): the record now carries the attempt identity; the SAME process
    # reaped this child and its group tested empty, so nothing can write and the record resolves (False).
    check("959av av-13: the pre-spawn record carries token, boot, spawner", isinstance(got.get("token"), str) and got["token"] and got.get("spawner") == os.getpid(), str(got))
    check("959au au-4: _gdelt_filter_alive resolves to False once this process reaped the child (was: unknown forever)", worker._gdelt_filter_alive(jid) is False)
    # a legacy record without identity stays unknown
    wp.write_text(json.dumps({"pgid": None, "spawning": True}))
    check("959au au-4: a record WITHOUT identity stays unknown (True)", worker._gdelt_filter_alive(jid) is True)
    wp.unlink()
    check("959au au-4: with NO record the filter was never launched (False)", worker._gdelt_filter_alive(jid) is False)


def test_959av_13_pgid_null_receipt_resolves():
    _fixtures_env()
    import subprocess as _sp, uuid, signal
    jid = "av13"
    wp = worker._gdelt_writer_path(jid); wp.parent.mkdir(parents=True, exist_ok=True)
    cur = worker._boot_id()
    # a spawner that is gone: a finished child's pid
    dead = _sp.Popen("true", shell=True); dead.wait()
    tok = "avtok" + uuid.uuid4().hex
    env = dict(os.environ); env[worker._SPAWN_ENV] = tok
    live = _sp.Popen("sleep 30", shell=True, env=env, start_new_session=True)
    base = {"pgid": None, "spawning": True, "token": tok, "boot": cur, "spawner": dead.pid, "spawner_start": 1}
    try:
        wp.write_text(json.dumps(base))
        check("959av av-13: a filter of this attempt still runs (token in its environment) -> held", worker._gdelt_filter_alive(jid) is True)
        # spawner alive (this process, real start time), nothing reaped -> held even with no filter visible
        wp.write_text(json.dumps(dict(base, token="none" + tok, spawner=os.getpid(), spawner_start=worker._proc_starttime(os.getpid()))))
        check("959av av-13: the spawning worker is alive -> held", worker._gdelt_filter_alive(jid) is True)
        # spawner pid reused (start time differs) and no filter carries the token -> resolved
        wp.write_text(json.dumps(dict(base, token="none" + tok, spawner=os.getpid(), spawner_start=-5)))
        check("959av av-13: a reused spawner pid and no filter of the attempt -> resolved", worker._gdelt_filter_alive(jid) is False)
        # other boot -> resolved even though a process with the token exists
        wp.write_text(json.dumps(dict(base, boot="other-boot-id")))
        check("959av av-13: after a reboot (different boot id) the record resolves", worker._gdelt_filter_alive(jid) is False)
        # same boot, spawner gone, filter killed -> resolved
        wp.write_text(json.dumps(base))
        os.killpg(live.pid, signal.SIGKILL); live.wait()
        for _ in range(50):
            if not worker._proc_has_spawn_token(tok):
                break
            time.sleep(0.1)
        check("959av av-13: spawner gone and no filter carries the token -> resolved", worker._gdelt_filter_alive(jid) is False)
        # a record naming a spawner that cannot be told apart (no identity fields) stays unknown
        wp.write_text(json.dumps({"pgid": None, "spawning": True}))
        check("959av av-13: no identity fields -> unknown (True)", worker._gdelt_filter_alive(jid) is True)
        # malformed token type stays unknown
        wp.write_text(json.dumps(dict(base, token=7)))
        check("959av av-13: a non-string token -> unknown (True)", worker._gdelt_filter_alive(jid) is True)
    finally:
        try: os.killpg(live.pid, signal.SIGKILL)
        except OSError: pass
        wp.unlink(missing_ok=True)


def test_959av_12_progress_recorded_before_release():
    jid = "j-av12"
    worker._gdelt_progress_clear(jid)
    worker._intent_path(jid).unlink(missing_ok=True)
    seen = {}
    orig_rel = worker._gdelt_release_intent_with_obligation
    orig_clear = worker._gdelt_candidate_clear
    def spy_rel(j, sha=None, *a, **k):
        seen["at_release"] = worker._gdelt_progress_read(j)
        return orig_rel(j, sha, *a, **k)
    def spy_clear(j, *a, **k):
        seen.setdefault("at_clear", worker._gdelt_progress_read(j))
        return orig_clear(j, *a, **k)
    worker._gdelt_release_intent_with_obligation = spy_rel
    worker._gdelt_candidate_clear = spy_clear
    try:
        _progress_run(jid, 5)
    finally:
        worker._gdelt_release_intent_with_obligation = orig_rel
        worker._gdelt_candidate_clear = orig_clear
    check("959av av-12: premise: the published-incomplete path ran", "at_release" in seen, str(seen))
    check("959av av-12: the progress record exists BEFORE the intent is released", (seen.get("at_release") or {}).get("total") == 5, str(seen))
    check("959av av-12: the progress record exists BEFORE the candidate is cleared", (seen.get("at_clear") or {}).get("total") == 5, str(seen))
    check("959av av-12: it is keyed by the publication (last_pub set)", bool((worker._gdelt_progress_read(jid) or {}).get("last_pub")), str(worker._gdelt_progress_read(jid)))
    worker._gdelt_progress_clear(jid)
    # 959aw aw-9: a progress write that fails releases nothing and clears nothing
    jid = "j-aw9"
    worker._gdelt_progress_clear(jid)
    worker._intent_path(jid).unlink(missing_ok=True)
    seen9 = []
    o_rel, o_clear, o_note = worker._gdelt_release_intent_with_obligation, worker._gdelt_candidate_clear, worker._gdelt_note_incomplete
    worker._gdelt_release_intent_with_obligation = lambda j, *a, **k: seen9.append("release") or o_rel(j, *a, **k)
    worker._gdelt_candidate_clear = lambda j, *a, **k: seen9.append("clear") or o_clear(j, *a, **k)
    pubs9, notes9, state9 = [], [], {}
    def _note9(*a, **k):
        notes9.append(a[0] if a else None)   # 959de F-2188: the progress write was attempted after a publisher call
        return None                          # the durable write failed
    worker._gdelt_note_incomplete = _note9
    try:
        _progress_run(jid, 5, pubs=pubs9)
        # 959de F-2188: BEFORE fixture cleanup, the intent and candidate must still exist
        state9["intent"] = worker._intent_path(jid).exists()
        state9["candidate"] = worker._gdelt_candidate_path(jid).exists()
    finally:
        worker._gdelt_release_intent_with_obligation, worker._gdelt_candidate_clear, worker._gdelt_note_incomplete = o_rel, o_clear, o_note
        worker._intent_path(jid).unlink(missing_ok=True)
    check("959de F-2188: the publisher ran (a publication happened) before the failed progress write", pubs9 == [jid], str(pubs9))
    check("959de F-2188: _gdelt_note_incomplete was called (the failed progress write was reached)", notes9 == [jid], str(notes9))
    check("959aw aw-9: a failed progress write releases no intent and clears no candidate on the published-incomplete path", seen9 == [], str(seen9))
    check("959de F-2188: the intent and the candidate still exist after the failed progress write", state9.get("intent") is True and state9.get("candidate") is True, str(state9))
    worker._gdelt_progress_clear(jid)


@_git_isolated
def test_959au_5_transient_counts_complete_records_only():
    _fixtures_env()
    # the helper itself: terminated records only, then distinct; absent file is 0
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.txt"
        check("959au au-5: a missing ledger counts 0", worker._gdelt_distinct_terminated(p) == 0)
        for raw, want, why in ((b"", 0, "empty"), (b"a\nb\na\nc", 2, "unterminated final line not counted"),
                               (b"a\nb\na\nc\n", 3, "terminated final line counted, duplicate once"),
                               (b"a\n\n  b  \n \n", 2, "blank lines ignored, names stripped"),
                               (b"partial", 0, "only an unterminated fragment")):
            p.write_bytes(raw)
            check("959au au-5: %s" % why, worker._gdelt_distinct_terminated(p) == want, "%r -> %s" % (raw, worker._gdelt_distinct_terminated(p)))
    # both report paths: master-download-failed (restored state) and the normal path
    jid = "tr-side"
    done = "".join("f%d\n" % i for i in range(2))
    _make_archive_run("2026-11-27", "110000", "x", jid, done, matches='{"c": 1}\n', macro='{"m": 1}\n',
                      config={"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501235959", "out": "/o"}},
                      extra_state={"transient.txt": "t1\nt2\nt1\nt3"}, mode="live")
    def boom(req, timeout=300):
        raise OSError("down")
    o_url = worker.urlopen; worker.urlopen = boom
    try:
        wd = worker.OUT / "t959au5-mdf"; wd.mkdir(parents=True, exist_ok=True)
        worker.run_gdelt_fetch({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}, wd)
    finally:
        worker.urlopen = o_url
    data = json.loads((wd / "gdelt" / "gdelt_fetch.json").read_text())
    check("959au au-5: master-download-failed sidecar counts 2 distinct complete records, not 3",
          data.get("transient_files") == 2, str(data))
    job = {"id": "tr-norm", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    def runner(cmd):
        st = Path(_tok(cmd, "--state"))
        st.mkdir(parents=True, exist_ok=True)
        (st / "transient.txt").write_text("n1\nn2\nn1\nn3")
        class P:
            returncode = 0; stdout = "gkg-filter-status unfinished=0 absent=0\n"; stderr = ""
        return P()
    wd2 = worker.OUT / "t959au5-norm"
    _run_capture(job, wd2, runner)
    data2 = json.loads((wd2 / "gdelt" / "gdelt_fetch.json").read_text())
    check("959au au-5: normal-path sidecar counts 2 distinct complete records, not 3",
          data2.get("transient_files") == 2, str(data2))


class _Resp:
    """Streaming fake HTTP response; records every read size."""
    reads = []
    def __init__(self, b):
        import io as _io
        self.f = _io.BytesIO(b)
    def read(self, n=-1):
        _Resp.reads.append(n)
        return self.f.read(n)
    def __enter__(self): return self
    def __exit__(self, *a): return False

def test_959j_durability_and_failures():
    import contextlib
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # 1: every restored file and the binding are fsynced BEFORE the first swap rename,
    # and the parent directories are fsynced after the last one.
    _mk("j-sync", matches='{"ok": 1}\n', macro='{"m": 1}\n')
    wd = worker.OUT / "t959j-sync"
    events = []
    o_tree, o_dir, o_ren, o_fs = worker._fsync_tree, worker._fsync_dir, os.rename, os.fsync
    def tree(root):
        names = sorted(p.name for p in Path(root).rglob("*") if p.is_file())
        events.append(("tree", names))
        return o_tree(root)
    def ren(a, b, *x, **k):
        events.append(("rename", str(b)))
        return o_ren(a, b, *x, **k)
    worker._fsync_tree = tree
    worker._fsync_dir = lambda d: (events.append(("dir", str(d))), o_dir(d))[1]
    os.rename = ren
    try:
        res, seen = _run_capture({"id": "j-sync", "job": fix}, wd, lambda c: _Res())
    finally:
        worker._fsync_tree, worker._fsync_dir, os.rename = o_tree, o_dir, o_ren
    kinds = [e[0] for e in events]
    t = kinds.index("tree"); first_ren = kinds.index("rename")
    check("restored match files and the binding are fsynced before the swap",
          t < first_ren and {"matches.jsonl", "macro_matches.jsonl", worker.GDELT_BINDING, "done.txt"} <= set(events[t][1]))
    last_ren = len(kinds) - 1 - kinds[::-1].index("rename")
    after = {e[1] for e in events[last_ren + 1:] if e[0] == "dir"}
    check("the parent directories of both swapped directories are fsynced after the renames", str(wd) in after)
    # the helper really syncs every file and directory
    d = Path(_test_tmp.mkdtemp()); (d / "a").mkdir(); (d / "a" / "f").write_text("x"); (d / "g").write_text("y")
    n = []
    os.fsync = lambda fd: (n.append(fd), o_fs(fd))[1]
    try:
        o_tree(d)
    finally:
        os.fsync = o_fs
    check("_fsync_tree syncs 2 files and 2 directories (a, root)", len(n) == 4)
    # 2: a failing explicit --resume-from lookup after the own-ID lookup bound picked stops the run
    calls = []
    o_pick = worker._gdelt_pick_published_ranked
    def pick(arch, src, mode, strict=False, window=None, digests=None):
        # 959n F5: production passes window=(start, end); without the kwarg
        # the stub raised TypeError first and the check passed vacuously.
        # 959dh F9: the run path now takes the whole ranking, so the stub returns one.
        calls.append((src, window))
        if len(calls) == 1:
            return []
        raise RuntimeError("git failed")
    worker._gdelt_pick_published_ranked = pick
    try:
        res, seen = _run_capture({"id": "j-own", "job": fix + " --resume-from j-pred"}, worker.OUT / "t959j-pred", lambda c: _Res())
    finally:
        worker._gdelt_pick_published_ranked = o_pick
    check("959n F5: the own-ID lookup returned None, then the predecessor lookup was reached with the job window",
          calls == [("j-own", ("20240501000000", "20240501000000")), ("j-pred", ("20240501000000", "20240501000000"))], str(calls))
    check("a failing predecessor lookup is an unknown resume state: nothing runs", res == {"gdelt-fetch": "archive-check-failed"} and "cmd" not in seen)
    # 3: empty or invalid live master lists
    for body, label in ((b"", "empty"), (b"\n  \n", "blank"), (b"<html>oops</html>", "html"), (b"\xff\xfe", "undecodable")):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_bytes(body)
        try:
            worker._validate_master_file(tf); ok = False
        except Exception:
            ok = True
        check("master listing %s is rejected" % label, ok)
    good = b"123 abc http://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"
    tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_bytes(good)
    check("a valid listing passes", worker._validate_master_file(tf) == 1)
    livejob = "gdelt-fetch --start 20240501000000 --end 20240501000000"
    o_open = worker.urlopen
    goodt = b"123 abc http://data.gdeltproject.org/gdeltv2/20240501000000.translation.gkg.csv.zip\n"
    for body, want, nran in ((b"", "master-download-failed", 0), (good, "ok", 1)):
        ran = []
        worker.urlopen = lambda req, timeout=0, _b=body: _Resp(_stream_body(req, _b))
        try:
            res, seen = _run_capture({"id": "j-live%d" % nran, "job": livejob}, worker.OUT / ("t959j-live%d" % nran), lambda c: ran.append(c) or _Res())
        finally:
            worker.urlopen = o_open
        check("live master body %r -> %s, filter launched %d time(s)" % (body[:6], want, nran), res == {"gdelt-fetch": want} and len(ran) == nran)
    # 4: checkpoint I/O failures are distinct from refusals
    for rc, out, want in ((75, "gkg-filter-checkpoint-error safe=1 OSError\n", "checkpoint-io-incomplete"),
                          (75, "gkg-filter-checkpoint-error safe=0 OSError\n", "checkpoint-io-failed"),
                          (1, "state config mismatch\ngkg-filter-refusal\n", "refused"),
                          (1, "legacy\ngkg-filter-migration-refusal\ngkg-filter-refusal\n", "checkpoint-migration-required"),
                          (1, "note gkg-filter-migration-refusal x\ngkg-filter-refusal\n", "refused"),
                          (1, "Traceback (most recent call last):\nboom\n", "unexpected-exit-1"),
                          (137, "", "unexpected-exit-137"),
                          (-9, "", "unexpected-exit--9"),
                          (2, "usage: error\n", "unexpected-exit-2")):
        res, seen = _run_capture({"id": "j-ck%d-%s" % (rc, want), "job": fix}, worker.OUT / ("t959j-ck%d-%s" % (rc, want)), lambda c, rc=rc, out=out: _Res(rc, out))
        check("filter rc %d / %r -> %s" % (rc, out[:30], want), res == {"gdelt-fetch": want})
    check("959av av-11: checkpoint-migration-required publishes nothing and is NOT incomplete/terminal",
          "checkpoint-migration-required" in worker.GDELT_NO_PUBLISH and "checkpoint-migration-required" not in worker.GDELT_INCOMPLETE)
    check("checkpoint-io-incomplete is incomplete (archived, never queue-done); checkpoint-io-failed publishes nothing",
          "checkpoint-io-incomplete" in worker.GDELT_INCOMPLETE and "checkpoint-io-failed" in worker.GDELT_NO_PUBLISH
          and "checkpoint-io-failed" not in worker.GDELT_INCOMPLETE and "refused" not in worker.GDELT_INCOMPLETE)
    # 5: cleanup replay is bound to the intent it may remove
    jid = "j-bind"; ip = worker._intent_path(jid); ip.parent.mkdir(parents=True, exist_ok=True)
    ip.write_text('{"job": "A", "started": "t1"}')
    real_unlink = Path.unlink
    def failing(self, *a, **k):
        if self == ip:
            raise OSError("ro")
        return real_unlink(self, *a, **k)
    Path.unlink = failing
    try:
        worker._gdelt_release_intent(jid, "shaA")
    finally:
        Path.unlink = real_unlink
    mk = worker._gdelt_cleanup_marker(jid)
    check("the marker records the intent identity", json.loads(mk.read_text()).get("intent") == worker._gdelt_intent_identity(jid) is not None)
    ip.write_text('{"job": "A", "started": "t2"}')   # attempt B admitted after A's intent deletion was lost
    worker._gdelt_retry_cleanup(jid)
    check("a stale marker leaves B's intent intact and is dropped", ip.exists() and not mk.exists())
    ip.unlink(); ip.write_text('{"job": "A", "started": "t1"}')
    Path.unlink = failing
    try:
        worker._gdelt_release_intent(jid, "shaA")
    finally:
        Path.unlink = real_unlink
    o_rc = worker._release_claim
    worker._release_claim = lambda j, only_own=False, expect_attempt=False, status=None: True     # claim release has its own tests
    try:
        worker._gdelt_retry_cleanup(jid)
    finally:
        worker._release_claim = o_rc
    check("a matching marker retries A's cleanup", not ip.exists() and not mk.exists())
    # 6: repeated no-publish failures stall and defer, total never lowered, nothing published
    j6 = "j-nopub"; worker._gdelt_progress_clear(j6)
    pubs = []
    _progress_run(j6, 5, pubs=pubs); worker._intent_path(j6).unlink(missing_ok=True)
    o_pub, o_run = worker.publish, worker.run_gdelt_fetch
    worker.publish = lambda job, wd, m: pubs.append(1) or "sha"
    worker.run_gdelt_fetch = lambda job, wd: {"gdelt-fetch": "archive-check-failed"}
    rets = []
    try:
        for i in range(worker.GDELT_STALL_LIMIT):
            rets.append(worker._execute({"id": j6, "job": fix}))
            if i == 0:
                first_deferred = worker._gdelt_deferred(j6)
    finally:
        worker.publish, worker.run_gdelt_fetch = o_pub, o_run
    rec = worker._gdelt_progress_read(j6)
    check("no-publish failures publish nothing and release the claim", pubs == [pubs[0]] and rets == ["incomplete"] * worker.GDELT_STALL_LIMIT)
    check("first no-publish retry stays eligible; the stored total stays 5", first_deferred is False and rec["total"] == 5)
    check("repeated no-publish failures defer the job", worker._gdelt_deferred(j6) is True)
    # 959az2 F11: the no-publish branch persists the claim obligation BEFORE the intent goes; when that
    # write fails the intent is kept (the job is not reported incomplete).
    j7 = "j-nopub-oblig"; worker._gdelt_progress_clear(j7)
    o_pub, o_run, o_po = worker.publish, worker.run_gdelt_fetch, worker._gdelt_persist_claim_obligation
    worker.publish = lambda job, wd, m: "sha"
    worker.run_gdelt_fetch = lambda job, wd: {"gdelt-fetch": "archive-check-failed"}
    worker._gdelt_persist_claim_obligation = lambda *a, **k: False
    try:
        r7 = worker._execute({"id": j7, "job": fix})
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._gdelt_persist_claim_obligation = o_pub, o_run, o_po
    check("959az2 F11: an obligation that cannot be persisted keeps the intent and the attempt is not reported incomplete",
          worker._intent_path(j7).exists() and r7 != "incomplete", str((r7, worker._intent_path(j7).exists())))
    worker._intent_path(j7).unlink(missing_ok=True)
    # 959az2 F11 sibling (candidate-retain-failed): same obligation-first rule
    j8 = "j-retain-oblig"; worker._gdelt_progress_clear(j8)
    o_pub, o_run, o_po = worker.publish, worker.run_gdelt_fetch, worker._gdelt_persist_claim_obligation
    o_ens, o_ret = worker._gdelt_ensure_archive_checkout, worker._gdelt_candidate_retain
    worker.publish = lambda job, wd, m: "sha"
    worker.run_gdelt_fetch = lambda job, wd: {"gdelt-fetch": "ok"}
    worker._gdelt_ensure_archive_checkout = lambda *a, **k: True
    worker._gdelt_candidate_retain = lambda *a, **k: False
    worker._gdelt_persist_claim_obligation = lambda *a, **k: False
    try:
        r8 = worker._execute({"id": j8, "job": fix})
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._gdelt_persist_claim_obligation = o_pub, o_run, o_po
        worker._gdelt_ensure_archive_checkout, worker._gdelt_candidate_retain = o_ens, o_ret
    check("959az2 F11 sibling: candidate-retain-failed with an unpersistable obligation keeps the intent and is not reported incomplete",
          worker._intent_path(j8).exists() and r8 != "incomplete", str((r8, worker._intent_path(j8).exists())))
    worker._intent_path(j8).unlink(missing_ok=True)

def test_959j_more_asks():
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # (b) a VALID listing with no files in the requested window still succeeds
    other = b"123 abc http://data.gdeltproject.org/gdeltv2/20990101000000.gkg.csv.zip\n"
    ran = []
    o_open = worker.urlopen
    worker.urlopen = lambda req, timeout=0: _Resp(_stream_body(req, other))
    try:
        res, seen = _run_capture({"id": "j-win", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000"}, worker.OUT / "t959j-win", lambda c: ran.append(c) or _Res(0, "gkg-filter-status unfinished=0 absent=0\n"))
    finally:
        worker.urlopen = o_open
    check("a valid listing with no files in the window still succeeds (filter launched)", res == {"gdelt-fetch": "ok"} and len(ran) == 1)
    # (c) a retryable checkpoint failure is never marked done and keeps progress
    j = "j-ckprog"; worker._gdelt_progress_clear(j)
    done = []
    r = _progress_run(j, 4, status="checkpoint-io-incomplete", mark_done=lambda job, sha, extra=None, attempt=None, recover=False: done.append(sha))
    rec = worker._gdelt_progress_read(j)
    check("checkpoint-io-incomplete: not marked done, claim released for retry, progress total kept",
          not done and r == "incomplete" and rec["total"] == 4)

def test_959k():
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # F5: a post-swap sync failure moves the NEW state aside and restores the previous pair
    _fixtures_env()
    _mk("k-sw", matches='{"ok": 1}\n')
    wd = worker.OUT / "t959k-sw"; _local_state(wd, "LOCAL\n", binding="worker-runs/older/run")
    (wd / "gdelt-out").mkdir(parents=True, exist_ok=True)
    (wd / "gdelt-out" / "matches.jsonl").write_text('{"local": 1}\n')
    o_ren, o_dir = os.rename, worker._fsync_dir
    box = {"n": 0, "raised": False}
    def ren(a, b, *x, **k):
        box["n"] += 1
        return o_ren(a, b, *x, **k)
    def fdir(d):
        if box["n"] >= 4 and not box["raised"]:
            box["raised"] = True
            raise OSError("sync failed after the swap")
        return o_dir(d)
    os.rename, worker._fsync_dir = ren, fdir
    try:
        res, seen = _run_capture({"id": "k-sw", "job": fix}, wd, lambda c: _Res())
    finally:
        os.rename, worker._fsync_dir = o_ren, o_dir
    check("sync failure after the state install: rollback confirmed, previous pair back, run stops as unknown resume state",
          box["raised"] and res == {"gdelt-fetch": "archive-check-failed"} and "cmd" not in seen
          and (wd / "gdelt-state" / "done.txt").read_text() == "LOCAL\n"
          and (wd / "gdelt-out" / "matches.jsonl").read_text() == '{"local": 1}\n'
          and not (wd / "gdelt-state" / worker.GDELT_BINDING).read_text().count("k-sw"))
    # F5: rollback itself fails -> local reuse invalidated (no binding, no done markers)
    _mk("k-sw2", matches='{"ok": 1}\n')
    wd = worker.OUT / "t959k-sw2"; _local_state(wd, "LOCAL\n", binding="worker-runs/older/run")
    # 959ab F: old output too, so the swap makes 4 renames, the fdir hook fires and the rollback runs
    (wd / "gdelt-out").mkdir(parents=True, exist_ok=True)
    (wd / "gdelt-out" / "matches.jsonl").write_text('{"local": 1}\n')
    box = {"n": 0, "raised": False}
    def ren2(a, b, *x, **k):
        box["n"] += 1
        if Path(a).name == "prev-state":
            raise OSError("rollback rename failed")
        return o_ren(a, b, *x, **k)
    os.rename, worker._fsync_dir = ren2, fdir
    try:
        res, seen = _run_capture({"id": "k-sw2", "job": fix}, wd, lambda c: _Res())
    finally:
        os.rename, worker._fsync_dir = o_ren, o_dir
    st = wd / "gdelt-state"
    # 1141: an unconfirmed rollback self-heals: the pair is quarantined (no
    # binding, no done markers left behind) and the run continues.
    check("an unconfirmed rollback self-heals: pair re-initialised, local reuse invalidated, filter runs",
          box["raised"] and res != {"gdelt-fetch": "restore-rollback-failed"} and "cmd" in seen
          and (wd / ".gdelt-selfheal.json").exists()
          and not (st / worker.GDELT_BINDING).exists() and not (st / "done.txt").exists(), str(res))
    # F6: an unreadable intent identity is a mismatch: marker and intent kept (959q F4)
    jid = "k-unread"; ip = worker._intent_path(jid); ip.parent.mkdir(parents=True, exist_ok=True)
    ip.write_text('{"job": "A", "started": "t1"}')
    mk = worker._gdelt_cleanup_marker(jid); mk.parent.mkdir(parents=True, exist_ok=True)
    mk.write_text(json.dumps({"archive_sha": "x", "intent": "deadbeef"}))
    o_id = worker._gdelt_intent_identity
    worker._gdelt_intent_identity = lambda j: None   # present but unreadable
    try:
        worker._gdelt_retry_cleanup(jid)
    finally:
        worker._gdelt_intent_identity = o_id
    check("959q F4: unreadable intent identity: intent AND marker kept (retry evidence)", ip.exists() and mk.exists())
    ip.unlink()
    mk.write_text(json.dumps({"archive_sha": "x", "intent": "deadbeef"}))
    o_rc = worker._release_claim
    worker._release_claim = lambda j, only_own=False, expect_attempt=False, status=None: True
    try:
        worker._gdelt_retry_cleanup(jid)
    finally:
        worker._release_claim = o_rc
    check("an absent intent still clears the marker", not mk.exists() and not ip.exists())
    # F7: checkpoint-io-failed quarantines the unsafe local pair before the retry is admitted
    wds = []
    def run_with(status, jid):
        def fake_run(job, wd):
            for d, f in (("gdelt-state", "done.txt"), ("gdelt-out", "matches.jsonl")):
                (Path(wd) / d).mkdir(parents=True, exist_ok=True); (Path(wd) / d / f).write_text("x\n")
            # 959az2 F6: the fixture is a BOUND checkpoint (config.json beside the ledger), as a real filter run leaves it
            _bound_config(None, state=str(Path(wd) / "gdelt-state"), out=str(Path(wd) / "gdelt-out"))
            wds.append(Path(wd))
            return {"gdelt-fetch": status}
        pubs = []
        o_pub, o_run = worker.publish, worker.run_gdelt_fetch
        worker.publish = lambda job, wd, m: pubs.append(1) or "sha"
        worker.run_gdelt_fetch = fake_run
        try:
            r = worker._execute({"id": jid, "job": fix})
        finally:
            worker.publish, worker.run_gdelt_fetch = o_pub, o_run
        return r, pubs
    worker._gdelt_progress_clear("k-ckf")
    r, pubs = run_with("checkpoint-io-failed", "k-ckf")
    q = list((worker.JOB_STATE / "gdelt-quarantine").glob("k-ckf-*"))
    wdirs = [p for p in worker.OUT.rglob("gdelt-state") if p.is_dir() and (p / "done.txt").exists() and (p.parent.name.startswith("k-ckf") or "k-ckf" in str(p))]
    check("checkpoint-io-failed: nothing published, retry admitted, unsafe pair quarantined",
          r == "incomplete" and not pubs and len(q) == 1 and (q[0] / "gdelt-state" / "done.txt").exists()
          and (q[0] / "gdelt-out" / "matches.jsonl").exists() and not wdirs)
    worker._gdelt_progress_clear("k-cki")
    r, pubs = run_with("checkpoint-io-incomplete", "k-cki")
    qi = list((worker.JOB_STATE / "gdelt-quarantine").glob("k-cki-*"))
    check("checkpoint-io-incomplete keeps the safe local checkpoint (no quarantine) and publishes", r == "incomplete" and pubs and not qi)
    # F7: when the pair cannot be set aside, the retry is NOT admitted (intent stays)
    worker._gdelt_progress_clear("k-ckn")
    o_ren = os.rename
    def ren3(a, b, *x, **k):
        if "gdelt-quarantine" in str(b):
            raise OSError("cannot move")
        return o_ren(a, b, *x, **k)
    os.rename = ren3
    try:
        r, pubs = run_with("checkpoint-io-failed", "k-ckn")
    finally:
        os.rename = o_ren
    check("unconfirmed quarantine: no retry admitted, intent kept, nothing published",
          r is None and not pubs and worker._intent_path("k-ckn").exists())
    worker._intent_path("k-ckn").unlink(missing_ok=True)
    # N2: the master download is streamed in bounded reads and a rejected listing leaves nothing behind
    _fixtures_env()
    livejob = "gdelt-fetch --start 20240501000000 --end 20240501000000"
    good = b"123 abc http://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n" * 3
    _Resp.reads.clear()
    o_open = worker.urlopen
    worker.urlopen = lambda req, timeout=0: _Resp(_stream_body(req, good))
    ran = []
    try:
        res, seen = _run_capture({"id": "k-stream", "job": livejob}, worker.OUT / "t959k-stream", lambda c: ran.append(c) or _Res())
    finally:
        worker.urlopen = o_open
    check("streamed download: bounded reads only, filter launched, ok", res == {"gdelt-fetch": "ok"} and _Resp.reads and all(n > 0 for n in _Resp.reads))
    worker.urlopen = lambda req, timeout=0: _Resp(b"<html>not a listing</html>")
    ran = []
    try:
        res, seen = _run_capture({"id": "k-stream2", "job": livejob}, worker.OUT / "t959k-stream2", lambda c: ran.append(c) or _Res())
    finally:
        worker.urlopen = o_open
    check("an invalid streamed listing is master-download-failed and the filter never runs", res == {"gdelt-fetch": "master-download-failed"} and not ran)

def test_959l():
    # M2: a body that only resembles a listing is rejected; a valid master whose
    # entries are all outside any window still passes
    def vf(body):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_bytes(body)
        try:
            return worker._validate_master_file(tf)
        except ValueError:
            return None
    gk = b"123 abc http://data.gdeltproject.org/gdeltv2/20150218230000.gkg.csv.zip\n"
    check("M2: placeholder line with 3 fields but no GKG archive is rejected", vf(b"123 placeholder /maintenance\n") is None)
    check("M2: export/mentions-only master is rejected",
          vf(b"1 a http://x/gdeltv2/20150218230000.export.CSV.zip\n") is None)
    check("M2: non-14-digit GKG name is rejected", vf(b"1 a http://data.gdeltproject.org/gdeltv2/2015.gkg.csv.zip\n") is None)
    check("M2: a recognisable GKG entry passes (window is not consulted)", vf(gk) == 1)
    check("M2: translation-style GKG entry passes",
          vf(b"1 a http://data.gdeltproject.org/gdeltv2/20150218230000.translation.gkg.csv.zip\n") == 1)
    # M3: makedirs failure is a named no-publish, retryable outcome (no escape)
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    o_mk = worker._makedirs_durable
    def boom(path): raise OSError("no space")
    worker._makedirs_durable = boom
    try:
        res = worker.run_gdelt_fetch({"id": "l-mk", "job": fix}, worker.OUT / "t959l-mk")
    finally:
        worker._makedirs_durable = o_mk
    check("M3: makedirs OSError returns setup-io-failed, not an exception",
          res == {"gdelt-fetch": "setup-io-failed"} and "setup-io-failed" in worker.GDELT_NO_PUBLISH)
    o_pmk = Path.mkdir
    def pmk(self, *a, **k):
        if self.name == "gdelt" and "t959l-rd" in str(self):
            raise OSError("no inodes")
        return o_pmk(self, *a, **k)
    Path.mkdir = pmk
    try:
        res = worker.run_gdelt_fetch({"id": "l-rd", "job": fix}, worker.OUT / "t959l-rd")
    finally:
        Path.mkdir = o_pmk
    check("M3: run-dir creation failure is the same named outcome", res == {"gdelt-fetch": "setup-io-failed"})
    pubs = []
    o_pub, o_run = worker.publish, worker.run_gdelt_fetch
    worker.publish = lambda job, wd, m: pubs.append(1) or "sha"
    worker.run_gdelt_fetch = lambda job, wd: {"gdelt-fetch": "setup-io-failed"}
    try:
        r = worker._execute({"id": "l-mk2", "job": fix})
    finally:
        worker.publish, worker.run_gdelt_fetch = o_pub, o_run
    check("M3: through execute(): nothing published, intent released, retry admitted",
          r == "incomplete" and not pubs and not worker._intent_path("l-mk2").exists())
    # M4: a missing checkpoint output removes the earlier run_dir copy (master failure path)
    _ensure_remote()
    wd = worker.OUT / "t959l-stale"; (wd / "gdelt").mkdir(parents=True, exist_ok=True)
    (wd / "gdelt" / "matches.jsonl").write_text('{"stale": 1}\n')
    (wd / "gdelt" / "macro_matches.jsonl").write_text('{"stale": 1}\n')
    o_url = worker.urlopen
    def fail_url(*a, **k): raise OSError("net down")
    worker.urlopen = fail_url
    live = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode live"
    try:
        res = worker.run_gdelt_fetch({"id": "l-stale", "job": live}, wd)
    finally:
        worker.urlopen = o_url
    check("M4: master failure outcome", res == {"gdelt-fetch": "master-download-failed"}, str(res))
    check("M4: stale matches copies are removed when the checkpoint has no source",
          not (wd / "gdelt" / "matches.jsonl").exists() and not (wd / "gdelt" / "macro_matches.jsonl").exists())
    wd = worker.OUT / "t959l-stale2"; (wd / "gdelt").mkdir(parents=True, exist_ok=True)
    (wd / "gdelt" / "matches.jsonl").write_text('{"stale": 1}\n')
    _mk("l-stale2", matches="")  # 959ac-11: done marks need a matches file
    res, seen = _run_capture({"id": "l-stale2", "job": fix}, wd, lambda c: _Res())
    check("M4: main copy loop also drops a stale copy", not (wd / "gdelt" / "matches.jsonl").exists() or
          (wd / "gdelt" / "matches.jsonl").read_text() != '{"stale": 1}\n')
    # M5: bounded retention of gdelt-quarantine
    q = worker.JOB_STATE / "gdelt-quarantine"
    if q.exists():
        _sh.rmtree(q)
    q.mkdir(parents=True)
    now = time.time()
    for k in range(worker.GDELT_QUARANTINE_KEEP_MAX + 3):
        d = q / ("job-%d" % k); (d / "gdelt-state").mkdir(parents=True)
        os.utime(d, (now - k * 60, now - k * 60))
    old = q / "job-old"; old.mkdir()
    os.utime(old, (now - (worker.GDELT_QUARANTINE_KEEP_DAYS + 1) * 86400,) * 2)
    worker.prune_gdelt_quarantine()
    left = sorted(p.name for p in q.iterdir())
    check("M5: only the newest KEEP_MAX survive and the over-age one is gone",
          len(left) == worker.GDELT_QUARANTINE_KEEP_MAX and "job-old" not in left and "job-0" in left and "job-12" not in left, str(left))
    # 959o N2: fewer directories than KEEP_MAX: only the expired one is pruned, the recent one stays
    _sh.rmtree(q); q.mkdir(parents=True)
    exp, rec = q / "job-expired", q / "job-recent"
    for _d in (exp, rec):
        (_d / "gdelt-state").mkdir(parents=True)
    os.utime(exp, (now - (worker.GDELT_QUARANTINE_KEEP_DAYS + 1) * 86400,) * 2)
    os.utime(rec, (now - 60, now - 60))
    worker.prune_gdelt_quarantine()
    left = sorted(p.name for p in q.iterdir())
    check("959o N2: below KEEP_MAX only the expired directory is removed", 2 < worker.GDELT_QUARANTINE_KEEP_MAX and left == ["job-recent"], str(left))
    # m3: a failed fetch is not a confirmation
    calls = []
    o_gb, o_push = worker.git_bus, worker.push_bus
    def gb_fail(cmd, timeout=120):
        calls.append(cmd)
        if cmd.startswith("fetch"):
            return _Res(1, "")
        return _Res(0, "")          # a stale/empty ls-tree would fake success
    worker.git_bus, worker.push_bus = gb_fail, lambda *a, **k: True
    try:
        ok = worker._release_claim("l-claim")
    finally:
        worker.git_bus, worker.push_bus = o_gb, o_push
    check("m3: failed fetch means NOT confirmed (ls-tree never trusted)", ok is False and not any(c.startswith("ls-tree") for c in calls), str(calls))
    # m5: claim released after the deferred intent cleanup; own claims only
    def run_cleanup(owner, fetch_ok=True, push_ok=True, marker_attempt="att-1"):
        j = "l-cl"; ip = worker._intent_path(j); ip.parent.mkdir(parents=True, exist_ok=True); ip.write_text("x")
        ident = worker._gdelt_intent_identity(j)
        mk = worker._gdelt_cleanup_marker(j); mk.parent.mkdir(parents=True, exist_ok=True)
        _m = {"archive_sha": "s", "intent": ident}
        if marker_attempt is not None:
            _m["claim_attempt"] = marker_attempt     # 959o F6: a marker with an identity
        mk.write_text(json.dumps(_m))
        st = {"claim": True, "pushed": []}
        def gb(cmd, timeout=120):
            if cmd.startswith("fetch"):
                return _Res(0 if fetch_ok else 1, "")
            if cmd.startswith("rev-parse"): return _Res(0, "c" * 40 + "\n")   # 959az2 F10 (existing fake extended)
            if cmd.startswith("ls-tree"):
                return _Res(0, "queue/claims/l-cl.json\n" if st["claim"] else "")
            if cmd.startswith("show"):
                return _Res(0, json.dumps({"worker": owner} if marker_attempt is None else {"worker": owner, "attempt": "att-1"}))
            return _Res(0, "")
        def push(msg, *a, **k):
            st["pushed"].append(msg)
            if push_ok:
                st["claim"] = False
            return push_ok
        o_gb, o_push, o_id = worker.git_bus, worker.push_bus, os.uname
        worker.git_bus, worker.push_bus = gb, push
        try:
            worker._gdelt_retry_cleanup(j)
        finally:
            worker.git_bus, worker.push_bus = o_gb, o_push
        return st, mk, ip
    me = os.uname().nodename
    st, mk, ip = run_cleanup(me)
    check("m5: own claim released after the replayed intent is removed; marker cleared",
          not ip.exists() and st["pushed"] and not mk.exists(), str(st))
    st, mk, ip = run_cleanup("another-host")
    check("m5: a claim placed by another worker is never deleted (nothing pushed)",
          not ip.exists() and not st["pushed"] and not mk.exists(), str(st))
    st, mk, ip = run_cleanup(me, push_ok=False)
    check("m5: failed release keeps a claim_pending marker for the next cycle",
          not ip.exists() and mk.exists() and json.loads(mk.read_text()) == {"claim_pending": True, "claim_attempt": "att-1"}, str(st))
    # 959o F6 repro through the real _release_claim: a legacy marker without an attempt id and a
    # same-host legacy claim without one (None == None) must NOT be unlinked or pushed.
    st, mk, ip = run_cleanup(me, marker_attempt=None)
    check("959o F6: marker without attempt + same-host legacy claim without attempt: nothing pushed, claim kept, marker dropped",
          not ip.exists() and not st["pushed"] and st["claim"] is True and not mk.exists(), str(st))
    # next cycle: succeeds, marker cleared
    mk.parent.mkdir(parents=True, exist_ok=True)
    mk.write_text(json.dumps({"claim_pending": True, "claim_attempt": "att-1"}))   # the pending marker of the failed release
    st2 = {"claim": True}
    def gb2(cmd, timeout=120):
        if cmd.startswith("rev-parse"): return _Res(0, "c" * 40 + "\n")   # 959az2 F10 (existing fake extended)
        if cmd.startswith("ls-tree"):
            return _Res(0, "queue/claims/l-cl.json\n" if st2["claim"] else "")
        if cmd.startswith("show"):
            return _Res(0, json.dumps({"worker": me, "attempt": "att-1"}))   # 959o F3: same nonempty attempt as the marker
        return _Res(0, "")
    def push2(msg, *a, **k):
        st2["claim"] = False; return True
    o_gb, o_push = worker.git_bus, worker.push_bus
    worker.git_bus, worker.push_bus = gb2, push2
    try:
        worker._gdelt_retry_cleanup("l-cl")
    finally:
        worker.git_bus, worker.push_bus = o_gb, o_push
    check("m5: the pending marker is cleared once the release is confirmed", not mk.exists())
    check("959o F3: the replay removed the remote claim AND cleared the marker (identity-less refusal is the separate 959n F14 case)",
          st2["claim"] is False and not mk.exists(), str(st2))


def test_959m_claim_attempt_identity_f11():
    """F11: a replayed cleanup removes only the claim of the attempt that
    recorded the marker, never a later attempt's claim on the same host."""
    me = os.uname().nodename
    def run(marker, remote, intent_present=True, completed=False):
        j = "m-f11"; ip = worker._intent_path(j); ip.parent.mkdir(parents=True, exist_ok=True); ip.write_text("x")
        if not intent_present:
            ip.unlink()   # 959ao-12: a claim_pending marker is written AFTER the intent was released
        mk = worker._gdelt_cleanup_marker(j); mk.parent.mkdir(parents=True, exist_ok=True)
        m = dict(marker)
        if m.pop("_ident", False):
            m["intent"] = worker._gdelt_intent_identity(j)
        mk.write_text(json.dumps(m))
        st = {"claim": True, "pushed": []}
        def gb(cmd, timeout=120):
            if cmd.startswith("fetch"):
                return _Res(0, "")
            if cmd.startswith("rev-parse"): return _Res(0, "c" * 40 + "\n")   # 959az2 F10 (existing fake extended)
            if cmd.startswith("ls-tree"):
                return _Res(0, "queue/claims/m-f11.json\n" if st["claim"] else "")
            if cmd.startswith("show"):
                return _Res(0, json.dumps(remote))
            return _Res(0, "")
        def push(msg, *a, **k):
            st["pushed"].append(msg); st["claim"] = False; return True
        o_gb, o_push, o_cd = worker.git_bus, worker.push_bus, worker._gdelt_completion_durable
        worker.git_bus, worker.push_bus = gb, push
        worker._gdelt_completion_durable = lambda jid: completed
        try:
            worker._gdelt_retry_cleanup(j)
        finally:
            worker.git_bus, worker.push_bus, worker._gdelt_completion_durable = o_gb, o_push, o_cd
        return st, mk
    st, mk = run({"_ident": True, "claim_attempt": "A"}, {"worker": me, "attempt": "B"})
    check("959m F11: marker from attempt A + a newer same-host claim (attempt B): nothing pushed, marker dropped",
          not st["pushed"] and not mk.exists(), str(st))
    st, mk = run({"_ident": True, "claim_attempt": "A"}, {"worker": me, "attempt": "A"})
    check("959m F11: the claim of the recording attempt is still released", len(st["pushed"]) == 1 and not mk.exists(), str(st))
    st, mk = run({"claim_pending": True, "claim_attempt": "A"}, {"worker": me, "attempt": "B"}, intent_present=False)
    check("959m F11: claim_pending marker for A leaves B's claim in place", not st["pushed"] and not mk.exists(), str(st))
    st, mk = run({"claim_pending": True, "claim_attempt": "A"}, {"worker": me, "attempt": "A"}, intent_present=False)
    check("959m F11: claim_pending marker releases its own attempt's claim", len(st["pushed"]) == 1 and not mk.exists(), str(st))
    # 959ao-12: the replay keeps the claim while the intent stands and completion is not durable
    st, mk = run({"claim_pending": True, "claim_attempt": "A"}, {"worker": me, "attempt": "A"}, intent_present=True, completed=False)
    check("959ao-12: intent present and no durable completion: the claim is NOT released and the marker stays",
          not st["pushed"] and mk.exists() and st["claim"] is True, str(st))
    st, mk = run({"claim_pending": True, "claim_attempt": "A"}, {"worker": me, "attempt": "A"}, intent_present=True, completed=True)
    check("959ao-12: completion durable: the claim is released and the marker dropped",
          len(st["pushed"]) == 1 and not mk.exists(), str(st))
    st, mk = run({"_ident": True, "claim_attempt": "A"}, {"worker": me, "attempt": "A"}, intent_present=True, completed=False)
    check("959ao-12: the intent-release path also keeps its claim when the intent could not be cleared (control: existing behaviour releases when the intent is released)",
          len(st["pushed"]) == 1 and not mk.exists(), str(st))
    st, mk = run({"claim_pending": True}, {"worker": me, "attempt": "B"})
    check("959m F11: legacy claim_pending marker (no identity) never releases a claim", not st["pushed"] and not mk.exists(), str(st))


def test_959ar_10_local_receipt_alone_is_not_durable_completion():
    o_done, o_rp = worker.done, worker._receipt_paths
    jid = "ar10-job"
    out = {}
    try:
        worker._receipt_paths = lambda j: [Path("/nonexistent/receipt.json")]
        worker.done = lambda j: False
        worker._VERIFIED_DONE.discard(jid)
        out["receipt_only"] = worker._gdelt_completion_durable(jid)
        worker.done = lambda j: True
        out["bus_done"] = worker._gdelt_completion_durable(jid)
        worker.done = lambda j: False
        worker._VERIFIED_DONE.add(jid)
        out["verified"] = worker._gdelt_completion_durable(jid)
    finally:
        worker.done, worker._receipt_paths = o_done, o_rp
        worker._VERIFIED_DONE.discard(jid)
    check("959ar-10: a local receipt alone is not durable completion (claim stays)", out["receipt_only"] is False, str(out))
    check("959ar-10: a bus done record is durable completion", out["bus_done"] is True, str(out))
    check("959ar-10: _VERIFIED_DONE is durable completion", out["verified"] is True, str(out))


def test_959ar_8_setup_cleanup_marker_is_bound_to_the_admitted_intent():
    jid = "ar8-job"
    ip = worker._intent_path(jid)
    mp = worker._gdelt_cleanup_marker(jid)
    for q in (ip, mp):
        q.unlink(missing_ok=True)
    out = {}
    o_dp = worker._done_or_pending
    worker._done_or_pending = lambda j: False
    try:
        assert worker._begin_execution({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501000000"})
        admitted = worker._gdelt_intent_identity(jid)
        saved = ip.read_bytes()
        # storage trouble: the intent can be neither read nor unlinked (a directory stands in)
        ip.unlink(); ip.mkdir()
        out["released"] = worker._gdelt_release_intent(jid, drop_marker=False)
        marker = json.loads(mp.read_text()) if mp.exists() else None
        out["marker_intent"] = marker.get("intent") if marker else None
        # storage recovers: the same intent is back, the replay removes exactly it
        ip.rmdir(); ip.write_bytes(saved)
        worker._gdelt_retry_cleanup(jid)
        out["intent_after_replay"] = ip.exists()
        # replacement variant: storage recovers with a DIFFERENT intent in place
        ip.unlink(missing_ok=True)
        assert worker._begin_execution({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501000000"})
        ip.unlink(); ip.mkdir()
        worker._gdelt_release_intent(jid, drop_marker=False)
        ip.rmdir(); ip.write_text(json.dumps({"job": "gdelt-fetch other", "started": "later"}))
        worker._gdelt_retry_cleanup(jid)
        out["replacement_kept"] = ip.exists()
    finally:
        worker._done_or_pending = o_dp
        for q in (ip, mp):
            if q.is_dir(): q.rmdir()
            else: q.unlink(missing_ok=True)
        worker._ADMITTED_INTENT.pop(jid, None)
    check("959ar-8: the failed release reports False and the marker carries the admitted intent identity",
          out["released"] is False and out["marker_intent"] == admitted and isinstance(admitted, str), str((out, admitted)))
    check("959ar-8: replay after recovery removes exactly that intent", out["intent_after_replay"] is False, str(out))
    check("959ar-8: a replacement intent is left untouched by the replay", out["replacement_kept"] is True, str(out))


def test_959m_f7_f8_f5():
    """F7 scheme-less entry rejected, valid out-of-window entry passes; F8
    OUT parent is synced and a failing sync is the retryable setup outcome;
    F5 the publish strip removes only restore stages."""
    def vf(body):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_bytes(body)
        try:
            return worker._validate_master_file(tf)
        except ValueError:
            return None
    check("959m F7: scheme-less path entry is not usable coverage",
          vf(b"123 abc /20990101000000.gkg.csv.zip\n") is None)
    check("959m F7: wrong host is not usable coverage",
          vf(b"123 abc https://evil.example/20990101000000.gkg.csv.zip\n") is None)
    check("959m F7: valid https entry outside any window still establishes the listing",
          vf(b"123 abc https://data.gdeltproject.org/gdeltv2/20150218230000.gkg.csv.zip\n") == 1)
    check("959q F2: a bare-path entry among valid ones refuses the whole listing",
          vf(b"1 a /x/20150218230000.gkg.csv.zip\n123 abc http://data.gdeltproject.org/gdeltv2/20150218230000.gkg.csv.zip\n") is None)
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    o = worker._fsync_dir
    seen = []
    wd = worker.OUT / "t959m-f8"
    def spy(path):
        seen.append(str(path))
        if str(path) == str(wd.parent) and spy.fail:
            raise OSError("sync")
        return o(path)
    spy.fail = True
    worker._fsync_dir = spy
    try:
        res = worker.run_gdelt_fetch({"id": "m-f8", "job": fix}, wd)
    finally:
        worker._fsync_dir = o
    check("959m F8: a failing sync of OUT is the retryable no-publish setup outcome and OUT was synced",
          res == {"gdelt-fetch": "setup-io-failed"} and str(wd.parent) in seen, str((res, seen[-3:])))
    d = Path(_test_tmp.mkdtemp())
    (d / ".gdelt-restore-abc" / "prev-out").mkdir(parents=True)
    (d / ".gdelt-restore-abc" / "prev-out" / "m.jsonl").write_text("x")
    (d / "gdelt").mkdir(); (d / "gdelt" / "keep.txt").write_text("k")
    check("959n F6: the strip is the helper publish() calls", worker._strip_restore_stages(d) == 0
          and "_strip_restore_stages(stage)" in inspect.getsource(worker._publish_run))
    check("959m F5: the strip removes the restore stage and keeps everything else",
          not (d / ".gdelt-restore-abc").exists() and (d / "gdelt" / "keep.txt").exists())


@_git_isolated
def test_959m_f6_f9_f10_f12():
    _fixtures_env()
    # F6: the output directory's parent is synced after the output install and BEFORE the state install
    _mk("m-f6", matches='{"ok": 1}\n')
    arch = worker.ROOT / "archive-push"
    wd = worker.OUT / "t959m-f6"; _local_state(wd, "LOCAL\n", binding="worker-runs/older/run")
    (wd / "gdelt-out").mkdir(parents=True, exist_ok=True); (wd / "gdelt-out" / "matches.jsonl").write_text('{"local": 1}\n')
    real_r, real_s, ev = os.rename, worker._fsync_dir, []
    def spy_r(src, dst, *a, **k):
        ev.append(("rename", Path(dst).name)); return real_r(src, dst, *a, **k)
    def spy_s(path):
        ev.append(("sync", str(path))); return real_s(path)
    os.rename, worker._fsync_dir = spy_r, spy_s
    try:
        worker._gdelt_restore_remote(arch, "m-f6", wd / "gdelt-state", wd / "gdelt-out", mode="fixtures")
    finally:
        os.rename, worker._fsync_dir = real_r, real_s
    i_out = max(i for i, e in enumerate(ev) if e == ("rename", "gdelt-out"))
    i_st = max(i for i, e in enumerate(ev) if e == ("rename", "gdelt-state"))
    check("959m F6: a directory sync of the workdir sits between the output install and the state install",
          i_out < i_st and any(e == ("sync", str(wd)) for e in ev[i_out + 1:i_st]), str(ev[i_out:i_st + 1]))
    # F9: a predecessor with another window is never restored nor published under the current plan
    live = "gdelt-fetch --start 20240601000000 --end 20240630235959 --mode fixtures"
    _make_archive_run("2026-11-27", "100000", "x", "m-f9-may", "MAY\n", matches='{"file": "f1", "company": "MAY"}\n',
                      window=("20240501000000", "20240531235959"))
    called = []
    res, seen = _run_capture({"id": "m-f9-june", "job": live + " --resume-from m-f9-may"}, worker.OUT / "t959m-f9",
                             lambda c: called.append(c) or _Res())
    wd9 = worker.OUT / "t959m-f9"
    check("959m F9: May predecessor + June plan is rejected, filter never runs, no May matches or state installed",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and not called
          and not (wd9 / "gdelt-out" / "matches.jsonl").exists() and not (wd9 / "gdelt-state" / "done.txt").exists()
          and not (wd9 / "gdelt" / "gdelt_fetch.json").exists(), str(res))
    _make_archive_run("2026-11-27", "110000", "x", "m-f9-ok", "JUNE\n", window=("20240601000000", "20240630235959"))
    res, seen = _run_capture({"id": "m-f9-ok2", "job": live + " --resume-from m-f9-ok"}, worker.OUT / "t959m-f9b", lambda c: _Res())
    check("959m F9: a predecessor with the same window still restores", seen["state_text"] == "JUNE\n")
    # F10: an unsafe exit is classified before any checkpoint file is read
    for safe, want in (("safe=0", "checkpoint-io-failed"), ("safe=1", "checkpoint-io-failed")):
        def runner(c, safe=safe):
            sd = Path(_tok(c, "--state"))
            (sd / "absent.txt").unlink(missing_ok=True)
            (sd / "absent.txt").mkdir()          # unreadable as a file: read_text raises
            return _Res(75, "gkg-filter-checkpoint-error " + safe + "\n")
        _reads = []
        _o_rt = Path.read_text
        def _rt(self, *a, **k):
            if self.name == "absent.txt":
                _reads.append(1)
            return _o_rt(self, *a, **k)
        Path.read_text = _rt
        _o_rb = Path.read_bytes   # 959ak-b ak-5: the absent count now reads bytes
        def _rb(self, *a, **k):
            if self.name == "absent.txt":
                _reads.append(1)
            return _o_rb(self, *a, **k)
        Path.read_bytes = _rb
        try:
            res, seen = _run_capture({"id": "m-f10-" + safe, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959 --mode fixtures"},
                                     worker.OUT / ("t959m-f10-" + safe), runner)
            got = res
        except Exception as e:
            got = "raised %s" % type(e).__name__
        finally:
            Path.read_text = _o_rt
            Path.read_bytes = _o_rb
        check("959p F5: absent.txt is read only in the safe=1 case (%s: %d reads)" % (safe, len(_reads)),
              (len(_reads) > 0) == (safe == "safe=1"), str(_reads))
        check("959m F10: rc 75 %s with an unreadable absent.txt returns %s instead of raising" % (safe, want),
              got == {"gdelt-fetch": want}, str(got))
    # F12: a failed publish of an incomplete gdelt-fetch run does not leave the job gated
    jid = "m-f12"
    o_pub, o_md, o_run, o_rpf = worker.publish, worker._mark_done, worker.run_gdelt_fetch, worker._record_publish_failure
    def fake_run(job, wd):
        g = Path(wd) / "gdelt"; g.mkdir(parents=True, exist_ok=True)
        (g / "gdelt_fetch.json").write_text(json.dumps({"files_done": 1, "macro_files_done": 0}))
        return {"gdelt-fetch": "budget-exhausted"}
    failed = []
    worker.publish = lambda job, wd, m: None
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: failed.append("done")
    worker.run_gdelt_fetch = fake_run
    worker._record_publish_failure = lambda job: failed.append("recorded")
    try:
        out = worker._execute({"id": jid, "job": "gdelt-fetch --start 20200101000000 --end 20200131235959 --mode fixtures"})
    finally:
        worker.publish, worker._mark_done, worker.run_gdelt_fetch, worker._record_publish_failure = o_pub, o_md, o_run, o_rpf
    check("959m F12: failed publish of a budget-limited run records the failure, releases the intent, reports incomplete (claim release), never marks done",
          out == "incomplete" and failed == ["recorded"] and not worker._intent_path(jid).exists(), str((out, failed)))


@_git_isolated
def test_959n_worker_findings():
    _fixtures_env()
    base = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # F7: a negative budget is refused at parse time; 0 stays unlimited.
    check("959n F7: --budget-seconds -1 is refused", worker.parse_gdelt_fetch_job(base + " --budget-seconds -1") is None)
    p0 = worker.parse_gdelt_fetch_job(base + " --budget-seconds 0")
    p5 = worker.parse_gdelt_fetch_job(base + " --budget-seconds 5")
    check("959n F7: 0 stays unlimited and a positive value passes",
          p0 is not None and p0["budget_seconds"] == 0 and p5 is not None and p5["budget_seconds"] == 5)
    # F9: restore memory does not scale with the checkpoint (streamed tar and
    # line-by-line validation). 8 MB of matches; the old code peaked at ~3x.
    import tracemalloc
    line = json.dumps({"file": "f1", "company": "X" * 200}) + "\n"
    big = line * (8 * 1024 * 1024 // len(line))
    d9 = _make_archive_run("2026-11-27", "100400", "x", "n-f9", "f1\n", matches=big,
                           window=("20240501000000", "20240501000000"))
    arch = worker.ROOT / "archive-push"
    picked = worker._gdelt_pick_published(arch, "n-f9", "fixtures")
    w9 = worker.OUT / "t959n-f9"; w9.mkdir(parents=True, exist_ok=True)
    # 959aq-9: a fresh tracing session. A tracer already running (PYTHONTRACEMALLOC=1)
    # holds the 8 MiB fixture and start() would not reset it, so stop it first, measure
    # the restore alone, and always stop ours and restore the caller's state in finally.
    _was_tracing = tracemalloc.is_tracing()
    if _was_tracing:
        tracemalloc.stop()
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        worker._gdelt_restore_remote(arch, "n-f9", w9 / "st", w9 / "out", mode="fixtures", picked=picked,
                                     window=("20240501000000", "20240501000000"))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
        if _was_tracing:
            tracemalloc.start()
    check("959n F9: peak Python memory of an 8 MB checkpoint restore stays under half the file (4 MB)", peak < len(big) // 2, str(peak))
    check("959n F9: the matches were installed intact and no scratch tar is left",
          (w9 / "out" / "matches.jsonl").read_bytes() == big.encode() and not list(w9.rglob("archive.tar")))
    # F10: mkdtemp failing is a named no-publish outcome, not an escaping OSError.
    import tempfile as _tf
    o_mk = _tf.mkdtemp
    def bad_mk(*a, **k):
        raise OSError("no space")
    _tf.mkdtemp = bad_mk
    try:
        res = worker.run_gdelt_fetch({"id": "n-f10", "job": base}, worker.OUT / "t959n-f10")
    except OSError:
        res = "ESCAPED"
    finally:
        _tf.mkdtemp = o_mk
    check("959n F10: mkdtemp OSError returns setup-io-failed", res == {"gdelt-fetch": "setup-io-failed"}, str(res))
    # F8: restored config window must match the job window before install.
    def side_only(d, side):
        (d / "gdelt" / "gdelt_fetch.json").write_text(json.dumps(side))
        arch = worker.ROOT / "archive-push"
        _git("add", "-A", str(d), cwd=arch); _git("commit", "-m", "side " + d.name, cwd=arch)
        _git("push", "origin", "HEAD:archive", cwd=arch)
    badcfg = {"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20230101000000", "end": "20230101000000", "out": "/o"}}
    _make_archive_run("2026-11-27", "100000", "x", "n-f8a", "OLDWINDOW\n", config=badcfg,
                      window=("20240501000000", "20240501000000"))   # sidecar matches; only the config differs
    res, seen = _run_capture({"id": "n-f8a", "job": base}, worker.OUT / "t959n-f8a", lambda c: _Res())
    check("959n F8: a restored config for another window is refused, nothing installed, filter not run",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen
          and not (worker.OUT / "t959n-f8a" / "gdelt-state" / "done.txt").exists(), str((res, seen.get("state_text"))))
    d = _make_archive_run("2026-11-27", "100100", "x", "n-f8b", "LEGACY\n", config={})
    side_only(d, {"mode": "fixtures"})
    res, seen = _run_capture({"id": "n-f8b", "job": base}, worker.OUT / "t959n-f8b", lambda c: _Res())
    check("959n F8: a bound-less sidecar with a bound-less checkpoint is refused",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen, str(res))
    okcfg = {"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1], "start": "20240501000000", "end": "20240501000000", "out": "/o"}}
    d = _make_archive_run("2026-11-27", "100200", "x", "n-f8c", "LEGACY-OK\n", config=okcfg)
    side_only(d, {"mode": "fixtures"})
    res, seen = _run_capture({"id": "n-f8c", "job": base}, worker.OUT / "t959n-f8c", lambda c: _Res())
    check("959n F8: a bound-less sidecar is accepted when the checkpoint config establishes the window",
          seen.get("state_text") == "LEGACY-OK\n", str((res, seen.get("state_text"))))
    # 959u F3: the sidecar window is not a substitute for config.json.
    base_win = ("20240501000000", "20240501000000")
    _make_archive_run("2026-11-27", "100300", "x", "u-f3a", "NOCFG\n", config={}, window=base_win)
    res, seen = _run_capture({"id": "u-f3a", "job": base}, worker.OUT / "t959u-f3a", lambda c: _Res())
    check("959u F3: no config.json is refused even though the sidecar establishes the window, nothing installed, filter not run",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen
          and not (worker.OUT / "t959u-f3a" / "gdelt-state" / "done.txt").exists(), str((res, seen.get("state_text"))))
    _make_archive_run("2026-11-27", "100400", "x", "u-f3b", "MACROROWS\n", matches='{"ok": 1}\n', macro='{"m": 1}\n',
                      config={"config.json": {"start": base_win[0], "end": base_win[1]}}, window=base_win, macro_config=False)
    res, seen = _run_capture({"id": "u-f3b", "job": base}, worker.OUT / "t959u-f3b", lambda c: _Res())
    check("959u F3: macro rows without macro_config.json are refused, filter not run",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen, str((res, seen.get("state_text"))))
    _make_archive_run("2026-11-27", "100500", "x", "u-f3c", "BOTHCFG\n", matches='{"ok": 1}\n', macro='{"m": 1}\n',
                      config={"config.json": {"start": base_win[0], "end": base_win[1], "out": "/old"},
                              "macro_config.json": {"start": base_win[0], "end": base_win[1], "out": "/old"}}, window=base_win)
    res, seen = _run_capture({"id": "u-f3c", "job": base}, worker.OUT / "t959u-f3c", lambda c: _Res())
    check("959u F3: compatible configs for both channels still restore (out rebound)",
          seen.get("state_text") == "BOTHCFG\n", str((res, seen.get("state_text"))))
    # F11 / F12: the master-download-failure handler and the status order.
    import shutil as _shu
    _make_archive_run("2026-11-27", "100300", "x", "n-f11", "f1\n", matches='{"file": "f1"}\n', mode="live",
                      window=("20240501000000", "20240501000000"))
    o_url, o_cp = worker.urlopen, worker.shutil.copy2
    def boom(req, timeout=300):
        raise OSError("down")
    def cp_fail(*a, **k):
        raise OSError("copy failed")
    worker.urlopen = boom; worker.shutil.copy2 = cp_fail
    try:
        wd = worker.OUT / "t959n-f11"; wd.mkdir(parents=True, exist_ok=True)
        try:
            res = worker.run_gdelt_fetch({"id": "n-f11", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000"}, wd)
        except OSError:
            res = "ESCAPED"
    finally:
        worker.urlopen, worker.shutil.copy2 = o_url, o_cp
    check("959n F11: a checkpoint copy failure in the download-failure handler is checkpoint-io-failed",
          res == {"gdelt-fetch": "checkpoint-io-failed"}, str(res))
    def runner(cmd):
        out = Path(_tok(cmd, "--out"))
        (out / "matches.jsonl").write_text('{"a": 1}\n')
        raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
    worker.shutil.copy2 = cp_fail
    try:
        res, _ = _run_capture({"id": "n-f12", "job": base}, worker.OUT / "t959n-f12", runner)
    finally:
        worker.shutil.copy2 = o_cp
    check("959n F12: a timeout plus a copy failure is checkpoint-io-failed (no publish), not timeout",
          res == {"gdelt-fetch": "checkpoint-io-failed"}, str(res))
    # F13: the pending release is persisted BEFORE the claim delete, kept when unconfirmed.
    def exec_incomplete(rel_result):
        jid = "n-f13"
        mk = worker._gdelt_cleanup_marker(jid); mk.parent.mkdir(parents=True, exist_ok=True); mk.unlink(missing_ok=True)
        before = []
        o_ex, o_rel, o_att = worker._execute, worker._release_claim, worker._local_claim_attempt
        worker._execute = lambda job: "incomplete"
        def rel(job_id, *a, **k):
            before.append(json.loads(mk.read_text()) if mk.exists() else None)
            return rel_result
        worker._release_claim = rel
        worker._local_claim_attempt = lambda j: "ATT-1"
        try:
            worker.execute({"id": jid, "job": base})
        finally:
            worker._execute, worker._release_claim, worker._local_claim_attempt = o_ex, o_rel, o_att
        return before, mk
    before, mk = exec_incomplete(False)
    check("959n F13: pending marker with the attempt exists before the delete and stays when unconfirmed",
          before == [{"claim_pending": True, "claim_attempt": "ATT-1"}] and mk.exists(), str((before, mk.exists())))
    mk.unlink(missing_ok=True)
    before, mk = exec_incomplete(True)
    check("959n F13: a confirmed release clears the marker",
          before == [{"claim_pending": True, "claim_attempt": "ATT-1"}] and not mk.exists())
    # F14: a missing/null/non-string/empty claim_attempt is identity-less.
    me = os.uname().nodename
    for label, marker in (("missing", {"claim_pending": True}), ("null", {"claim_pending": True, "claim_attempt": None}),
                          ("empty", {"claim_pending": True, "claim_attempt": ""}), ("non-string", {"claim_pending": True, "claim_attempt": 7})):
        j = "n-f14"; mk = worker._gdelt_cleanup_marker(j); mk.parent.mkdir(parents=True, exist_ok=True)
        mk.write_text(json.dumps(marker)); pushed = []
        def gb(cmd, timeout=120):
            if cmd.startswith("rev-parse"): return _Res(0, "c" * 40 + "\n")   # 959az2 F10 (existing fake extended)
            if cmd.startswith("ls-tree"):
                return _Res(0, "queue/claims/n-f14.json\n")
            if cmd.startswith("show"):
                return _Res(0, json.dumps({"worker": me}))   # a claim with no attempt either
            return _Res(0, "")
        o_gb, o_push = worker.git_bus, worker.push_bus
        worker.git_bus, worker.push_bus = gb, (lambda m, *a, **k: pushed.append(m) or True)
        try:
            worker._gdelt_retry_cleanup(j)
        finally:
            worker.git_bus, worker.push_bus = o_gb, o_push
        check("959n F14: %s claim_attempt drops the marker without releasing" % label, not pushed and not mk.exists(), str(pushed))
    # F15: a failed publish of an incomplete run records the stall.
    noted = []
    o_pub, o_run, o_note = worker.publish, worker.run_gdelt_fetch, worker._gdelt_note_incomplete
    def fake_run(job, wd):
        g = Path(wd) / "gdelt"; g.mkdir(parents=True, exist_ok=True)
        (g / "gdelt_fetch.json").write_text(json.dumps({"files_done": 4, "macro_files_done": 1, "absent_files": 2, "transient_files": 3}))
        return {"gdelt-fetch": "timeout"}
    worker.publish = lambda job, wd, m: None
    worker.run_gdelt_fetch = fake_run
    worker._gdelt_note_incomplete = lambda jid, total, now_ts=None: noted.append((jid, total))
    o_rd15 = worker._gdelt_progress_read
    worker._gdelt_progress_read = lambda jid: {"total": 7, "stalls": 0}
    try:
        worker._execute({"id": "n-f15", "job": base})
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._gdelt_note_incomplete = o_pub, o_run, o_note
        worker._gdelt_progress_read = o_rd15
    # 959p F1: local progress (10) is unverified after a failed publish; the stall is recorded at the stored total (7)
    check("959n F15 / 959p F1: the failed-publish incomplete path records the stall at the stored total",
          noted == [("n-f15", 0)], str(noted))  # 959q F8: caller passes 0; callee keeps the stored total



def test_959o_worker_findings():
    _fixtures_env()
    base = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # U1: the LAST complete anchored checkpoint-error record on STDOUT decides, for both guards.
    SAFE1, SAFE0 = "gkg-filter-checkpoint-error safe=1 setup OSError\n", "gkg-filter-checkpoint-error safe=0 sync OSError\n"
    cases = (("safe=1 then a later safe=0 record", SAFE1 + "x\n" + SAFE0, "", "checkpoint-io-failed", False),
             ("safe=0 then a later safe=1 record", SAFE0 + SAFE1, "", "checkpoint-io-incomplete", True),
             ("safe=1 only on stderr", "", SAFE1, "checkpoint-io-failed", False),
             ("safe=1 not at the line start", "note: gkg-filter-checkpoint-error safe=1\n", "", "checkpoint-io-failed", False),
             ("no record at all", "something else\n", "", "checkpoint-io-failed", False),
             ("safe=1 truncated (no newline) after an earlier safe=0", SAFE0 + "gkg-filter-checkpoint-error safe=1", "", "checkpoint-io-failed", False),
             ("safe=1 record", SAFE1, "", "checkpoint-io-incomplete", True))
    for i, (label, out, err, want, copied) in enumerate(cases):
        wd = worker.OUT / ("t959o-u1-%d" % i)
        def runner(cmd, out=out, err=err):
            (Path(_tok(cmd, "--out")) / "matches.jsonl").write_text('{"a": 1}\n')
            return _Res(75, out, err)
        res, _ = _run_capture({"id": "o-u1-%d" % i, "job": base}, wd, runner)
        check("959o U1: %s -> %s" % (label, want), res == {"gdelt-fetch": want}, str(res))
        check("959o U1: %s -> checkpoint %s (the second guard agrees)" % (label, "copied" if copied else "not copied"),
              (wd / "gdelt" / "matches.jsonl").exists() == copied)
    # F4: a marked refusal still copies its (consistent) checkpoint; an unexpected exit does not.
    for rc, out, copied, lab in ((1, "refusal msg\ngkg-filter-refusal\n", True, "marked refusal"), (137, "", False, "SIGKILL")):
        wd = worker.OUT / ("t959o-f4c-%d" % rc)
        def runner(cmd, rc=rc, out=out):
            (Path(_tok(cmd, "--out")) / "matches.jsonl").write_text('{"a": 1}\n')
            return _Res(rc, out)
        _run_capture({"id": "o-f4c-%d" % rc, "job": base}, wd, runner)
        check("959o F4: %s -> checkpoint %s" % (lab, "copied" if copied else "not copied"), (wd / "gdelt" / "matches.jsonl").exists() == copied)
    # F4: a SIGKILL-style exit is retryable: no publish, not done, quarantined, claim released.
    pubs, dones, quar = [], [], []
    o_pub, o_md, o_run, o_q = worker.publish, worker._mark_done, worker.run_gdelt_fetch, worker._gdelt_quarantine_checkpoint
    worker.publish = lambda job, wd, m: pubs.append(job["id"]) or "sha"
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: dones.append(job["id"]) or True
    worker._gdelt_quarantine_checkpoint = lambda jid, wd, *_a: quar.append(jid) or True
    rets = {}
    try:
        for st, jid in (("unexpected-exit-137", "o-f4-137"), ("unexpected-exit--9", "o-f4-sig"), ("unexpected-exit-1", "o-f4-1"),
                        ("refused", "o-f4-ref"), ("resume-predecessor-missing", "o-f7-pred"), ("resume-mode-mismatch", "o-f7-mode")):
            worker.run_gdelt_fetch = lambda job, wd, st=st: {"gdelt-fetch": st}
            rets[jid] = worker._execute({"id": jid, "job": base})
    finally:
        worker.publish, worker._mark_done, worker.run_gdelt_fetch, worker._gdelt_quarantine_checkpoint = o_pub, o_md, o_run, o_q
    for jid in ("o-f4-137", "o-f4-sig", "o-f4-1"):
        check("959o F4: %s is never published and never marked done" % jid, jid not in pubs and jid not in dones)
        check("959o F4: %s checkpoint is quarantined and the claim is released for retry" % jid, jid in quar and rets[jid] == "incomplete", str((quar, rets[jid])))
    check("959o F4: a marked refusal keeps the terminal behaviour (published, marked done)", "o-f4-ref" in pubs and "o-f4-ref" in dones)
    for jid in ("o-f7-pred", "o-f7-mode"):
        check("959o F7: %s neither publishes nor marks done" % jid, jid not in pubs and jid not in dones)
        check("959o F7: %s is retryable (claim released, stall noted)" % jid, rets[jid] == "incomplete", str(rets[jid]))
    check("959o F7: both statuses are in the no-publish set", all(x in worker.GDELT_NO_PUBLISH for x in ("resume-predecessor-missing", "resume-mode-mismatch")))
    # F5: ENOSPC on the log or sidecar write after the intent exists is the no-publish retry outcome.
    for target in ("gdelt-fetch.log", "gdelt_fetch.json"):
        real_wt = Path.write_text
        def wt(self, *a, **k):
            if self.name == target:
                raise OSError(28, "No space left on device")
            return real_wt(self, *a, **k)
        Path.write_text = wt
        try:
            res, _ = _run_capture({"id": "o-f5-" + target[:8], "job": base}, worker.OUT / ("t959o-f5-" + target[:8]), lambda c: _Res())
        finally:
            Path.write_text = real_wt
        # 959an-6: this used to expect checkpoint-io-failed (the old test encoded the quarantine);
        # a report-only failure with a safe checkpoint is the separate report-io-failed status.
        check("959o F5: ENOSPC writing %s is report-io-failed (no publish), not an escaped OSError" % target,
              res == {"gdelt-fetch": "report-io-failed"} and worker._gdelt_no_publish(res["gdelt-fetch"]), str(res))
    # F8: a publication TimeoutExpired for an incomplete run takes the unconfirmed-publication path.
    noted, failed, released = [], [], []
    o_pub, o_run, o_note, o_rf, o_ri = worker.publish, worker.run_gdelt_fetch, worker._gdelt_note_incomplete, worker._record_publish_failure, worker._gdelt_release_intent
    def fake_run(job, wd):
        g = Path(wd) / "gdelt"; g.mkdir(parents=True, exist_ok=True)
        (g / "gdelt_fetch.json").write_text(json.dumps({"files_done": 2, "macro_files_done": 0, "absent_files": 0, "transient_files": 0}))
        return {"gdelt-fetch": "timeout"}
    def boom(job, wd, m):
        raise _sp.TimeoutExpired("git push", 600)
    worker.publish, worker.run_gdelt_fetch = boom, fake_run
    worker._gdelt_note_incomplete = lambda jid, total, now_ts=None: noted.append((jid, total))
    worker._record_publish_failure = lambda job: failed.append(job["id"])
    worker._gdelt_release_intent = lambda jid, *a, **k: released.append(jid) or True
    try:
        ret = worker._execute({"id": "o-f8", "job": base})
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._gdelt_note_incomplete = o_pub, o_run, o_note
        worker._record_publish_failure, worker._gdelt_release_intent = o_rf, o_ri
    check("959o F8: publish TimeoutExpired on an incomplete run: failure recorded, stall noted, intent released, claim released",
          failed == ["o-f8"] and noted == [("o-f8", 0)] and released == ["o-f8"] and ret == "incomplete", str((failed, noted, released, ret)))


@_git_isolated
def test_959p_f2_split_matches():
    """959p F2: oversize matches files are committed as line-aligned parts and rebuilt on restore."""
    d = Path(_test_tmp.mkdtemp())
    src, dst = d / "src" / "matches.jsonl", d / "run" / "matches.jsonl"
    src.parent.mkdir(); dst.parent.mkdir()
    lines = ['{"file": "f%d", "pad": "%s"}\n' % (i, "x" * (i % 7)) for i in range(40)]
    body = "".join(lines).encode()
    src.write_bytes(body)
    (dst.parent / "matches.jsonl.part0099").write_text("stale\n")
    worker._gdelt_copy_matches(src, dst, limit=200)
    parts = sorted(dst.parent.glob("matches.jsonl.part[0-9][0-9][0-9][0-9]"))
    check("959p F2: oversize file becomes parts, whole file absent, stale part dropped",
          len(parts) > 1 and not dst.exists() and parts[-1].name != "matches.jsonl.part0099", str([q.name for q in parts]))
    check("959p F2: every part within the limit and ends on a line boundary",
          all(q.stat().st_size <= 200 and q.read_bytes().endswith(b"\n") for q in parts))
    check("959p F2: parts concatenate to the original", b"".join(q.read_bytes() for q in parts) == body)
    worker._gdelt_join_parts(dst.parent, "matches.jsonl")
    check("959p F2: join rebuilds the identical file and removes the parts",
          dst.read_bytes() == body and not list(dst.parent.glob("matches.jsonl.part[0-9][0-9][0-9][0-9]")))
    worker._gdelt_copy_matches(src, dst, limit=len(body))
    check("959p F2: a file at the limit is copied whole, no parts",
          dst.read_bytes() == body and not list(dst.parent.glob("matches.jsonl.part[0-9][0-9][0-9][0-9]")))
    (dst.parent / "matches.jsonl.part0000").write_text("x\n")
    try:
        worker._gdelt_join_parts(dst.parent, "matches.jsonl"); both = False
    except RuntimeError:
        both = True
    check("959p F2: parts next to a whole file are refused", both)
    # restore from a published run that holds parts only
    _fixtures_env()
    jid = "f2-parts"
    rd = _make_archive_run("2026-11-27", "120000", "x", jid, "f1\n", published=False, no_matches=True)
    (rd / "gdelt" / "matches.jsonl.part0000").write_text('{"file": "f1", "a": 1}\n')
    (rd / "gdelt" / "matches.jsonl.part0001").write_text('{"file": "f1", "a": 2}\n')
    arch = worker.ROOT / "archive-push"
    _git("add", "-A", str(rd), cwd=arch); _git("commit", "-m", "run " + rd.name, cwd=arch)
    _git("push", "origin", "HEAD:archive", cwd=arch)
    wd = worker.OUT / "t959p-f2"; wd.mkdir(parents=True, exist_ok=True)
    got = worker._gdelt_restore_remote(arch, jid, wd / "gdelt-state", wd / "gdelt-out", mode="fixtures")
    mp = wd / "gdelt-out" / "matches.jsonl"
    check("959p F2: restore rebuilds matches.jsonl from the published parts",
          got is not None and mp.exists() and mp.read_text() == '{"file": "f1", "a": 1}\n{"file": "f1", "a": 2}\n'
          and not list((wd / "gdelt-out").glob("*.part*")), str(got))


@_git_isolated
def test_959p_worker_findings():
    import subprocess as sp
    # F10: no failure path of publish() leaves residue in the archive checkout
    root = Path(_test_tmp.mkdtemp())
    arch = root / "archive-push"
    arch.mkdir()
    for c in (["init", "-q", "-b", "archive"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        sp.run(["git", "-C", str(arch)] + c, check=True)
    (arch / "keep.txt").write_text("k")
    sp.run(["git", "-C", str(arch), "add", "-A"], check=True)
    sp.run(["git", "-C", str(arch), "commit", "-qm", "base"], check=True)
    o_root, o_run = worker.ROOT, worker._publish_run
    worker.ROOT = root
    def residue():
        (arch / "worker-runs" / "2026-01-01" / "x__j").mkdir(parents=True)
        (arch / "worker-runs" / "2026-01-01" / "x__j" / "f").write_text("partial")
        (arch / "keep.txt").write_text("edited")
        sp.run(["git", "-C", str(arch), "add", "-A"], check=True)   # even a staged residue
    def porcelain():
        return sp.run(["git", "-C", str(arch), "status", "--porcelain"], capture_output=True, text=True).stdout
    try:
        worker._publish_run = lambda j, r, m: (residue(), False)[1]
        res = worker.publish({"id": "j"}, root / "res", {})
        check("959p F10: a False publish leaves a clean archive checkout", res is False and porcelain() == "" and (arch / "keep.txt").read_text() == "k", porcelain())
        def boom(j, r, m):
            residue(); raise RuntimeError("boom")
        worker._publish_run = boom
        try:
            worker.publish({"id": "j"}, root / "res", {}); raised = False
        except RuntimeError:
            raised = True
        check("959p F10: an exception leaves a clean checkout and still propagates", raised and porcelain() == "", porcelain())
        worker._publish_run = lambda j, r, m: "deadbeef"
        check("959p F10: a successful publish is untouched", worker.publish({"id": "j"}, root / "res", {}) == "deadbeef")
    finally:
        worker.ROOT, worker._publish_run = o_root, o_run
    # F10: the run is staged outside the checkout; a failing move leaves nothing in it
    root2 = Path(_test_tmp.mkdtemp())
    arch2 = root2 / "archive-push"; arch2.mkdir()
    for c in (["init", "-q", "-b", "archive"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        sp.run(["git", "-C", str(arch2)] + c, check=True)
    (arch2 / "keep.txt").write_text("k")
    sp.run(["git", "-C", str(arch2), "add", "-A"], check=True)
    sp.run(["git", "-C", str(arch2), "commit", "-qm", "base"], check=True)
    resd = root2 / "results"; resd.mkdir(); (resd / "a.txt").write_text("a")
    o_sh, o_root = worker.sh, worker.ROOT
    worker.ROOT = root2
    real_sh = worker.sh
    stage_seen = []
    mv_calls = []     # 959av av-7: every mv the publication issues
    def fake_sh(cmd, *a, **k):
        if "rev-parse refs/remotes/origin/archive" in cmd:   # 959t F5: tip == HEAD in a remote-less stub
            return real_sh(cmd.replace("refs/remotes/origin/archive", "HEAD"), *a, **k)
        if "pull --ff-only" in cmd or "fetch origin" in cmd \
                or "merge-base --is-ancestor" in cmd \
                or "rev-parse -q --verify refs/remotes" in cmd:
            # 959r F9: the checkout has no origin here; the remote-sync
            # steps (now checked) are stubbed as successful.
            return real_sh("true", timeout=10)
        if cmd.startswith("cp -r") or "-exec cp -r" in cmd:
            stage_seen.append(cmd)
        if " mv " in cmd:
            mv_calls.append(cmd)
            return real_sh("false", timeout=10)
        return real_sh(cmd, *a, **k)
    worker.sh = fake_sh
    try:
        res = worker.publish({"id": "j2", "job": "x"}, resd, {})
    finally:
        worker.sh, worker.ROOT = o_sh, o_root
    check("959av av-7: the injected move failure was reached, exactly one mv call, before the cleanup assertions", len(mv_calls) == 1, str(mv_calls))
    check("959p F10: the copy target is outside the archive checkout", stage_seen and str(arch2) not in stage_seen[0], str(stage_seen))
    check("959p F10: a failing move returns False and leaves the checkout clean", res is False and not (arch2 / "worker-runs").exists()
          and sp.run(["git", "-C", str(arch2), "status", "--porcelain"], capture_output=True, text=True).stdout == "")
    check("959p F10: the staging directory is removed", not list(root2.glob("publish-stage-*")))
    # F4: stream validation is separate from the window check
    en = b"1 a http://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"
    tr = b"1 a http://data.gdeltproject.org/gdeltv2/20240501000000.translation.gkg.csv.zip\n"
    def vf(b, st):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_bytes(b)
        try:
            return worker._validate_master_file(tf, "x", st)
        except ValueError:
            return "refused"
    check("959p F4: english listing accepted as english, translation as translation", vf(en, "english") == 1 and vf(tr, "translation") == 1)
    check("959p F4: a swapped listing is refused both ways", vf(tr, "english") == "refused" and vf(en, "translation") == "refused")
    check("959p F4: a listing with no entries in any window still passes the stream check", vf(b"1 a http://data.gdeltproject.org/gdeltv2/19990101000000.gkg.csv.zip\n", "english") == 1)
    # F3: the diagnostic log write is best effort on both no-publish paths
    _fixtures_env()
    live = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode live"
    _make_archive_run("2026-11-27", "100000", "x", "p959-pred", "FIXTURE-STATE\n", mode="fixtures")
    real_wt = Path.write_text
    def wt(self, *a, **k):
        if self.name == "gdelt-fetch.log":
            raise OSError(28, "No space left on device")
        return real_wt(self, *a, **k)
    Path.write_text = wt
    _http2, _restore2 = _block_urlopen()
    try:
        res, _ = _run_capture({"id": "p959-succ", "job": live + " --resume-from p959-pred"}, worker.OUT / "t959p-f3a", lambda c: _Res())
        o_pick = worker._gdelt_pick_published_ranked
        boom_seen = []
        def pick_boom(arch, src, mode, strict=False, window=None, digests=None):   # 959de F-3456: matches the production call
            boom_seen.append(digests)
            raise RuntimeError("git failed")
        worker._gdelt_pick_published_ranked = pick_boom
        try:
            res2, _ = _run_capture({"id": "p959-own", "job": live + " --resume-from p959-pred"}, worker.OUT / "t959p-f3b", lambda c: _Res())
        finally:
            worker._gdelt_pick_published_ranked = o_pick
    finally:
        Path.write_text = real_wt
        _restore2()
    check("959ap-2: the restore-gate F3 cases made no HTTP request", _http2 == [], str(_http2))
    check("959p F3: ENOSPC on the log in the predecessor-refusal path still returns the original status", res == {"gdelt-fetch": "resume-mode-mismatch"}, str(res))
    check("959p F3: ENOSPC on the log in the archive-lookup-failure path still returns the original status", res2 == {"gdelt-fetch": "archive-check-failed"}, str(res2))
    check("959de F-3456: the injected lookup fault itself was reached (not a TypeError from the stub signature)",
          len(boom_seen) >= 1, str(boom_seen))
    # F1: a failed publication records a stall from the STORED total, never local progress
    noted = []
    o_pub, o_run, o_note, o_rf, o_ri, o_rd = worker.publish, worker.run_gdelt_fetch, worker._gdelt_note_incomplete, worker._record_publish_failure, worker._gdelt_release_intent, worker._gdelt_progress_read
    def fake_run(job, wd):
        g = Path(wd) / "gdelt"; g.mkdir(parents=True, exist_ok=True)
        (g / "gdelt_fetch.json").write_text(json.dumps({"files_done": 24, "macro_files_done": 0, "absent_files": 0, "transient_files": 0}))
        return {"gdelt-fetch": "timeout"}
    worker.publish, worker.run_gdelt_fetch = (lambda j, w, m: None), fake_run
    worker._gdelt_note_incomplete = lambda jid, total, now_ts=None: noted.append((jid, total))
    worker._gdelt_progress_read = lambda jid: {"total": 100, "stalls": 0}
    worker._record_publish_failure = lambda job: None
    worker._gdelt_release_intent = lambda jid, *a, **k: True
    try:
        worker._execute({"id": "p959-f1", "job": live})
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._gdelt_note_incomplete = o_pub, o_run, o_note
        worker._record_publish_failure, worker._gdelt_release_intent, worker._gdelt_progress_read = o_rf, o_ri, o_rd
    check("959q F8: failed publication passes 0 (callee keeps the stored total 100; local progress 24 never used)", noted == [("p959-f1", 0)], str(noted))
    # F1 end to end: the real recorder keeps the mark and counts the stall
    jid = "p959-f1-real"
    worker._gdelt_progress_write = getattr(worker, "_gdelt_progress_write", None)
    worker._gdelt_note_incomplete(jid, 100)
    r1 = worker._gdelt_progress_read(jid)
    worker._gdelt_note_incomplete(jid, int((worker._gdelt_progress_read(jid) or {}).get("total") or 0))
    r2 = worker._gdelt_progress_read(jid)
    check("959p F1: the stored total is unchanged and stalls advance", r2["total"] == 100 and r2["stalls"] == r1["stalls"] + 1, str((r1, r2)))


class _RespCL(_Resp):
    """_Resp with a Content-Length header (959q F6)."""
    def __init__(self, b, cl):
        _Resp.__init__(self, b)
        # cl: None (no header) or an int delta added to the true length
        self.headers = {"Content-Length": str(len(b) + cl)} if cl is not None else {}


@_git_isolated
def test_959q_findings():
    import io as _io
    fixjob = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # F1: --resume-from with no archive configured is no fresh start
    _fixtures_env()
    o_root, o_url = worker.ROOT, os.environ.pop("GATOR_BUS_URL", None)
    worker.ROOT = Path(_test_tmp.mkdtemp())
    root_f1 = worker.ROOT
    try:
        res, seen = _run_capture({"id": "q-f1", "job": fixjob + " --resume-from q-pred"},
                                 worker.OUT / "t959q-f1", lambda c: _Res(), archive=None)
        res2, seen2 = _run_capture({"id": "q-f1b", "job": fixjob},
                                   worker.OUT / "t959q-f1b", lambda c: _Res(), archive=None)
    finally:
        worker.ROOT = o_root
        if o_url is not None:
            os.environ["GATOR_BUS_URL"] = o_url
    check("959y F6: neither no-archive run created archive-push",
          not (root_f1 / "archive-push").exists())
    check("959q F1: --resume-from without an archive returns archive-check-failed, filter not launched",
          res == {"gdelt-fetch": "archive-check-failed"} and "cmd" not in seen, str(res))
    check("959q F1: no predecessor and no archive stays a valid fresh start (filter launched)",
          "cmd" in seen2 and res2 != {"gdelt-fetch": "archive-check-failed"}, str(res2))
    # F2: bare-path / foreign-host entries refuse the listing
    for line in (b"1 a /x/20240501000000.gkg.csv.zip\n",
                 b"1 a https://evil.example/x/20240501000000.gkg.csv.zip\n"):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"
        tf.write_bytes(line + b"1 a https://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n")
        try:
            worker._validate_master_file(tf, "m", "english"); ok = False
        except ValueError:
            ok = True
        check("959q F2: listing with an unfetchable GKG entry is refused (%r)" % line[:12], ok)
    # F6: truncated master download
    good = b"123 abc http://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"
    livejob = "gdelt-fetch --start 20240501000000 --end 20240501000000"
    o_open = worker.urlopen
    for cl, want, tag in ((10, "master-download-failed", "short"), (-1, "master-download-failed", "long"),
                          (0, "ok", "exact"), (None, "ok", "absent")):
        ran = []
        worker.urlopen = lambda req, timeout=0, _c=cl: _RespCL(_stream_body(req, good), _c)
        try:
            res, seen = _run_capture({"id": "q-f6" + tag, "job": livejob}, worker.OUT / ("t959q-f6" + tag),
                                     lambda c: ran.append(c) or _Res())
        finally:
            worker.urlopen = o_open
        check("959q F6: Content-Length %s -> %s" % (tag, want),
              res == {"gdelt-fetch": want}, str(res))
    # F4: unreadable intent keeps the marker, returns False
    jid = "q-f4"; ip = worker._intent_path(jid); ip.parent.mkdir(parents=True, exist_ok=True)
    ip.write_text("{")
    mk = worker._gdelt_cleanup_marker(jid); mk.parent.mkdir(parents=True, exist_ok=True)
    mk.write_text("{}")
    o_id = worker._gdelt_intent_identity
    worker._gdelt_intent_identity = lambda j: None
    try:
        r = worker._gdelt_release_intent(jid, "sha", expect="deadbeef")
    finally:
        worker._gdelt_intent_identity = o_id
    check("959q F4: unreadable intent: marker and intent kept, returns False", r is False and mk.exists() and ip.exists())
    worker._gdelt_intent_identity = lambda j: "other"
    try:
        r = worker._gdelt_release_intent(jid, "sha", expect="deadbeef")
    finally:
        worker._gdelt_intent_identity = o_id
    check("959q F4: readable different digest: marker dropped, intent kept, True", r is True and not mk.exists() and ip.exists())
    ip.unlink()
    # 959ai-4: initialise the LOCAL archive after the no-archive controls and before
    # the publisher-fault loop (standalone, with no archive or bus URL, dispatch
    # would skip the publish() stub and the cases would pass on the stall path).
    _ensure_remote()
    # F3 / F5 / F8: publish raising OSError, or returning False for a non-incomplete tool
    case_no = [0]
    for label, pubfn, tool in (("OSError", None, "ok"), ("False/ok tool", lambda j, w, m: None, "ok"),
                               ("False/incomplete tool", lambda j, w, m: None, "timeout")):
        noted, released = [], []
        case_no[0] += 1
        base = {"id": "q-f3-%d" % case_no[0], "job": fixjob}   # fresh id: a prior case's intent must not gate this one
        o_pub, o_run, o_note, o_rel = (worker.publish, worker.run_gdelt_fetch,
                                       worker._gdelt_note_incomplete, worker._gdelt_release_intent)
        def fake_run(job, wd, _t=tool):
            g = Path(wd) / "gdelt"; g.mkdir(parents=True, exist_ok=True)
            (g / "gdelt_fetch.json").write_text(json.dumps({"files_done": 4}))
            return {"gdelt-fetch": _t}
        def raiser(j, w, m):
            raise OSError("disk")
        pub_calls = []
        worker.publish = lambda j, w, m, _f=(pubfn or raiser): pub_calls.append(1) or _f(j, w, m)
        worker.run_gdelt_fetch = fake_run
        worker._gdelt_note_incomplete = lambda jid, total, now_ts=None: noted.append((jid, total))
        worker._gdelt_release_intent = lambda jid, *a, **k: released.append(jid) or True
        o_rd = worker._gdelt_progress_read
        worker._gdelt_progress_read = lambda jid: {"total": "not-a-number", "stalls": 0}  # int() would raise
        o_done = worker._mark_done; marked = []
        worker._mark_done = lambda j, s: marked.append(j)
        try:
            out = worker._execute(base)
        except BaseException as e:
            out = "RAISED %r" % e
        finally:
            (worker.publish, worker.run_gdelt_fetch, worker._gdelt_note_incomplete,
             worker._gdelt_release_intent) = o_pub, o_run, o_note, o_rel
            worker._gdelt_progress_read = o_rd; worker._mark_done = o_done
        check("959q F3/F5/F8: failed publication (%s): stall noted with 0, intent released, incomplete, not done" % label,
              out == "incomplete" and noted == [(base["id"], 0)] and released == [base["id"]] and not marked,
              str((out, noted, released, marked)))
        check("959ai-4: the publisher stub was reached exactly once for (%s)" % label, pub_calls == [1], str(pub_calls))
    # F7: lost-reply push: unconfirmed local commit kept on a ref, branch moved back
    _ensure_remote()
    arch = worker.ROOT / "archive-push"
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    _git("reset", "--hard", "origin/archive", cwd=arch)
    (arch / "unconfirmed.txt").write_text("u\n")
    _git("add", "-A", cwd=arch); _git("commit", "-m", "unconfirmed", cwd=arch)
    sha = _git("rev-parse", "HEAD", cwd=arch).strip()
    (arch / "junk.txt").write_text("residue\n")
    check("959q F7: cleanup reports clean", worker._publish_clean_residue(arch) is True)
    check("959q F7: unconfirmed commit is kept on refs/unconfirmed/<sha>",
          _git("rev-parse", "refs/unconfirmed/" + sha, cwd=arch).strip() == sha)
    check("959q F7: HEAD is back on the remote branch tip and the residue file is gone",
          _git("rev-parse", "HEAD", cwd=arch).strip() == _git("rev-parse", "origin/archive", cwd=arch).strip()
          and not (arch / "junk.txt").exists())
    # push-landed case: the commit stays at HEAD
    (arch / "landed.txt").write_text("l\n")
    _git("add", "-A", cwd=arch); _git("commit", "-m", "landed", cwd=arch)
    lsha = _git("rev-parse", "HEAD", cwd=arch).strip()
    _git("push", "origin", "HEAD:archive", cwd=arch)
    worker._publish_clean_residue(arch)
    check("959q F7: a commit that landed on the remote stays at HEAD, no unconfirmed ref",
          _git("rev-parse", "HEAD", cwd=arch).strip() == lsha
          and _sp.run(["git", "rev-parse", "-q", "--verify", "refs/unconfirmed/" + lsha], cwd=arch).returncode != 0)
    # F9 + N1: publish() with split matches; no gdelt-out duplicate; originals restorable
    jid = "q-n1"
    wd = worker.OUT / "t959q-n1"
    if wd.exists():
        _sh.rmtree(wd)
    lines = ['{"file": "f%d", "pad": "%s"}\n' % (i, "x" * (i % 7)) for i in range(40)]
    body = "".join(lines).encode()
    _dg5 = worker._gdelt_input_digests()
    def runner(cmd):
        od = Path(_tok(cmd, "--out")); od.mkdir(parents=True, exist_ok=True)
        (od / "matches.jsonl").write_bytes(body)
        sd = Path(_tok(cmd, "--state")); sd.mkdir(parents=True, exist_ok=True)
        # 959ag-10: every row's archive has a completion marker (this test is
        # about part splitting, not about unmarked rows)
        (sd / "done.txt").write_text("".join("f%d\n" % i for i in range(40)))
        # 959aa N5: a matching config, so the published checkpoint is restorable
        (sd / "config.json").write_text(json.dumps({
            "start": "20240501000000", "end": "20240501000000",
            _dg5["config.json"][0]: _dg5["config.json"][1], "out": str(od)}))
        return _Res()
    o_lim = worker.GDELT_MATCH_PART_BYTES
    worker.GDELT_MATCH_PART_BYTES = 200
    try:
        res, seen = _run_capture({"id": jid, "job": fixjob}, wd, runner)
        sha = worker.publish({"id": jid, "job": fixjob}, wd, {"job": fixjob})
    finally:
        worker.GDELT_MATCH_PART_BYTES = o_lim
    check("959q N1: publish() returned a commit sha", bool(sha), str(res))
    tree = _git("ls-tree", "-r", "--name-only", "HEAD", cwd=arch).splitlines()
    mine = [t for t in tree if "__" + jid in t]
    parts = sorted(t for t in mine if "/gdelt/matches.jsonl.part" in t and not t.endswith(".parts.json"))
    check("959q N1: committed tree holds the parts and no unsplit duplicate",
          len(parts) > 1 and not any(t.endswith("/gdelt/matches.jsonl") for t in mine), str(mine))
    check("959q F9: committed tree has no gdelt-out/ entries, but keeps gdelt-state/",
          not any("/gdelt-out/" in t for t in mine) and any("/gdelt-state/done.txt" in t for t in mine), str(mine))
    check("959q N1: committed parts concatenate to the original bytes",
          b"".join(_sp.run(["git", "show", "HEAD:" + t], cwd=arch, capture_output=True).stdout for t in parts) == body)
    check("959q F9: local gdelt-out/matches.jsonl is untouched for retries",
          (wd / "gdelt-out" / "matches.jsonl").read_bytes() == body)
    # 959aa N5: the checkpoint publish() wrote restores into a fresh workdir, bytes and done state intact
    wd5 = worker.OUT / "t959aa-n5-fresh"
    if wd5.exists():
        _sh.rmtree(wd5)
    wd5.mkdir(parents=True)
    got5 = worker._gdelt_restore_remote(arch, jid, wd5 / "gdelt-state", wd5 / "gdelt-out", mode="fixtures")
    check("959aa N5: the published split checkpoint restores, match bytes identical, done state present",
          got5 is not None and (wd5 / "gdelt-out" / "matches.jsonl").read_bytes() == body
          and (wd5 / "gdelt-state" / "done.txt").read_text() == "".join("f%d\n" % i for i in range(40))
          and not list((wd5 / "gdelt-out").glob("*.part*")), str(got5))
    # 959v F3: with the post-copy strip disabled, gdelt-out/ still never reaches the stage
    jid3 = "v-f3"
    wd3 = worker.OUT / "t959v-f3"
    if wd3.exists():
        _sh.rmtree(wd3)
    res3, _s3 = _run_capture({"id": jid3, "job": fixjob}, wd3, runner)
    o_sh = worker.sh
    def sh_nostrip(cmd, *a, **k):
        if "rm -rf" in cmd and cmd.rstrip().endswith("/gdelt-out"):
            return _Res()
        return o_sh(cmd, *a, **k)
    worker.sh = sh_nostrip
    try:
        sha3 = worker.publish({"id": jid3, "job": fixjob}, wd3, {"job": fixjob})
    finally:
        worker.sh = o_sh
    tree3 = [t for t in _git("ls-tree", "-r", "--name-only", "HEAD", cwd=arch).splitlines() if "__" + jid3 in t]
    check("959v F3: staging copy excludes gdelt-out/ itself (strip disabled), state and parts kept, local copy intact",
          bool(sha3) and not any("/gdelt-out/" in t for t in tree3) and any("/gdelt-state/done.txt" in t for t in tree3)
          and (wd3 / "gdelt-out" / "matches.jsonl").exists(), str(tree3))
    # F10: fixtures mode passes --offline; live mode does not
    res, seen = _run_capture({"id": "q-f10", "job": fixjob}, worker.OUT / "t959q-f10", lambda c: _Res())
    check("959q F10: fixtures mode launches the filter with --offline", "--offline" in shlex.split(seen["cmd"]))
    ran = []
    worker.urlopen = lambda req, timeout=0: _Resp(_stream_body(req, good))
    try:
        res, seen = _run_capture({"id": "q-f10l", "job": livejob}, worker.OUT / "t959q-f10l", lambda c: _Res())
    finally:
        worker.urlopen = o_open
    check("959q F10: live mode keeps downloading (no --offline)", "--offline" not in shlex.split(seen["cmd"]))
    # F10 filter side + M1
    fx = Path(_test_tmp.mkdtemp())
    (fx / "m.txt").write_text("1 a https://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n")
    al = worker.CODE / "evaluation" / "gdelt_alias_table.csv"
    r = _sp.run([sys.executable, str(worker.CODE / "scripts" / "gdelt_gkg_filter.py"), "--offline",
                 "--master", str(fx / "m.txt"), "--aliases", str(al), "--start", "20240501000000",
                 "--end", "20240501000000", "--state", str(fx / "s"), "--out", str(fx / "o")],
                capture_output=True, text=True, timeout=60)
    check("959q F10: filter --offline refuses a listing with a file still to do (exit 1, no download)",
          r.returncode == 1 and "--offline" in (r.stdout + r.stderr), str((r.returncode, r.stderr[-200:])))
    sys.path.insert(0, str(worker.CODE / "scripts"))
    import gdelt_gkg_filter as gf
    o_fs = gf.fsync_dir
    base_d = Path(_test_tmp.mkdtemp()); target = base_d / "a" / "b"
    def fs(path):
        if str(path) == str(base_d.parent):   # an ancestor above the new directories
            raise PermissionError("search-only")
        return o_fs(path)
    gf.fsync_dir = fs
    try:
        gf.makedirs_durable(str(target)); ok = True
    except PermissionError:
        ok = False
    finally:
        gf.fsync_dir = o_fs
    check("959q M1: a read-denied ancestor above the parent is skipped, no PermissionError", ok)
    def fs2(path):
        if str(path) == str(target.parent):
            raise PermissionError("denied")
        return o_fs(path)
    target.mkdir(parents=True, exist_ok=True)   # existing dir: only the ancestor walk runs
    gf.fsync_dir = fs2
    try:
        gf.makedirs_durable(str(target)); hard = False
    except PermissionError:
        hard = True
    finally:
        gf.fsync_dir = o_fs
    # 959ad-2: this encoded the bug for a directory the job did NOT create.
    check("959ad-2: a read-denied direct parent of a pre-existing directory is tolerated", not hard)
    new_t = target / "c"
    def fs3(path):
        if str(path) == str(new_t.parent):
            raise PermissionError("denied")
        return o_fs(path)
    gf.fsync_dir = fs3
    try:
        gf.makedirs_durable(str(new_t)); hard2 = False
    except PermissionError:
        hard2 = True
    finally:
        gf.fsync_dir = o_fs
    check("959q M1: a read-denied direct parent of a directory the job created is still a hard error", hard2)


@_git_isolated
def test_959s_worker_findings():
    import subprocess as sp
    _fixtures_env()
    # F4: a same-second republication must not publish over an existing dest
    root = Path(_test_tmp.mkdtemp()); arch = root / "archive-push"; arch.mkdir()
    for c in (["init", "-q", "-b", "archive"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        sp.run(["git", "-C", str(arch)] + c, check=True)
    (arch / "keep.txt").write_text("k")
    sp.run(["git", "-C", str(arch), "add", "-A"], check=True)
    sp.run(["git", "-C", str(arch), "commit", "-qm", "base"], check=True)
    resd = root / "results"; resd.mkdir(); (resd / "a.txt").write_text("a")
    class _FixedDT:
        @staticmethod
        def now(tz=None):
            import datetime as _d
            return _d.datetime(2026, 11, 28, 12, 0, 0, tzinfo=_d.timezone.utc)
    dest = arch / "worker-runs" / "2026-11-28" / "120000__x__j4"
    dest.mkdir(parents=True); (dest / "manifest.json").write_text("OLD")
    sp.run(["git", "-C", str(arch), "add", "-A"], check=True)   # a published run is tracked
    sp.run(["git", "-C", str(arch), "commit", "-qm", "old run"], check=True)
    o_sh, o_root, o_dt = worker.sh, worker.ROOT, worker.datetime
    real_sh = worker.sh
    def fake_sh(cmd, *a, **k):
        if "rev-parse refs/remotes/origin/archive" in cmd:   # 959t F5: tip == HEAD in a remote-less stub
            return real_sh(cmd.replace("refs/remotes/origin/archive", "HEAD"), *a, **k)
        if "pull --ff-only" in cmd or "fetch origin" in cmd or "merge-base --is-ancestor" in cmd \
                or "rev-parse -q --verify refs/remotes" in cmd:
            return real_sh("true", timeout=10)
        return real_sh(cmd, *a, **k)
    worker.sh, worker.ROOT, worker.datetime = fake_sh, root, _FixedDT
    try:
        res = worker._publish_run({"id": "j4", "job": "x"}, resd, {"id": "new"})
    finally:
        worker.sh, worker.ROOT, worker.datetime = o_sh, o_root, o_dt
    check("959s F4: publishing over an existing dest returns False", res is False, str(res))
    check("959s F4: the old manifest is untouched and no staging dir is nested inside it",
          (dest / "manifest.json").read_text() == "OLD" and [p.name for p in dest.iterdir()] == ["manifest.json"],
          str(sorted(p.name for p in dest.iterdir())))
    check("959s F4: the staging dir is removed", not list(root.glob("publish-stage-*")))
    # F5: one overall deadline over the master download, including the read loop
    import time as _t
    class _Slow:
        reads = 0
        chunks = 0
        clock = 0.0
        def read(self, n=-1):
            _Slow.reads += 1
            if _Slow.reads > 60:
                return b""
            _Slow.clock += 0.05      # fake monotonic time advances per nonempty chunk
            _Slow.chunks += 1
            return b"x" * 16
        def __enter__(self): return self
        def __exit__(self, *a): return False
    _ensure_remote()
    o_url, o_dl = worker.urlopen, worker.GDELT_MASTER_DOWNLOAD_DEADLINE_S
    worker.urlopen = lambda req, timeout=300: _Slow()
    worker.GDELT_MASTER_DOWNLOAD_DEADLINE_S = 0.1
    _o_mono = worker.time.monotonic
    worker.time.monotonic = lambda: _Slow.clock
    wd = worker.OUT / "t959s-f5"; wd.mkdir(parents=True, exist_ok=True)
    try:
        r5 = worker.run_gdelt_fetch({"id": "s-f5", "job": "gdelt-fetch --start 20240501000000 --end 20240531235959"}, wd)
    finally:
        worker.urlopen, worker.GDELT_MASTER_DOWNLOAD_DEADLINE_S = o_url, o_dl
        worker.time.monotonic = _o_mono
    check("959s F5: a slow-but-alive master hits the overall deadline and routes to master-download-failed",
          r5 == {"gdelt-fetch": "master-download-failed"}, str(r5))
    check("959s F5: at least one chunk was read and the download was rejected before EOF (fake clock, no sleeps)",
          _Slow.chunks >= 1 and _Slow.reads <= 60 and _Slow.chunks < 60, str((_Slow.chunks, _Slow.reads)))
    check("959s F5: no partial master listing left behind", not any("masterfilelist" in str(q) for q in wd.rglob("*")))
    # F7: the marker replacement is atomic; a failure mid-write keeps the old marker
    mk = Path(_test_tmp.mkdtemp()) / "marker.json"
    worker._write_synced(mk, '{"claim_pending": true, "claim_attempt": "a1"}')
    real_fs = os.fsync
    def bad_fsync(fd):
        raise OSError("disk")
    os.fsync = bad_fsync
    try:
        try:
            worker._write_synced(mk, '{"claim_pending": true, "claim_attempt": "a2"}'); raised = False
        except OSError:
            raised = True
    finally:
        os.fsync = real_fs
    check("959s F7: a failed marker rewrite raises and leaves the ORIGINAL marker parseable and unchanged",
          raised and json.loads(mk.read_text()) == {"claim_pending": True, "claim_attempt": "a1"}, mk.read_text())
    j7 = "s-f7"; m7 = worker._gdelt_cleanup_marker(j7); m7.parent.mkdir(parents=True, exist_ok=True)
    m7.write_text(json.dumps({"claim_pending": True, "claim_attempt": "att-7"}))
    o_rc = worker._release_claim
    calls = []
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: calls.append(expect_attempt) or False
    os.fsync = bad_fsync
    try:
        worker._gdelt_retry_cleanup(j7)
    finally:
        os.fsync = real_fs; worker._release_claim = o_rc
    check("959s F7: after a stop the retry still finds a parseable marker and retries the release",
          calls == ["att-7"] and m7.exists(), str((calls, m7.exists())))
    m7.unlink(missing_ok=True)
    # 959t F3: intent-digest marker, claim release fails, then the marker rewrite fails
    j3 = "t-f3"; ip3 = worker._intent_path(j3); ip3.parent.mkdir(parents=True, exist_ok=True)
    ip3.write_text('{"job": "x"}')
    m3 = worker._gdelt_cleanup_marker(j3); m3.parent.mkdir(parents=True, exist_ok=True)
    orig3 = json.dumps({"intent": worker._gdelt_intent_identity(j3), "claim_attempt": "att-3"})
    m3.write_text(orig3)
    calls3 = []
    o_rc3, o_ws3 = worker._release_claim, worker._write_synced
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: calls3.append(expect_attempt) or False
    def bad_ws(path, text):
        raise OSError("marker rewrite failed")
    worker._write_synced = bad_ws
    # 959as-6: both replays and the assertion between them sit in ONE try/finally that restores
    # _release_claim and _write_synced, so a failing check cannot leave the stub installed.
    try:
        worker._gdelt_retry_cleanup(j3)
        check("959t F3: after claim-release failure and marker-rewrite failure the ORIGINAL marker is still readable and unchanged",
              calls3 == ["att-3"] and m3.exists() and m3.read_text() == orig3 and not ip3.exists(), str((calls3, m3.exists())))
        worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: calls3.append(expect_attempt) or True
        worker._write_synced = o_ws3
        worker._gdelt_retry_cleanup(j3)
    finally:
        worker._release_claim, worker._write_synced = o_rc3, o_ws3
    check("959t F3: a healthy replay releases the matching claim and drops the marker",
          calls3 == ["att-3", "att-3"] and not m3.exists(), str((calls3, m3.exists())))
    check("959as-6: _release_claim and _write_synced are the real functions again after the replays",
          worker._release_claim is o_rc3 and worker._write_synced is o_ws3)
    # F8: restored checkpoint = latest PUBLISHED, not the latest by clock-derived name
    _make_archive_run("2026-11-27", "100400", "x", "s-f8", "A\n", mode="fixtures")
    arch8 = worker.ROOT / "archive-push"
    p1 = worker._gdelt_pick_published(arch8, "s-f8", "fixtures")
    _make_archive_run("2026-11-27", "090000", "x", "s-f8", "B\n", mode="fixtures")   # published later, clock behind
    p2 = worker._gdelt_pick_published(arch8, "s-f8", "fixtures")
    _make_archive_run("2026-11-26", "235900", "x", "s-f8", "C\n", mode="fixtures")   # published later, earlier date dir
    p3 = worker._gdelt_pick_published(arch8, "s-f8", "fixtures")
    check("959s F8: first published run is picked", p1 and p1[0].endswith("2026-11-27/100400__x__s-f8"), str(p1 and p1[0]))
    check("959s F8: a later publication with a smaller HHMMSS (clock behind) wins", p2 and p2[0].endswith("2026-11-27/090000__x__s-f8"), str(p2 and p2[0]))
    check("959s F8: a later publication in an earlier date dir (midnight case) wins", p3 and p3[0].endswith("2026-11-26/235900__x__s-f8"), str(p3 and p3[0]))


@_git_isolated
def test_959aq_15_staging_space_keeps_the_checkpoint():
    import errno as _errno
    _fixtures_env()
    # the helper: ENOSPC/EDQUOT while staging is its own error class; other OSErrors keep their meaning
    src = Path(_test_tmp.mkdtemp()) / "matches.jsonl"
    src.write_text('{"a": 1}\n')
    dst = Path(_test_tmp.mkdtemp()) / "matches.jsonl"
    o_cp = worker.shutil.copy2
    def raiser(code):
        def f(*a, **k):
            raise OSError(code, "injected")
        return f
    for label, code, want_space in (("ENOSPC", _errno.ENOSPC, True), ("EDQUOT", _errno.EDQUOT, True),
                                    ("EIO", _errno.EIO, False)):
        worker.shutil.copy2 = raiser(code)
        try:
            try:
                worker._gdelt_copy_matches_trimmed(src, dst)
                kind = "none"
            except worker._GdeltStagingSpaceError:
                kind = "space"
            except OSError:
                kind = "os"
        finally:
            worker.shutil.copy2 = o_cp
        check("959aq-15: %s while staging is %s" % (label, "a staging-space error" if want_space else "still a plain OSError"),
              kind == ("space" if want_space else "os"), kind)
    # post-filter path: the filter synced a SAFE checkpoint, then the staging copy ran out of space
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    base = fix
    def runner(cmd):
        out = Path(_tok(cmd, "--out"))
        (out / "matches.jsonl").write_text('{"a": 1}\n')
        (Path(_tok(cmd, "--state")) / "done.txt").write_text("f1\n")
        # 959aw aw-6: the config belongs to the checkpoint THIS command runs on (--state / --out), so the
        # EIO case below binds its own t959aq15-eio checkpoint instead of rewriting the ENOSPC fixture's
        _bound_config(None, state=_tok(cmd, "--state"), out=_tok(cmd, "--out"))
        return _Res()
    worker.shutil.copy2 = raiser(_errno.ENOSPC)
    try:
        res, _ = _run_capture({"id": "aq15-post", "job": base}, worker.OUT / "t959aq15-post", runner)
    finally:
        worker.shutil.copy2 = o_cp
    check("959aq-15: staging ENOSPC after a safe filter run is the retryable no-publish setup-io-failed, not checkpoint-io-failed",
          res == {"gdelt-fetch": "setup-io-failed"}, str(res))
    check("959aq-15: the local checkpoint is untouched", (worker.OUT / "t959aq15-post" / "gdelt-out" / "matches.jsonl").read_text() == '{"a": 1}\n')
    # 959au au-8: the retained checkpoint must be one the NEXT run accepts: a bound config sits beside the
    # completed ledger, the copy fault is removed, and the next run reaches the filter with the same ledger
    pw = worker.OUT / "t959aq15-post"
    check("959au au-8: the ENOSPC fixture's checkpoint carries a bound config.json", (pw / "gdelt-state" / "config.json").exists())
    seen8 = []
    def runner8(cmd):
        st8 = Path(_tok(cmd, "--state"))
        seen8.append(((st8 / "done.txt").read_text() if (st8 / "done.txt").exists() else None, (st8 / "config.json").exists()))
        (Path(_tok(cmd, "--out")) / "matches.jsonl").write_text('{"a": 1}\n')
        return _Res()
    res8, _ = _run_capture({"id": "aq15-post", "job": base}, pw, runner8)
    check("959au au-8: with the fault removed the next run reaches the filter with the same checkpoint (f1 ledger, config kept)",
          len(seen8) == 1 and seen8[0] == ("f1\n", True), str((seen8, res8)))
    # a non-space copy failure still quarantines (unchanged)
    worker.shutil.copy2 = raiser(_errno.EIO)
    try:
        res, _ = _run_capture({"id": "aq15-eio", "job": base}, worker.OUT / "t959aq15-eio", runner)
    finally:
        worker.shutil.copy2 = o_cp
    check("959aq-15: an EIO copy failure stays checkpoint-io-failed", res == {"gdelt-fetch": "checkpoint-io-failed"}, str(res))
    # 959aw aw-6: the EIO fixture is itself a bound reusable checkpoint (own config.json, out = its own gdelt-out)
    pe = worker.OUT / "t959aq15-eio"
    cfg_e = json.loads((pe / "gdelt-state" / "config.json").read_text()) if (pe / "gdelt-state" / "config.json").exists() else None
    check("959aw aw-6: the EIO checkpoint carries its own bound config.json whose out is its own gdelt-out",
          cfg_e is not None and cfg_e["out"] == str(pe / "gdelt-out"), str(cfg_e))
    cfg_p = json.loads((pw / "gdelt-state" / "config.json").read_text())
    check("959aw aw-6: the ENOSPC fixture's config still points at its own gdelt-out (not rewritten by the EIO case)",
          cfg_p["out"] == str(pw / "gdelt-out"), str(cfg_p))
    # master-download-failure path
    _make_archive_run("2026-11-27", "100300", "x", "aq15-md", "f1\n", matches='{"file": "f1"}\n', mode="live",
                      window=("20240501000000", "20240501000000"))
    o_url = worker.urlopen
    def down(req, timeout=300):
        raise OSError("down")
    for code, want in ((_errno.ENOSPC, "setup-io-failed"), (_errno.EIO, "checkpoint-io-failed")):
        worker.urlopen = down; worker.shutil.copy2 = raiser(code)
        try:
            wd = worker.OUT / ("t959aq15-md%d" % code); wd.mkdir(parents=True, exist_ok=True)
            res = worker.run_gdelt_fetch({"id": "aq15-md", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000"}, wd)
        finally:
            worker.urlopen, worker.shutil.copy2 = o_url, o_cp
        check("959aq-15: the master-download failure handler with errno %d gives %s" % (code, want),
              res == {"gdelt-fetch": want}, str(res))
    # dispatch: setup-io-failed keeps the local pair (no quarantine), publishes nothing
    wds = []
    def run_with(status, jid):
        def fake_run(job, wd):
            for d, f in (("gdelt-state", "done.txt"), ("gdelt-out", "matches.jsonl")):
                (Path(wd) / d).mkdir(parents=True, exist_ok=True); (Path(wd) / d / f).write_text("x\n")
            # 959az2 F6: the fixture is a BOUND checkpoint (config.json beside the ledger), as a real filter run leaves it
            _bound_config(None, state=str(Path(wd) / "gdelt-state"), out=str(Path(wd) / "gdelt-out"))
            wds.append(Path(wd))
            return {"gdelt-fetch": status}
        pubs = []
        o_pub, o_run = worker.publish, worker.run_gdelt_fetch
        worker.publish = lambda job, wd, m: pubs.append(1) or "sha"
        worker.run_gdelt_fetch = fake_run
        try:
            r = worker._execute({"id": jid, "job": fix})
        finally:
            worker.publish, worker.run_gdelt_fetch = o_pub, o_run
        return r, pubs
    worker._gdelt_progress_clear("aq15-d")
    r, pubs = run_with("setup-io-failed", "aq15-d")
    q = list((worker.JOB_STATE / "gdelt-quarantine").glob("aq15-d-*"))
    check("959aq-15: dispatch of setup-io-failed publishes nothing and quarantines nothing", not pubs and not q, str((r, pubs, q)))
    # 959az2 F6: the dispatch returns 'incomplete' with admission open, and the NEXT run reuses the original
    # ledger and match bytes (the retained checkpoint is accepted, not rebuilt)
    check("959az2 F6: dispatch returns 'incomplete' and the intent is released (admission open)",
          r == "incomplete" and not worker._intent_path("aq15-d").exists(), str((r, worker._intent_path("aq15-d").exists())))
    nxt = []
    def runner_next(cmd):
        st_, out_ = Path(_tok(cmd, "--state")), Path(_tok(cmd, "--out"))
        nxt.append(((st_ / "done.txt").read_bytes() if (st_ / "done.txt").exists() else None,
                    (out_ / "matches.jsonl").read_bytes() if (out_ / "matches.jsonl").exists() else None,
                    (st_ / "config.json").exists()))
        return _Res()
    if wds:
        res_n, _ = _run_capture({"id": "aq15-d", "job": fix}, wds[-1], runner_next)
    check("959az2 F6: the next run reaches the filter on the original ledger and match bytes with the bound config kept",
          wds and nxt == [(b"x\n", b"x\n", True)], str((nxt, wds)))


@_git_isolated
def test_959aq_14_a_tag_cannot_shadow_the_restore_ref():
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    _make_archive_run("2026-11-27", "100000", "x", "aq14-tag", "TAGPUB\n", matches='{"ok": 1}\n')
    arch = worker.ROOT / "archive-push"
    root_commit = _git("rev-list", "--max-parents=0", "refs/remotes/origin/archive", cwd=str(arch)).split()[0]
    _git("tag", "origin/archive", root_commit, cwd=str(arch))   # a tag with the short ref's name, pointing at an older tree
    try:
        short = _git("rev-parse", "origin/archive", cwd=str(arch)).strip()
        res, seen = _run_capture({"id": "aq14-tag", "job": fix}, worker.OUT / "t959aq14", lambda c: _Res())
    finally:
        _git("tag", "-d", "origin/archive", cwd=str(arch))
    check("959aq-14: the short name origin/archive is shadowed by the tag in this fixture (the test is not vacuous)",
          short == root_commit, "%s %s" % (short, root_commit))
    check("959aq-14: restore still reads the real remote-tracking ref, not the tag",
          seen.get("state_text") == "TAGPUB\n", str((res, seen.get("state_text"))))
    check("959aq-14: the restore ref is the full refs/remotes name", worker.GDELT_RESTORE_REF == "refs/remotes/origin/archive")


def test_959aq_16_cross_device_quarantine():
    import errno as _errno
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    o_ren, o_rm = os.rename, worker.shutil.rmtree
    def exdev_rename(a, b, *x, **k):
        # the workdir and JOB_STATE are on different devices: a move into the quarantine tree fails
        if "gdelt-quarantine" in str(b) and not str(b).endswith(".copying") and Path(a).name in ("gdelt-state", "gdelt-out"):
            raise OSError(_errno.EXDEV, "Invalid cross-device link")
        return o_ren(a, b, *x, **k)
    wds = []
    def run_with(status, jid):
        def fake_run(job, wd):
            for d, f in (("gdelt-state", "done.txt"), ("gdelt-out", "matches.jsonl")):
                (Path(wd) / d).mkdir(parents=True, exist_ok=True); (Path(wd) / d / f).write_text("x\n")
            # 959az2 F6: the fixture is a BOUND checkpoint (config.json beside the ledger), as a real filter run leaves it
            _bound_config(None, state=str(Path(wd) / "gdelt-state"), out=str(Path(wd) / "gdelt-out"))
            wds.append(Path(wd))
            return {"gdelt-fetch": status}
        pubs = []
        o_pub, o_run = worker.publish, worker.run_gdelt_fetch
        worker.publish = lambda job, wd, m: pubs.append(1) or "sha"
        worker.run_gdelt_fetch = fake_run
        try:
            r = worker._execute({"id": jid, "job": fix})
        finally:
            worker.publish, worker.run_gdelt_fetch = o_pub, o_run
        return r, pubs
    # 1: the move completes across devices, the retry is admitted
    worker._gdelt_progress_clear("aq16-a")
    os.rename = exdev_rename
    try:
        r, pubs = run_with("checkpoint-io-failed", "aq16-a")
    finally:
        os.rename = o_ren
    q = list((worker.JOB_STATE / "gdelt-quarantine").glob("aq16-a-*"))
    wdirs = [p for p in worker.OUT.rglob("gdelt-state") if p.is_dir() and "aq16-a" in str(p)]
    check("959aq-16: with a cross-device rename the pair is copied into the quarantine and the source removed; retry admitted",
          r == "incomplete" and not pubs and len(q) == 1 and (q[0] / "gdelt-state" / "done.txt").read_text() == "x\n"
          and (q[0] / "gdelt-out" / "matches.jsonl").read_text() == "x\n" and not wdirs
          and not [p for p in q[0].iterdir() if p.name.endswith(".copying")], str((r, pubs, q, wdirs)))
    check("959aq-16: the intent is released (the record is dropped later, after the claim hand-off, as for a same-device move)",
          not worker._intent_path("aq16-a").exists())
    # 2: the source removal fails after the copy: the job is held, a replay finishes without recopying over the destination
    worker._gdelt_progress_clear("aq16-b")
    state = {"fail": True}
    def rm_fail(path, *a, **k):
        if state["fail"] and Path(path).name in ("gdelt-state", "gdelt-out") and "gdelt-quarantine" not in str(path):
            raise OSError(_errno.EIO, "injected rmtree failure")
        return o_rm(path, *a, **k)
    os.rename = exdev_rename; worker.shutil.rmtree = rm_fail
    try:
        r, pubs = run_with("checkpoint-io-failed", "aq16-b")
    finally:
        os.rename = o_ren; worker.shutil.rmtree = o_rm
    check("959aq-16: an unconfirmed source removal holds the job (no retry, intent kept, record kept)",
          r is None and not pubs and worker._intent_path("aq16-b").exists()
          and (worker.JOB_STATE / "gdelt-quarantine" / "aq16-b.pending.json").exists(), str((r, pubs)))
    state["fail"] = False
    os.rename = exdev_rename
    try:
        done = worker._gdelt_replay_quarantine("aq16-b")
    finally:
        os.rename = o_ren
    qb = list((worker.JOB_STATE / "gdelt-quarantine").glob("aq16-b-*"))
    wdb = [p for p in worker.OUT.rglob("gdelt-state") if p.is_dir() and "aq16-b" in str(p)]
    check("959aq-16: the replay finishes the move, releases the intent and drops the record",
          done is True and len(qb) == 1 and (qb[0] / "gdelt-state" / "done.txt").read_text() == "x\n" and not wdb
          and not worker._intent_path("aq16-b").exists()
          and not (worker.JOB_STATE / "gdelt-quarantine" / "aq16-b.pending.json").exists(), str((done, qb, wdb)))
    # 3: the helper never overwrites a complete destination with a leftover source
    base = Path(_test_tmp.mkdtemp())
    (base / "src").mkdir(); (base / "src" / "f").write_text("partial leftover")
    (base / "dst").mkdir(); (base / "dst" / "f").write_text("complete")
    os.rename = exdev_rename
    try:
        worker._gdelt_move_dir(base / "src", base / "dst")
    finally:
        os.rename = o_ren
    check("959aq-16: a complete destination is kept and the leftover source removed",
          (base / "dst" / "f").read_text() == "complete" and not (base / "src").exists())


@_git_isolated
def test_959ar_2_bus_checkouts_are_disposable():
    for nm, d in (("BUS", worker.BUS), ("BUS_PUB", worker.BUS_PUB)):
        top = _sp.run(["git", "-C", str(d), "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
        check("959ar ar-2: %s is its own repository, not an enclosing checkout" % nm,
              os.path.realpath(top) == os.path.realpath(str(d)), top)
    # a publish failure that reaches push_bus stages nothing outside BUS.
    # 959bb F-959-6: the probe checkout lives INSIDE the tree this test protects (ROOT, which holds
    # the bus checkout) rather than in an unrelated temp directory. A `git add -A` that resolved the
    # wrong toplevel - the failure this test exists for - can only reach a repository inside that
    # tree; a probe somewhere else could never be staged and the check passed vacuously.
    outside = Path(worker.ROOT) / "ar-2-probe"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "f.txt").write_text("x")
    # 959bc F-959-6: the probe is a PLAIN directory, not a git repo. As its own repository its
    # status could never change when an enclosing `git add -A` staged it (the outer index is not
    # the inner one), so before==after was unfalsifiable. As plain files, a wrong-toplevel add
    # shows up in the enclosing repository's status, which is what is compared here.

    def _enclosing_status():
        """status of every repository at or above ROOT (the repositories a wrong-toplevel
        `git add -A` could stage into), or None when there is none."""
        out = []
        q = Path(worker.ROOT).resolve()
        while True:
            if (q / ".git").exists():
                out.append(_sp.run(["git", "-C", str(q), "status", "--porcelain"],
                                   capture_output=True, text=True).stdout)
            if q.parent == q:
                break
            q = q.parent
        return out or None

    # 959dd F7: ROOT had no enclosing repository, so _enclosing_status() was None before and after and
    # before==after passed vacuously. Make ROOT itself a disposable enclosing repository holding a tracked
    # file with an UNSTAGED edit; the parent index must be unchanged by the real bus staging path. Inherited
    # repository-location variables are stripped from the fixture commands (parent discovery is kept: no
    # GIT_CEILING_DIRECTORIES or similar is set).
    _loc = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX", "GIT_CEILING_DIRECTORIES")
    _genv = {k: v for k, v in os.environ.items() if k not in _loc}

    def _fx(*args):
        return _sp.run(["git", "-C", str(worker.ROOT), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false"] + list(args),
                       capture_output=True, text=True, env=_genv)
    _root_git = Path(worker.ROOT) / ".git"
    _pre_existing = _root_git.exists()
    if not _pre_existing:
        _fx("init", "-q")
        (Path(worker.ROOT) / "enclosing-tracked.txt").write_text("v1\n")
        _fx("add", "enclosing-tracked.txt")
        _fx("commit", "-q", "-m", "enclosing fixture")
        (Path(worker.ROOT) / "enclosing-tracked.txt").write_text("v2 unstaged edit\n")
    idx_before = _fx("diff", "--cached", "--name-only").stdout
    before = _enclosing_status()
    check("959dd F7: premise: the enclosing fixture repository exists with an unstaged edit and an empty index",
          before is not None and any(" M enclosing-tracked.txt" in b_ for b_ in before) and idx_before == "",
          str((before, idx_before)))
    try:
        worker.push_bus("ar-2 probe")
        after = _enclosing_status()
        idx_after = _fx("diff", "--cached", "--name-only").stdout
        top_after = _sp.run(["git", "-C", str(worker.BUS), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True).stdout.strip()
        staged = [ln for blob in (after or []) for ln in blob.splitlines() if "ar-2-probe" in ln and not ln.startswith("??")]   # 959dd F7: untracked ("??") is not staged
    finally:
        _sh.rmtree(outside, ignore_errors=True)
        if not _pre_existing:
            _sh.rmtree(_root_git, ignore_errors=True)
            (Path(worker.ROOT) / "enclosing-tracked.txt").unlink(missing_ok=True)
    check("959dd F7: the enclosing repository's index is unchanged after the real push_bus staging path",
          idx_after == idx_before == "", str((idx_before, idx_after)))
    check("959ar ar-2: push_bus stages nothing into an enclosing repository",
          before == after, "%r %r" % (before, after))
    check("959ar ar-2: ... and never stages the probe directory", staged == [], str(staged))
    check("959ar ar-2: the bus checkout still resolves to itself after push_bus",
          os.path.realpath(top_after) == os.path.realpath(str(worker.BUS)), top_after)


def test_959aq_17_claim_obligation_before_the_intent_goes():
    _fixtures_env()
    _ensure_remote()      # 959au au-9: a local archive, so dispatch reaches publish() whatever GATOR_BUS_URL is
    published = []
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    def claim(jid, attempt):
        cl = worker.BUS / "queue" / "claims" / (jid + ".json")
        cl.parent.mkdir(parents=True, exist_ok=True)
        cl.write_text(json.dumps({"worker": "w", "attempt": attempt}))
    def run_dispatch(jid, status):
        def fake_run(job, wd):
            for d, f in (("gdelt-state", "done.txt"), ("gdelt-out", "matches.jsonl")):
                (Path(wd) / d).mkdir(parents=True, exist_ok=True); (Path(wd) / d / f).write_text("x\n")
            return {"gdelt-fetch": status}
        o_pub, o_run = worker.publish, worker.run_gdelt_fetch
        worker.publish = lambda job, wd, m: published.append(job["id"]) or "sha-aq17"
        worker.run_gdelt_fetch = fake_run
        try:
            return worker._execute({"id": jid, "job": fix})
        finally:
            worker.publish, worker.run_gdelt_fetch = o_pub, o_run
    # 1: _execute alone (execute() never reaches its own marker write: the simulated stop)
    worker._gdelt_progress_clear("aq17-a")
    claim("aq17-a", "ATT-PRODUCER")
    # 959ay F10: spy on the intent unlink: when it happens the durable marker must ALREADY name the producing
    # attempt (an unlink first and an obligation write afterwards would leave a stop between them without a record)
    _at_unlink = []
    _real_unlink = Path.unlink
    _mk_a = worker._gdelt_cleanup_marker("aq17-a")
    def _spy_unlink(self, *a_, **k_):
        if self.name == "aq17-a.intent":
            _at_unlink.append(json.loads(_mk_a.read_text()) if _mk_a.exists() else None)
        return _real_unlink(self, *a_, **k_)
    Path.unlink = _spy_unlink
    try:
        r = run_dispatch("aq17-a", "timeout")
    finally:
        Path.unlink = _real_unlink
    check("959ay F10: when the intent is unlinked the claim marker already names ATT-PRODUCER",
          _at_unlink and all(m == {"claim_pending": True, "claim_attempt": "ATT-PRODUCER"} for m in _at_unlink), str(_at_unlink))
    check("959au au-9: the publisher ran for the case that depends on a successful publication (a)", published == ["aq17-a"], str(published))
    mp = worker._gdelt_cleanup_marker("aq17-a")
    data = json.loads(mp.read_text()) if mp.exists() else None
    check("959aq-17: an incomplete published attempt leaves the claim obligation durable after the intent is gone",
          r == "incomplete" and not worker._intent_path("aq17-a").exists()
          and data == {"claim_pending": True, "claim_attempt": "ATT-PRODUCER"}, str((r, data)))
    # 2: the replay releases only the producing attempt's claim, and only once the intent is gone
    calls = []
    o_rel = worker._release_claim
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: calls.append((jid, only_own, expect_attempt)) or True
    try:
        claim("aq17-a", "ATT-REPLACEMENT")        # a peer or a later attempt now holds the claim
        worker._gdelt_retry_cleanup("aq17-a")
    finally:
        worker._release_claim = o_rel
    check("959aq-17: the replay asks to release the PRODUCING attempt (never the replacement) and drops the marker",
          calls == [("aq17-a", True, "ATT-PRODUCER")] and not mp.exists(), str((calls, mp.exists())))
    # 3: while the intent still stands and completion is not durable the replay keeps the claim
    mk = worker._gdelt_cleanup_marker("aq17-c"); mk.parent.mkdir(parents=True, exist_ok=True)
    mk.write_text(json.dumps({"claim_pending": True, "claim_attempt": "ATT-C"}))
    worker._intent_path("aq17-c").write_text("{}")
    calls.clear()
    worker._release_claim = lambda *a, **k: calls.append(a) or True
    try:
        worker._gdelt_retry_cleanup("aq17-c")
    finally:
        worker._release_claim = o_rel
        worker._intent_path("aq17-c").unlink(missing_ok=True); mk.unlink(missing_ok=True)
    check("959aq-17: the obligation is not acted on while the intent still stands", calls == [])
    # 4: an obligation that cannot be persisted keeps the intent
    worker._gdelt_progress_clear("aq17-d")
    claim("aq17-d", "ATT-D")
    o_pers = worker._gdelt_persist_claim_obligation
    worker._gdelt_persist_claim_obligation = lambda jid, att: False
    try:
        r = run_dispatch("aq17-d", "timeout")
    finally:
        worker._gdelt_persist_claim_obligation = o_pers
    check("959au au-9: the publisher ran for the obligation-failure case (d) too", published == ["aq17-a", "aq17-d"], str(published))
    check("959aq-17: when the obligation cannot be written the intent is kept and nothing is released (job held)",
          r is None and worker._intent_path("aq17-d").exists(), str(r))
    worker._intent_path("aq17-d").unlink(missing_ok=True)


@_git_isolated
def test_959aq_13_destructive_recovery_needs_its_own_worktree():
    import subprocess as sp
    base = Path(_test_tmp.mkdtemp())
    parent = base / "dev"; parent.mkdir()
    _git("init", "-b", "main", str(parent))
    (parent / "work.txt").write_text("unstaged edit\n")
    _git("add", "work.txt", cwd=str(parent))
    _git("commit", "-m", "x", cwd=str(parent))
    (parent / "work.txt").write_text("UNSAVED developer edit\n")
    inner = parent / "archive-push"; inner.mkdir()    # an ordinary dir inside the developer's checkout
    own = base / "own"; own.mkdir(); _git("init", "-b", "archive", str(own))
    check("959aq-13: the real guard is False for a plain directory inside another repo and True for its own worktree",
          not _real_own_worktree(inner) and _real_own_worktree(own))
    worker._archive_is_own_worktree = _real_own_worktree
    try:
        ok = worker._publish_clean_residue(inner)
    finally:
        worker._archive_is_own_worktree = lambda arch: True
    check("959aq-13: cleanup refuses and the parent checkout's unsaved edit survives (no reset --hard, no clean)",
          ok is False and (parent / "work.txt").read_text() == "UNSAVED developer edit\n", str(ok))
    # a mutant that drops the guard would reset the PARENT repo: prove the premise
    check("959aq-13 premise: git -C inside the plain directory resolves to the parent repository",
          os.path.realpath(_git("rev-parse", "--show-toplevel", cwd=str(inner)).strip()) == os.path.realpath(str(parent)))


@_git_isolated
def test_959t_worker_f5_f6():
    import subprocess as sp
    # F5: a failed update-ref (unconfirmed commit not preserved) fails cleanup
    arch = Path(_test_tmp.mkdtemp())
    real_sh = worker.sh
    seen = []
    def fake_sh(cmd, *a, **k):
        seen.append(cmd)
        if "rev-parse HEAD" in cmd:
            return real_sh("echo abc123", timeout=10)
        if "symbolic-ref -q HEAD" in cmd:   # 959w F3: attached to the local archive branch
            return real_sh("echo refs/heads/archive", timeout=10)
        if "merge-base --is-ancestor" in cmd or "update-ref" in cmd:
            return real_sh("false", timeout=10)
        return real_sh("true", timeout=10)
    o_sh = worker.sh
    worker.sh = fake_sh
    try:
        res = worker._publish_clean_residue(arch)
    finally:
        worker.sh = o_sh
    check("959t F5: update-ref failure makes cleanup fail (unconfirmed commit still ahead)",
          res is False and any("update-ref" in c for c in seen), str((res, seen)))
    check("959w F3: attached branch: cleanup tries to preserve the ahead commit on refs/unconfirmed",
          any("update-ref refs/unconfirmed/abc123 abc123" in c for c in seen), str(seen))
    check("959w F3: attached branch: a failed update-ref never resets onto the remote tip",
          not any("reset -q --hard refs/remotes/origin/archive" in c for c in seen)
          and any("reset -q --hard HEAD" in c for c in seen), str(seen))
    # F5b: HEAD must equal the refreshed archive tip, not merely descend from it
    root5 = Path(_test_tmp.mkdtemp())
    arch5 = root5 / "archive-push"; arch5.mkdir()
    for c in (["init", "-q", "-b", "archive"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        sp.run(["git", "-C", str(arch5)] + c, check=True)
    (arch5 / "k.txt").write_text("k")
    sp.run(["git", "-C", str(arch5), "add", "-A"], check=True)
    sp.run(["git", "-C", str(arch5), "commit", "-qm", "base"], check=True)
    res5 = root5 / "results"; res5.mkdir(); (res5 / "a.txt").write_text("a")
    staged5 = []
    def sh5(cmd, *a, **k):
        if "rev-parse refs/remotes/origin/archive" in cmd:
            return real_sh("echo zzzz", timeout=10)
        if "pull --ff-only" in cmd or "fetch origin" in cmd or "merge-base --is-ancestor" in cmd \
                or "rev-parse -q --verify refs/remotes" in cmd:
            return real_sh("true", timeout=10)
        if cmd.startswith("cp -r") or "-exec cp -r" in cmd:   # 959y F5: the publisher's find ... -exec cp -r form
            staged5.append(cmd)
        return real_sh(cmd, *a, **k)
    o_sh5, o_root5 = worker.sh, worker.ROOT
    worker.sh, worker.ROOT = sh5, root5
    try:
        r5 = worker.publish({"id": "j5", "job": "x"}, res5, {})
    finally:
        worker.sh, worker.ROOT = o_sh5, o_root5
    check("959t F5: a checkout whose HEAD differs from the archive tip stages nothing and fails",
          r5 is False and not staged5, str((r5, staged5)))
    # 959y F5: positive control, the spy must see staging when the tip matches
    ctl = []
    def sh5c(cmd, *a, **k):
        if "rev-parse refs/remotes/origin/archive" in cmd:
            return real_sh(cmd.replace("refs/remotes/origin/archive", "HEAD"), *a, **k)
        if "pull --ff-only" in cmd or "fetch origin" in cmd or "merge-base --is-ancestor" in cmd \
                or "rev-parse -q --verify refs/remotes" in cmd or " push" in cmd:
            return real_sh("true", timeout=10)
        if cmd.startswith("cp -r") or "-exec cp -r" in cmd:
            ctl.append(cmd)
        return real_sh(cmd, *a, **k)
    worker.sh, worker.ROOT = sh5c, root5
    try:
        worker.publish({"id": "j5c", "job": "x"}, res5, {})
    except BaseException:
        pass
    finally:
        worker.sh, worker.ROOT = o_sh5, o_root5
    check("959y F5: the staging spy detects the publisher's staging command when the tip matches", bool(ctl), str(ctl))
    # F9: a failed history lookup with several candidates propagates, no timestamp fallback
    _make_archive_run("2026-11-27", "100400", "x", "s-f9", "A\n", mode="fixtures")
    _make_archive_run("2026-11-27", "090000", "x", "s-f9", "B\n", mode="fixtures")   # published later, clock behind
    arch9 = worker.ROOT / "archive-push"
    ok9 = worker._gdelt_pick_published(arch9, "s-f9", "fixtures")
    o_go = worker._git_out
    def bad_log(a, *args, **k):
        if args and args[0] == "log":
            raise RuntimeError("history unreadable")
        return o_go(a, *args, **k)
    worker._git_out = bad_log
    try:
        try:
            worker._gdelt_pick_published(arch9, "s-f9", "fixtures"); raised9 = False
        except RuntimeError:
            raised9 = True
        _make_archive_run("2026-11-27", "110000", "x", "s-f9b", "C\n", mode="fixtures")
        single = worker._gdelt_pick_published(arch9, "s-f9b", "fixtures")
    finally:
        worker._git_out = o_go
    check("959t F9: history read OK picks the later publication (B)", ok9 and ok9[0].endswith("090000__x__s-f9"), str(ok9 and ok9[0]))
    check("959t F9: failed history lookup with two candidates raises instead of picking by timestamp", raised9)
    check("959t F9: a single candidate needs no ordering and still resolves", single is not None)
    # F8: EOF arriving after the deadline is not accepted
    class _LateEOF:
        reads = 0
        headers = {}
        def read(self, n=-1):
            _LateEOF.reads += 1
            if _LateEOF.reads == 1:
                return b"1 abc https://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip\n"
            # 959u F2: the clock is still inside the deadline when this EOF
            # read happens; only after it returns does the clock pass the
            # deadline. No real sleep.
            _LateEOF.eof_reads.append(_clk8.now)
            _clk8.now += 0.3
            return b""
        def __enter__(self): return self
        def __exit__(self, *a): return False
    import types as _types8, time as _real_time8
    class _Clock8:
        now = 0.0
        def monotonic(self): return self.now
        def __getattr__(self, name): return getattr(_real_time8, name)
    _clk8 = _Clock8()
    _LateEOF.eof_reads = []
    o_time8 = worker.time
    worker.time = _clk8
    opened8 = []
    o_url8, o_dl8 = worker.urlopen, worker.GDELT_MASTER_DOWNLOAD_DEADLINE_S
    def _open8(req, timeout=300):
        opened8.append(timeout); _LateEOF.reads = 0
        return _LateEOF()
    validated8 = []
    o_val8 = worker._validate_master_file
    worker._validate_master_file = lambda *a, **k: validated8.append(a[0]) or o_val8(*a, **k)
    worker.urlopen = _open8
    worker.GDELT_MASTER_DOWNLOAD_DEADLINE_S = 0.2
    wd8 = worker.OUT / "t959t-f8"; wd8.mkdir(parents=True, exist_ok=True)
    try:
        r8 = worker.run_gdelt_fetch({"id": "t-f8", "job": "gdelt-fetch --start 20240501000000 --end 20240531235959"}, wd8)
    finally:
        worker.urlopen, worker.GDELT_MASTER_DOWNLOAD_DEADLINE_S = o_url8, o_dl8
        worker.time = o_time8
        worker._validate_master_file = o_val8
    check("959t F8: EOF after the deadline is a master-download-failed, not accepted",
          r8 == {"gdelt-fetch": "master-download-failed"} and len(opened8) == 1 and not validated8, str((r8, opened8, validated8)))
    check("959u F2: the EOF read occurred, inside the deadline, then the clock passed it",
          _LateEOF.eof_reads == [0.0] and _clk8.now > 0.2, str((_LateEOF.eof_reads, _clk8.now)))
    check("959t F8: the connection timeout is bounded by the remaining deadline", opened8 and opened8[0] <= 0.2, str(opened8))
    # F6: the claim-cleanup marker directory is made durable before the write
    jid = "t-f6"
    mk = worker._gdelt_cleanup_marker(jid); mk.unlink(missing_ok=True)
    order = []
    o_ed, o_ws = worker._ensure_durable_dir, worker._write_synced
    o_ex, o_rel, o_att = worker._execute, worker._release_claim, worker._local_claim_attempt
    worker._ensure_durable_dir = lambda path: order.append("dir") or o_ed(path)
    worker._write_synced = lambda path, text: order.append("write") or o_ws(path, text)
    worker._execute = lambda job: "incomplete"
    worker._release_claim = lambda *a, **k: False
    worker._local_claim_attempt = lambda j: "ATT-6"
    try:
        worker.execute({"id": jid, "job": "x"})
    finally:
        worker._ensure_durable_dir, worker._write_synced = o_ed, o_ws
        worker._execute, worker._release_claim, worker._local_claim_attempt = o_ex, o_rel, o_att
    mk.unlink(missing_ok=True)
    check("959t F6: marker directory durably created before the marker write",
          order[:2] == ["dir", "write"], str(order))


def test_959v_quarantine_record_identity():
    root = worker.JOB_STATE / "gdelt-quarantine"
    worker._ensure_durable_dir(root)
    def mk(jid, tag):
        wd = worker.OUT / ("t959v-" + tag)
        if wd.exists():
            _sh.rmtree(wd)
        for n in ("gdelt-state", "gdelt-out"):
            (wd / n).mkdir(parents=True, exist_ok=True); (wd / n / "f").write_text(tag + n)
        return wd
    def intent(jid, attempt):
        ip = worker._intent_path(jid); ip.write_text(json.dumps({"job": "x", "attempt": attempt})); return ip
    def clean(jid):
        worker._intent_path(jid).unlink(missing_ok=True)
        (root / (jid + ".pending.json")).unlink(missing_ok=True)
        worker._gdelt_cleanup_marker(jid).unlink(missing_ok=True)
    released = []
    o_rc, o_lc = worker._release_claim, worker._local_claim_attempt
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: released.append((jid, only_own, expect_attempt)) or True
    worker._local_claim_attempt = lambda jid: "att-NOW"
    try:
        # F5: no intent at admission -> nothing recorded, nothing moved
        j = "v-f5a"; wd = mk(j, "f5a"); clean(j)
        r = worker._gdelt_quarantine_checkpoint(j, wd)
        check("959v F5: admission without an intent holds, writes no identity-less record, moves nothing",
              r is False and not (root / (j + ".pending.json")).exists() and (wd / "gdelt-state" / "f").exists()
              and (wd / "gdelt-out" / "f").exists(), str(r))
        # F5: unreadable record is kept as evidence, never overwritten
        j = "v-f5b"; wd = mk(j, "f5b"); clean(j); intent(j, 1)
        rec = root / (j + ".pending.json"); rec.write_text("{not json")
        r = worker._gdelt_quarantine_checkpoint(j, wd)
        check("959v F5: an unreadable record is not overwritten and nothing is moved",
              r is False and rec.read_text() == "{not json" and (wd / "gdelt-state" / "f").exists(), str(r))
        clean(j)
        # F5: a record with no identity cannot proceed in replay
        j = "v-f5c"; wd = mk(j, "f5c"); clean(j); ip = intent(j, 1)
        rec = root / (j + ".pending.json"); q = root / (j + "-q"); q.mkdir(exist_ok=True)
        rec.write_text(json.dumps({"qdir": str(q), "workdir": str(wd), "intent": None}))
        r = worker._gdelt_replay_quarantine(j)
        check("959v F5: replay of an identity-less record holds: record and intent kept, nothing moved",
              r is False and rec.exists() and ip.exists() and (wd / "gdelt-state" / "f").exists()
              and not (q / "gdelt-state").exists(), str(r))
        clean(j)
        # F8: stale record (attempt A) while attempt B is live: replay moves nothing, retires the record
        j = "v-f8a"; wd = mk(j, "f8a"); clean(j); ipb = intent(j, "B")
        rec = root / (j + ".pending.json"); q = root / (j + "-qa"); q.mkdir(exist_ok=True)
        rec.write_text(json.dumps({"qdir": str(q), "workdir": str(wd), "intent": "identity-of-A", "claim_attempt": "att-A"}))
        released.clear()
        r = worker._gdelt_replay_quarantine(j)
        check("959v F8: a stale record never moves the live attempt's state/out, is retired, B's intent stays",
              r is True and not rec.exists() and ipb.exists() and (wd / "gdelt-state" / "f").exists()
              and (wd / "gdelt-out" / "f").exists() and not (q / "gdelt-state").exists(), str(r))
        check("959v F4: the stale record releases only ITS claim attempt, never the replacement",
              released == [(j, True, "att-A")], str(released))
        clean(j)
        # F8 at admission: stale record is retired, a fresh record binds B, the move goes to a NEW qdir
        j = "v-f8b"; wd = mk(j, "f8b"); clean(j); ipb = intent(j, "B")
        rec = root / (j + ".pending.json"); qa = root / (j + "-qa"); qa.mkdir(exist_ok=True)
        rec.write_text(json.dumps({"qdir": str(qa), "workdir": str(wd), "intent": "identity-of-A", "claim_attempt": "att-A"}))
        r = worker._gdelt_quarantine_checkpoint(j, wd)
        d = json.loads(rec.read_text())
        check("959v F8: admission after a stale record binds the CURRENT intent, uses a new destination, keeps claim att-NOW",
              r is True and d["intent"] == worker._gdelt_intent_identity(j) and d["qdir"] != str(qa)
              and d["claim_attempt"] == "att-NOW" and not (qa / "gdelt-state").exists()
              and (Path(d["qdir"]) / "gdelt-state" / "f").exists(), str((r, d)))
        # F4: a stale-record claim release that fails is handed to the claim cleanup marker with the RECORDED attempt
        clean(j); ipb = intent(j, "B2"); wd = mk(j, "f8b2")
        rec.write_text(json.dumps({"qdir": str(qa), "workdir": str(wd), "intent": "identity-of-A", "claim_attempt": "att-A"}))
        worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: False
        r = worker._gdelt_replay_quarantine(j)
        mk_data = json.loads(worker._gdelt_cleanup_marker(j).read_text())
        check("959v F4: a failed release is handed off durably with the recorded attempt (claim_pending), not the current one",
              r is True and mk_data == {"claim_pending": True, "claim_attempt": "att-A"} and not rec.exists(), str((r, mk_data)))
        worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: released.append((jid, only_own, expect_attempt)) or True
        clean(j)
        # F4: matching replay (same intent) releases the recorded attempt even when a later claim exists
        j = "v-f4"; wd = mk(j, "f4"); clean(j); ip = intent(j, "A")
        rec = root / (j + ".pending.json")
        worker._local_claim_attempt = lambda jid: "att-A"
        rq = worker._gdelt_quarantine_checkpoint(j, wd)
        d = json.loads(rec.read_text())
        worker._local_claim_attempt = lambda jid: "att-LATER"
        released.clear()
        r = worker._gdelt_replay_quarantine(j)
        check("959v F4: admission records the claim attempt; replay releases that attempt, not the later claim",
              rq is True and d["claim_attempt"] == "att-A" and r is True and released == [(j, True, "att-A")]
              and not rec.exists() and not ip.exists(), str((rq, d, r, released)))
        clean(j)
    finally:
        worker._release_claim, worker._local_claim_attempt = o_rc, o_lc


@_git_isolated
def test_959v_archive_rebase_recovery():
    import subprocess as sp
    def g(cwd, *a):
        return sp.run(["git", "-C", str(cwd)] + list(a), capture_output=True, text=True, check=True).stdout.strip()
    def setup():
        base = Path(_test_tmp.mkdtemp())
        bare, arch, other = base / "bare.git", base / "archive-push", base / "other"
        sp.run(["git", "init", "-q", "--bare", "-b", "archive", str(bare)], check=True)
        sp.run(["git", "clone", "-q", str(bare), str(other)], check=True)
        for r in (other,):
            g(r, "config", "user.email", "t@t"); g(r, "config", "user.name", "t")
        g(other, "checkout", "-q", "-b", "archive")
        (other / "f.txt").write_text("base\n"); g(other, "add", "-A"); g(other, "commit", "-qm", "base"); g(other, "push", "-q", "origin", "archive")
        sp.run(["git", "clone", "-q", "--branch", "archive", str(bare), str(arch)], check=True)
        g(arch, "config", "user.email", "t@t"); g(arch, "config", "user.name", "t")
        (other / "f.txt").write_text("remote\n"); g(other, "commit", "-qam", "remote change"); g(other, "push", "-q", "origin", "archive")
        (arch / "f.txt").write_text("local\n"); g(arch, "commit", "-qam", "local unconfirmed")   # conflicts with the remote change
        return base, arch
    o_sh = worker.sh
    # (a) the rebase times out after leaving a half-done rebase
    base, arch = setup()
    local_sha = g(arch, "rev-parse", "HEAD")
    seen = []
    def sh_to(cmd, *a, **k):
        r = o_sh(cmd, *a, **k)
        # 959cc F13: match the command push_archive actually runs
        # ("git -C {arch} rebase refs/remotes/origin/archive"); the old
        # " rebase origin/archive" never matched, so no TimeoutExpired
        # was ever injected and the test proved nothing.
        if "rebase refs/remotes/origin/archive" in cmd:
            seen.append(cmd)
            raise sp.TimeoutExpired(cmd, 180)
        return r
    worker.sh = sh_to
    try:
        try:
            r = worker.push_archive(arch); raised = False
        except sp.TimeoutExpired:
            r, raised = None, True
    finally:
        worker.sh = o_sh
    attached = sp.run(["git", "-C", str(arch), "symbolic-ref", "-q", "HEAD"], capture_output=True, text=True).stdout.strip()
    check("959cc F13: the hook observed the rebase and injected TimeoutExpired",
          len(seen) == 1, str(seen))
    check("959v F6: a rebase timeout in push_archive is recovered: returns False, no exception, rebase aborted, HEAD attached, local commit kept",
          r is False and not raised and attached == "refs/heads/archive" and g(arch, "rev-parse", "HEAD") == local_sha, str((r, raised, attached)))
    # (b) an interrupted rebase left behind is recovered by the residue cleanup; the commit is preserved
    base, arch = setup()
    local_sha = g(arch, "rev-parse", "HEAD")
    g(arch, "fetch", "-q", "origin", "+refs/heads/archive:refs/remotes/origin/archive")
    sp.run(["git", "-C", str(arch), "rebase", "origin/archive"], capture_output=True, text=True)   # conflicts: stays mid-rebase
    mid = sp.run(["git", "-C", str(arch), "symbolic-ref", "-q", "HEAD"], capture_output=True, text=True).returncode != 0
    ok = worker._publish_clean_residue(arch)
    check("959v F6: premise: the checkout was mid-rebase with a detached HEAD", mid)
    check("959v F6: cleanup recovers the interrupted rebase: clean, HEAD attached to archive at the remote tip, commit kept on refs/unconfirmed",
          ok is True and worker._archive_head_attached(arch)
          and g(arch, "rev-parse", "HEAD") == g(arch, "rev-parse", "refs/remotes/origin/archive")
          and g(arch, "rev-parse", "refs/unconfirmed/" + local_sha) == local_sha,
          str((ok, g(arch, "status", "--porcelain=v1", "-b"))))
    rb = [p for p in ("rebase-merge", "rebase-apply") if Path(g(arch, "rev-parse", "--path-format=absolute", "--git-path", p)).exists()]
    check("959v F6: the interrupted rebase state is gone after cleanup", not rb, str(rb))
    # (c) a detached HEAD with no rebase running is re-attached; its commit is preserved
    base, arch = setup()
    g(arch, "fetch", "-q", "origin", "+refs/heads/archive:refs/remotes/origin/archive")
    g(arch, "checkout", "-q", "--detach", "refs/remotes/origin/archive")
    ok = worker._publish_clean_residue(arch)
    check("959v F6: a detached HEAD is re-attached to the local archive branch before staging",
          ok is True and worker._archive_head_attached(arch), str(ok))
    # (c2) 959az2 F8: a checkout on another NAMED branch is not detached: cleanup refuses and keeps unstaged edits
    base, arch = setup()
    g(arch, "checkout", "-q", "-b", "someone-elses-branch")
    _tracked = g(arch, "ls-files").splitlines()[0]
    _edit = Path(arch) / _tracked
    _edit.write_text(_edit.read_text() + "unstaged edit\n")
    ok = worker._publish_clean_residue(arch)
    check("959az2 F8: another named branch -> cleanup refuses and the unstaged edit survives",
          ok is False and g(arch, "symbolic-ref", "-q", "HEAD") == "refs/heads/someone-elses-branch"
          and _edit.read_text().endswith("unstaged edit\n"), str(ok))
    # (e) a detached HEAD on an unconfirmed commit keeps that commit on a ref
    base, arch = setup()
    lsha = g(arch, "rev-parse", "HEAD")
    g(arch, "fetch", "-q", "origin", "+refs/heads/archive:refs/remotes/origin/archive")
    g(arch, "checkout", "-q", "--detach", lsha)
    g(arch, "branch", "-q", "-f", "archive", "refs/remotes/origin/archive")
    ok = worker._publish_clean_residue(arch)
    check("959v F6: a detached HEAD's unconfirmed commit is preserved on refs/unconfirmed before the checkout moves",
          ok is True and worker._archive_head_attached(arch) and g(arch, "rev-parse", "refs/unconfirmed/" + lsha) == lsha, str(ok))
    # (d) a checkout that cannot be re-attached makes cleanup report failure (publication blocked)
    base, arch = setup()
    g(arch, "checkout", "-q", "--detach", "HEAD")
    class _Fail:
        returncode, stdout, stderr = 1, "", "no"
    worker.sh = lambda cmd, *a, **k: _Fail() if "checkout -q -f archive" in cmd else o_sh(cmd, *a, **k)
    try:
        ok = worker._publish_clean_residue(arch)
    finally:
        worker.sh = o_sh
    check("959v F6: a HEAD that cannot be attached to the local archive branch fails the cleanup", ok is False, str(ok))


def test_959u_worker():
    _fixtures_env()
    qroot = worker.JOB_STATE / "gdelt-quarantine"
    # F4: replay releases the intent BEFORE dropping the record, so a failed
    # sync after the record is gone cannot leave the intent held.
    jid = "u-f4a"
    wd = worker.OUT / "t959u-f4a"; wd.mkdir(parents=True, exist_ok=True)
    qd = qroot / "u-f4a-q"; qd.mkdir(parents=True, exist_ok=True)
    ip = worker._intent_path(jid); ip.parent.mkdir(parents=True, exist_ok=True); ip.write_text('{"job": "x"}')
    rec = qroot / (jid + ".pending.json")
    rec.write_text(json.dumps({"qdir": str(qd), "workdir": str(wd), "intent": worker._gdelt_intent_identity(jid)}))
    o_fs = worker._fsync_dir
    fired = []
    def fs_root_fails(d):
        # 959aw aw-7: the fault is injected only on a root sync that happens AFTER the record is gone
        # (replay order: release intent, hand off claim, unlink record, sync root). A sync while the
        # record still exists is passed through, so a replay that synced before unlinking never fires it.
        if Path(d) == qroot and not rec.exists():
            fired.append(1)
            raise OSError("sync root failed")
        return o_fs(d)
    worker._fsync_dir = fs_root_fails
    try:
        r = worker._gdelt_replay_quarantine(jid)
    finally:
        worker._fsync_dir = o_fs
    check("959aw aw-7: the post-unlink root-sync fault fired", len(fired) >= 1, str(fired))
    check("959aw aw-7: the record was already gone when the fault fired", not rec.exists())
    check("959u F4: a failed root sync after the replay leaves no held intent", r is False and not ip.exists(), str((r, ip.exists())))
    check("959u F4: the next admission is not blocked", worker._done_or_pending(jid) is False)
    # a failed intent release keeps the record for the next replay
    jid = "u-f4b"
    ip = worker._intent_path(jid); ip.write_text('{"job": "x"}')
    rec = qroot / (jid + ".pending.json")
    rec.write_text(json.dumps({"qdir": str(qd), "workdir": str(wd), "intent": worker._gdelt_intent_identity(jid)}))
    o_rel = worker._gdelt_release_intent
    worker._gdelt_release_intent = lambda *a, **k: False
    try:
        r = worker._gdelt_replay_quarantine(jid)
    finally:
        worker._gdelt_release_intent = o_rel
    check("959u F4: a failed intent release keeps the record and reports False", r is False and rec.exists() and ip.exists())
    check("959u F4: the next replay completes and drops the record", worker._gdelt_replay_quarantine(jid) is True
          and not rec.exists() and not ip.exists())
    # checkpoint path: the record stays until the caller drops it
    jid = "u-f4c"
    wdc = worker.OUT / "t959u-f4c"
    for n in ("gdelt-state", "gdelt-out"):
        (wdc / n).mkdir(parents=True, exist_ok=True); (wdc / n / "f").write_text(n)
    ipc = worker._intent_path(jid); ipc.write_text('{"job": "x"}')
    recc = qroot / (jid + ".pending.json")
    def fs_root_fails_after_unlink(d):
        # the sync of the record write sees the record; a sync after an
        # unlink does not
        if Path(d) == qroot and not recc.exists():
            raise OSError("sync root failed")
        return o_fs(d)
    worker._fsync_dir = fs_root_fails_after_unlink
    try:
        rc = worker._gdelt_quarantine_checkpoint(jid, wdc)
    finally:
        worker._fsync_dir = o_fs
    check("959u F4: a root sync failure cannot drop the record while the intent is held",
          rc is True and recc.exists() and ipc.exists(), str((rc, recc.exists(), ipc.exists())))
    # F5: the registry is not read before the gdelt-fetch dispatch
    calls = {"reg": 0, "fetch": 0, "intent_at_dispatch": None}
    o_reg, o_run = worker.registry, worker.run_gdelt_fetch
    def reg_boom():
        calls["reg"] += 1
        raise OSError("tools.json transient")
    def fake_run(job, workdir):
        calls["fetch"] += 1
        # 959v F2: the intent exists when dispatch begins (made by _execute)
        calls["intent_at_dispatch"] = worker._intent_path(job["id"]).exists()
        return {"gdelt-fetch": "setup-io-failed"}
    worker.registry, worker.run_gdelt_fetch = reg_boom, fake_run
    try:
        out = worker._execute({"id": "u-f5", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"})
        try:
            worker._execute_body({"id": "u-f5b", "job": "run something x"})
            generic = "no-raise"
        except OSError:
            generic = "raised"
    finally:
        worker.registry, worker.run_gdelt_fetch = o_reg, o_run
    check("959u F5: a registry read error does not stop a gdelt-fetch job, the intent is released",
          out == "incomplete" and calls["fetch"] == 1 and not worker._intent_path("u-f5").exists(), str((out, calls)))
    check("959v F2: the intent existed when the gdelt-fetch dispatch began (made by _execute)",
          calls["intent_at_dispatch"] is True, str(calls))
    check("959u F5: registry-backed jobs still load the registry", generic == "raised" and calls["reg"] == 1, str((generic, calls)))
    # F6: a pending source workdir is never pruned; an absent one syncs its parent
    wd6 = worker.OUT / "t959u-f6"; wd6.mkdir(parents=True, exist_ok=True)
    os.utime(wd6, (1, 1))
    rec6 = qroot / "u-f6.pending.json"
    rec6.write_text(json.dumps({"qdir": str(qd), "workdir": str(wd6), "intent": None}))
    worker.prune_out()
    check("959u F6: a pending source workdir survives retention", wd6.exists())
    rec6.unlink()
    worker.prune_out()
    check("959u F6: without a pending record the old workdir is pruned", not wd6.exists())
    jid = "u-f6b"
    gone = worker.OUT / "t959u-f6-gone"
    _sh.rmtree(gone, ignore_errors=True)
    ip6 = worker._intent_path(jid); ip6.write_text('{"job": "x"}')
    rec6b = qroot / (jid + ".pending.json")
    rec6b.write_text(json.dumps({"qdir": str(qd), "workdir": str(gone), "intent": worker._gdelt_intent_identity(jid)}))
    synced = []
    worker._fsync_dir = lambda d: (synced.append(Path(d)), o_fs(d))[1]
    try:
        r6 = worker._gdelt_replay_quarantine(jid)
    finally:
        worker._fsync_dir = o_fs
    check("959u F6: an absent source workdir syncs its parent, then releases the intent and drops the record",
          r6 is True and not ip6.exists() and not rec6b.exists() and gone not in synced and worker.OUT in synced,
          str((r6, synced)))
    # other sync errors stay retryable
    ip6.write_text('{"job": "x"}')
    rec6b.write_text(json.dumps({"qdir": str(qd), "workdir": str(gone), "intent": worker._gdelt_intent_identity(jid)}))
    def fs_eio(d):
        raise OSError("EIO")
    worker._fsync_dir = fs_eio
    try:
        r6b = worker._gdelt_replay_quarantine(jid)
    finally:
        worker._fsync_dir = o_fs
    check("959u F6: another sync error is retryable (False, intent and record kept)", r6b is False and ip6.exists() and rec6b.exists())
    ip6.unlink(); rec6b.unlink()
    # F7: the quarantine root is made durable before the record or any move
    jid = "u-f7"
    wd7 = worker.OUT / "t959u-f7"
    for n in ("gdelt-state", "gdelt-out"):
        (wd7 / n).mkdir(parents=True, exist_ok=True); (wd7 / n / "f").write_text(n)
    worker._ensure_durable_dir(worker.JOB_STATE)
    worker._intent_path(jid).write_text('{"job": "x", "attempt": 1}')   # 959v F5: admission needs an intent to bind
    events = []
    o_ed, o_ws, o_ren = worker._ensure_durable_dir, worker._write_synced, os.rename
    worker._ensure_durable_dir = lambda p: (events.append(("dir", Path(p))), o_ed(p))[1]
    worker._write_synced = lambda p, t: (events.append(("write", Path(p))), o_ws(p, t))[1]
    os.rename = lambda a, b, *x, **k: (events.append(("rename", Path(a).name)), o_ren(a, b, *x, **k))[1]
    try:
        worker._gdelt_quarantine_checkpoint(jid, wd7)
    finally:
        worker._ensure_durable_dir, worker._write_synced, os.rename = o_ed, o_ws, o_ren
    kinds = [e[0] for e in events]
    check("959u F7: the root is durably created before the record write and before either move",
          ("dir", qroot) in events and events.index(("dir", qroot)) < kinds.index("write") < kinds.index("rename"), str(events))
    (qroot / (jid + ".pending.json")).unlink(missing_ok=True)
    worker._intent_path(jid).unlink(missing_ok=True)


@_git_isolated
def test_959w_f4_to_f8():
    import contextlib
    import subprocess as sp
    _fixtures_env()
    real_sh = worker.sh
    # F4: detached HEAD: the checkout needs a resolved dsha AND a successful update-ref
    def detached(dsha, ur_ok):
        seen = []
        ur = [ur_ok] if not isinstance(ur_ok, list) else list(ur_ok)
        def fsh(cmd, *a, **k):
            seen.append(cmd)
            if "symbolic-ref -q HEAD" in cmd:
                return real_sh("false", timeout=10)
            if "rev-parse HEAD" in cmd:
                return real_sh("echo %s" % dsha if dsha else "true", timeout=10)
            if "update-ref" in cmd:
                ok = ur.pop(0) if len(ur) > 1 else ur[0]
                return real_sh("true" if ok else "false", timeout=10)
            if "merge-base --is-ancestor" in cmd:
                return real_sh("false", timeout=10)
            return real_sh("true", timeout=10)
        arch = Path(_test_tmp.mkdtemp())
        o = worker.sh
        worker.sh = fsh
        try:
            res = worker._publish_clean_residue(arch)
        finally:
            worker.sh = o
        return res, seen
    res, seen = detached("abc123", False)
    check("959w F4: update-ref failure on a detached HEAD: no checkout, cleanup fails",
          res is False and not any("checkout -q -f archive" in c for c in seen), str((res, seen)))
    check("959w F4: update-ref failure: nothing is reset onto the remote tip",
          not any("reset -q --hard refs/remotes" in c for c in seen), str(seen))
    res, seen = detached("abc123", [False, True])   # a LATER update-ref of the same sha succeeds
    check("959w F4: an unpreserved detached commit is never reset onto the remote tip, even if a later update-ref works",
          res is False and not any("reset -q --hard refs/remotes" in c for c in seen)
          and any("reset -q --hard HEAD" in c for c in seen), str((res, seen)))
    res, seen = detached("", True)
    check("959w F4: an empty detached sha: no checkout, no update-ref of an empty name, cleanup fails",
          res is False and not any("checkout -q -f archive" in c for c in seen)
          and not any("update-ref refs/unconfirmed/ " in c for c in seen), str((res, seen)))
    res, seen = detached("abc123", True)
    check("959w F4: a resolved sha with a successful update-ref still reaches the checkout",
          any("checkout -q -f archive" in c for c in seen), str(seen))

    # F5: a failed copy of one entry stops the publish before anything is moved or committed
    root5 = Path(_test_tmp.mkdtemp())
    arch5 = root5 / "archive-push"; arch5.mkdir()
    for c in (["init", "-q", "-b", "archive"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        sp.run(["git", "-C", str(arch5)] + c, check=True)
    (arch5 / "keep.txt").write_text("k")
    sp.run(["git", "-C", str(arch5), "add", "-A"], check=True)
    sp.run(["git", "-C", str(arch5), "commit", "-qm", "base"], check=True)
    res5 = root5 / "results"; res5.mkdir()
    (res5 / "a.txt").write_text("a")
    (res5 / "b.txt").write_text("b")
    (res5 / "bad.txt").write_text("bad")
    (res5 / "gdelt-out").mkdir(); (res5 / "gdelt-out" / "x").write_text("x")
    ran = []
    staged = []
    wrapped_rc = []
    def fsh5(cmd, *a, **k):
        if "find" in cmd and "! -name gdelt-out" in cmd:
            # 959aa N6: run the PRODUCTION staging command and RETURN ITS OWN
            # result. A test-local cp wrapper (first on PATH for this command)
            # copies like the real cp, then exits non-zero when the selected
            # input (bad.txt) is among its arguments: permission independent
            # (a privileged process reads a chmod-0 file) and the failure
            # comes from the staging command itself, not from a second command.
            ran.append(cmd)
            wrap = root5 / "cpwrap"; wrap.mkdir(exist_ok=True)
            (wrap / "cp").write_text('#!/bin/sh\n/bin/cp "$@" || exit $?\nfor a in "$@"; do case "$a" in *bad.txt) echo "cp wrapper: failing for bad.txt" >&2; exit 1;; esac; done\n')
            (wrap / "cp").chmod(0o755)
            real = real_sh("PATH=%s:$PATH; export PATH; %s" % (wrap, cmd), *a, **k)
            staged.append(sorted(q.name for st in root5.glob("publish-stage-*") for q in st.rglob("*") if q.is_file()))
            wrapped_rc.append(real.returncode)
            return real
        if "rev-parse refs/remotes/origin/archive" in cmd:
            return real_sh(cmd.replace("refs/remotes/origin/archive", "HEAD"), *a, **k)
        if "pull --ff-only" in cmd or "fetch origin" in cmd or "merge-base --is-ancestor" in cmd \
                or "rev-parse -q --verify refs/remotes" in cmd:
            return real_sh("true", timeout=10)
        ran.append(cmd)
        return real_sh(cmd, *a, **k)
    o_sh, o_root = worker.sh, worker.ROOT
    worker.sh, worker.ROOT = fsh5, root5
    try:
        r5 = worker.publish({"id": "w5", "job": "x"}, res5, {})
    finally:
        worker.sh, worker.ROOT = o_sh, o_root
    check("959x F4: the production staging copy really ran before the injected failure",
          len(staged) == 1 and "bad.txt" in staged[0] and "a.txt" in staged[0], str(staged))
    check("959aa N6: the staging command's own result was the failure (non-zero from the cp wrapper)",
          len(wrapped_rc) == 1 and wrapped_rc[0] != 0, str(wrapped_rc))
    check("959w F5: one failing copy fails the publish", r5 is False, str(r5))
    check("959w F5: nothing is moved into the archive checkout after the failed copy",
          not any(" mv " in c for c in ran) and not (arch5 / "worker-runs").exists(), str([c for c in ran if " mv " in c]))
    check("959w F5: the staging directory is discarded", not list(root5.glob("publish-stage-*")))
    check("959w F5: the copy excludes gdelt-out and uses the checked form",
          any("find" in c and "! -name gdelt-out" in c and c.rstrip().endswith("+") for c in ran), str([c for c in ran if "find" in c]))

    # F6: aliases/themes digests are validated BEFORE the snapshot installs
    dg = worker._gdelt_input_digests()
    win = {"start": "20240501000000", "end": "20240501000000", "out": "/o"}
    for label, cfg in (
            ("aliases", {"config.json": dict(win, aliases_sha256="0" * 64)}),
            ("themes", {"config.json": dict(win, aliases_sha256=dg["config.json"][1]),
                        "macro_config.json": dict(win, themes_sha256="1" * 64)}),
            ("missing digest", {"config.json": dict(win, aliases_sha256=None)})):
        jid = "w-f6-" + label.replace(" ", "")
        d = _make_archive_run("2026-11-27", "100000", "x", jid, "SNAP\n", config=cfg, macro="{}\n" if label == "themes" else None)
        wd = worker.OUT / ("t959w-f6-" + label.replace(" ", ""))
        if wd.exists():
            _sh.rmtree(wd)
        res, seen = _run_capture({"id": jid, "job": FIXJOB}, wd, lambda c: _Res())
        check("959w F6: a checkpoint with a different %s digest is refused before install, filter not run" % label,
              res == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen
              and not (wd / "gdelt-state" / "done.txt").exists(), str((res, seen.get("state_text"))))
    check("959w F6: the refusal status is an existing no-publish status that leaves the job open",
          worker._gdelt_no_publish("resume-mode-mismatch"))
    jid = "w-f6-ok"
    _make_archive_run("2026-11-27", "100000", "x", jid, "SNAP-OK\n", config={"config.json": dict(win)})
    wd = worker.OUT / "t959w-f6-ok"
    if wd.exists():
        _sh.rmtree(wd)
    res, seen = _run_capture({"id": jid, "job": FIXJOB}, wd, lambda c: _Res())
    check("959w F6: a matching checkpoint stays resumable with out rebound",
          seen.get("state_text") == "SNAP-OK\n"
          and json.loads((wd / "gdelt-state" / "config.json").read_text())["out"] == str(wd / "gdelt-out"), str((res, seen.get("state_text"))))

    # F7: the initial record write fails (ENOSPC): pair parked in place, intent kept, recovered later
    root = worker.JOB_STATE / "gdelt-quarantine"
    jid = "w-f7"
    wd = worker.OUT / jid
    if wd.exists():
        _sh.rmtree(wd)
    for n in ("gdelt-state", "gdelt-out"):
        (wd / n).mkdir(parents=True, exist_ok=True); (wd / n / "f").write_text(n)
    ip = worker._intent_path(jid); ip.parent.mkdir(parents=True, exist_ok=True); ip.write_text('{"job": "x", "attempt": 1}')
    (root / (jid + ".pending.json")).unlink(missing_ok=True)
    o_ws, o_la = worker._write_synced, worker._local_claim_attempt
    worker._local_claim_attempt = lambda j: "att-W7"
    def enospc(path, text):
        raise OSError(28, "No space left on device")
    worker._write_synced = enospc
    o_rc7 = worker._release_claim
    try:      # 959av av-8: one try/finally from the quarantine call through the replay restores the claim reader
        try:
            r = worker._gdelt_quarantine_checkpoint(jid, wd)
        finally:
            worker._write_synced = o_ws
        parked = sorted(p.name for p in wd.glob(".gdelt-restore-unsafe-*"))
        check("959w F7: a failed record write holds the job (False) and keeps the intent", r is False and ip.exists(), str((r, ip.exists())))
        check("959w F7: the unsafe pair is no longer at its reusable paths and is parked under the intent's identity",
              not (wd / "gdelt-state").exists() and not (wd / "gdelt-out").exists() and len(parked) == 2, str(parked))
        check("959w F7: no pending record exists yet", not (root / (jid + ".pending.json")).exists())
        check("959w F7: a held attempt cannot be admitted over it (intent still blocks)", worker._intent_path(jid).exists())
        worker._release_claim = (lambda j, only_own=False, expect_attempt=False, status=None: True)
        try:
            r2 = worker._gdelt_replay_quarantine(jid)   # admission after space is back
        finally:
            pass
        qd = sorted(root.glob(jid + "-*"))
        check("959w F7: admission replay recovers the parked pair into a quarantine directory and releases the intent",
              r2 is True and not ip.exists() and not (root / (jid + ".pending.json")).exists()
              and qd and (qd[-1] / "gdelt-state" / "f").read_text() == "gdelt-state"
              and (qd[-1] / "gdelt-out" / "f").read_text() == "gdelt-out"
              and not list(wd.glob(".gdelt-restore-unsafe-*")), str((r2, qd)))
    finally:
        worker._release_claim, worker._local_claim_attempt = o_rc7, o_la
    # F7: replay with a still-failing record write keeps everything and retries later
    jid = "w-f7b"; wd = worker.OUT / jid
    if wd.exists():
        _sh.rmtree(wd)
    for n in ("gdelt-state", "gdelt-out"):
        (wd / n).mkdir(parents=True, exist_ok=True)
    ip = worker._intent_path(jid); ip.write_text('{"job": "x", "attempt": 2}')
    worker._write_synced = enospc
    try:
        worker._gdelt_quarantine_checkpoint(jid, wd)
        r3 = worker._gdelt_replay_quarantine(jid)
    finally:
        worker._write_synced = o_ws
    check("959w F7: while the disk is still full replay returns False, keeps the intent and the parked pair",
          r3 is False and ip.exists() and len(list(wd.glob(".gdelt-restore-unsafe-*"))) == 2, str(r3))
    ip.unlink(missing_ok=True)
    for q in wd.glob(".gdelt-restore-unsafe-*"):
        _sh.rmtree(q)

    # F8: an unreadable intent keeps BOTH records
    jid = "w-f8"; wd = worker.OUT / jid
    if wd.exists():
        _sh.rmtree(wd)
    for n in ("gdelt-state", "gdelt-out"):
        (wd / n).mkdir(parents=True, exist_ok=True); (wd / n / "f").write_text(n)
    ip = worker._intent_path(jid)
    ip.unlink(missing_ok=True)
    ip.mkdir()      # exists but cannot be read as a file: identity is None
    q = root / (jid + "-q"); q.mkdir(exist_ok=True)
    rec = root / (jid + ".pending.json")
    rec.write_text(json.dumps({"qdir": str(q), "workdir": str(wd), "intent": "a" * 64, "claim_attempt": "att-X"}))
    rel = []
    o_rc8 = worker._release_claim
    worker._release_claim = lambda j, only_own=False, expect_attempt=False, status=None: rel.append(j) or True
    try:
        r8 = worker._gdelt_replay_quarantine(jid)
    finally:
        worker._release_claim = o_rc8
    check("959w F8: an unreadable intent: replay returns False and keeps the pending record",
          r8 is False and rec.exists(), str(r8))
    check("959w F8: the intent path is untouched, no claim released, nothing moved",
          ip.exists() and not rel and (wd / "gdelt-state" / "f").exists() and not (q / "gdelt-state").exists(), str(rel))
    ip.rmdir(); rec.unlink(missing_ok=True)
    # F8 control: a readable intent of a different attempt still retires the stale record
    ip.write_text('{"job": "x", "attempt": "B"}')
    rec.write_text(json.dumps({"qdir": str(q), "workdir": str(wd), "intent": "b" * 64, "claim_attempt": "att-X"}))
    worker._release_claim = lambda j, only_own=False, expect_attempt=False, status=None: True
    try:
        r8b = worker._gdelt_replay_quarantine(jid)
    finally:
        worker._release_claim = o_rc8
    check("959w F8: a readable different-attempt intent still retires the stale record",
          r8b is True and not rec.exists() and ip.exists(), str(r8b))
    ip.unlink(missing_ok=True)


@_git_isolated
def test_959x_worker_findings():
    import shutil as _sh
    _fixtures_env()
    dg = worker._gdelt_input_digests()
    win = {"start": "20240501000000", "end": "20240501000000"}
    good = dict(win, aliases_sha256=dg["config.json"][1], out="/predecessor/out")
    # F0: a restored config without `out` is routed to the no-publish mismatch before install
    for label, cfg, mac in (
            ("config.json", {"config.json": {k: v for k, v in good.items() if k != "out"}}, None),
            ("macro_config.json", {"config.json": dict(good),
                                   "macro_config.json": dict(win, themes_sha256=dg["macro_config.json"][1])}, "{}\n")):
        jid = "x-f0-" + label[:5]
        _make_archive_run("2026-11-27", "100000", "x", jid, "SNAP\n", config=cfg, macro=mac, omit_out=True)
        wd = worker.OUT / ("t959x-f0-" + label[:5])
        if wd.exists():
            _sh.rmtree(wd)
        _local_state(wd, "LOCAL\n")
        res, seen = _run_capture({"id": jid, "job": FIXJOB}, wd, lambda c: _Res())
        check("959x F0: a restored %s with no out path is refused before install, filter not run" % label,
              res == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen
              and (wd / "gdelt-state" / "done.txt").read_text() == "LOCAL\n", str((res, seen.get("state_text"))))
    jid = "x-f0-ok"
    _make_archive_run("2026-11-27", "100000", "x", jid, "SNAP-OK\n", config={"config.json": dict(good, out="/elsewhere")})
    wd = worker.OUT / "t959x-f0-ok"
    if wd.exists():
        _sh.rmtree(wd)
    res, seen = _run_capture({"id": jid, "job": FIXJOB}, wd, lambda c: _Res())
    check("959x F0: a compatible config is installed with its out rebound to this run",
          seen.get("state_text") == "SNAP-OK\n"
          and json.loads((wd / "gdelt-state" / "config.json").read_text())["out"] == str(wd / "gdelt-out"), str(res))

    # F6: master-download failure publishes only a window-bound state
    live = "gdelt-fetch --start 20240501000000 --end 20240531235959"
    def boom(req, timeout=300):
        raise OSError("down")
    o_url = worker.urlopen
    worker.urlopen = boom
    try:
        wd = worker.OUT / "t959x-f6-unbound"
        if wd.exists():
            _sh.rmtree(wd)
        (wd / "gdelt-state").mkdir(parents=True)
        (wd / "gdelt-state" / "config.json.tmp").write_text("{")
        res = worker.run_gdelt_fetch({"id": "x-f6a", "job": live}, wd)
        check("959x F6: a state with only an unbound config.json.tmp is not published after a master failure",
              res == {"gdelt-fetch": "master-download-unbound"} and worker._gdelt_no_publish(res["gdelt-fetch"])
              and not (wd / "gdelt" / "gdelt_fetch.json").exists(), str(res))
        wd = worker.OUT / "t959x-f6-bound"
        if wd.exists():
            _sh.rmtree(wd)
        (wd / "gdelt-state").mkdir(parents=True)
        (wd / "gdelt-state" / "config.json").write_text(json.dumps(
            dict(good, out=str(wd / "gdelt-out"), start="20240501000000", end="20240531235959")))
        (wd / "gdelt-state" / "done.txt").write_text("f1\n")
        # 959ad-4: done marks with NO matches file is a shape restore refuses:
        # nothing is published and the status is a no-publish one.
        res = worker.run_gdelt_fetch({"id": "x-f6b0", "job": live}, wd)
        check("959ad-4: master failure with done marks and no matches file publishes nothing",
              res == {"gdelt-fetch": "master-download-failed-unrestorable"}
              and worker._gdelt_no_publish(res["gdelt-fetch"])
              and not (wd / "gdelt" / "gdelt_fetch.json").exists(), str(res))
        (wd / "gdelt-state" / "macro_done.txt").write_text("m1\n")
        (wd / "gdelt-out").mkdir(exist_ok=True)
        (wd / "gdelt-out" / "matches.jsonl").write_text("")
        # 959al-7: give this case a VALID macro config so the ONLY defect is the missing
        # macro_matches.jsonl (otherwise the missing config alone makes it unrestorable).
        _mk, _mv = worker._gdelt_input_digests()["macro_config.json"]
        _mcfg = wd / "gdelt-state" / "macro_config.json"
        _mcfg.write_text(json.dumps(
            {_mk: _mv, "out": str(wd / "gdelt-out"), "start": "20240501000000", "end": "20240531235959"}))
        res = worker.run_gdelt_fetch({"id": "x-f6b1", "job": live}, wd)
        check("959ad-4: the macro channel is validated too (macro done marks, no macro matches)",
              res == {"gdelt-fetch": "master-download-failed-unrestorable"}, str(res))
        (wd / "gdelt-out" / "macro_matches.jsonl").write_text("")
        _mcfg_saved = _mcfg.read_text(); _mcfg.unlink()   # the b2 case has NO macro config
        res = worker.run_gdelt_fetch({"id": "x-f6b2", "job": live}, wd)
        # 959ap-3: the missing-config checkpoint is now refused earlier, before the master
        # list is touched (local-state-mismatch, retryable no-publish); this test encoded the old route.
        # 1141: the unbound-ledger pair is quarantined and the run continues;
        # the master failure then takes its ordinary no-publish path.
        check("959ae-8: macro done marks with NO macro config are quarantined and the run continues",
              res == {"gdelt-fetch": "master-download-failed"}
              and (wd / ".gdelt-selfheal.json").exists(), str(res))
        # 959ae-8: this fixture had macro done marks and NO macro_config.json,
        # a shape restore refuses (it encoded the bug); give it a valid macro config.
        # 1141: the heal above re-initialised the pair, so rebuild the fixture
        # state the next case needs before restoring its macro config.
        (wd / "gdelt-state" / "config.json").write_text(json.dumps(
            dict(good, out=str(wd / "gdelt-out"), start="20240501000000", end="20240531235959")))
        (wd / "gdelt-state" / "done.txt").write_text("f1\n")
        (wd / "gdelt-state" / "macro_done.txt").write_text("m1\n")
        (wd / "gdelt-out" / "matches.jsonl").write_text("")
        (wd / "gdelt-out" / "macro_matches.jsonl").write_text("")
        _mcfg.write_text(_mcfg_saved)
        res = worker.run_gdelt_fetch({"id": "x-f6b", "job": live}, wd)
        check("959x F6: a window-bound checkpoint is still published with the master failure",
              res == {"gdelt-fetch": "master-download-failed"}
              and (wd / "gdelt" / "gdelt_fetch.json").exists()
              and (wd / "gdelt" / "matches.jsonl").exists()
              and (wd / "gdelt" / "macro_matches.jsonl").exists(), str(res))
        wd = worker.OUT / "t959x-f6-other"
        if wd.exists():
            _sh.rmtree(wd)
        (wd / "gdelt-state").mkdir(parents=True)
        (wd / "gdelt-state" / "config.json").write_text(json.dumps(dict(good, out=str(wd / "gdelt-out"), start="20240101000000", end="20240131235959")))
        res = worker.run_gdelt_fetch({"id": "x-f6c", "job": live}, wd)
        # 959y F8: a stale local checkpoint is now refused BEFORE any download
        # (it used to be caught only after the master failure).
        # 1141: a checkpoint bound to another window is quarantined and the
        # run continues on a clean state instead of fast-failing.
        check("959x F6: a checkpoint bound to another window is quarantined, then the run continues",
              res != {"gdelt-fetch": "local-state-mismatch"}
              and (wd / ".gdelt-selfheal.json").exists(), str(res))
        wd = worker.OUT / "t959x-f6-fresh"
        if wd.exists():
            _sh.rmtree(wd)
        wd.mkdir(parents=True)
        res = worker.run_gdelt_fetch({"id": "x-f6d", "job": live}, wd)
        check("959x F6: a fresh start with no state keeps its failure report",
              res == {"gdelt-fetch": "master-download-failed"}, str(res))
    finally:
        worker.urlopen = o_url

    # F7: impossible calendar timestamps are rejected, valid edge ones kept
    base = "gdelt-fetch --start %s --end %s"
    for st, en, ok in (("20240230000000", "20240301000000", False),
                       ("20240201000000", "20240230000000", False),
                       ("20230229000000", "20230301000000", False),
                       ("20241301000000", "20241301000000", False),
                       ("20240431000000", "20240501000000", False),
                       ("20240501240000", "20240502000000", False),
                       ("20240501006000", "20240502000000", False),
                       ("20240501000060", "20240502000000", False),
                       ("20240229000000", "20240229235959", True),
                       ("20240501000000", "20240501000000", True),
                       ("20241231235959", "20241231235959", True)):
        plan = worker.parse_gdelt_fetch_job(base % (st, en))
        check("959x F7: %s..%s %s" % (st, en, "accepted" if ok else "rejected"), (plan is not None) == ok, str(plan))

    # F8: a stale local pair (digest changed between retries) is not reused by the fast path
    stale = dict(good, aliases_sha256="0" * 64)
    jid = "x-f8"
    b = _make_archive_run("2026-11-27", "100000", "x", jid, "SNAP\n", config={"config.json": dict(good)})
    wd = worker.OUT / "t959x-f8"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b))
    # 959ad-5: the ONLY difference from the good config is the stale digest
    (wd / "gdelt-state" / "config.json").write_text(json.dumps(dict(stale, out=str(wd / "gdelt-out"))))
    res, seen = _run_capture({"id": jid, "job": FIXJOB}, wd, lambda c: _Res())
    check("959x F8: a bound local checkpoint with a stale aliases digest is replaced by the published snapshot",
          seen.get("state_text") == "SNAP\n", str((res, seen.get("state_text"))))
    wd = worker.OUT / "t959x-f8b"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b))
    (wd / "gdelt-state" / "config.json").write_text(json.dumps(dict(good, out=str(wd / "gdelt-out"))))
    res, seen = _run_capture({"id": jid, "job": FIXJOB}, wd, lambda c: _Res())
    check("959x F8: a compatible local checkpoint keeps the fast path", seen.get("state_text") == "LOCAL\n", str(res))
    wd = worker.OUT / "t959x-f8c"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b))
    (wd / "gdelt-state" / "config.json").write_text(json.dumps(dict(good, out=str(wd / "gdelt-out"), start="20240101000000")))
    res, seen = _run_capture({"id": jid, "job": FIXJOB}, wd, lambda c: _Res())
    check("959x F8: a local checkpoint bound to another window is not reused either",
          seen.get("state_text") == "SNAP\n", str((res, seen.get("state_text"))))
    jid2 = "x-f8d"
    _make_archive_run("2026-11-27", "100000", "x", jid2, "SNAP2\n", config={"config.json": dict(stale)})
    wd = worker.OUT / "t959x-f8d"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n")
    (wd / "gdelt-state" / "config.json").write_text(json.dumps(stale))
    res, seen = _run_capture({"id": jid2, "job": FIXJOB}, wd, lambda c: _Res())
    check("959x F8: when neither the local pair nor the snapshot is compatible: no-publish mismatch, filter not run",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen, str((res, seen.get("state_text"))))

    # F3: _run_capture stubs the plain `sh` archive transport (git clone / network URLs)
    real_sh_before = worker.sh
    got = {}
    never = str(Path(_test_tmp.mkdtemp()) / "x-f3-never")   # 959ac-6: fresh, cannot be a leftover
    def probe(c):
        got["clone"] = worker.sh("git clone https://example.invalid/bus %s" % shlex.quote(never), timeout=10)
        got["fetch"] = worker.sh("git -C %s fetch origin" % shlex.quote(str(worker.ROOT / "archive-push")), timeout=60)
        got["url"] = worker.sh("echo https://example.invalid/y", timeout=10)
        return _Res()
    wd = worker.OUT / "t959x-f3"
    if wd.exists():
        _sh.rmtree(wd)
    res, seen = _run_capture({"id": "x-f3", "job": FIXJOB}, wd, probe)
    check("959x F3: a git clone and a network URL through `sh` are blocked, not run",
          got["clone"].returncode == 128 and got["url"].returncode == 128 and len(seen["blocked"]) == 2
          and not Path(never).exists(), str((got["clone"].returncode, seen["blocked"])))
    check("959x F3: the local archive fetch still runs through the real `sh`",
          got["fetch"].returncode == 0, str(got["fetch"].returncode))
    check("959x F3: `sh` is restored after the run", worker.sh is real_sh_before)
    # F5: prune keeps parked state bound to a retained intent, with no pending record
    jid = "x-f5"
    wd = worker.OUT / jid
    if wd.exists():
        _sh.rmtree(wd)
    wd.mkdir(parents=True)
    ip = worker._intent_path(jid); ip.parent.mkdir(parents=True, exist_ok=True)
    ip.write_text('{"job": "x", "attempt": 5}')
    ident = worker._gdelt_intent_identity(jid)
    halves = [wd / (worker._GDELT_PARK_PREFIX + ident[:12] + "-" + n) for n in ("gdelt-state", "gdelt-out")]
    for h in halves:
        h.mkdir(); (h / "f").write_text("x")
    os.utime(wd, (1, 1))
    (worker.JOB_STATE / "gdelt-quarantine" / (jid + ".pending.json")).unlink(missing_ok=True)
    worker.prune_out()
    check("959x F5: an old workdir with parked halves bound to the retained intent survives prune with no pending record",
          wd.exists() and all(h.exists() for h in halves))
    for h in halves:
        os.rename(h, wd / (worker._GDELT_PARK_PREFIX + "0" * 12 + h.name[len(worker._GDELT_PARK_PREFIX) + 12:]))   # 959aa N7: replace only the digest
    os.utime(wd, (1, 1))
    worker.prune_out()
    check("959x F5: parked halves bound to some OTHER identity do not keep the workdir", not wd.exists())
    wd.mkdir(parents=True)
    h = wd / (worker._GDELT_PARK_PREFIX + ident[:12] + "-gdelt-state"); h.mkdir()
    ip.unlink()
    os.utime(wd, (1, 1))
    worker.prune_out()
    check("959x F5: with the intent released the old workdir is prunable again", not wd.exists())
    ip.unlink(missing_ok=True)

    # 959dg: prune_out never goes through a shell and survives a vanished entry
    _decoy = worker.OUT / "dg-a"; _decoy.mkdir(parents=True, exist_ok=True)
    _odd = worker.OUT / "dg-a dg-b"; _odd.mkdir(parents=True, exist_ok=True)
    _meta = worker.OUT / "dg-m;touch dg-pwned"; _meta.mkdir(parents=True, exist_ok=True)
    os.utime(_odd, (1, 1)); os.utime(_meta, (1, 1))
    worker.prune_out()
    check("959dg: an old workdir whose name holds a space is removed whole", not _odd.exists())
    check("959dg: a young sibling named by one word of that name is NOT deleted", _decoy.exists())
    check("959dg: a metacharacter name is removed without running a command",
          not _meta.exists() and not (worker.OUT / "dg-pwned").exists() and not Path("dg-pwned").exists())
    _sh.rmtree(_decoy, ignore_errors=True)
    _rt = worker.OUT / "dg-vanish"; _rt.mkdir(parents=True, exist_ok=True)
    _real_rmtree = worker.shutil.rmtree
    def _gone(path, *a, **k):
        raise FileNotFoundError(path)
    os.utime(_rt, (1, 1))
    worker.shutil.rmtree = _gone
    try:
        worker.prune_out(); _ok = True
    except Exception:
        _ok = False
    finally:
        worker.shutil.rmtree = _real_rmtree
    check("959dg: an entry that vanishes during prune does not abort the pass", _ok)
    _sh.rmtree(_rt, ignore_errors=True)

    # F9: a crash after the record write, before the halves are renamed back: the intent is NOT released
    jid = "x-f9"
    wd = worker.OUT / jid
    if wd.exists():
        _sh.rmtree(wd)
    wd.mkdir(parents=True)
    ip = worker._intent_path(jid); ip.write_text('{"job": "x", "attempt": 9}')
    ident = worker._gdelt_intent_identity(jid)
    halves = {n: wd / (worker._GDELT_PARK_PREFIX + ident[:12] + "-" + n) for n in ("gdelt-state", "gdelt-out")}
    for n, h in halves.items():
        h.mkdir(); (h / "f").write_text(n)
    root = worker.JOB_STATE / "gdelt-quarantine"
    root.mkdir(parents=True, exist_ok=True)
    qd = root / (jid + "-1")
    qd.mkdir(exist_ok=True)
    rec = root / (jid + ".pending.json")
    rec.write_text(json.dumps({"qdir": str(qd), "workdir": str(wd), "intent": ident, "claim_attempt": None}))
    r = worker._gdelt_replay_quarantine(jid)
    check("959x F9: replay quarantines the parked halves, then releases the intent and drops the record",
          r is True and not ip.exists() and not rec.exists()
          and (qd / "gdelt-state" / "f").read_text() == "gdelt-state"
          and (qd / "gdelt-out" / "f").read_text() == "gdelt-out"
          and not any(h.exists() for h in halves.values()), str(r))
    # a parked half whose canonical name is already taken holds the intent and the record
    jid = "x-f9b"
    wd = worker.OUT / jid
    if wd.exists():
        _sh.rmtree(wd)
    wd.mkdir(parents=True)
    ip = worker._intent_path(jid); ip.write_text('{"job": "x", "attempt": 10}')
    ident = worker._gdelt_intent_identity(jid)
    h = wd / (worker._GDELT_PARK_PREFIX + ident[:12] + "-gdelt-state"); h.mkdir(); (h / "f").write_text("parked")
    (wd / "gdelt-state").mkdir(); (wd / "gdelt-state" / "f").write_text("canon")
    qd = root / (jid + "-1"); qd.mkdir(exist_ok=True)
    rec = root / (jid + ".pending.json")
    rec.write_text(json.dumps({"qdir": str(qd), "workdir": str(wd), "intent": ident, "claim_attempt": None}))
    r = worker._gdelt_replay_quarantine(jid)
    check("959x F9: a parked half that cannot be put back holds the intent and the record, nothing lost",
          r is False and ip.exists() and rec.exists() and h.exists() and (h / "f").read_text() == "parked"
          and (wd / "gdelt-state" / "f").read_text() == "canon", str(r))
    ip.unlink(missing_ok=True); rec.unlink(missing_ok=True)


@_git_isolated
def test_959y_worker():
    import io as _io
    import urllib.error as _ue
    from urllib.request import Request
    # F7: an unreadable pending record stops pruning
    q = worker.JOB_STATE / "gdelt-quarantine"
    if q.exists():
        _sh.rmtree(q)
    q.mkdir(parents=True)
    now = time.time()
    for k in range(worker.GDELT_QUARANTINE_KEEP_MAX + 2):
        d = q / ("y7-%d" % k); (d / "gdelt-state").mkdir(parents=True)
        os.utime(d, (now - k * 60,) * 2)
    (q / "bad.pending.json").write_text("{not json")
    worker.prune_gdelt_quarantine()
    check("959y F7: an unparseable pending record skips pruning (nothing removed)",
          len([p for p in q.iterdir() if p.is_dir()]) == worker.GDELT_QUARANTINE_KEEP_MAX + 2)
    (q / "bad.pending.json").unlink()
    worker.prune_gdelt_quarantine()
    check("959y F7: readable pending records allow the normal count retention",
          len([p for p in q.iterdir() if p.is_dir()]) == worker.GDELT_QUARANTINE_KEEP_MAX)
    _sh.rmtree(q)
    # F13: digest mismatch is not window-bound
    sd = Path(_test_tmp.mkdtemp())
    dg = worker._gdelt_input_digests()
    good = {"start": "20240501000000", "end": "20240501000000", dg["config.json"][0]: dg["config.json"][1]}
    (sd / "config.json").write_text(json.dumps(good))
    check("959y F13: matching window and digest is window-bound",
          worker._gdelt_state_window_bound(sd, "20240501000000", "20240501000000") is True)
    (sd / "config.json").write_text(json.dumps(dict(good, aliases_sha256="0" * 64)))
    check("959y F13: matching window but stale aliases digest is not window-bound",
          worker._gdelt_state_window_bound(sd, "20240501000000", "20240501000000") is False)
    (sd / "config.json").write_text(json.dumps({"start": "20240501000000", "end": "20240501000000"}))
    check("959y F13: a config with no digest is not window-bound",
          worker._gdelt_state_window_bound(sd, "20240501000000", "20240501000000") is False)
    # F9: no durable quarantine root parks the pair in place
    root = worker.JOB_STATE / "gdelt-quarantine"
    jid = "y-f9"
    wd = worker.OUT / "ty-f9"
    if wd.exists():
        _sh.rmtree(wd)
    for n in ("gdelt-state", "gdelt-out"):
        (wd / n).mkdir(parents=True); (wd / n / "f").write_text("x")
    worker._intent_path(jid).write_text(json.dumps({"job": "x", "attempt": 1}))
    o_edd = worker._ensure_durable_dir
    def bad_edd(p, *a, **k):
        if Path(p) == root:
            raise OSError("no space")
        return o_edd(p, *a, **k)
    worker._ensure_durable_dir = bad_edd
    try:
        r = worker._gdelt_quarantine_checkpoint(jid, wd)
    except BaseException as e:
        r = repr(e)
    finally:
        worker._ensure_durable_dir = o_edd
        worker._intent_path(jid).unlink(missing_ok=True)
    check("959y F9: a failing quarantine root returns False and leaves no pair under the live names",
          r is False and not (wd / "gdelt-state").exists() and not (wd / "gdelt-out").exists()
          and len(list(wd.iterdir())) == 2, str((r, list(wd.iterdir()))))
    # F11: archive URL fallback and a named outcome instead of KeyError
    o_env = os.environ.pop("GATOR_BUS_URL", None)
    o_gb = worker.git_bus
    try:
        worker.git_bus = lambda cmd, timeout=120: _Res(0, "https://example.invalid/bus.git\n", "")
        u1 = worker._archive_url()
        worker.git_bus = lambda cmd, timeout=120: _Res(1, "", "")
        u2 = worker._archive_url()
        o_r = worker.ROOT
        worker.ROOT = Path(_test_tmp.mkdtemp())
        try:
            r11 = worker._publish_run({"id": "y11", "job": "x"}, Path(_test_tmp.mkdtemp()), {})
        except KeyError:
            r11 = "KeyError"
        finally:
            worker.ROOT = o_r
    finally:
        worker.git_bus = o_gb
        if o_env is not None:
            os.environ["GATOR_BUS_URL"] = o_env
    check("959y F11: the BUS origin URL is used when GATOR_BUS_URL is unset", u1 == "https://example.invalid/bus.git", u1)
    check("959y F11: no URL anywhere gives '' and publish returns False, no KeyError", u2 == "" and r11 is False, str((u2, r11)))
    _fixtures_env()
    o_root11 = worker.ROOT
    worker.ROOT = Path(_test_tmp.mkdtemp())
    o_env = os.environ.pop("GATOR_BUS_URL", None)
    worker.git_bus = lambda cmd, timeout=120: _Res(1, "", "")
    try:
        res11, seen11 = _run_capture({"id": "y-f11", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"},
                                     worker.OUT / "ty-f11", lambda c: _Res(), archive=None)
        pub = worker.publish({"id": "y-f11b", "job": "x"}, Path(_test_tmp.mkdtemp()), {})
    except KeyError as e:
        pub = "KeyError"
    finally:
        worker.git_bus = o_gb
        worker.ROOT = o_root11
        if o_env is not None:
            os.environ["GATOR_BUS_URL"] = o_env
    check("959y F11: publish with no archive and no URL returns False (no exception)", pub is False, str(pub))
    # F12: redirects
    class _R(_Resp):
        def __init__(self, url):
            _Resp.__init__(self, b"x"); self._u = url
        def geturl(self): return self._u
        def close(self): pass
    o_uo = worker.urlopen
    try:
        worker.urlopen = lambda req, timeout=None: _R("http://data.gdeltproject.org/x")
        try:
            worker._urlopen_approved(Request("https://data.gdeltproject.org/x"), "data.gdeltproject.org", 5); a = "ok"
        except _ue.HTTPError:
            a = "refused"
        worker.urlopen = lambda req, timeout=None: _R("https://evil.example/x")
        try:
            worker._urlopen_approved(Request("https://data.gdeltproject.org/x"), "data.gdeltproject.org", 5); b = "ok"
        except _ue.HTTPError:
            b = "refused"
        worker.urlopen = lambda req, timeout=None: _R("https://data.gdeltproject.org/other/x")
        c = worker._urlopen_approved(Request("https://data.gdeltproject.org/x"), "data.gdeltproject.org", 5).geturl()
        # 959ax ax-9: the seam path also refuses a different file name on the approved host
        worker.urlopen = lambda req, timeout=None: _R("https://data.gdeltproject.org/y")
        try:
            worker._urlopen_approved(Request("https://data.gdeltproject.org/x"), "data.gdeltproject.org", 5); c2 = "ok"
        except _ue.HTTPError as e_:
            c2 = "refused:" + str(e_.reason)
    finally:
        worker.urlopen = o_uo
    check("959y F12: a redirect to http on the approved host is refused", a == "refused", a)
    check("959y F12: a redirect to another host is refused", b == "refused", b)
    check("959y F12: https on the approved host with the same file name is accepted", c == "https://data.gdeltproject.org/other/x", c)
    check("959ax ax-9: a seam-path redirect to another file name on the approved host is refused", c2 == "refused:redirected to a different file", c2)
    h = worker._ApprovedRedirects("data.gdeltproject.org")
    rq = Request("https://data.gdeltproject.org/a")
    def hop(u):
        try:
            h.redirect_request(rq, _io.BytesIO(b""), 302, "Found", {}, u); return "followed"
        except _ue.HTTPError:
            return "refused"
    check("959y F12: the real redirect handler refuses a foreign or http hop and follows an approved one",
          hop("https://evil.example/") == "refused" and hop("http://data.gdeltproject.org/") == "refused"
          and hop("https://data.gdeltproject.org/sub/a") == "followed")
    check("959ax ax-9: the real handler refuses a redirect to another listing name on the approved host, accepts the same name",
          hop("https://data.gdeltproject.org/b") == "refused" and hop("https://data.gdeltproject.org/masterfilelist.txt") == "refused"
          and hop("https://data.gdeltproject.org/a?x=1") == "followed" and hop("https://data.gdeltproject.org/") == "refused")
    # an English master may not redirect to the translation master on the same host (the review's case)
    rq_m = Request("https://data.gdeltproject.org/gdeltv2/masterfilelist.txt")
    def hop_m(u):
        try:
            h.redirect_request(rq_m, _io.BytesIO(b""), 302, "Found", {}, u); return "followed"
        except _ue.HTTPError:
            return "refused"
    check("959ax ax-9: masterfilelist.txt does not redirect to masterfilelist-translation.txt but may relocate under the same name",
          hop_m("https://data.gdeltproject.org/gdeltv2/masterfilelist-translation.txt") == "refused"
          and hop_m("https://data.gdeltproject.org/mirror/masterfilelist.txt") == "followed")
    # F10: a bounds-omitting config is not restored
    _make_archive_run("2026-11-27", "120000", "x", "y-f10", "A\n", matches='{"file": "f1"}\n', macro='{"file": "f1"}\n',
                      config={"config.json": {"start": "20240501000000", "end": "20240501000000"}, "macro_config.json": {}})
    res10, seen10 = _run_capture({"id": "y-f10b", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures --resume-from y-f10"},
                                 worker.OUT / "ty-f10", lambda c: _Res())
    check("959y F10: a macro_config with no bounds is refused though config.json has them",
          res10 == {"gdelt-fetch": "resume-mode-mismatch"} and "cmd" not in seen10, str(res10))


def test_959ab_worker_findings():
    # H: a symlink out with completed files is refused by the filter, so it is incompatible here too
    dg = worker._gdelt_input_digests()
    win = ("20240501000000", "20240501235959")
    cfg = {"aliases_sha256": dg["config.json"][1], "start": win[0], "end": win[1]}
    sd = _test_tmp.mkdtemp(); od = Path(os.path.realpath(_test_tmp.mkdtemp()))
    link = Path(os.path.realpath(_test_tmp.mkdtemp())) / "lnk"; os.symlink(od, link)
    (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(link))))
    check("959ab H: a symlink out with no completed files stays compatible", worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "done.txt").write_text("20240501000000.gkg.csv.zip\n")
    check("959ab H: a symlink out with completed files in done.txt is incompatible",
          not worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(od))))
    check("959ab H: an unchanged canonical checkpoint with completed files is still accepted",
          worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "done.txt").write_text("")
    (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(link))))
    check("959ab H: an empty done.txt does not block a symlink out", worker._gdelt_local_state_compatible(sd, win, dg, od))
    # 959az2 F9: an unterminated final marker is not a completed file; a terminated one still is
    (sd / "done.txt").write_text("20240501000000.gkg.csv.zip")
    check("959az2 F9: an UNTERMINATED marker does not block a symlink out", worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "done.txt").write_text("20240501000000.gkg.csv.zip\n20240501001500.gkg.csv.zip")
    check("959az2 F9: a terminated marker before an unterminated one still blocks",
          not worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "done.txt").write_text("")
    (sd / "done.txt").unlink()
    (sd / "done.txt").mkdir()
    check("959ab H: an unreadable done.txt (not merely absent) leaves a symlink out incompatible",
          not worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "done.txt").rmdir()
    check("959ab H: an absent done.txt leaves a symlink out compatible", worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "done.txt").write_text("")
    if "macro_config.json" in dg:
        (sd / "macro_config.json").write_text(json.dumps({dg["macro_config.json"][0]: dg["macro_config.json"][1], "start": win[0], "end": win[1], "out": str(link)}))
        (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(od))))
        (sd / "macro_done.txt").write_text("20240501000000.gkg.csv.zip\n")
        check("959ab H: the macro channel is judged against macro_done.txt",
              not worker._gdelt_local_state_compatible(sd, win, dg, od))
    # C: the clone spy never runs the real shell for a clone
    ran, cmds = [], []
    spy = _make_no_clone_spy(lambda c, *a, **k: ran.append(c) or _Res(0, "ok"), cmds)
    r = spy("git clone x y")
    check("959ab C: a clone command gets a failed result and the real shell is not called",
          r.returncode != 0 and ran == [] and cmds == ["git clone x y"], str((r.returncode, ran, cmds)))
    r2 = spy("echo hi")
    check("959ab C: any other command passes through", r2.returncode == 0 and ran == ["echo hi"], str(ran))
    # D: no raw call of the stdlib mkdtemp is left in this file (they bypass atexit cleanup)
    import re as _re
    src = Path(__file__).read_text()
    raw = [m.start() for m in _re.finditer(r"(?<![\w.])tempfile\.mkdtemp\(", src)]
    check("959ab D: every scratch dir goes through _test_tmp.mkdtemp", not raw, str(len(raw)))

def test_959ad_worker_findings():
    _fixtures_env()
    _ensure_remote()
    # 959-6: the whole local config must equal the expected one
    d = Path(_test_tmp.mkdtemp()); out = d / "out"; out.mkdir()
    win = ("20240501000000", "20240501000000")
    dgs = {"config.json": ("aliases_sha256", "AA")}
    cfg = {"aliases_sha256": "AA", "start": win[0], "end": win[1], "out": str(out)}
    (d / "st").mkdir()
    def compat(c):
        (d / "st" / "config.json").write_text(json.dumps(c))
        return worker._gdelt_local_state_compatible(d / "st", win, dgs, out)
    check("959ad-6: an exact local config is compatible", compat(cfg) is True)
    check("959ad-6: a local config with an extra key is incompatible", compat(dict(cfg, extra=1)) is False)
    link = d / "lnk"; os.symlink(out, link)
    check("959ad-6: the permitted empty-mark legacy symlink rebind is still accepted", compat(dict(cfg, out=str(link))) is True)
    # 959-8: an unparseable in-window archive URL with a query is refused, not ignored
    H = "https://data.gdeltproject.org/gdeltv2/"
    lst = d / "master.txt"
    # 959ag-5: the malformed entry (timestamp ...000100) is INSIDE this window,
    # next to a valid in-window sibling (...000000); the query value holds a slash
    # so the basename fallback must strip the query before taking the tail.
    win_m = ("20240501000000", "20240501000100")
    lst.write_text("1 aa %s20240501000000.gkg.csv.zip\n2 bb http://[bad/20240501000100.gkg.csv.zip?x=a/b\n" % H)
    try:
        worker._validate_master_file(lst, "english", stream="english", window=win_m); err = None
    except ValueError as e:
        err = str(e)
    check("959ad-8: an unparseable in-window archive URL with a query string is refused", err is not None, str(err))
    lst.write_text("1 aa %s20240501000000.gkg.csv.zip\n2 bb http://[bad/20240501000100.gkg.csv.zip\n" % H)
    try:
        worker._validate_master_file(lst, "english", stream="english", window=win_m); err2 = None
    except ValueError as e:
        err2 = str(e)
    # 959ag-6: the same entry with a query ending in /x and a fragment is also refused
    lst.write_text("1 aa %s20240501000000.gkg.csv.zip\n2 bb http://[bad/20240501000100.gkg.csv.zip?x=1/x\n" % H)
    try:
        worker._validate_master_file(lst, "english", stream="english", window=win_m); err3 = None
    except ValueError as e:
        err3 = str(e)
    check("959ag-6: an unparseable archive URL whose query ends in /x is still refused (basename from the full URL)", err3 is not None, str(err3))
    # a valid listing entry stays usable next to an unparseable non-archive URL with such a query
    lst.write_text("1 aa %s20240501000000.gkg.csv.zip\n2 bb http://[bad/other?x=1/x\n" % H)
    try:
        _nn = worker._validate_master_file(lst, "english", stream="english", window=win_m); err4 = None
    except ValueError as e:
        _nn, err4 = None, str(e)
    check("959ag-6: valid entries still establish the listing is usable beside a non-archive unparseable URL", err4 is None and _nn == 2, str((err4, _nn)))
    check("959ad-8: the same unparseable URL without a query is refused as before", err2 is not None, str(err2))
    # 959-10: a binding counts only when its basename is a recorded absent name
    ad = d / "ab"; ad.mkdir()
    (ad / "absent.txt").write_text("a.zip\nlegacy.zip\n")
    (ad / "absent_urls.txt").write_text("a.zip https://h/a.zip\nghost.zip https://h/g.zip\n")
    check("959ad-10: a binding for a name absent.txt does not list counts nothing (bound a + legacy = 2)",
          worker._gdelt_absent_count(ad) == 2, str(worker._gdelt_absent_count(ad)))
    (ad / "absent_urls.txt").write_text("a.zip https://h/a.zip\na.zip https://h/other/a.zip\n")
    check("959ad-10: two URLs for one recorded name still count as two pairs plus the legacy name",
          worker._gdelt_absent_count(ad) == 3, str(worker._gdelt_absent_count(ad)))
    # 959-11: a completed run whose gdelt_fetch.json is unreadable is not published with an empty stand-in
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    o_pub, o_run, o_md = worker.publish, worker.run_gdelt_fetch, worker._mark_done
    pubs, marked = [], []
    def run_stub(job, wd):
        g = Path(wd) / "gdelt"; g.mkdir(parents=True, exist_ok=True)
        (g / "gdelt_fetch.json").write_text("{not json")
        return {"gdelt-fetch": "ok"}
    worker.publish = lambda job, wd, m: (pubs.append(dict(m)), None)[1]
    worker.run_gdelt_fetch = run_stub
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: marked.append(sha) or True
    try:
        r = worker._execute({"id": "ad-11", "job": fix})
        check("959ad-11: an unreadable gdelt_fetch.json publishes nothing and keeps the job retryable",
              not pubs and not marked and r == "incomplete", str((r, pubs, marked)))
        # 959ae-5: None is the intent-held outcome (the intent could not be released,
        # the job stays blocked on this host); the retryable outcome is "incomplete"
        # with the job not done or pending afterwards.
        check("959ae-5: the job is not done or pending after the unreadable-summary run",
              worker._done_or_pending("ad-11") is False)
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done = o_pub, o_run, o_md


@_git_isolated
def test_959ae_worker_findings():
    import shutil as _shu
    _fixtures_env()
    dg = worker._gdelt_input_digests()
    win = ("20240501000000", "20240501235959")
    arch = worker.ROOT / "archive-push"
    # 959ae-7: restore through a symlinked parent binds the canonical (real) out path
    base = Path(os.path.realpath(_test_tmp.mkdtemp()))
    real = base / "real"; real.mkdir()
    link = base / "link"; os.symlink(real, link)
    cfg = {dg["config.json"][0]: dg["config.json"][1], "start": win[0], "end": win[1]}
    _make_archive_run("2026-11-27", "140000", "x", "ae-7", "f1\n", matches="", window=win,
                      config={"config.json": dict(cfg)})
    st, od = link / "gdelt-state", link / "gdelt-out"
    got = worker._gdelt_restore_remote(arch, "ae-7", st, od, mode="fixtures", window=win, digests=dg)
    saved = json.loads((real / "gdelt-state" / "config.json").read_text()) if got else {}
    check("959ae-7: the restored config binds the canonical out path, not the symlinked spelling",
          got is not None and saved.get("out") == str(real / "gdelt-out"), str((got, saved)))
    check("959ae-7: the restored state is accepted by the local compatibility check (no local-state-mismatch loop)",
          worker._gdelt_local_state_compatible(st, win, dg, od))
    # 959ae-8: publication checks apply the per-channel restore rules
    def bound(done=None, macro_done=None, cfg_main=True, cfg_macro=False, m=True, mm=False, **kw):
        sd = Path(_test_tmp.mkdtemp()); odr = Path(os.path.realpath(_test_tmp.mkdtemp()))
        if cfg_main:
            (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(odr))))
        if cfg_macro:
            k, v = dg["macro_config.json"]
            (sd / "macro_config.json").write_text(json.dumps({k: v, "start": win[0], "end": win[1], "out": str(odr)}))
        if done is not None:
            (sd / "done.txt").write_text(done)
        if macro_done is not None:
            (sd / "macro_done.txt").write_text(macro_done)
        if m:
            (odr / "matches.jsonl").write_text("")
        if mm:
            (odr / "macro_matches.jsonl").write_text("")
        return worker._gdelt_state_window_bound(sd, win[0], win[1], out_dir=odr, **kw)
    check("959ae-8: main marks + config + an EMPTY matches file is publishable", bound(done="f1\n") is True)
    check("959ae-8: macro marks with an empty macro file but NO macro config is refused", bound(done="f1\n", macro_done="m1\n", mm=True) is False)
    check("959ae-8: macro marks with its config and an empty macro file is accepted",
          bound(done="f1\n", macro_done="m1\n", mm=True, cfg_macro=True) is True)
    check("959ae-8: marks with no matches file at all are refused (timeout path too)", bound(done="f1\n", m=False) is False)
    check("959ae-8: check_done_pairs=False leaves that case to the master-failure caller", bound(done="f1\n", m=False, check_done_pairs=False) is True)
    check("959ae-8: blank marks do not require anything", bound(done="\n", macro_done="  \n") is True)
    # 959ae-10: claim release builds on the fetched revision, retries, never removes a replacement
    host = os.uname().nodename
    rel = "queue/claims/ae10.json"
    def fake_bus(claim_seq, push_results, sticky=False):
        """claim_seq: the claim visible on origin at fetch #1, #2, ... (None = gone).
        959dd F8: every fetch resolves to a DISTINCT SHA (a*40, b*40, ...) and the claim contents
        belong to that SHA; ls-tree, show and reset read the revision they are GIVEN (an unknown
        revision fails), so an implementation that keeps using the first SHA is detected."""
        st = {"fetch": 0, "pushes": 0, "cmds": [], "gone": False, "log": [], "shas": [], "content": {}, "ops": []}
        def gb(cmd, timeout=120):
            st["cmds"].append(cmd)
            if cmd.startswith("fetch"):
                st["log"].append("fetch")
                st["fetch"] += 1
                sha = chr(ord("a") + st["fetch"] - 1) * 40
                st["shas"].append(sha)
                st["content"][sha] = None if st["gone"] else claim_seq[min(st["fetch"] - 1, len(claim_seq) - 1)]
                return _Res(0, "")
            if cmd.startswith("rev-parse"):     # 959az2 F10 (existing test changed): the queue commit is resolved to a SHA
                return _Res(0, st["shas"][-1] + "\n")
            if cmd.startswith(("ls-tree", "show", "reset --hard ")):
                m_ = re.search(r"\b([0-9a-f]{40})\b", cmd)
                rev = m_.group(1) if m_ else None
                st["ops"].append((cmd.split()[0], rev, st["shas"][-1] if st["shas"] else None))
                if rev not in st["content"]:
                    return _Res(1, "")          # an operation on a revision this fetch never produced
                cur = st["content"][rev]
            if cmd.startswith("reset --hard "):
                st["log"].append("reset")
                # 959ao-4: a reset restores the claim file in the checkout (as the real
                # reset to origin/queue does while the claim is still on origin), so the
                # worker must re-delete it before EVERY push
                if cur is not None:
                    (worker.BUS / rel).parent.mkdir(parents=True, exist_ok=True)
                    (worker.BUS / rel).write_text(json.dumps(cur))
            if cmd.startswith("ls-tree"):
                st["log"].append("lookup")
                return _Res(0, rel + "\n" if cur is not None else "")
            if cmd.startswith("show"):
                return _Res(0, json.dumps(cur))
            return _Res(0, "")
        def pb(msg):
            r = push_results[min(st["pushes"], len(push_results) - 1)]
            st["pushes"] += 1
            st["log"].append("push")
            st.setdefault("file_at_push", []).append((worker.BUS / rel).exists())
            if r and not sticky:
                st["gone"] = True
            return r
        return st, gb, pb
    o_gb, o_pb = worker.git_bus, worker.push_bus
    try:
        mine = {"worker": host, "attempt": "a1"}
        st, gb, pb = fake_bus([mine, mine, mine], [False, True])
        worker.git_bus, worker.push_bus = gb, pb
        ok = worker._release_claim("ae10")
        check("959ae-10: a rejected push is retried after a fresh fetch and the claim is confirmed gone",
              ok is True and st["pushes"] == 2, str((ok, st["pushes"], st["cmds"])))
        check("959ao-4: the claim file is absent from the checkout at each of the two pushes (deletion rebuilt after every reset)",
              st.get("file_at_push") == [False, False], str(st.get("file_at_push")))
        resets = [i for i, c in enumerate(st["cmds"]) if c.startswith("reset --hard " + "a" * 40)
                  or c.startswith("reset --hard " + "b" * 40)]
        check("959ae-10: each deletion is built on the fetched origin/queue revision", len(resets) == 2 and resets[0] > 0, str(st["cmds"]))
        check("959dd F8: each fetch produced its own SHA (three distinct) and every ls-tree/show/reset used the SHA of ITS fetch",
              len(set(st["shas"])) == 3 == len(st["shas"])
              and st["ops"] and all(rev == latest for _op, rev, latest in st["ops"]),
              str((st["shas"], st["ops"])))
        check("959dd F8: the third (post-push) commit no longer carries the claim while the first two did",
              [st["content"][x] is not None for x in st["shas"]] == [True, True, False], str(st["content"]))
        _nonfetch = [c for c in st["cmds"] if not c.startswith("fetch")]
        check("959az2 F10: after the fetch every read and the reset name the resolved SHA, never the short ref origin/queue",
              _nonfetch and not any("origin/queue" in c.replace("refs/remotes/origin/queue", "") for c in _nonfetch)
              and all(any(x in c for x in st["shas"]) for c in _nonfetch if c.startswith(("ls-tree", "show", "reset"))), str(st["cmds"]))
        # 959af-5: per attempt, fetch precedes reset and reset precedes push (one ordered log)
        lg = st["log"]
        attempts, cur_ = [], []
        for ev in lg:
            cur_.append(ev)
            if ev == "push":
                attempts.append(cur_); cur_ = []
        check("959af-5: two attempts, each ordered fetch < reset < push",
              len(attempts) == 2 and all(a_.index("fetch") < a_.index("reset") < a_.index("push") for a_ in attempts), str(lg))
        # 959af-4: after the successful push a FRESH fetch and claim lookup happen
        tail = lg[lg.index("push", len(lg) - 1 - lg[::-1].index("push")) + 1:] if "push" in lg else []
        check("959af-4: a fresh fetch then a claim lookup follow the successful push",
              tail[:1] == ["fetch"] and "lookup" in tail, str(lg))
        st, gb, pb = fake_bus([mine], [True], sticky=True)
        worker.git_bus, worker.push_bus = gb, pb
        ok = worker._release_claim("ae10")
        check("959af-4: a push that succeeded but whose lookup still finds the claim returns False",
              ok is False and st["pushes"] == 1, str((ok, st["pushes"], st["log"])))
        st, gb, pb = fake_bus([mine, mine, mine], [False, True])
        worker.git_bus, worker.push_bus = gb, pb
        repl = {"worker": "other-host", "attempt": "b1"}
        st, gb, pb = fake_bus([mine, repl, repl], [False, True])
        worker.git_bus, worker.push_bus = gb, pb
        ok = worker._release_claim("ae10")
        check("959ae-10: a replacement claim seen on retry is never removed (no second push)",
              st["pushes"] == 1 and not st["gone"], str((ok, st["pushes"])))
        st, gb, pb = fake_bus([mine], [False])
        worker.git_bus, worker.push_bus = gb, pb
        ok = worker._release_claim("ae10")
        check("959ae-10: a push that keeps failing is bounded (3 tries) and the claim is reported NOT removed",
              ok is False and st["pushes"] == 3, str((ok, st["pushes"])))
    finally:
        worker.git_bus, worker.push_bus = o_gb, o_pb
    # 959ae-11: reconciliation records the verified total, not a stall with 0
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    jid = "ae-11"
    worker._gdelt_progress_clear(jid)
    o_pub, o_run, o_md = worker.publish, worker.run_gdelt_fetch, worker._mark_done
    ran = []
    worker.publish = lambda job, wd, m: None
    worker.run_gdelt_fetch = lambda job, wd: ran.append(1) or {"gdelt-fetch": "ok"}
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: True
    try:
        cp = worker._gdelt_candidate_path(jid); cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "unfinished",
                                  "mode": "fixtures", "publication_id": "pid-ae11"}))
        _make_archive_run("2026-11-27", "140100", "x", jid, "f1\n", matches="", window=win,
                          manifest={"publication_id": "pid-ae11", "tools": {"gdelt-fetch": "unfinished"},
                                    "gdelt_fetch": {"files_done": 5, "macro_files_done": 2, "absent_files": 1, "transient_files": 1}})
        _l = worker._gdelt_candidate_landed(jid)
        check("959ae-11: the landed result carries the verified manifest total (9)", _l is not None and len(_l) == 3 and _l[2] == 9, str(_l))
        r = worker._execute({"id": jid, "job": fix})
        rec = worker._gdelt_progress_read(jid) or {}
        check("959ae-11: the reconciliation records the verified progress, not total 0", rec.get("total") == 9 and rec.get("stalls") == 0, str((r, rec)))
        cp.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "unfinished",
                                  "mode": "fixtures", "publication_id": "pid-ae11"}))
        worker._execute({"id": jid, "job": fix})
        rec = worker._gdelt_progress_read(jid) or {}
        # 959am-10: this used to expect a stall here (the old test encoded the bug):
        # replaying the SAME landed publication must not count a second stall.
        check("959am-10: replaying the same landed publication is idempotent (no stall)", rec.get("total") == 9 and rec.get("stalls") == 0, str(rec))
        # 959ap-4: an UNRELATED job publishes (the archive tip moves); replaying pid-ae11 again
        # must still count no second stall (the key is the publication id, not the tip).
        _make_archive_run("2026-11-27", "140150", "x", "ae-11-other", "o1\n", matches="", window=win,
                          manifest={"publication_id": "pid-unrelated", "tools": {"gdelt-fetch": "ok"}})
        cp.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "unfinished",
                                  "mode": "fixtures", "publication_id": "pid-ae11"}))
        worker._execute({"id": jid, "job": fix})
        rec = worker._gdelt_progress_read(jid) or {}
        check("959ap-4: replaying pid-ae11 after an unrelated publication moved the tip counts no stall",
              rec.get("total") == 9 and rec.get("stalls") == 0 and rec.get("last_pub") == "pid-ae11", str(rec))
        # a DISTINCT later publication with no progress still counts
        _make_archive_run("2026-11-27", "140200", "x", jid, "f1\n", matches="", window=win,
                          manifest={"publication_id": "pid-ae11b", "tools": {"gdelt-fetch": "unfinished"},
                                    "gdelt_fetch": {"files_done": 5, "macro_files_done": 2, "absent_files": 1, "transient_files": 1}})
        cp.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "unfinished",
                                  "mode": "fixtures", "publication_id": "pid-ae11b"}))
        worker._execute({"id": jid, "job": fix})
        rec = worker._gdelt_progress_read(jid) or {}
        check("959am-10: a distinct later publication with no progress still counts as a stall", rec.get("total") == 9 and rec.get("stalls") == 1, str(rec))
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done = o_pub, o_run, o_md
        worker._gdelt_progress_clear(jid); worker._gdelt_candidate_clear(jid)


@_git_isolated
def test_959ac_worker_findings():
    _fixtures_env()
    dg = worker._gdelt_input_digests()
    win = ("20240501000000", "20240501235959")
    arch = worker.ROOT / "archive-push"
    # 10: JSON-number bounds are refused by the filter, so local reuse and restore refuse them too
    sd = _test_tmp.mkdtemp(); od = Path(os.path.realpath(_test_tmp.mkdtemp()))
    base = {"aliases_sha256": dg["config.json"][1], "out": str(od)}
    (sd / "config.json").write_text(json.dumps(dict(base, start=int(win[0]), end=int(win[1]))))
    check("959ac-10: local reuse refuses a config with JSON-number bounds",
          not worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "config.json").write_text(json.dumps(dict(base, start=win[0], end=win[1])))
    check("959ac-10: string bounds still resume locally", worker._gdelt_local_state_compatible(sd, win, dg, od))
    def restore(jid, **kw):
        wd = worker.OUT / ("t959ac-" + jid); wd.mkdir(parents=True, exist_ok=True)
        try:
            return worker._gdelt_restore_remote(arch, jid, wd / "gdelt-state", wd / "gdelt-out", mode="fixtures",
                                                window=win, digests=dg), None
        except worker.GdeltRestoreMismatch as e:
            return None, str(e)
    _make_archive_run("2026-11-27", "130000", "x", "ac-10num", "f1\n", matches="",
                      config={"config.json": {"start": int(win[0]), "end": int(win[1])}}, window=win)
    got, err = restore("ac-10num")
    check("959ac-10: restore refuses number bounds (mismatch, nothing installed)", got is None and err is not None, str((got, err)))
    _make_archive_run("2026-11-27", "130100", "x", "ac-10str", "f1\n", matches="",
                      config={"config.json": {"start": win[0], "end": win[1]}}, window=win)
    got, err = restore("ac-10str")
    check("959ac-10: string bounds still restore", got is not None and err is None, str((got, err)))
    # 11: done markers need their matches file; a present empty file is accepted
    _make_archive_run("2026-11-27", "130200", "x", "ac-11no", "f1\n", no_matches=True, window=win)
    got, err = restore("ac-11no")
    check("959ac-11: done.txt with no matches.jsonl is refused", got is None and err is not None and "matches.jsonl" in err, str((got, err)))
    _make_archive_run("2026-11-27", "130300", "x", "ac-11empty", "f1\n", matches="", window=win)
    got, err = restore("ac-11empty")
    check("959ac-11: a present zero-byte matches.jsonl is accepted", got is not None and err is None, str((got, err)))
    # 959ad-7: the macro channel's config is what makes its zero-byte file valid
    _cfgw = {"start": win[0], "end": win[1]}
    _make_archive_run("2026-11-27", "130400", "x", "ac-11mac", "f1\n", matches="", window=win,
                      macro="", extra_state={"macro_done.txt": "f1\n"},
                      config={"config.json": dict(_cfgw), "macro_config.json": dict(_cfgw)})
    got, err = restore("ac-11mac")
    check("959ac-11: macro channel with macro_done and its (empty) file is accepted", got is not None and err is None, str((got, err)))
    _make_archive_run("2026-11-27", "130410", "x", "ad-7mac", "f1\n", matches="", window=win,
                      macro="", extra_state={"macro_done.txt": "f1\n"})
    got, err = restore("ad-7mac")
    check("959ad-7: macro_done entries with a zero-byte macro file and NO macro_config are refused",
          got is None and err is not None and "macro_config.json" in err, str((got, err)))
    _make_archive_run("2026-11-27", "130420", "x", "ad-7co", "f1\n", matches="", window=win,
                      config={"macro_config.json": dict(_cfgw)}, macro="")
    got, err = restore("ad-7co")
    check("959ad-7: done entries with a zero-byte matches.jsonl and NO config.json are refused",
          got is None and err is not None and " no config.json" in err, str((got, err)))
    _make_archive_run("2026-11-27", "130450", "x", "ac-11blank", "\n", no_matches=True, window=win)
    got, err = restore("ac-11blank")
    check("959ac-11: an empty done.txt with no matches file is accepted (nothing completed)", got is not None and err is None, str((got, err)))
    # 12: HTTPS:// and https:// spellings of one archive are one effective URL
    H = "https://data.gdeltproject.org/gdeltv2/"
    nm = "20240501000000.gkg.csv.zip"
    lst = Path(_test_tmp.mkdtemp()) / "master.txt"
    lst.write_text("1 aa HTTPS://data.gdeltproject.org/gdeltv2/%s\n2 bb %s%s\n" % (nm, H, nm))
    try:
        n = worker._validate_master_file(lst, "english", stream="english", window=win)
        err = None
    except ValueError as e:
        n, err = None, str(e)
    check("959ac-12: one archive spelled HTTPS:// and https:// is accepted", n == 2 and err is None, str((n, err)))
    lst.write_text("1 aa %s%s\n2 bb http://data.gdeltproject.org/gdeltv2/%s\n" % (H, nm, nm))
    try:
        worker._validate_master_file(lst, "english", stream="english", window=win); err = None
    except ValueError as e:
        err = str(e)
    check("959ac-12: http and https spellings are one effective URL", err is None, str(err))
    lst.write_text("1 aa %s%s\n2 bb %sother/%s\n" % (H, nm, H, nm))
    try:
        worker._validate_master_file(lst, "english", stream="english", window=win); err = None
    except ValueError as e:
        err = str(e)
    check("959ac-12: two different effective URLs for one basename are still refused", err is not None and "twice" in err, str(err))
    sys.path.insert(0, str(worker.CODE / "scripts"))
    import gdelt_gkg_filter as _G
    check("959ac-12: the worker's normalisation equals the filter's eff_url",
          all(worker._gdelt_eff_url(u) == _G.eff_url(u) for u in
              ("HTTP://a/b.zip", "Http://a/b.zip", "https://a/b.zip", "HTTPS://a/b.zip", "ftp://a/b.zip", "http://[bad/x.zip")))
    # 13: an unconfirmed publication that DID land is reconciled before any re-acquisition
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    jid = "ac-13"
    o_pub, o_run, o_md = worker.publish, worker.run_gdelt_fetch, worker._mark_done
    ran, marked = [], []
    def run_stub(job, wd):
        ran.append(1)
        st = Path(wd) / "gdelt-state"; st.mkdir(parents=True, exist_ok=True)
        (st / "done.txt").write_text("f1\n")
        return {"gdelt-fetch": "ok"}
    worker.publish = lambda job, wd, m: None
    worker.run_gdelt_fetch = run_stub
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: marked.append(sha) or True
    try:
        r1 = worker._execute({"id": jid, "job": fix})
        cand = worker._gdelt_candidate_path(jid)
        retained = cand.exists()
        check("959ac-13: the unconfirmed publication retains the candidate identity", r1 == "incomplete" and retained and not marked, str((r1, retained)))
        # the push actually landed
        _pid = json.loads(cand.read_text()).get("publication_id")
        check("959ad-9: the retained candidate records a publication id", isinstance(_pid, str) and len(_pid) >= 16, str(_pid))
        W = ("20240501000000", "20240501000000")
        # 959ad-9: an OLDER incomplete run with the same done.txt (other id, other status) must not confirm
        _make_archive_run("2026-11-27", "130450", "x", jid, "f1\n", matches="", window=W,
                          manifest={"publication_id": "older-attempt", "tools": {"gdelt-fetch": "unfinished"}})
        ran.clear(); marked.clear()
        r2o = worker._execute({"id": jid, "job": fix})
        check("959ad-9: an older run sharing the done.txt digest does not confirm the newer attempt (normal run, not marked done from it)",
              ran == [1] and not marked, str((r2o, ran, marked)))
        (worker._gdelt_candidate_path(jid)).write_text(json.dumps(
            {"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "ok", "mode": "fixtures", "publication_id": _pid}))
        # same id but a different recorded status: not confirmed
        _make_archive_run("2026-11-27", "130510", "x", jid, "f1\n", matches="", window=W,
                          manifest={"publication_id": _pid, "tools": {"gdelt-fetch": "unfinished"}})
        check("959ad-9: matching id with a different recorded status is not landed", worker._gdelt_candidate_landed(jid) is None)
        # same status AND digest but another attempt's id: not confirmed
        _make_archive_run("2026-11-27", "130515", "x", jid, "f1\n", matches="", window=W,
                          manifest={"publication_id": "other-attempt", "tools": {"gdelt-fetch": "ok"}})
        check("959ad-9: another attempt's id with the same status and digest is not landed", worker._gdelt_candidate_landed(jid) is None)
        # a record id of None against a manifest with no id must not match by equality of absences
        _rn = json.loads(worker._gdelt_candidate_path(jid).read_text()); _rn["publication_id"] = None
        worker._gdelt_candidate_path(jid).write_text(json.dumps(_rn))
        _make_archive_run("2026-11-27", "130516", "x", jid, "f1\n", matches="", window=W,
                          manifest={"tools": {"gdelt-fetch": "ok"}})
        check("959ad-9: a record with a null id does not match a manifest with no id", worker._gdelt_candidate_landed(jid) is None)
        worker._gdelt_candidate_path(jid).write_text(json.dumps(dict(_rn, publication_id=_pid)))
        # no id in the record (legacy shape): not confirmed
        _rec = json.loads(worker._gdelt_candidate_path(jid).read_text()); _rec.pop("publication_id")
        worker._gdelt_candidate_path(jid).write_text(json.dumps(_rec))
        _make_archive_run("2026-11-27", "130520", "x", jid, "f1\n", matches="", window=W,
                          manifest={"publication_id": _pid, "tools": {"gdelt-fetch": "ok"}})
        check("959ad-9: a candidate record without a publication id is not landed", worker._gdelt_candidate_landed(jid) is None)
        _rec["publication_id"] = _pid
        worker._gdelt_candidate_path(jid).write_text(json.dumps(_rec))
        _l = worker._gdelt_candidate_landed(jid)
        check("959ad-9: matching id + status + digest confirms, returning the PICKED run's status",
              _l is not None and _l[0] == "ok" and len(_l[1]) == 40, str(_l))
        ran.clear(); marked.clear()
        r2 = worker._execute({"id": jid, "job": fix})
        check("959ac-13: the next attempt reconciles: no re-acquisition, job marked done with the archive tip",
              r2 is None and not ran and len(marked) == 1 and len(marked[0]) == 40 and not cand.exists(), str((r2, ran, marked)))
        # not landed: a different candidate digest runs normally
        jid2 = "ac-13b"
        worker._gdelt_candidate_path(jid2).parent.mkdir(parents=True, exist_ok=True)
        # 959ae-6: the candidate and the published manifest carry the SAME nonempty
        # publication id and status, so only the done.txt digest differs and the
        # remote digest is actually read.
        worker._gdelt_candidate_path(jid2).write_text(json.dumps({"done_sha256": "0" * 64, "status": "ok", "mode": "fixtures", "publication_id": "pid-13b"}))
        _make_archive_run("2026-11-27", "130600", "x", jid2, "f1\n", matches="", window=("20240501000000", "20240501000000"),
                          manifest={"publication_id": "pid-13b", "tools": {"gdelt-fetch": "ok"}})
        check("959ae-6: same id and status but a different digest is not landed", worker._gdelt_candidate_landed(jid2) is None)
        ran.clear(); marked.clear()
        worker._execute({"id": jid2, "job": fix})
        check("959ac-13: a candidate that does not match the archive is not reconciled (normal run)", ran == [1], str(ran))
        check("959ae-6: the older publication does not mark the job done", not marked, str(marked))
        worker._gdelt_candidate_clear(jid2)
        # no record: normal run
        ran.clear(); worker._execute({"id": "ac-13c", "job": fix})
        check("959ac-13: no retained candidate: normal run", ran == [1], str(ran))
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done = o_pub, o_run, o_md
        for j in (jid, "ac-13b", "ac-13c"):
            worker._intent_path(j).unlink(missing_ok=True); worker._gdelt_candidate_clear(j)

@_git_isolated
def test_959ag_staged_rows_need_completion_markers():
    """959ag-7 / 959ag-10: staged, published and counted rows are trimmed and
    reconciled against done.txt / macro_done.txt, on the master-failure and the
    timeout path; the local checkpoint files are left as they were."""
    _fixtures_env()
    _ensure_remote()
    # --- master-download failure path (live mode, network down) ---
    jid = "ag-mdf"
    cfg = {"config.json": {"aliases_sha256": worker._gdelt_input_digests()["config.json"][1],
                           "start": "20240501000000", "end": "20240501235959", "out": "/old/out"}}
    co = '{"file": "f1", "company": "OLD"}\n{"file": "f9", "company": "ORPHAN"}\n{"file": "f1", "company": "PARTIAL'
    ma = '{"file": "f1", "theme": "M1"}\n{"file": "f9", "theme": "MORPHAN"}\n'
    _make_archive_run("2026-11-27", "100000", "x", jid, "f1\n", matches=co, macro=ma, config=cfg, mode="live",
                      extra_state={"macro_done.txt": "f1\n"}, window=("20240501000000", "20240501235959"))
    def boom(req, timeout=300):
        raise OSError("network down")
    o_url = worker.urlopen
    worker.urlopen = boom
    try:
        wd = worker.OUT / "t959ag-mdf"
        wd.mkdir(parents=True, exist_ok=True)
        res = worker.run_gdelt_fetch({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}, wd)
    finally:
        worker.urlopen = o_url
    check("959ag-7: master failure keeps its status", res == {"gdelt-fetch": "master-download-failed"}, str(res))
    pub = (wd / "gdelt" / "matches.jsonl").read_text()
    pubm = (wd / "gdelt" / "macro_matches.jsonl").read_text()
    rep = json.loads((wd / "gdelt" / "gdelt_fetch.json").read_text())
    check("959ag-10: master path publishes only rows with a completion marker (company)",
          pub == '{"file": "f1", "company": "OLD"}\n', repr(pub))
    check("959ag-10: master path publishes only rows with a completion marker (macro)",
          pubm == '{"file": "f1", "theme": "M1"}\n', repr(pubm))
    check("959ag-7: gdelt_fetch.json reports the staged counts (1 and 1), not the raw local lines (2 and 2)",
          rep["matches"] == 1 and rep["macro_matches"] == 1, str(rep))
    check("959ag-10: the local checkpoint files are left unchanged on the master path",
          (wd / "gdelt-out" / "matches.jsonl").read_text() == co.rsplit("\n", 1)[0] + "\n" and (wd / "gdelt-out" / "macro_matches.jsonl").read_text() == ma,
          repr((wd / "gdelt-out" / "matches.jsonl").read_text()))
    # --- timeout path ---
    _dg = worker._gdelt_input_digests()
    base = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    rows = '{"file": "f1", "company": "A"}\n{"file": "f2", "company": "NOMARK"}\n{"file": "f1", "company": "B"}\n'
    def runner(cmd):
        out = Path(_tok(cmd, "--out")); st = Path(_tok(cmd, "--state"))
        (out / "matches.jsonl").write_text(rows)
        (st / "done.txt").write_text("f1\n")
        (st / "config.json").write_text(json.dumps({
            _dg["config.json"][0]: _dg["config.json"][1], "start": "20240501000000", "end": "20240501000000", "out": str(out)}))
        raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
    wd2 = worker.OUT / "t959ag-to"
    res2, _ = _run_capture({"id": "ag-to", "job": base}, wd2, runner)
    check("959ag-10: the timeout path still classifies as a timeout", res2 == {"gdelt-fetch": "timeout"}, str(res2))
    check("959ag-10: timeout path publishes only rows with a completion marker",
          (wd2 / "gdelt" / "matches.jsonl").read_text() == '{"file": "f1", "company": "A"}\n{"file": "f1", "company": "B"}\n')
    check("959ag-10: timeout path counts the reconciled rows (2), not the raw 3",
          json.loads((wd2 / "gdelt-state-summary.json").read_text() if (wd2 / "gdelt-state-summary.json").exists()
                     else (wd2 / "gdelt" / "gdelt-state-summary.json").read_text())["matches"] == 2)
    check("959ag-10: the local checkpoint file keeps the unmarked row for the filter's own recovery",
          (wd2 / "gdelt-out" / "matches.jsonl").read_text() == rows)
    # --- the reconcile rule itself: unparseable lines and non-string identities are kept ---
    import tempfile as _tf
    with _tf.TemporaryDirectory() as _d:
        s = Path(_d) / "m.jsonl"
        # 959an-3/5: valid-UTF-8 junk ("not json") is the kept control; staging no longer
        # promises to keep a non-UTF-8 line (it is rejected before publication instead)
        s.write_bytes(b'{"file": "a"}\n{"file": "z"}\nnot json\n{"file": ["x"]}\n')
        n = worker._gdelt_reconcile_staged(s, {"a"})
        check("959ag-10: only string identities outside the done set are dropped",
              n == 1 and s.read_bytes() == b'{"file": "a"}\nnot json\n{"file": ["x"]}\n', repr(s.read_bytes()))
    check("959df R244-08 (was 959ag-10): a missing done file is unknown (None, never reconciled), not an empty set",
          worker._gdelt_done_names(worker.OUT / "nonexistent-dir", "done.txt") is None)


class _Crash(BaseException):
    pass


@_git_isolated
def test_959ag_publication_recovery_and_restore_point():
    """959ag-8: the candidate is recorded before the push and admission
    reconciles it while its intent is present; 959ag-9: the restore point is
    the most progressed run of the job, ties to the latest."""
    _fixtures_env()
    _ensure_remote()
    arch = worker.ROOT / "archive-push"
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # ---- ag-9: a stale attempt published later does not become the restore point ----
    _make_archive_run("2026-11-27", "100000", "x", "ag9-pick", "f1\nf2\nf3\n")
    _make_archive_run("2026-11-27", "110000", "x", "ag9-pick", "f1\n")      # stale, lands last
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    p1 = worker._gdelt_pick_published(arch, "ag9-pick", "fixtures")
    check("959ag-9: the most progressed run is the restore point over a later, lower-progress one",
          p1 is not None and "__x__ag9-pick" in p1[0] and "100000" in p1[0], str(p1 and p1[0]))
    _make_archive_run("2026-11-27", "120000", "x", "ag9-pick", "f1\nf2\nf3\n")   # same progress, newest
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    p2 = worker._gdelt_pick_published(arch, "ag9-pick", "fixtures")
    check("959ag-9: equal progress goes to the latest published run", p2 is not None and "120000" in p2[0], str(p2 and p2[0]))
    _make_archive_run("2026-11-27", "100000", "x", "ag9-single", "f1\n")
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    p3 = worker._gdelt_pick_published(arch, "ag9-single", "fixtures")
    check("959ag-9: a single run is still picked", p3 is not None and "ag9-single" in p3[0])
    # ---- ag-8 ----
    o_pub, o_run, o_md = worker.publish, worker.run_gdelt_fetch, worker._mark_done
    def run_stub(job, wd):
        (Path(wd) / "gdelt-state").mkdir(parents=True, exist_ok=True)
        (Path(wd) / "gdelt-state" / "done.txt").write_text("f1\n")
        (Path(wd) / "gdelt").mkdir(parents=True, exist_ok=True)
        return {"gdelt-fetch": "ok"}
    marked = []
    def mark_stub(job, sha, extra=None, attempt=None, recover=False):
        marked.append((job["id"], sha))
        return True
    seen_rec = []
    def crash_after_push(job, wd, m):
        seen_rec.append(worker._gdelt_candidate_path(job["id"]).exists())
        o_pub(job, wd, m)                 # the archive accepts the push
        raise _Crash()                    # the worker stops before publish() returns
    worker.run_gdelt_fetch = run_stub
    worker._mark_done = mark_stub
    worker.publish = crash_after_push
    jid = "ag8-landed"
    try:
        try:
            worker._execute({"id": jid, "job": fix})
        except _Crash:
            pass
        check("959ag-8: the candidate was recorded BEFORE the push", seen_rec == [True], str(seen_rec))
        check("959ag-8: after the crash the intent and the candidate survive",
              worker._intent_path(jid).exists() and worker._gdelt_candidate_path(jid).exists())
        ran = []
        worker.run_gdelt_fetch = lambda job, wd: ran.append(1) or {"gdelt-fetch": "ok"}
        worker.publish = lambda job, wd, m: ran.append("pub") or None
        _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
        tip = _git("rev-parse", "origin/archive", cwd=arch).strip()
        worker._done_or_pending(jid)
        check("959ag-8: admission finalises the landed run (marked done with the remote tip) without re-running",
              marked == [(jid, tip)] and not ran, str((marked, ran)))
        check("959ag-8: the candidate is cleared once reconciled", not worker._gdelt_candidate_path(jid).exists())
        # 959al-12: a landed candidate for a job that already holds a PENDING completion
        # receipt is not reconciled at admission (no second _mark_done over the receipt).
        jid12 = "al12-receipt"
        worker.run_gdelt_fetch = run_stub
        worker.publish = crash_after_push
        try:
            worker._execute({"id": jid12, "job": fix})
        except _Crash:
            pass
        rdir = worker._completion_dirs()[0]
        rdir.mkdir(parents=True, exist_ok=True)
        rcp = rdir / (jid12 + ".json")
        rcp.write_text('{"pending": "receipt"}')
        marked.clear()
        worker.publish = lambda job, wd, m: None
        try:
            r_pend = worker._done_or_pending(jid12)
            check("959ao-5: a pending completion receipt blocks admission (_done_or_pending is True)", r_pend is True, str(r_pend))
            check("959al-12: a pending receipt keeps admission from reconciling or re-marking (no _mark_done)",
                  marked == [] and rcp.read_text() == '{"pending": "receipt"}'
                  and worker._gdelt_candidate_path(jid12).exists() and worker._intent_path(jid12).exists(),
                  str((marked, rcp.read_text())))
            rcp.unlink()
            worker._done_or_pending(jid12)
            check("959al-12: without the receipt the same admission reconciles the landed run as before",
                  len(marked) == 1 and marked[0][0] == jid12, str(marked))
        finally:
            rcp.unlink(missing_ok=True)
            worker._gdelt_candidate_clear(jid12)
            worker._intent_path(jid12).unlink(missing_ok=True)
        marked.clear()
        # 959al-11: the claim-handoff obligation is on disk BEFORE the intent is removed,
        # on the absent and the landed-incomplete paths (simulate a stop right after).
        class _StopHere(Exception):
            pass
        o_probe, o_hand = worker._gdelt_candidate_probe, worker._gdelt_hand_off_claim
        incomplete_status = sorted(worker.GDELT_INCOMPLETE)[0]
        for label, probe in (("absent", ("absent",)),
                             ("landed incomplete", ("landed", incomplete_status, "tipsha", 1, "pid-stub"))):
            j11 = "al11-" + label.split()[0]
            worker._intent_path(j11).parent.mkdir(parents=True, exist_ok=True)
            worker._write_receipt(worker._intent_path(j11), json.dumps({"job": fix, "started": "x"}))
            c11 = worker._gdelt_candidate_path(j11); c11.parent.mkdir(parents=True, exist_ok=True)
            c11.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "ok",
                                       "mode": "fixtures", "publication_id": "pid-11",
                                       "intent": worker._gdelt_intent_identity(j11), "claim_attempt": "att-11"}))
            stub_args = []
            def _stop(jid_, att_, _a=stub_args):
                _a.append((jid_, att_))
                raise _StopHere()
            worker._gdelt_candidate_probe = lambda jid_, _p=probe: _p
            worker._gdelt_hand_off_claim = _stop
            stopped = False
            try:
                try:
                    worker._gdelt_reconcile_at_admission(j11)
                except _StopHere:
                    stopped = True
            finally:
                worker._gdelt_candidate_probe, worker._gdelt_hand_off_claim = o_probe, o_hand
            # 959ao-6: both cases must REACH the simulated stop (the claim handoff), with the job id and att-11
            check("959ao-6 (%s): reconciliation reached the claim handoff stop with the job id and att-11" % label,
                  stopped and stub_args == [(j11, "att-11")], str((stopped, stub_args)))
            mk = worker._gdelt_cleanup_marker(j11)
            mrec = json.loads(mk.read_text()) if mk.exists() else None
            check("959al-11 (%s): after a stop with the intent gone, the claim-handoff obligation is durable" % label,
                  not worker._intent_path(j11).exists() and mrec == {"claim_pending": True, "claim_attempt": "att-11"}, str(mrec))
            mk.unlink(missing_ok=True); c11.unlink(missing_ok=True)
        # 959al-10: a gdelt-fetch intent whose command no longer parses (no --end) and whose
        # published report was the terminal bad-job one is reconciled after a restart.
        badjob = "gdelt-fetch --start 20240501000000 --mode fixtures"
        j10 = "al10-badjob"
        check("959al-10: the fixture job text really fails the gdelt-fetch parse", worker.parse_gdelt_fetch_job(badjob) is None)
        worker._intent_path(j10).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._intent_path(j10), json.dumps({"job": badjob, "started": "x"}))
        c10 = worker._gdelt_candidate_path(j10); c10.parent.mkdir(parents=True, exist_ok=True)
        c10.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b""), "status": "bad-job",
                                   "mode": None, "publication_id": "pid-10",
                                   "intent": worker._gdelt_intent_identity(j10), "claim_attempt": None}))
        marked.clear()
        worker._gdelt_candidate_probe = lambda jid_: ("landed", "bad-job", "tip10", 0, "pid-stub")
        try:
            r10 = worker._gdelt_reconcile_at_admission(j10)
        finally:
            worker._gdelt_candidate_probe = o_probe
        check("959al-10: a published bad-job report is marked done at admission (terminal evidence)",
              r10 is not None and marked == [(j10, "tip10")] and not c10.exists(), str((r10, marked)))
        worker._intent_path(j10).unlink(missing_ok=True); c10.unlink(missing_ok=True)
        marked.clear()
        # unknown remote: everything retained, nothing marked done
        jid2 = "ag8-unknown"
        worker._intent_path(jid2).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._intent_path(jid2), json.dumps({"job": fix, "started": "x"}))
        cp = worker._gdelt_candidate_path(jid2); cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "ok",
                                  "mode": "fixtures", "publication_id": "pid-unknown",
                                  "intent": worker._gdelt_intent_identity(jid2)}))   # 959ai-15: bound to the intent
        o_sh = worker.sh
        def failing_sh(cmd, *a, **k):
            if "fetch origin" in cmd:
                return _Res(1, "", "network down")
            return o_sh(cmd, *a, **k)
        worker.sh = failing_sh
        marked.clear()
        try:
            b2 = worker._done_or_pending(jid2)
        finally:
            worker.sh = o_sh
        check("959ag-8: an unreadable remote keeps the intent held and the job blocked, not done",
              b2 is True and not marked and worker._intent_path(jid2).exists() and cp.exists(), str((b2, marked)))
        # verified absent: the candidate is dropped and the intent released so a retry can republish
        b3 = worker._done_or_pending(jid2)
        check("959ag-8: a remote that was read and does not hold the candidate releases the intent for a retry",
              b3 is False and not worker._intent_path(jid2).exists() and not cp.exists() and not marked, str((b3, marked)))
        # an in-flight attempt in this process is never reconciled under its own feet
        jid3 = "ag8-inflight"
        worker._write_receipt(worker._intent_path(jid3), json.dumps({"job": fix, "started": "x"}))
        cp3 = worker._gdelt_candidate_path(jid3)
        # 959al-4: the candidate carries the REAL intent digest, so only the in-flight guard
        # (not the missing-identity check) can leave it alone.
        cp3.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "ok",
                                   "mode": "fixtures", "publication_id": "pid-live",
                                   "intent": worker._gdelt_intent_identity(jid3)}))
        worker._GDELT_INFLIGHT.add(jid3)
        try:
            b4 = worker._done_or_pending(jid3)
        finally:
            worker._GDELT_INFLIGHT.discard(jid3)
        check("959ag-8: a live attempt's candidate is left alone", b4 is True and cp3.exists() and worker._intent_path(jid3).exists())
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done = o_pub, o_run, o_md
        for j in ("ag8-landed", "ag8-unknown", "ag8-inflight"):
            worker._gdelt_candidate_clear(j)
            worker._intent_path(j).unlink(missing_ok=True)


@_git_isolated
def test_959ai_worker_findings():
    """959ai: marker parsing, master fragment, fixture master dir, state summary,
    durable candidate retain, probe unknown vs absent, attempt-bound candidate,
    completion before candidate clear, claim handoff."""
    _fixtures_env()
    _ensure_remote()
    arch = worker.ROOT / "archive-push"
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # ---- ai-7: staged-row reconcile and counts use the same LF-terminated parser ----
    sd = Path(_test_tmp.mkdtemp())
    (sd / "done.txt").write_bytes(b"A\nB")
    check("959ai-7: an unterminated final marker does not authorise staged rows",
          worker._gdelt_done_names(sd, "done.txt") == {"A"} and worker._gdelt_count_markers(sd / "done.txt") == 1)
    (sd / "done.txt").write_bytes(b"A\nB\n")
    check("959ai-7: terminated markers are all counted and authorised",
          worker._gdelt_done_names(sd, "done.txt") == {"A", "B"} and worker._gdelt_count_markers(sd / "done.txt") == 2)
    check("959ai-7: names and counts agree on a ledger with no terminated line",
          worker._gdelt_terminated_markers(b"A") == [] and worker._gdelt_terminated_markers(b"") == [])
    # ---- ai-8: restore ranking counts terminated markers only ----
    ra = _make_archive_run("2026-11-26", "100000", "x", "ai8", "A\nB\n")
    rb = _make_archive_run("2026-11-27", "100000", "x", "ai8", "A\nC")
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    check("959ai-8: a stale unterminated ledger 'A\nC' counts 1, the older 'A\nB\n' counts 2",
          worker._gdelt_run_progress(arch, _rel(ra)) == 2 and worker._gdelt_run_progress(arch, _rel(rb)) == 1,
          str((worker._gdelt_run_progress(arch, _rel(ra)), worker._gdelt_run_progress(arch, _rel(rb)))))
    pk = worker._gdelt_pick_published(arch, "ai8", "fixtures")
    check("959ai-8: the older, more progressed run is the restore point (B is not lost)", pk is not None and pk[0] == _rel(ra), str(pk))
    # ---- ai-10: a fragment repeating the archive basename on an in-window URL ----
    H = "http://" + worker.GDELT_ALLOWED_HOST + "/gdeltv2/"
    lst = Path(_test_tmp.mkdtemp()) / "m.txt"
    wn = ("20240501000000", "20240501235959")
    base = "20240501000000.gkg.csv.zip"
    lst.write_text("1 aa %s%s#%s\n" % (H, base, base))
    try:
        worker._validate_master_file(lst, "english", stream="english", window=wn); e10 = None
    except ValueError as e:
        e10 = str(e)
    check("959ai-10: a fragment that repeats the basename on an in-window GKG URL is refused", e10 is not None and "fragment" in e10, str(e10))
    lst.write_text("1 aa %s%s\n" % (H, base))
    try:
        n10 = worker._validate_master_file(lst, "english", stream="english", window=wn); e10b = None
    except ValueError as e:
        n10, e10b = None, str(e)
    check("959ai-10: the same URL without the fragment stays accepted", e10b is None and n10 == 1, str((n10, e10b)))
    # ---- ai-12: fixtures mode with no master directory configured ----
    prev = os.environ.pop("GDELT_FIXTURE_MASTER_DIR", None)
    try:
        for val in (None, ""):
            if val is not None:
                os.environ["GDELT_FIXTURE_MASTER_DIR"] = val
            res, seen = _run_capture({"id": "ai12", "job": fix}, worker.OUT / ("t959ai-12-%s" % (val is None)), lambda c: _Res())
            check("959ai-12: fixtures with the master dir %s returns fixture-master-missing before any launch" % ("unset" if val is None else "empty"),
                  res == {"gdelt-fetch": "fixture-master-missing"} and "cmd" not in seen, str((res, seen.get("cmd"))))
    finally:
        if prev is None:
            os.environ.pop("GDELT_FIXTURE_MASTER_DIR", None)
        else:
            os.environ["GDELT_FIXTURE_MASTER_DIR"] = prev
    _fixtures_env()
    # ---- ai-11: the master-download-failed branch does not leave a stale state summary ----
    def boom(*a, **k):
        raise OSError("network down")
    o_url = worker.urlopen
    worker.urlopen = boom
    try:
        wd = worker.OUT / "t959ai-11"
        (wd / "gdelt").mkdir(parents=True, exist_ok=True)
        (wd / "gdelt" / "gdelt-state-summary.json").write_text('{"stale": 1}')
        res = worker.run_gdelt_fetch({"id": "ai11", "job": "gdelt-fetch --start 20240501000000 --end 20240501235959"}, wd)
    finally:
        worker.urlopen = o_url
    check("959ai-11: master-download-failed removes a previous attempt's state summary",
          res == {"gdelt-fetch": "master-download-failed"} and not (wd / "gdelt" / "gdelt-state-summary.json").exists(), str(res))
    # ---- candidate fixtures ----
    def intent(jid):
        worker._intent_path(jid).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._intent_path(jid), json.dumps({"job": fix, "started": "x"}))
    def cand(jid, **kw):
        rec = {"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "ok", "mode": "fixtures",
               "publication_id": "pid-" + jid}
        rec.update(kw)
        worker._gdelt_candidate_path(jid).parent.mkdir(parents=True, exist_ok=True)
        worker._gdelt_candidate_path(jid).write_text(json.dumps(rec))
    # ---- ai-13: a failed pre-push retain does not push ----
    o_pub, o_run, o_md, o_wr = worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._write_receipt
    pushed = []
    def run_stub(job, wd):
        st = Path(wd) / "gdelt-state"; st.mkdir(parents=True, exist_ok=True)
        (st / "done.txt").write_text("f1\n")
        return {"gdelt-fetch": "ok"}
    def failing_receipt(path, text):
        if str(path) == str(worker._gdelt_candidate_path("ai13")):   # 959al-5: only the candidate write faults
            raise OSError("disk full")
        return o_wr(path, text)
    worker.publish = lambda job, wd, m: pushed.append(1) or "deadbeef"
    worker.run_gdelt_fetch = run_stub
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: True
    worker._write_receipt = failing_receipt
    try:
        r13 = worker._execute({"id": "ai13", "job": fix})
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._write_receipt = o_pub, o_run, o_md, o_wr
    check("959ai-13: when the candidate cannot be retained nothing is pushed", pushed == [], str(pushed))
    check("959ai-13: the pre-publication failure takes the retry path (incomplete, intent released)",
          r13 == "incomplete" and not worker._intent_path("ai13").exists(), str(r13))
    # ---- al-9: no readable intent identity -> the candidate is not retained (caller must not push) ----
    worker._intent_path("al9").unlink(missing_ok=True)
    worker._gdelt_candidate_clear("al9")
    r_al9 = worker._gdelt_candidate_retain("al9", Path(_test_tmp.mkdtemp()), "ok", "fixtures", "p1")
    check("959al-9: retain returns False and writes no record when the intent cannot be read",
          r_al9 is False and not worker._gdelt_candidate_path("al9").exists(), str(r_al9))
    # 959ao-7: an intent that EXISTS but cannot be read (read error on that exact file) must
    # leave the intent in place and write no candidate, not only the "no file" case above.
    intent("al9c")
    _ip9 = worker._intent_path("al9c")
    _real_rb = Path.read_bytes
    def _rb_fail(self, *a, **k):
        if str(self) == str(_ip9):
            raise OSError("EIO reading the intent")
        return _real_rb(self, *a, **k)
    Path.read_bytes = _rb_fail
    try:
        r_al9c = worker._gdelt_candidate_retain("al9c", Path(_test_tmp.mkdtemp()), "ok", "fixtures", "p1")
    finally:
        Path.read_bytes = _real_rb
    check("959ao-7: an existing but unreadable intent stays in place and no candidate is written",
          r_al9c is False and _ip9.exists() and not worker._gdelt_candidate_path("al9c").exists(), str(r_al9c))
    intent("al9b")
    check("959al-9: with a readable intent the retain still succeeds",
          worker._gdelt_candidate_retain("al9b", Path(_test_tmp.mkdtemp()), "ok", "fixtures", "p1") is True)
    check("959ai-13: a durable retain succeeds and records the producing attempt's intent",
          (lambda jid: (intent(jid), worker._gdelt_candidate_retain(jid, Path(_test_tmp.mkdtemp()), "ok", "fixtures", "p1"),
                        json.loads(worker._gdelt_candidate_path(jid).read_text()).get("intent") == worker._gdelt_intent_identity(jid))[2])("ai13b"))
    # ---- ak-6 / ai-16 M3: the DIRECT publish path keeps the candidate until completion is durable ----
    o_pub, o_run, o_md, o_rp = worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._receipt_paths
    # 959ao-8: every stub is restored even when a check in the block raises
    try:
        worker.publish = lambda job, wd, m: "deadbeef"
        worker.run_gdelt_fetch = run_stub
        worker._receipt_paths = lambda jid: []
        marks = []
        worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: marks.append(sha) or False   # no durable completion
        try:
            r16m = worker._execute({"id": "ai16m", "job": fix})
            kept_m = worker._gdelt_candidate_path("ai16m").exists()
        finally:
            worker._mark_done = o_md
        check("959ak-b ak-6: with no durable completion the direct-publish candidate is retained (_mark_done was tried)",
              kept_m and len(marks) == 1, str((r16m, kept_m, marks)))
        # 959an-4: the candidate must EXIST when the publisher and _mark_done run (it is the
        # only reconcile record until completion is durable), and be gone only after
        # _mark_done has returned True: this fails if dispatch never creates a candidate or
        # never calls _mark_done.
        seen_n = {"pub": None, "done": None, "marks": 0}
        cpath_n = worker._gdelt_candidate_path("ai16n")
        def pub_n(job, wd, m):
            seen_n["pub"] = cpath_n.exists()
            return "deadbeef"
        def done_n(job, sha, extra=None):
            seen_n["done"] = cpath_n.exists()
            seen_n["marks"] += 1
            return True
        worker.publish, worker._mark_done = pub_n, done_n
        try:
            r16n = worker._execute({"id": "ai16n", "job": fix})
            kept_n = cpath_n.exists()
        finally:
            worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._receipt_paths = o_pub, o_run, o_md, o_rp
        check("959ak-b ak-6: after a durable completion the direct-publish candidate is cleared", not kept_n, str((r16n, kept_n)))
        check("959an-4: the publisher and _mark_done both saw the candidate before completion was durable",
              seen_n["pub"] is True and seen_n["done"] is True and seen_n["marks"] == 1, str(seen_n))
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._receipt_paths = o_pub, o_run, o_md, o_rp
    # ---- ai-14: unreadable manifest is unknown, not absent ----
    _make_archive_run("2026-11-27", "100000", "x", "ai14", "f1\n", manifest={"publication_id": "other", "tools": {"gdelt-fetch": "ok"}})
    cand("ai14")
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    check("959ai-14: every listed manifest readable and none matching is verified absent",
          worker._gdelt_candidate_probe("ai14") == ("absent",), str(worker._gdelt_candidate_probe("ai14")))
    o_git = worker._git_out
    def bad_manifest(a, *args):
        if args and args[0] == "show" and args[1].endswith("manifest.json"):
            raise RuntimeError("unreadable")
        return o_git(a, *args)
    worker._git_out = bad_manifest
    try:
        pr = worker._gdelt_candidate_probe("ai14")
    finally:
        worker._git_out = o_git
    check("959ai-14: a listed manifest that cannot be read and no other run confirming the candidate is unknown",
          pr == ("unknown",), str(pr))
    # ---- ai-15: a candidate bound to another attempt's intent never releases this intent ----
    intent("ai15")
    cand("ai15", intent="not-this-intent", claim_attempt="old")
    r15 = worker._gdelt_reconcile_at_admission("ai15")
    check("959ai-15: a leftover candidate of an earlier attempt leaves the later intent alone",
          r15 is None and worker._intent_path("ai15").exists() and worker._gdelt_candidate_path("ai15").exists(), str(r15))
    cand("ai15")   # legacy record with no identity
    check("959ai-15: a candidate with no recorded intent identity is not reconciled either",
          worker._gdelt_reconcile_at_admission("ai15") is None and worker._intent_path("ai15").exists())
    # ---- ai-16 / ai-17: absent branch hands off the producing claim, clears last ----
    intent("ai17")
    cand("ai17", intent=worker._gdelt_intent_identity("ai17"), claim_attempt="att-1", publication_id="pid-none")
    o_rc = worker._release_claim
    calls = []
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: calls.append((jid, expect_attempt)) or True
    try:
        r17 = worker._gdelt_reconcile_at_admission("ai17")
    finally:
        worker._release_claim = o_rc
    check("959ai-17: an absent candidate releases the intent and the PRODUCING attempt's claim only",
          r17 == ("absent",) and calls == [("ai17", "att-1")] and not worker._intent_path("ai17").exists()
          and not worker._gdelt_candidate_path("ai17").exists(), str((r17, calls)))
    # ---- 959ap-5: a failing claim-cleanup marker write must not inflate the stall count ----
    worker._gdelt_progress_clear("ap5")
    intent("ap5")
    cand("ap5", intent=worker._gdelt_intent_identity("ap5"), claim_attempt="att-5", publication_id="pid-ap5-a")
    o_pc = worker._gdelt_persist_claim_obligation
    worker._gdelt_persist_claim_obligation = lambda jid, att: False
    try:
        ra1 = worker._gdelt_reconcile_at_admission("ap5")
        ra2 = worker._gdelt_reconcile_at_admission("ap5")
        st_same = (worker._gdelt_progress_read("ap5") or {}).get("stalls")
        # a DISTINCT failed attempt (new publication id) still counts
        cand("ap5", intent=worker._gdelt_intent_identity("ap5"), claim_attempt="att-5", publication_id="pid-ap5-b")
        worker._gdelt_reconcile_at_admission("ap5")
        st_distinct = (worker._gdelt_progress_read("ap5") or {}).get("stalls")
    finally:
        worker._gdelt_persist_claim_obligation = o_pc
    check("959ap-5: the same absent attempt, two admissions with the marker write failing, counts ONE stall",
          ra1 == ("unknown",) and ra2 == ("unknown",) and st_same == 1, str((ra1, ra2, st_same)))
    check("959ap-5: a distinct failed attempt still adds a stall", st_distinct == 2, str(st_distinct))
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: True
    try:
        ra3 = worker._gdelt_reconcile_at_admission("ap5")
    finally:
        worker._release_claim = o_rc
    check("959ap-5: once cleanup succeeds the count is unchanged (2)",
          ra3 == ("absent",) and (worker._gdelt_progress_read("ap5") or {}).get("stalls") == 2, str((ra3, worker._gdelt_progress_read("ap5"))))
    worker._gdelt_progress_clear("ap5")
    # landed final status: the candidate stays until a durable completion receipt exists
    run = _make_archive_run("2026-11-28", "100000", "x", "ai16", "f1\n", manifest={"publication_id": "pid-ai16", "tools": {"gdelt-fetch": "ok"}})
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    intent("ai16")
    cand("ai16", intent=worker._gdelt_intent_identity("ai16"))
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: False
    o_rp = worker._receipt_paths
    worker._receipt_paths = lambda jid: []
    try:
        r16 = worker._gdelt_reconcile_at_admission("ai16")
        kept = worker._gdelt_candidate_path("ai16").exists()
    finally:
        worker._mark_done = o_md
        worker._receipt_paths = o_rp
    check("959ai-16: with no durable completion the landed candidate is retained and the job is not treated as done",
          r16 == ("unknown",) and kept, str((r16, kept)))
    marked = []
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: marked.append(sha) or True
    try:
        r16b = worker._gdelt_reconcile_at_admission("ai16")
    finally:
        worker._mark_done = o_md
    check("959ai-16: after a successful completion the candidate is cleared",
          r16b is not None and r16b[0] == "landed" and len(marked) == 1 and not worker._gdelt_candidate_path("ai16").exists(), str((r16b, marked)))

    # ---- aj-7: listed-but-unreadable marker file is NOT scored zero; verified-missing is ----
    o_go = worker._git_out
    def show_fail(a, *args):
        if args and args[0] == "show" and args[1].endswith("/gdelt-state/done.txt"):
            raise RuntimeError("git show failed")
        return o_go(a, *args)
    worker._git_out = show_fail
    try:
        try:
            worker._gdelt_run_progress(arch, _rel(ra)); raised7 = False
        except RuntimeError:
            raised7 = True
        try:
            pk7 = worker._gdelt_pick_published(arch, "ai8", "fixtures"); pick_raised = False
        except RuntimeError:
            pick_raised = True
    finally:
        worker._git_out = o_go
    check("959aj-7: a listed done.txt that git show cannot read propagates (no zero score)", raised7 and pick_raised, str((raised7, pick_raised)))
    def show_missing(a, *args):
        if args and args[0] == "show" and args[1].endswith("/gdelt-state/macro_done.txt"):
            raise RuntimeError("missing")
        return o_go(a, *args)
    worker._git_out = show_missing
    try:
        n7 = worker._gdelt_run_progress(arch, _rel(ra))
    finally:
        worker._git_out = o_go
    check("959aj-7: a verified-missing macro_done.txt scores zero and the run still counts its done.txt", n7 == 2, str(n7))
    # ---- aj-9: the candidate is still there when the intent release runs (cleared last) ----
    intent("aj9")
    cand("aj9", intent=worker._gdelt_intent_identity("aj9"), claim_attempt="att-9", publication_id="pid-none")
    o_ri, o_rc9, seen9 = worker._gdelt_release_intent, worker._release_claim, []
    def rel9(jid, *a, **k):
        seen9.append(worker._gdelt_candidate_path(jid).exists())
        return o_ri(jid, *a, **k)
    worker._gdelt_release_intent = rel9
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: True
    try:
        r9 = worker._gdelt_reconcile_at_admission("aj9")
    finally:
        worker._gdelt_release_intent = o_ri; worker._release_claim = o_rc9
    check("959aj-9: on the absent branch the candidate exists while the intent is released, and is cleared after",
          r9 == ("absent",) and seen9 == [True] and not worker._gdelt_candidate_path("aj9").exists(), str((r9, seen9)))
    # ---- aj-8: quarantine uses the captured identity when the intent cannot be read ----
    jq8 = "aj8"; intent(jq8)
    cap = worker._gdelt_intent_identity(jq8)
    wq = Path(_test_tmp.mkdtemp()); (wq / "gdelt-state").mkdir(); (wq / "gdelt-out").mkdir()
    o_ii = worker._gdelt_intent_identity
    worker._gdelt_intent_identity = lambda j: None
    try:
        okq = worker._gdelt_quarantine_checkpoint(jq8, wq, cap)
        okq_none = worker._gdelt_quarantine_checkpoint(jq8, wq)
    finally:
        worker._gdelt_intent_identity = o_ii
    rec8 = worker.JOB_STATE / "gdelt-quarantine" / (jq8 + ".pending.json")
    check("959aj-8: with the captured identity an unreadable intent still quarantines and writes the pending record",
          okq is True and rec8.exists() and json.loads(rec8.read_text()).get("intent") == cap
          and not (wq / "gdelt-state").exists(), str((okq, rec8.exists())))
    check("959aj-8: without a captured identity an unreadable intent holds (old behaviour)", okq_none is False)
    jm = "aj8m"; intent(jm)
    wm = Path(_test_tmp.mkdtemp()); (wm / "gdelt-state").mkdir(); (wm / "gdelt-out").mkdir()
    okm = worker._gdelt_quarantine_checkpoint(jm, wm, "some-other-identity")
    check("959aj-8: a readable intent that differs from the captured identity moves nothing",
          okm is False and (wm / "gdelt-state").exists() and (wm / "gdelt-out").exists(), str(okm))


@_git_isolated
def test_959ak_job_runs_skip_history_scan():
    _fixtures_env()
    _ensure_remote()
    arch = worker.ROOT / "archive-push"
    r1 = _make_archive_run("2026-11-26", "100000", "x", "ak10-one", "A\n")
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    o_go, seen = worker._git_out, []
    def spy(a, *args):
        seen.append(args[0])
        return o_go(a, *args)
    worker._git_out = spy
    try:
        runs0 = worker._gdelt_job_runs(arch, "ak10-none")
        n0 = seen.count("log")
        runs1 = worker._gdelt_job_runs(arch, "ak10-one")
        n1 = seen.count("log")
    finally:
        worker._git_out = o_go
    check("959ak-10: no run and one run read no history", runs0 == [] and runs1 == [_rel(r1)] and n0 == 0 and n1 == 0, str((runs0, runs1, n0, n1)))
    _make_archive_run("2026-11-27", "100000", "x", "ak10-one", "A\nB\n")
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    seen.clear(); worker._git_out = spy
    try:
        runs2 = worker._gdelt_job_runs(arch, "ak10-one")
    finally:
        worker._git_out = o_go
    check("959ak-10: two runs still read the publication order", len(runs2) == 2 and seen.count("log") == 1, str((runs2, seen)))
    def log_fail(a, *args):
        if args[0] == "log":
            raise RuntimeError("log failed")
        return o_go(a, *args)
    worker._git_out = log_fail
    try:
        try:
            worker._gdelt_job_runs(arch, "ak10-one"); raised = False
        except RuntimeError:
            raised = True
    finally:
        worker._git_out = o_go
    check("959ak-10: with two runs a failed history read still propagates", raised)


@_git_isolated
def test_959akb_worker_findings():
    import subprocess as _sp2
    _fixtures_env()
    _ensure_remote()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # ---- ak-3: restore stages and parked dirs are excluded DURING the publish copy ----
    wd = Path(_test_tmp.mkdtemp()) / "res"
    (wd / "gdelt").mkdir(parents=True)
    (wd / "gdelt" / "gdelt_fetch.json").write_text(json.dumps({"mode": "fixtures"}))
    (wd / "keep.txt").write_text("kept\n")
    for nm in (".gdelt-restore-abc123", ".gdelt-restore-unsafe-job-1"):
        (wd / nm / "prev-state").mkdir(parents=True)
        (wd / nm / "prev-state" / "done.txt").write_text("BACKUP\n")
    o_strip, calls = worker._strip_restore_stages, []
    worker._strip_restore_stages = lambda dest: calls.append(dest) or 0    # the after-copy strip is disabled
    try:
        sha = worker.publish({"id": "akb3", "job": fix}, wd, {"job": fix})
    finally:
        worker._strip_restore_stages = o_strip
    arch = worker.ROOT / "archive-push"
    tree = _git("ls-tree", "-r", "--name-only", "HEAD", cwd=arch).splitlines()
    mine = [x for x in tree if "__akb3" in x]
    check("959ak-b ak-3: the published run carries no restore stage or parked dir even without the after-copy strip",
          bool(sha) and any(x.endswith("/keep.txt") for x in mine) and not any(".gdelt-restore-" in x for x in mine), str(mine))
    check("959ak-b ak-3: the backups stay in the source workdir for recovery",
          (wd / ".gdelt-restore-abc123" / "prev-state" / "done.txt").read_text() == "BACKUP\n"
          and (wd / ".gdelt-restore-unsafe-job-1").is_dir())
    # ---- ak-5: absence progress counts LF-terminated lines only, in both files ----
    sd = Path(_test_tmp.mkdtemp())
    (sd / "absent.txt").write_bytes(b"a\nb")                         # b unterminated
    (sd / "absent_urls.txt").write_bytes(b"a https://x/a\nb https://x/b")
    c1 = worker._gdelt_absent_count(sd)
    (sd / "absent.txt").write_bytes(b"a\nb\n")
    c2 = worker._gdelt_absent_count(sd)                                 # b named, its binding still unterminated
    (sd / "absent_urls.txt").write_bytes(b"a https://x/a\nb https://x/b\n")
    c3 = worker._gdelt_absent_count(sd)
    check("959ak-b ak-5: an unterminated name and binding do not count (1), a terminated name with an unterminated binding counts once as a legacy name (2), all terminated counts 2",
          (c1, c2, c3) == (1, 2, 2), str((c1, c2, c3)))
    (sd / "absent.txt").write_bytes(b"a\n")
    # 959ar ar-8: a record with more than two fields is not a binding (the filter ignores it)
    (sd / "absent.txt").write_bytes(b"a\n")
    (sd / "absent_urls.txt").write_bytes(b"a https://x/a\na https://x/other extra\n")
    check("959ar ar-8: a three-field record does not raise the absent count (still 1)", worker._gdelt_absent_count(sd) == 1, str(worker._gdelt_absent_count(sd)))
    (sd / "absent_urls.txt").write_bytes(b"a https://x/a\na https://x/other\n")
    check("959ar ar-8: a valid two-field second binding still counts (2)", worker._gdelt_absent_count(sd) == 2, str(worker._gdelt_absent_count(sd)))
    (sd / "absent_urls.txt").write_bytes(b"a https://x/a\na https://x/a2")   # a re-404 binding cut mid-append
    check("959ak-b ak-5: an unterminated extra binding is not progress", worker._gdelt_absent_count(sd) == 1, str(worker._gdelt_absent_count(sd)))
    # ---- ak-4: a timeout with a complete safe=0 record is not archived as a plain timeout ----
    dg = worker._gdelt_input_digests()
    def mk(out_text):
        def runner(cmd):
            out = Path(_tok(cmd, "--out")); st = Path(_tok(cmd, "--state"))
            (out / "matches.jsonl").write_text('{"file": "f1"}\n')
            (st / "done.txt").write_text("f1\n")
            (st / "config.json").write_text(json.dumps({dg["config.json"][0]: dg["config.json"][1],
                                                        "start": "20240501000000", "end": "20240501000000", "out": str(out)}))
            raise _sp2.TimeoutExpired(cmd, 7200, output=out_text, stderr=b"")
        return runner
    for i, (label, txt, want) in enumerate((
            ("a complete safe=0 record", b"gkg-filter-checkpoint-error safe=0 write\n", "checkpoint-io-failed"),
            ("a safe=1 record", b"gkg-filter-checkpoint-error safe=1 write\n", "timeout"),
            ("an unterminated safe=0 line", b"gkg-filter-checkpoint-error safe=0", "timeout"),
            ("no record", b"progress 0/1\n", "timeout"))):
        res, _ = _run_capture({"id": "akb4-%d" % i, "job": fix}, worker.OUT / ("t959akb4-%d" % i), mk(txt))
        check("959ak-b ak-4: a timeout with %s -> %s" % (label, want), res == {"gdelt-fetch": want}, str(res))
    check("959ak-b ak-4: the unsafe timeout copied nothing and published no match rows",
          not (worker.OUT / "t959akb4-0" / "gdelt" / "matches.jsonl").exists(),
          str(list((worker.OUT / "t959akb4-0").rglob("*"))[:10]))


@_git_isolated
def test_959ah_worker_findings():
    _fixtures_env()
    _ensure_remote()
    arch = worker.ROOT / "archive-push"
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    # ---- ah-4: only a verified-absent sidecar is legacy ----
    _make_archive_run("2026-11-27", "100000", "x", "ah4-own", "F\n", mode="fixtures")
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    real_git_out = worker._git_out
    reached = []   # 959ak-b ak-2: each fault stub must actually be hit at the sidecar read
    def read_fail(a, *args):
        if args and args[0] == "show" and args[1].endswith("gdelt_fetch.json"):
            reached.append("read_fail")
            raise RuntimeError("git show failed")
        return real_git_out(a, *args)
    def garbage(a, *args):
        if args and args[0] == "show" and args[1].endswith("gdelt_fetch.json"):
            reached.append("garbage")
            return b"{not json"
        return real_git_out(a, *args)
    # The published run is a FIXTURES run: request "fixtures", so a mode rejection
    # (GdeltRestoreMismatch) cannot stand in for the fault. The sidecar read is
    # the only thing that can fail the pick here, with the expected exception type.
    for label, fake, tag, want_exc in (("a failed sidecar read", read_fail, "read_fail", RuntimeError),
                                       ("an unparseable sidecar", garbage, "garbage", ValueError)):
        worker._git_out = fake
        del reached[:]
        try:
            got = worker._gdelt_pick_published(arch, "ah4-own", "fixtures"); raised = None
        except Exception as e:
            got, raised = None, e
        finally:
            worker._git_out = real_git_out
        check("959ah-4: %s reached the sidecar show" % label, reached == [tag], str(reached))
        check("959ah-4: %s fails the pick with %s (not a mode rejection)" % (label, want_exc.__name__),
              got is None and isinstance(raised, want_exc) and not isinstance(raised, worker.GdeltRestoreMismatch),
              str((got, type(raised).__name__, raised)))
    try:
        worker._gdelt_pick_published(arch, "ah4-own", "live"); mm = None
    except worker.GdeltRestoreMismatch as e:
        mm = e
    check("959ah-4: a readable sidecar still gates the mode (mismatch)", mm is not None)
    _make_archive_run("2026-11-27", "100000", "x", "ah4-legacy", "F\n", mode=None)
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    lg = worker._gdelt_pick_published(arch, "ah4-legacy", "live")
    check("959ah-4: a verified-absent sidecar is still a legacy run for the job's own id", lg is not None)
    # ---- ah-5: archive URL in the wrong field ----
    import tempfile as _tf
    H = "https://data.gdeltproject.org/gdeltv2/"
    wn = ("20240501000000", "20240501000000")
    with _tf.TemporaryDirectory() as _d:
        lst = Path(_d) / "m.txt"
        lst.write_text("1 aa %s20240501000000.gkg.csv.zip\n2 %s20240501000000.gkg.csv.zip /maintenance\n" % (H, H))
        try:
            worker._validate_master_file(lst, "english", stream="english", window=wn); e5 = None
        except ValueError as e:
            e5 = str(e)
        check("959ah-5: an in-window archive URL in the checksum field is refused", e5 is not None and "checksum" in e5, str(e5))
        lst.write_text("1 aa %s20240501000000.gkg.csv.zip\n2 %s20240601000000.gkg.csv.zip /maintenance\n" % (H, H))
        try:
            n5 = worker._validate_master_file(lst, "english", stream="english", window=wn); e5b = None
        except ValueError as e:
            n5, e5b = None, str(e)
        check("959ah-5: an out-of-window archive URL there is not refused (the filter ignores it)", e5b is None and n5 == 2, str((n5, e5b)))
    # ---- ah-6: the macro channel's matches file for the local fast path ----
    a = _make_archive_run("2026-11-26", "100000", "x", "ah6-1", "SNAP-A\n")
    b = _make_archive_run("2026-11-27", "100000", "x", "ah6-1", "SNAP-B\n")
    wd = worker.OUT / "t959ah-6"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b))
    (wd / "gdelt-state" / "macro_done.txt").write_text("f1\n")
    res, seen = _run_capture({"id": "ah6-1", "job": fix}, wd, lambda c: _Res())
    check("959ah-6: macro_done.txt without macro_matches.jsonl is not a local checkpoint (restored from the archive)",
          seen.get("state_text") == "SNAP-B\n", str((res, seen.get("state_text"))))
    wd = worker.OUT / "t959ah-6b"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b))
    (wd / "gdelt-state" / "macro_done.txt").write_text("f1\n")
    (wd / "gdelt-out" / "macro_matches.jsonl").touch()
    # 959ai-5: the positive control gives BOTH channels their matching configs
    _macro_cfg = lambda w: (w / "gdelt-state" / "macro_config.json").write_text(json.dumps({
        "themes_sha256": worker._gdelt_input_digests()["macro_config.json"][1],
        "start": "20240501000000", "end": "20240501000000", "out": str(w / "gdelt-out")}))
    _macro_cfg(wd)
    res, seen = _run_capture({"id": "ah6-1", "job": fix}, wd, lambda c: _Res())
    check("959ah-6: with the macro matches file present the fast path still holds", seen.get("state_text") == "LOCAL\n", str(seen.get("state_text")))
    # 959ai-5/9: a missing config requires a restore even though the match file exists
    wd = worker.OUT / "t959ai-9a"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b), config=False)
    res, seen = _run_capture({"id": "ah6-1", "job": fix}, wd, lambda c: _Res())
    check("959ai-9: a missing config.json (markers, matches and binding present) restores from the archive",
          seen.get("state_text") == "SNAP-B\n", str((res, seen.get("state_text"))))
    wd = worker.OUT / "t959ai-9b"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b))
    (wd / "gdelt-state" / "macro_done.txt").write_text("f1\n")
    (wd / "gdelt-out" / "macro_matches.jsonl").touch()
    res, seen = _run_capture({"id": "ah6-1", "job": fix}, wd, lambda c: _Res())
    check("959ai-9: macro markers listed but macro_config.json missing restores from the archive",
          seen.get("state_text") == "SNAP-B\n", str((res, seen.get("state_text"))))
    wd = worker.OUT / "t959ah-6c"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n", binding=_rel(b))
    res, seen = _run_capture({"id": "ah6-1", "job": fix}, wd, lambda c: _Res())
    check("959ah-6: an empty or absent macro_done.txt keeps the fast path", seen.get("state_text") == "LOCAL\n", str(seen.get("state_text")))
    # ---- ah-7: configured fixture master dir with a missing master file ----
    fxd = Path(_test_tmp.mkdtemp())
    prev = os.environ.get("GDELT_FIXTURE_MASTER_DIR")
    try:
        for label, files in (("translation master missing", ["masterfilelist.txt"]),
                             ("english master missing", ["masterfilelist-translation.txt"]),
                             ("both missing", [])):
            for f in fxd.iterdir():
                f.unlink()
            for f in files:
                (fxd / f).write_text("")
            os.environ["GDELT_FIXTURE_MASTER_DIR"] = str(fxd)
            ran = []
            res, seen = _run_capture({"id": "ah7-" + label.split()[0], "job": fix}, worker.OUT / ("t959ah-7-" + label.split()[0]),
                                     lambda c: ran.append(c) or _Res())
            check("959ah-7: %s -> named outcome, the filter never runs" % label,
                  res == {"gdelt-fetch": "fixture-master-missing"} and not ran, str((res, ran)))
        for f in ("masterfilelist.txt", "masterfilelist-translation.txt"):
            (fxd / f).write_text("")
        ran = []
        res, seen = _run_capture({"id": "ah7-both", "job": fix}, worker.OUT / "t959ah-7-both", lambda c: ran.append(c) or _Res())
        check("959ah-7: both master files present passes both flags to the filter",
              ran and "--master " in ran[0] and "--master-translation" in ran[0], str(ran))
        # ---- al-8: a RELATIVE master dir is passed to the filter as an absolute, resolved path ----
        _cwd = os.getcwd()
        try:
            os.chdir(str(fxd.parent))
            os.environ["GDELT_FIXTURE_MASTER_DIR"] = fxd.name   # relative value
            ran = []
            res, seen = _run_capture({"id": "al8", "job": fix}, worker.OUT / "t959al-8", lambda c: ran.append(c) or _Res())
        finally:
            os.chdir(_cwd)
        _want = str(fxd.resolve() / "masterfilelist.txt")
        _want_t = str(fxd.resolve() / "masterfilelist-translation.txt")
        # 959bb F-959-7: assert the RESOLVED paths as argv values. The old substring search built
        # "--master <path> " and could not match a shell-quoted path containing spaces, so the
        # check failed for a correct command whenever the fixture path had one.
        _argv = shlex.split(ran[0]) if ran else []

        def _flag_value(flag):
            return _argv[_argv.index(flag) + 1] if flag in _argv[:-1] else None

        check("959al-8: a relative fixture master dir reaches the filter as an absolute path",
              _flag_value("--master") == _want and _flag_value("--master-translation") == _want_t,
              str(ran))
    finally:
        if prev is None:
            os.environ.pop("GDELT_FIXTURE_MASTER_DIR", None)
        else:
            os.environ["GDELT_FIXTURE_MASTER_DIR"] = prev
    # ---- ah-8: only newline-terminated markers count ----
    with _tf.TemporaryDirectory() as _d:
        f = Path(_d) / "done.txt"
        f.write_bytes(b"f1\nf2\n\nf3")
        check("959ah-8: an unterminated prefix is not a completed file", worker._gdelt_count_markers(f) == 2, str(worker._gdelt_count_markers(f)))
        f.write_bytes(b"f1")
        check("959ah-8: a single unterminated marker counts zero", worker._gdelt_count_markers(f) == 0)
        check("959ah-8: an absent ledger counts zero", worker._gdelt_count_markers(Path(_d) / "none") == 0)
    _dg = worker._gdelt_input_digests()
    def runner(cmd):
        out = Path(_tok(cmd, "--out")); st = Path(_tok(cmd, "--state"))
        (out / "matches.jsonl").write_text("")
        (st / "done.txt").write_bytes(b"f1\nf2")
        (st / "macro_done.txt").write_bytes(b"m1\nm2")
        (out / "macro_matches.jsonl").write_text("")   # 959ai-6: the macro channel carries its match file ...
        (st / "macro_config.json").write_text(json.dumps({   # ... and its config, so the run is timeout-bound
            _dg["macro_config.json"][0]: _dg["macro_config.json"][1], "start": "20240501000000", "end": "20240501000000", "out": str(out)}))
        (st / "config.json").write_text(json.dumps({
            _dg["config.json"][0]: _dg["config.json"][1], "start": "20240501000000", "end": "20240501000000", "out": str(out)}))
        raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
    wd = worker.OUT / "t959ah-8"
    _fixtures_env()
    res, _ = _run_capture({"id": "ah8-to", "job": fix}, wd, runner)
    summ = json.loads((wd / "gdelt" / "gdelt-state-summary.json").read_text())
    check("959ah-8: the timeout summary counts 1 and 1, not 2 and 2", summ["files_done"] == 1 and summ["macro_files_done"] == 1, str((res, summ)))
    check("959ai-6: the run is timeout-bound (both channels have config and matches): outcome is timeout",
          res == {"gdelt-fetch": "timeout"}, str(res))


class GdeltExc(Exception):
    pass


def test_959an_policy_report_and_prune():
    import shutil as _sh
    import subprocess as _sp
    _fixtures_env()
    base = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    _dg = worker._gdelt_input_digests()
    # an-3/5: one policy: a complete non-UTF-8 line is never published; "not json" is
    for label, body, publishes in (("non-UTF-8 line", b'{"file": "f1"}\n\xff\xfe\n', False),
                                   ("valid UTF-8 junk line", b'{"file": "f1"}\nnot json\n', True)):
        jid = "an35-" + label[:3]
        def runner(cmd, body=body):
            out, st = Path(_tok(cmd, "--out")), Path(_tok(cmd, "--state"))
            (out / "matches.jsonl").write_bytes(body)
            (st / "done.txt").write_text("f1\n")
            (st / "config.json").write_text(json.dumps({
                _dg["config.json"][0]: _dg["config.json"][1], "start": "20240501000000", "end": "20240501000000", "out": str(out)}))
            raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
        wd = worker.OUT / ("t959an35-" + label[:3])
        res, _ = _run_capture({"id": jid, "job": base}, wd, runner)
        pub = (wd / "gdelt" / "matches.jsonl")
        if publishes:
            check("959an-3/5: %s: the timeout checkpoint is published (restore preserves it too)" % label,
                  res == {"gdelt-fetch": "timeout"} and pub.exists() and pub.read_bytes() == body, str((res, pub.exists())))
        else:
            check("959an-3/5: %s: rejected before publication (checkpoint-io-failed, nothing copied)" % label,
                  res == {"gdelt-fetch": "checkpoint-io-failed"} and not pub.exists(), str((res, pub.exists())))
    # an-6: a report-only failure keeps the local pair; an unsafe checkpoint keeps the quarantine
    pubs, quar = [], []
    o_pub, o_md, o_run, o_q = worker.publish, worker._mark_done, worker.run_gdelt_fetch, worker._gdelt_quarantine_checkpoint
    worker.publish = lambda job, wd, m: pubs.append(job["id"]) or "sha"
    worker._mark_done = lambda job, sha, extra=None, attempt=None, recover=False: True
    worker._gdelt_quarantine_checkpoint = lambda jid, wd, *_a: quar.append(jid) or True
    rets = {}
    try:
        for st, jid in (("report-io-failed", "an6-rep"), ("checkpoint-io-failed", "an6-ck")):
            worker.run_gdelt_fetch = lambda job, wd, st=st: {"gdelt-fetch": st}
            rets[jid] = worker._execute({"id": jid, "job": base})
    finally:
        worker.publish, worker._mark_done, worker.run_gdelt_fetch, worker._gdelt_quarantine_checkpoint = o_pub, o_md, o_run, o_q
    check("959an-6: report-io-failed publishes nothing, releases the claim and does NOT quarantine the local pair",
          "an6-rep" not in pubs and "an6-rep" not in quar and rets["an6-rep"] == "incomplete", str((pubs, quar, rets)))
    check("959an-6: checkpoint-io-failed still quarantines", "an6-ck" in quar, str(quar))
    real_wt = Path.write_text
    def wt(self, *a, **k):
        if self.name == "gdelt-fetch.log":
            raise OSError(28, "No space left on device")
        return real_wt(self, *a, **k)
    Path.write_text = wt
    try:
        res, _ = _run_capture({"id": "an6-unsafe", "job": base}, worker.OUT / "t959an6-unsafe", lambda c: _Res(137, ""))
    finally:
        Path.write_text = real_wt
    check("959an-6: a report failure beside an unsafe exit keeps checkpoint-io-failed (quarantine)",
          res == {"gdelt-fetch": "checkpoint-io-failed"}, str(res))
    # an-7: one listing for destinations and pending records; a failed listing skips pruning
    q = worker.JOB_STATE / "gdelt-quarantine"
    _sh.rmtree(q, ignore_errors=True); q.mkdir(parents=True)
    exp = q / "job-expired"; (exp / "gdelt-state").mkdir(parents=True)
    os.utime(exp, (1, 1))
    (q / "job-expired.pending.json").write_text(json.dumps({"qdir": str(exp), "workdir": "/nonexistent"}))
    real_iter = Path.iterdir
    calls = []
    def flaky(self):
        if self == q:
            calls.append(1)
            if len(calls) >= 2:
                raise OSError(5, "I/O error")   # a SECOND listing would fail
        return real_iter(self)
    Path.iterdir = flaky
    try:
        worker.prune_gdelt_quarantine()
    finally:
        Path.iterdir = real_iter
    check("959an-7: the expired destination named by a pending record survives (one listing, no second scan)",
          exp.exists() and len(calls) == 1, str((exp.exists(), len(calls))))
    def failing(self):
        if self == q:
            raise OSError(5, "I/O error")
        return real_iter(self)
    Path.iterdir = failing
    try:
        worker.prune_gdelt_quarantine()
    finally:
        Path.iterdir = real_iter
    check("959an-7: a failed listing skips pruning", exp.exists())
    # 959aq review-11: an expired destination with NO pending record is unprotected: it must still
    # survive the injected listing error (pruning must not fall back to another scan) and go
    # after a healthy listing.
    orphan = q / "job-orphan"; (orphan / "gdelt-state").mkdir(parents=True)
    os.utime(orphan, (1, 1))
    Path.iterdir = failing
    try:
        worker.prune_gdelt_quarantine()
    finally:
        Path.iterdir = real_iter
    check("959aq review-11: an unprotected expired destination survives a failed listing", orphan.exists() and exp.exists())
    check("959aq review-11: ... and a healthy listing removes the unprotected one while the protected one stays",
          (worker.prune_gdelt_quarantine(), not orphan.exists() and exp.exists())[1])
    (q / "job-expired.pending.json").unlink()
    worker.prune_gdelt_quarantine()
    check("959an-7: retention still applies to a destination no pending record protects", not exp.exists())


def test_959ao_9_known_completion_skips_reconcile():
    calls = []
    o_rec, o_done, o_cl = worker._gdelt_reconcile_at_admission, worker.done, worker._gdelt_retry_cleanup
    worker._gdelt_reconcile_at_admission = lambda jid: calls.append(jid)
    worker._gdelt_retry_cleanup = lambda jid: None
    try:
        worker.done = lambda jid: True
        r1 = worker._done_or_pending("ao9a")
        c1 = list(calls)
        worker.done = lambda jid: False
        worker._done_or_pending("ao9b")
        c2 = list(calls)
    finally:
        worker._gdelt_reconcile_at_admission, worker.done, worker._gdelt_retry_cleanup = o_rec, o_done, o_cl
    check("959ao-9: with the queue already recording completion the candidate is not reconciled and the job reads as done",
          c1 == [] and r1 is True, str((c1, r1)))
    check("959ao-9: control: not done and no receipt still reconciles", c2 == ["ao9b"], str(c2))


def test_959ao_10_claim_rechecks_queue_membership():
    (worker.BUS / "queue").mkdir(parents=True, exist_ok=True)
    qp = worker.BUS / "queue" / "queue.json"
    jb = {"id": "ao10b", "job": "sweep-lite POUL.CA", "added": worker.now()}
    pushed = []
    o_push, o_dp = worker.push_bus, worker._done_or_pending
    worker.push_bus = lambda msg, *a, **k: pushed.append(msg) or True
    worker._done_or_pending = lambda jid: False
    try:
        qp.write_text(json.dumps([]))   # a peer removed B since the cycle's snapshot
        r_gone = worker.claim(jb)
        gone_file = (worker.BUS / "queue" / "claims" / "ao10b.json").exists()
        qp.write_text(json.dumps([{"id": "other", "job": "x"}, jb]))   # a fresh read that still has B
        r_kept = worker.claim(jb)
        qp.write_text("{not json")   # unreadable queue admits nothing
        (worker.BUS / "queue" / "claims" / "ao10b.json").unlink(missing_ok=True)
        r_bad = worker.claim(jb)
    finally:
        worker.push_bus, worker._done_or_pending = o_push, o_dp
        qp.unlink(missing_ok=True)
        (worker.BUS / "queue" / "claims" / "ao10b.json").unlink(missing_ok=True)
    check("959ao-10: a job removed from the queue since the snapshot is not claimed (no claim file, no push)",
          r_gone is False and not gone_file and pushed[:1] != ["claim ao10b"] or (r_gone is False and not gone_file), str((r_gone, gone_file, pushed)))
    check("959ao-10: a fresh read that still has the job admits it", r_kept is True and pushed == ["claim ao10b"], str((r_kept, pushed)))
    check("959ao-10: an unreadable queue claims nothing", r_bad is False and pushed == ["claim ao10b"], str((r_bad, pushed)))


def test_959ar_3_queue_change_inside_the_cleanup_gate():
    (worker.BUS / "queue").mkdir(parents=True, exist_ok=True)
    qp = worker.BUS / "queue" / "queue.json"
    cf = worker.BUS / "queue" / "claims" / "ao10b.json"
    jb = {"id": "ao10b", "job": "sweep-lite POUL.CA", "added": worker.now()}
    pushed = []
    o_push, o_dp = worker.push_bus, worker._done_or_pending
    worker.push_bus = lambda msg, *a, **k: pushed.append(msg) or True
    res = {}
    try:
        for name, remove in (("removed", True), ("kept", False)):
            pushed.clear(); cf.unlink(missing_ok=True)
            qp.write_text(json.dumps([jb]))
            def gate(jid, _rm=remove):
                if _rm:
                    qp.write_text(json.dumps([]))   # a peer removes the job while cleanup runs
                return False
            worker._done_or_pending = gate
            res[name] = (worker.claim(jb), cf.exists(), list(pushed))
    finally:
        worker.push_bus, worker._done_or_pending = o_push, o_dp
        qp.unlink(missing_ok=True); cf.unlink(missing_ok=True)
    check("959ar-3: a job removed from the queue inside the cleanup gate is not claimed (no claim file, no push)",
          res["removed"] == (False, False, []), str(res["removed"]))
    check("959ar-3: control, cleanup that leaves the job queued claims it", res["kept"][0] is True and res["kept"][2] == ["claim ao10b"], str(res["kept"]))


def test_959ar_4_failed_clone_removes_partial_checkout():
    import shutil as _sh
    root = worker.ROOT / "archive-push"
    saved = (worker.sh, worker._archive_url)
    def fake_sh(cmd, timeout=120, **k):
        if cmd.startswith("git clone"):
            dest = Path(shlex.split(cmd)[-1])      # 959av av-10: the clone writes the STAGING dir
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "partial-sentinel").write_text("x")
            seen.append(dest)
            return _Res(128, "")
        return _Res(0, "")
    seen = []
    had = root.exists()
    moved = False      # 959au au-10: delete/restore only after the backup move succeeded
    try:
        if had:
            _sh.move(str(root), str(root) + ".ar4bak")
            moved = True
        worker.sh, worker._archive_url = fake_sh, lambda: "file:///nowhere"
        r = worker._gdelt_ensure_archive_checkout()
        left = root.exists() or any(d.exists() for d in seen)
    finally:
        worker.sh, worker._archive_url = saved
        if moved or not had:
            _sh.rmtree(root, ignore_errors=True)
        if moved:
            _sh.move(str(root) + ".ar4bak", str(root))
    check("959ar-4: a failed clone returns False", r is False)
    check("959ar-4: the partial archive-push directory and its sentinel are removed", not left)
    check("959av av-10: the partial clone was written to the staging path, never to archive-push",
          len(seen) == 1 and seen[0].name == "archive-push.staging", str(seen))


@_git_isolated
def test_959ar_5_probe_after_clone_reports_absent():
    import shutil as _sh
    root = worker.ROOT / "archive-push"
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-ar5-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "archive", str(bare))
    _seed_archive(bare, seed)
    saved_url = worker._archive_url
    had = root.exists()
    cpath = worker._gdelt_candidate_path("ar5")
    out = {}
    moved = False      # 959au au-10: delete/restore only after the backup move succeeded
    try:
        if had:
            _sh.move(str(root), str(root) + ".ar5bak")
            moved = True
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps({"done_sha256": "0" * 64, "publication_id": "pub-none", "status": "ok"}))
        worker._archive_url = lambda: str(bare)
        out["cloned_absent"] = worker._gdelt_candidate_probe("ar5")
        out["checkout"] = root.exists()
        # control: an unreadable archive stays unknown
        _sh.rmtree(root, ignore_errors=True)
        worker._archive_url = lambda: str(base / "does-not-exist.git")
        out["unreadable"] = worker._gdelt_candidate_probe("ar5")
    finally:
        worker._archive_url = saved_url
        cpath.unlink(missing_ok=True)
        if moved or not had:
            _sh.rmtree(root, ignore_errors=True)
        if moved:
            _sh.move(str(root) + ".ar5bak", str(root))
    check("959ar-5: after cloning a local archive with no matching publication the probe says absent", out["cloned_absent"] == ("absent",) and out["checkout"], str(out))
    check("959ar-5: control, an unreadable archive stays unknown", out["unreadable"] == ("unknown",), str(out))


def test_959ar_6_unbound_local_rows_are_refused_before_launch():
    _fixtures_env()
    job = {"id": "ar6-%d", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"}
    res_all = {}
    for name, files in (("company", {"matches.jsonl": '{"file": "f1", "company": "X"}\n'}),
                        ("macro", {"macro_matches.jsonl": '{"file": "f1", "theme": "T"}\n'}),
                        ("empty", {"matches.jsonl": ""})):
        wd = worker.OUT / ("t959ar6-" + name)
        (wd / "gdelt-out").mkdir(parents=True, exist_ok=True)
        (wd / "gdelt-state").mkdir(parents=True, exist_ok=True)
        for fn, txt in files.items():
            (wd / "gdelt-out" / fn).write_text(txt)
        launched = []
        res, seen = _run_capture(dict(job, id="ar6-" + name), wd, lambda c: launched.append(c) or _Res(0, ""))
        res_all[name] = (res, bool(launched))
    # 1141: unbound rows no longer fast-fail: the pair is quarantined (rows kept
    # as evidence) and the run continues on a clean state; the filter launches
    # only after that reset, so no unbound row is ever published.
    for _name in ("company", "macro"):
        check("959ar-6: unbound %s rows are quarantined, not published (1141)" % _name,
              res_all[_name][0] != {"gdelt-fetch": "local-state-mismatch"}
              and res_all[_name][1] is True
              and (worker.OUT / ("t959ar6-" + _name) / ".gdelt-selfheal.json").exists(),
              str(res_all[_name]))
    check("959ar-6: control, an empty unbound channel stays eligible and launches",
          res_all["empty"][1] is True, str(res_all["empty"]))


def _staged_clone_sh(cmd, ok=True):
    """959av av-10: answer the staged-clone protocol for a fake sh: a `git clone` creates its destination
    (the staging dir), and the three verification commands see a healthy clone. None when cmd is not part of it."""
    if cmd.startswith("git clone"):
        if not ok:
            return _Res(1, "")
        Path(shlex.split(cmd)[-1]).mkdir(parents=True, exist_ok=True)
        return _Res(0, "")
    if "rev-parse --show-toplevel" in cmd:
        return _Res(0, shlex.split(cmd)[2] + "\n")
    if "symbolic-ref -q HEAD" in cmd:
        return _Res(0, "refs/heads/archive\n")
    if "rev-parse --verify -q HEAD^{commit}" in cmd:
        return _Res(0, "deadbeef\n")
    return None


def test_959av_10_staged_clone():
    """959av av-10: the archive clone is staged, verified, then renamed into place."""
    import shutil as _sh
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-av10-"))
    arch = base / "archive-push"
    stage = base / "archive-push.staging"
    saved = worker.sh
    log = []
    mode = {"clone": "ok", "head": "refs/heads/archive\n", "commit": 0, "toplevel": None}
    def fake_sh(cmd, timeout=120, **k):
        log.append(cmd)
        if cmd.startswith("git clone"):
            if mode["clone"] == "fail":
                Path(shlex.split(cmd)[-1]).mkdir(parents=True, exist_ok=True)
                return _Res(128, "")
            Path(shlex.split(cmd)[-1]).mkdir(parents=True, exist_ok=True)
            return _Res(0, "")
        if "rev-parse --show-toplevel" in cmd:
            return _Res(0, (mode["toplevel"] or shlex.split(cmd)[2]) + "\n")
        if "symbolic-ref -q HEAD" in cmd:
            return _Res(0 if mode["head"] else 1, mode["head"] or "")
        if "rev-parse --verify -q HEAD^{commit}" in cmd:
            return _Res(mode["commit"], "")
        return _Res(0, "")
    worker.sh = fake_sh
    own_saved = worker._archive_is_own_worktree
    worker._archive_is_own_worktree = _real_own_worktree      # the harness stubs it to True; this test needs the real check
    try:
        (stage).mkdir(); (stage / "leftover").write_text("old")      # a leftover staging dir from a killed run
        ok = worker._archive_clone_staged("file:///nowhere", arch)
        check("959av av-10: a verified staged clone is renamed to archive-push; staging is gone and the stale leftover was removed",
              ok is True and arch.is_dir() and not stage.exists() and not (arch / "leftover").exists(), str(log))
        _sh.rmtree(arch)
        for label, upd in (("clone failure", {"clone": "fail"}), ("detached HEAD", {"head": ""}),
                           ("HEAD that is not the archive branch", {"head": "refs/heads/other\n"}),
                           ("HEAD that resolves to no commit", {"commit": 1}),
                           ("clone that is not its own worktree", {"toplevel": str(base / "elsewhere")})):
            mode.update({"clone": "ok", "head": "refs/heads/archive\n", "commit": 0, "toplevel": None}); mode.update(upd)
            r = worker._archive_clone_staged("file:///nowhere", arch)
            check("959av av-10: %s leaves no archive-push and no staging directory, returns False" % label,
                  r is False and not arch.exists() and not stage.exists(), str((r, arch.exists(), stage.exists())))
        mode.update({"clone": "ok", "head": "refs/heads/archive\n", "commit": 0, "toplevel": None})
        arch.mkdir(); (arch / "mine").write_text("keep")
        n = len(log)
        r = worker._archive_clone_staged("file:///nowhere", arch)
        check("959av av-10: an existing archive-push is kept untouched and the staging copy is dropped",
              r is True and (arch / "mine").read_text() == "keep" and not stage.exists(), str(r))
    finally:
        worker.sh = saved
        worker._archive_is_own_worktree = own_saved
        _sh.rmtree(base, ignore_errors=True)


def test_959ao_11_archive_checkout_before_candidate():
    import shutil as _sh
    root = worker.ROOT / "archive-push"
    saved = (worker.sh, worker._archive_url)
    calls = []
    def fake_sh(cmd, timeout=120, **k):
        calls.append(cmd)
        r = _staged_clone_sh(cmd, state["clone_ok"])
        return r if r is not None else _Res(0, "")
    state = {"clone_ok": True}
    worker.sh, worker._archive_url = fake_sh, lambda: "file:///nowhere"
    had = root.exists()
    moved = False      # 959au au-10: delete/restore only after the backup move succeeded
    try:
        if had:
            _sh.move(str(root), str(root) + ".ao11bak")
            moved = True
        r_ok = worker._gdelt_ensure_archive_checkout()
        made = root.exists()
        _sh.rmtree(root, ignore_errors=True)
        state["clone_ok"] = False
        r_bad = worker._gdelt_ensure_archive_checkout()
        left = root.exists()
        worker._archive_url = lambda: ""
        r_nourl = worker._gdelt_ensure_archive_checkout()
        # the probe creates the checkout instead of reporting unknown forever
        state["clone_ok"] = True
        worker._archive_url = lambda: "file:///nowhere"
        _sh.rmtree(root, ignore_errors=True)
        cand_id = "ao11"
        worker._gdelt_candidate_path(cand_id).parent.mkdir(parents=True, exist_ok=True)
        worker._gdelt_candidate_path(cand_id).write_text(json.dumps({"done_sha256": "0" * 64, "publication_id": "p"}))
        worker._gdelt_candidate_probe(cand_id)
        probe_cloned = any(c.startswith("git clone") for c in calls[-4:]) and root.exists()
    finally:
        worker.sh, worker._archive_url = saved
        if moved or not had:
            _sh.rmtree(root, ignore_errors=True)
        if moved:
            _sh.move(str(root) + ".ao11bak", str(root))
        worker._gdelt_candidate_path("ao11").unlink(missing_ok=True)
    check("959ao-11: a missing archive checkout is cloned from the origin", r_ok is True and made)
    check("959ao-11: a failed clone returns False and leaves no half checkout", r_bad is False and not left)
    check("959ao-11: no origin returns False", r_nourl is False)
    check("959ao-11: the reconciliation probe creates the missing checkout (not unknown forever)", probe_cloned, str(calls))


def test_959ap_6_origin_is_one_git_argument():
    import shutil as _sh
    root = worker.ROOT / "archive-push"
    origin = "/tmp/mirror with space/archive.git"
    saved = (worker.sh, worker._archive_url)
    calls = []
    def fake_sh(cmd, timeout=120, **k):
        calls.append(cmd)
        return _Res(1, "")        # every clone fails: only the command line is under test
    worker.sh, worker._archive_url = fake_sh, lambda: origin
    had = root.exists()
    moved = False      # 959au au-10: delete/restore only after the backup move succeeded
    try:
        if had:
            _sh.move(str(root), str(root) + ".ap6bak")
            moved = True
        worker._gdelt_ensure_archive_checkout()
        c_ensure = [c for c in calls if "git clone" in c]
        calls.clear()
        worker._publish_run({"id": "ap6"}, Path(_test_tmp.mkdtemp()), {})
        c_pub = [c for c in calls if "git clone" in c]
        calls.clear()
        _run_capture({"id": "ap6", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"},
                     worker.OUT / "t959ap6", lambda c: _Res(), archive=None)
        c_fetch = [c for c in calls if "git clone" in c]
    finally:
        worker.sh, worker._archive_url = saved
        if moved or not had:
            _sh.rmtree(root, ignore_errors=True)
        if moved:
            _sh.move(str(root) + ".ap6bak", str(root))
    for label, got in (("_gdelt_ensure_archive_checkout", c_ensure), ("_publish_run", c_pub), ("run_gdelt_fetch lookup", c_fetch)):
        argv = shlex.split(got[0]) if got else []
        check("959ap-6: %s clones with the origin as ONE argument" % label,
              len(got) >= 1 and argv[-2] == origin and argv[-1] == str(root) + ".staging" and len(argv) == 7, str(got))


def test_959ap_7_invalid_utf8_themes_is_setup_failure():
    themes = worker.CODE / "evaluation" / "gdelt_macro_themes.csv"
    good = themes.read_bytes()
    try:
        themes.write_bytes(good + b"\xff\xfe\x80 not utf-8\n")
        try:
            worker._gdelt_input_digests(); raised = None
        except OSError as e:
            raised = e
        except Exception as e:      # noqa: BLE001 - the old behaviour (UnicodeDecodeError)
            raised = e
        res, seen = _run_capture({"id": "ap7", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"},
                                 worker.OUT / "t959ap7", lambda c: _Res())
    finally:
        themes.write_bytes(good)
    check("959ap-7: the digest helper raises OSError (not UnicodeDecodeError) for invalid UTF-8 themes",
          isinstance(raised, OSError) and not isinstance(raised, UnicodeError), repr(raised))
    check("959ap-7: a run with invalid UTF-8 themes returns the retryable setup-io-failed",
          res == {"gdelt-fetch": "setup-io-failed"}, str(res))
    check("959ap-7: the filter was not launched", "cmd" not in seen, str(seen.get("cmd")))


def test_959ap_8_refresh_thread_joined_on_every_outcome():
    import threading
    bus = Path(_test_tmp.mkdtemp())
    (bus / "queue" / "claims").mkdir(parents=True)
    o_bus, o_exec, o_sec, o_push = worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus
    results = {}
    try:
        worker.BUS = bus
        worker.CLAIM_REFRESH_SECONDS = 0.05
        for label, how in (("done", "done"), ("failed", "raise"), ("none", None)):
            jid = "ap8-" + label
            (bus / "queue" / "claims" / (jid + ".json")).write_text(json.dumps({"attempt": "A1", "worker": "w"}))
            fin = threading.Event()
            started = threading.Event()
            gate = threading.Event()          # the refresh push stays blocked until the releaser opens it
            returned = threading.Event()      # set by this thread the moment execute() has returned
            seen_at_release = []
            def slow_push(msg, _f=fin, _s=started, _g=gate):
                _s.set()
                _g.wait(10)                   # 959as-7: blocked on an event, no sleep: no scheduler race
                _f.set()
                return True
            def releaser(_r=returned, _g=gate, _s=seen_at_release):
                # If execute() joins the refresh thread it CANNOT return while the push is blocked,
                # so this wait times out (False). If the join were removed it returns at once (True).
                _s.append(_r.wait(0.5))
                _g.set()
            worker.push_bus = slow_push
            def fake_exec(job, _h=how, _s=started):
                _s.wait(5)                # the refresh thread is inside its (blocked) push
                if _h == "raise":
                    raise RuntimeError("boom")
                return _h
            worker._execute = fake_exec
            rel_t = threading.Thread(target=releaser)
            rel_t.start()
            try:
                worker.execute({"id": jid, "job": "gdelt-fetch"})
            except RuntimeError:
                pass
            returned.set()
            rel_t.join(5)
            results[label] = (fin.is_set(), started.is_set(), seen_at_release[0] if seen_at_release else None)
    finally:
        worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus = o_bus, o_exec, o_sec, o_push
    for label, (fin_set, st, ret_early) in results.items():
        check("959ap-8: outcome %s: the refresh thread had finished its push before execute returned" % label,
              st and fin_set, str(results))
        check("959as-7: outcome %s: execute() did not return while the refresh push was still blocked" % label,
              ret_early is False, str(results))



@_git_isolated
def test_959ap_9_unknown_probe_stays_on_reconciliation():
    _fixtures_env()
    _ensure_remote()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    _make_archive_run("2026-11-27", "100000", "x", "ap9-other", "f1\n", manifest={"publication_id": "other", "tools": {"gdelt-fetch": "ok"}})
    def setup(jid):
        # the earlier attempt retained its candidate and RELEASED its intent (the
        # unconfirmed-publication path), so only the candidate record is on disk
        worker._intent_path(jid).unlink(missing_ok=True)
        worker._gdelt_candidate_path(jid).parent.mkdir(parents=True, exist_ok=True)
        worker._gdelt_candidate_path(jid).write_text(json.dumps({
            "done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "ok", "mode": "fixtures",
            "publication_id": "pid-" + jid}))
    o_sh, o_run, o_pub = worker.sh, worker.run_gdelt_fetch, worker.publish
    ran = []
    def run_stub(job, wd):
        ran.append(job["id"])
        return {"gdelt-fetch": "master-download-failed"}
    def failing_fetch(cmd, *a, **k):
        if "fetch origin" in cmd:
            return _Res(1, "", "remote unreadable (test)")
        return o_sh(cmd, *a, **k)
    worker.run_gdelt_fetch = run_stub
    worker.publish = lambda job, wd, m: "deadbeef"
    try:
        setup("ap9u")
        worker.sh = failing_fetch
        r_u = worker._execute({"id": "ap9u", "job": fix})
        kept_u = worker._gdelt_candidate_path("ap9u").exists()
        worker.sh = o_sh
        setup("ap9a")
        r_a = worker._execute({"id": "ap9a", "job": fix})
    finally:
        worker.sh, worker.run_gdelt_fetch, worker.publish = o_sh, o_run, o_pub
        for j in ("ap9u", "ap9a"):
            worker._gdelt_candidate_path(j).unlink(missing_ok=True)
            worker._intent_path(j).unlink(missing_ok=True)
    check("959ap-9: an unreadable remote (unknown) starts no acquisition", "ap9u" not in ran, str(ran))
    check("959ap-9: unknown keeps the candidate and takes the retryable path (incomplete)",
          kept_u and r_u == "incomplete", str((kept_u, r_u)))
    check("959ap-9: a verified absent result still goes on to acquisition", "ap9a" in ran, str((ran, r_a)))


def test_959ap_10_prepublication_stop_is_recoverable():
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    def intent(jid):
        worker._intent_path(jid).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._intent_path(jid), json.dumps({"job": fix, "started": "x"}))
    def state(jid, age):
        d = worker.OUT / jid / "gdelt-state"; d.mkdir(parents=True, exist_ok=True)
        f = d / "done.txt"; f.write_text("f1\n")
        t = time.time() - age
        os.utime(f, (t, t)); os.utime(d, (t, t))
    released = []
    o_rc = worker._release_claim
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: released.append((jid, expect_attempt)) or True
    try:
        # stop after the filter began, before the candidate: recovered once the checkpoint is quiet
        intent("ap10a"); worker._gdelt_candidate_clear("ap10a"); state("ap10a", 3600)
        check("959ap-10 setup: the pre-publication phase is recorded", worker._gdelt_prepub_mark("ap10a")
              and worker._gdelt_prepub_path("ap10a").exists())
        r = worker._gdelt_reconcile_at_admission("ap10a")
        check("959ap-10: a pre-publication stop is recovered at admission (intent released, phase cleared)",
              r == ("recovered",) and not worker._intent_path("ap10a").exists()
              and not worker._gdelt_prepub_path("ap10a").exists(), str(r))
        check("959ap-10: admission is open again after the recovery",
              worker._done_or_pending("ap10a") is False)
        # a checkpoint that is still being written: retained, retried
        intent("ap10b"); state("ap10b", 1); worker._gdelt_prepub_mark("ap10b")
        r = worker._gdelt_reconcile_at_admission("ap10b")
        check("959ap-10: a checkpoint modified within the quiet window keeps the intent (unknown)",
              r == ("unknown",) and worker._intent_path("ap10b").exists(), str(r))
        # a phase record of an earlier attempt never releases a later intent
        intent("ap10c"); state("ap10c", 3600); worker._gdelt_prepub_mark("ap10c")
        worker._write_receipt(worker._intent_path("ap10c"), json.dumps({"job": fix, "started": "later"}))
        r = worker._gdelt_reconcile_at_admission("ap10c")
        check("959ap-10: a phase record bound to another intent leaves the intent alone",
              r is None and worker._intent_path("ap10c").exists(), str(r))
        # no phase record: today's behaviour (the intent holds the job)
        intent("ap10d"); state("ap10d", 3600)
        r = worker._gdelt_reconcile_at_admission("ap10d")
        check("959ap-10: an intent with neither candidate nor phase record is left alone",
              r is None and worker._intent_path("ap10d").exists(), str(r))
        # quiet window boundary: exactly GDELT_PREPUB_QUIET_SECONDS since the last change is quiet
        intent("ap10f"); state("ap10f", 0)
        f10 = worker.OUT / "ap10f" / "gdelt-state"
        t0 = max(p_.stat().st_mtime for p_ in [f10] + list(f10.iterdir()))
        q = worker.GDELT_PREPUB_QUIET_SECONDS
        check("959ap-10: quiet exactly at the window length, not before",
              worker._gdelt_prepub_quiet("ap10f", now_ts=t0 + q) is True
              and worker._gdelt_prepub_quiet("ap10f", now_ts=t0 + q - 1) is False)
        # retaining the candidate clears the phase record (the candidate carries recovery from then on)
        intent("ap10g"); worker._gdelt_prepub_mark("ap10g")
        check("959ap-10: retain succeeds", worker._gdelt_candidate_retain("ap10g", Path(_test_tmp.mkdtemp()), "ok", "fixtures", "p1") is True)
        check("959ap-10: retaining the candidate clears the phase record", not worker._gdelt_prepub_path("ap10g").exists())
        # the dispatch records the phase before the filter runs, and the retained candidate clears it
        _fixtures_env()
        o_run, o_pub, o_md = worker.run_gdelt_fetch, worker.publish, worker._mark_done
        seen = {}
        def run_stub(job, wd):
            seen["phase"] = worker._gdelt_prepub_path(job["id"]).exists()
            st = Path(wd) / "gdelt-state"; st.mkdir(parents=True, exist_ok=True)
            (st / "done.txt").write_text("f1\n")
            return {"gdelt-fetch": "ok"}
        def pub_stub(job, wd, m):
            # 959as-8: at publication time the candidate must already be retained AND the phase
            # record must already be replaced (not merely absent through intent cleanup later)
            seen["pub_ran"] = True
            seen["cand_at_pub"] = worker._gdelt_candidate_path(job["id"]).exists()
            seen["phase_at_pub"] = worker._gdelt_prepub_path(job["id"]).exists()
            return "deadbeef"
        # 959as-8: publication is only reached with an archive URL and checkout; both are stubbed
        # so the dispatch really calls publish() (without them it stops at archive-url-unavailable
        # and the phase record disappears through intent cleanup instead).
        o_au8, o_ec8 = worker._archive_url, worker._gdelt_ensure_archive_checkout
        worker._archive_url = lambda: "file:///nonexistent-archive-for-test"
        worker._gdelt_ensure_archive_checkout = lambda: True
        worker.run_gdelt_fetch, worker.publish, worker._mark_done = run_stub, pub_stub, (lambda job, sha, extra=None, attempt=None, recover=False: True)
        try:
            worker._execute({"id": "ap10e", "job": fix})
        finally:
            worker.run_gdelt_fetch, worker.publish, worker._mark_done = o_run, o_pub, o_md
            worker._archive_url, worker._gdelt_ensure_archive_checkout = o_au8, o_ec8
        check("959ap-10: the phase record exists while the filter runs", seen.get("phase") is True, str(seen))
        check("959ap-10: it is gone once the candidate is retained", not worker._gdelt_prepub_path("ap10e").exists())
        check("959as-8: the publisher ran and saw the candidate present and the phase record absent",
              seen.get("pub_ran") is True and seen.get("cand_at_pub") is True and seen.get("phase_at_pub") is False, str(seen))
    finally:
        worker._release_claim = o_rc
        for j in ("ap10a", "ap10b", "ap10c", "ap10d", "ap10e", "ap10f", "ap10g"):
            worker._intent_path(j).unlink(missing_ok=True)
            worker._gdelt_prepub_clear(j)
            worker._gdelt_candidate_clear(j)


def test_959as_11_unreadable_ledger_is_incompatible_not_an_escape():
    sd = Path(_test_tmp.mkdtemp())
    digests = {"macro_config.json": ("themes_sha256", "x")}
    window = ("20240501000000", "20240501000000")
    check("959as-11: no config and no ledger at all is compatible (fresh channel)",
          worker._gdelt_local_state_compatible(sd, window, digests) is True)
    (sd / "macro_done.txt").write_text("")
    check("959as-11: no config and an empty ledger is compatible",
          worker._gdelt_local_state_compatible(sd, window, digests) is True)
    real_rt = Path.read_text
    hits = []
    def rt(self, *a_, **k_):
        if self.name == "macro_done.txt":
            hits.append(1)
            raise PermissionError(13, "denied (test)")
        return real_rt(self, *a_, **k_)
    Path.read_text = rt
    try:
        try:
            res = worker._gdelt_local_state_compatible(sd, window, digests)
            err = None
        except OSError as e:
            res, err = None, e
    finally:
        Path.read_text = real_rt
    check("959as-11: the injected ledger read fault fired", len(hits) == 1, str(hits))
    check("959as-11: an unreadable macro ledger returns False (unknown compatibility), no OSError escapes",
          res is False and err is None, str((res, err)))


def test_959as_12_unreadable_candidate_is_unknown_not_absent():
    jid = "as12"
    cp = worker._gdelt_candidate_path(jid)
    cp.parent.mkdir(parents=True, exist_ok=True)
    cp.unlink(missing_ok=True)
    check("959as-12: no candidate file at all is none", worker._gdelt_candidate_probe(jid) == ("none",))
    try:
        for label, body in (("invalid JSON", "{not json"), ("a non-object record", "[1]"),
                            ("a record missing its fields", "{}"),
                            ("a record with no publication id", json.dumps({"done_sha256": "0" * 64})),
                            ("a record with an empty publication id", json.dumps({"done_sha256": "0" * 64, "publication_id": ""}))):
            cp.write_text(body)
            check("959as-12: %s is unknown (retained evidence), not none" % label,
                  worker._gdelt_candidate_probe(jid) == ("unknown",), str(worker._gdelt_candidate_probe(jid)))
        cp.write_text(json.dumps({"done_sha256": "0" * 64, "publication_id": "p"}))
        real_rt = Path.read_text
        hits = []
        def rt(self, *a_, **k_):
            if self == cp:
                hits.append(1)
                raise PermissionError(13, "denied (test)")
            return real_rt(self, *a_, **k_)
        Path.read_text = rt
        try:
            r = worker._gdelt_candidate_probe(jid)
        finally:
            Path.read_text = real_rt
        check("959as-12: the injected read fault fired and an unreadable candidate is unknown",
              len(hits) == 1 and r == ("unknown",), str((hits, r)))
    finally:
        cp.unlink(missing_ok=True)


def test_959as_13_15_recovery_needs_a_dead_writer_and_finished_quarantine():
    import subprocess as _sp
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    def intent(jid):
        worker._intent_path(jid).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._intent_path(jid), json.dumps({"job": fix, "started": "x"}))
    def quiet_state(jid):
        d = worker.OUT / jid / "gdelt-state"; d.mkdir(parents=True, exist_ok=True)
        f_ = d / "done.txt"; f_.write_text("f1\n")
        t = time.time() - 3600
        os.utime(f_, (t, t)); os.utime(d, (t, t))
    o_rc, o_qc = worker._release_claim, worker._gdelt_quarantine_checkpoint
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: True
    procs = []
    jobs = ("as13a", "as13b", "as13c", "as15a", "as15b", "as15c")
    try:
        # sh_group records the group it starts (pid == pgid) when a record path is set
        rec = Path(_test_tmp.mkdtemp()) / "w.json"
        worker._GROUP_RECORD.path = str(rec)
        try:
            worker.sh_group("true")
        finally:
            worker._GROUP_RECORD.path = None
        got = json.loads(rec.read_text())
        check("959as-13: sh_group records the new process group id durably", isinstance(got.get("pgid"), int) and got["pgid"] > 1, str(got))
        # a live filter group with every checkpoint mtime quiet: NOT released
        intent("as13a"); quiet_state("as13a"); worker._gdelt_candidate_clear("as13a"); worker._gdelt_prepub_mark("as13a")
        p = _sp.Popen(["sleep", "60"], start_new_session=True); procs.append(p)
        worker._write_receipt(worker._gdelt_writer_path("as13a"),
                              json.dumps({"pgid": p.pid, "starttime": worker._proc_starttime(p.pid)}))
        check("959as-13 setup: the checkpoint is quiet", worker._gdelt_prepub_quiet("as13a") is True)
        r = worker._gdelt_reconcile_at_admission("as13a")
        check("959as-13: a quiet checkpoint with a LIVE recorded filter group keeps the intent (unknown)",
              r == ("unknown",) and worker._intent_path("as13a").exists(), str(r))
        p.kill(); p.wait()
        r = worker._gdelt_reconcile_at_admission("as13a")
        check("959as-13: once the recorded group is gone the pre-publication stop is recovered",
              r == ("recovered",) and not worker._intent_path("as13a").exists()
              and not worker._gdelt_writer_path("as13a").exists(), str(r))
        # a recorded pid that now belongs to a process with another start time is a reused pid: gone
        intent("as13b"); quiet_state("as13b"); worker._gdelt_candidate_clear("as13b"); worker._gdelt_prepub_mark("as13b")
        p2 = _sp.Popen(["sleep", "60"], start_new_session=True); procs.append(p2)
        st_now = worker._proc_starttime(p2.pid)
        worker._write_receipt(worker._gdelt_writer_path("as13b"), json.dumps({"pgid": p2.pid, "starttime": (st_now or 0) + 12345}))
        r = worker._gdelt_reconcile_at_admission("as13b")
        check("959as-13: a recorded pgid whose pid was reused (other start time) does not hold the intent",
              (st_now is None) or (r == ("recovered",)), str((r, st_now)))
        # an unreadable writer record cannot rule the filter out
        intent("as13c"); quiet_state("as13c"); worker._gdelt_candidate_clear("as13c"); worker._gdelt_prepub_mark("as13c")
        wp = worker._gdelt_writer_path("as13c"); wp.parent.mkdir(parents=True, exist_ok=True); wp.write_text("{broken")
        r = worker._gdelt_reconcile_at_admission("as13c")
        check("959as-13: an unreadable writer record keeps the intent", r == ("unknown",) and worker._intent_path("as13c").exists(), str(r))
        # as-15: an unsafe outcome must finish quarantine before the attempt reopens
        calls = []
        intent("as15a"); quiet_state("as15a"); worker._gdelt_candidate_clear("as15a"); worker._gdelt_prepub_mark("as15a")
        inside = []      # 959au au-11: the phase record as seen INSIDE each quarantine call
        def q_fail(jid, wd, ident=None, claim_attempt=None):
            try:
                inside.append(json.loads(worker._gdelt_prepub_path(jid).read_text()).get("unsafe"))
            except Exception:
                inside.append("unreadable")
            calls.append(jid)
            return False
        worker._gdelt_quarantine_checkpoint = q_fail
        check("959as-15: marking then a failed quarantine reports failure", worker._gdelt_quarantine_checkpoint_marked("as15a", worker.OUT / "as15a", "i") is False)
        rec15 = json.loads(worker._gdelt_prepub_path("as15a").read_text())
        check("959as-15: the unsafe outcome is recorded durably BEFORE quarantine (record kept, flagged)", rec15.get("unsafe") is True, str(rec15))
        check("959au au-11: the first quarantine call already saw unsafe: true in the phase record", inside[:1] == [True], str(inside))
        r = worker._gdelt_reconcile_at_admission("as15a")
        check("959as-15: recovery with an unresolved unsafe outcome and a failing quarantine keeps the intent",
              r == ("unknown",) and worker._intent_path("as15a").exists() and calls.count("as15a") == 2, str((r, calls)))
        worker._gdelt_quarantine_checkpoint = lambda jid, wd, ident=None, claim_attempt=None: calls.append(jid) or True
        r = worker._gdelt_reconcile_at_admission("as15a")
        check("959as-15: once the quarantine completes the attempt is reopened", r == ("recovered",) and not worker._intent_path("as15a").exists(), str(r))
        # an ordinary interrupted attempt (no unsafe flag) never calls quarantine
        calls[:] = []
        intent("as15b"); quiet_state("as15b"); worker._gdelt_candidate_clear("as15b"); worker._gdelt_prepub_mark("as15b")
        r = worker._gdelt_reconcile_at_admission("as15b")
        check("959as-15: ordinary pre-publication recovery (no unsafe outcome) does not touch quarantine",
              r == ("recovered",) and calls == [], str((r, calls)))
    finally:
        worker._release_claim, worker._gdelt_quarantine_checkpoint = o_rc, o_qc
        for pr in procs:
            try:
                pr.kill(); pr.wait()
            except OSError:
                pass
        for j in jobs:
            worker._intent_path(j).unlink(missing_ok=True)
            worker._gdelt_prepub_clear(j)
            worker._gdelt_candidate_clear(j)
            worker._gdelt_writer_path(j).unlink(missing_ok=True)


def test_959as_14_earlier_attempts_candidate_does_not_block_prepub_recovery():
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    def setup(jid):
        worker._intent_path(jid).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._intent_path(jid), json.dumps({"job": fix, "started": "x"}))
        d = worker.OUT / jid / "gdelt-state"; d.mkdir(parents=True, exist_ok=True)
        f_ = d / "done.txt"; f_.write_text("f1\n")
        t = time.time() - 3600
        os.utime(f_, (t, t)); os.utime(d, (t, t))
        worker._gdelt_candidate_clear(jid)
        worker._gdelt_prepub_mark(jid)
    def cand(jid, body):
        p = worker._gdelt_candidate_path(jid); p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    o_rc = worker._release_claim
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: True
    jobs = ("as14a", "as14b", "as14c", "as14d")
    try:
        setup("as14a")
        cand("as14a", json.dumps({"intent": "0" * 64, "done_sha256": "0" * 64, "publication_id": "p"}))
        r = worker._gdelt_reconcile_at_admission("as14a")
        check("959as-14: B's pre-publication stop is recovered although A's candidate (another intent identity) is present",
              r == ("recovered",) and not worker._intent_path("as14a").exists(), str(r))
        setup("as14b")
        cand("as14b", "{broken")
        r = worker._gdelt_reconcile_at_admission("as14b")
        check("959as-14: an UNREADABLE candidate is not permission to recover; the intent stays",
              r != ("recovered",) and worker._intent_path("as14b").exists(), str(r))
        setup("as14c")
        cand("as14c", json.dumps({"done_sha256": "0" * 64, "publication_id": "p"}))
        r = worker._gdelt_reconcile_at_admission("as14c")
        check("959as-14: a candidate with NO recorded intent identity is not permission to recover",
              r != ("recovered",) and worker._intent_path("as14c").exists(), str(r))
        setup("as14d")
        cand("as14d", json.dumps({"intent": worker._gdelt_intent_identity("as14d"), "done_sha256": "0" * 64, "publication_id": "p"}))
        check("959as-14: a candidate of the CURRENT intent is not an earlier attempt's",
              worker._gdelt_candidate_is_earlier_attempt("as14d") is False)
    finally:
        worker._release_claim = o_rc
        for j in jobs:
            worker._intent_path(j).unlink(missing_ok=True)
            worker._gdelt_prepub_clear(j)
            worker._gdelt_candidate_clear(j)
            worker._gdelt_writer_path(j).unlink(missing_ok=True)


def test_959ap_11_local_pair_incomplete_has_a_recovery_route():
    import shutil
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    ran = []
    o_sh = worker.sh_group
    # 959as-9: hermetic. _run_gdelt_fetch clones the archive (through sh, which the sh_group stub
    # does not intercept) whenever archive-push is missing and an archive URL exists; with no URL
    # the clone is not attempted and the local-pair path is the one under test.
    o_au = worker._archive_url
    worker._archive_url = lambda: ""
    def _count(cmd, cwd=None, env=None, timeout=3600):
        ran.append(cmd); return _Res()
    worker.sh_group = _count
    def seed(jid, with_matches=False):
        wd = worker.OUT / jid
        shutil.rmtree(wd, ignore_errors=True)
        (wd / "gdelt-state").mkdir(parents=True); (wd / "gdelt-out").mkdir(parents=True)
        (wd / "gdelt-state" / "done.txt").write_text("a.gkg.csv.zip\n")
        _bound_config(wd)
        if with_matches:
            (wd / "gdelt-out" / "matches.jsonl").write_text("")
        return wd
    try:
        # confirmed missing match file, no published snapshot: the pair is quarantined and the intent released
        wd = seed("ap11a")
        r = worker._execute({"id": "ap11a", "job": fix})
        check("959ap-11: a confirmed missing match file takes the retry path (incomplete), filter not run",
              r == "incomplete" and ran == [], str((r, ran)))
        check("959ap-11: the unusable pair is set aside so the retry can reacquire (no live state/out)",
              not (wd / "gdelt-state").exists() and not (wd / "gdelt-out").exists())
        check("959ap-11: the intent is released", not worker._intent_path("ap11a").exists())
        # a ledger that cannot be read is NOT confirmed missing: non-destructive retry, pair untouched
        wd = seed("ap11b")
        real_rt = Path.read_text
        faults = []
        def rt(self, *a_, **k_):
            if self.name == "done.txt" and "ap11b" in str(self):
                faults.append(str(self))     # 959as-10: record that the injected fault fired
                raise OSError("EIO reading the ledger (test)")
            return real_rt(self, *a_, **k_)
        Path.read_text = rt
        try:
            r2 = worker._execute({"id": "ap11b", "job": fix})
        finally:
            Path.read_text = real_rt
        check("959as-10: the injected ledger read fault fired (the ledger read was reached)", len(faults) >= 1, str((faults, r2)))
        check("959au au-12: the unreadable ledger leaves the job retryable: incomplete, no filter launch, intent released (not pending)",
              r2 == "incomplete" and ran == [] and worker._done_or_pending("ap11b") is False,
              str((r2, ran, worker._done_or_pending("ap11b"))))
        check("959ap-11: an unreadable ledger keeps the pair in place (non-destructive retry)",
              (wd / "gdelt-state" / "done.txt").exists() and (wd / "gdelt-out").exists(), str(r2))
        # a present zero-byte matches file is a complete pair: the filter runs
        ran.clear(); seed("ap11c", with_matches=True)
        worker._execute({"id": "ap11c", "job": fix})
        check("959ap-11: a present zero-byte match file still passes (filter runs)", len(ran) == 1, str(ran))
    finally:
        worker.sh_group = o_sh
        worker._archive_url = o_au
        for j in ("ap11a", "ap11b", "ap11c"):
            worker._intent_path(j).unlink(missing_ok=True)


@_git_isolated
def test_959cc_remote_claim_fencing():
    """959cc F7/F9: the admitted attempt is validated against a FRESH fetch of
    origin/queue. A peer that replaces the attempt remotely (from a separate checkout;
    the old worker's checkout is NOT updated, as when its refresh pushes fail) stops
    the old attempt from publishing or writing completion. The no-replacement control
    still owns the claim."""
    base = Path(_test_tmp.mkdtemp(prefix="gdelt-bus-cc7-"))
    bare, seed = base / "bare.git", base / "seed"
    _git("init", "--bare", "-b", "queue", str(bare))
    _git("init", "-b", "queue", str(seed))
    (seed / "queue" / "claims").mkdir(parents=True)
    me = os.uname().nodename
    for jid in ("cc7-own", "cc7-repl"):
        (seed / "queue" / "claims" / (jid + ".json")).write_text(
            json.dumps({"worker": me, "attempt": "A1"}))
    _git("add", "-A", cwd=seed); _git("commit", "-m", "seed", cwd=seed)
    _git("push", str(bare), "queue:queue", cwd=seed)
    bus = base / "bus"
    _git("clone", "--branch", "queue", str(bare), str(bus))
    _git("config", "user.name", "t", cwd=bus); _git("config", "user.email", "t@example.invalid", cwd=bus)
    o_bus, o_att = worker.BUS, dict(worker._ADMITTED_ATTEMPT)
    out = {}
    try:
        worker.BUS = bus
        worker._ADMITTED_ATTEMPT.clear()
        worker._ADMITTED_ATTEMPT.update({"cc7-own": "A1", "cc7-repl": "A1"})
        out["own_remote"] = worker._claim_still_owned_remote("cc7-own")
        # a peer replaces cc7-repl's attempt on origin from a SEPARATE checkout; the
        # old worker's bus checkout is NOT updated (its refresh pushes fail).
        _git("pull", "--no-rebase", "--no-edit", str(bare), "queue", cwd=seed)
        (seed / "queue" / "claims" / "cc7-repl.json").write_text(
            json.dumps({"worker": "peer", "attempt": "A2"}))
        _git("add", "-A", cwd=seed); _git("commit", "-m", "replacement", cwd=seed)
        _git("push", str(bare), "queue:queue", cwd=seed)
        out["local_stale"] = worker._claim_still_owned("cc7-repl")   # the local file still names A1
        out["repl_remote"] = worker._claim_still_owned_remote("cc7-repl")
        out["publish"] = worker.publish({"id": "cc7-repl", "job": "gdelt-fetch --start 1 --end 2"},
                                        worker.OUT / "cc7-repl", {})
        out["mark_done"] = worker._mark_done({"id": "cc7-repl", "job": "gdelt-fetch --start 1 --end 2"},
                                             "sha-cc7")
        out["receipt"] = bool(worker._receipt_paths("cc7-repl"))
        out["own_after"] = worker._claim_still_owned_remote("cc7-own")   # control
    finally:
        worker.BUS = o_bus
        worker._ADMITTED_ATTEMPT.clear()
        worker._ADMITTED_ATTEMPT.update(o_att)
    check("959cc F7/F9: the unreplaced attempt still owns the claim on a fresh fetch",
          out["own_remote"] is True, str(out))
    check("959cc F7/F9: premise: the local claim file lags the peer reclaim (stale A1)",
          out["local_stale"] is True, str(out))
    check("959cc F7/F9: a fresh fetch shows the replacement: not owned",
          out["repl_remote"] is False, str(out))
    check("959cc F7/F9: the superseded attempt publishes nothing",
          not out["publish"], str(out.get("publish")))
    check("959cc F7/F9: ... and writes no completion marker and no receipt",
          out["mark_done"] is False and out["receipt"] is False, str(out))
    check("959cc F7/F9: the no-replacement control still owns the claim after the peer push",
          out["own_after"] is True, str(out))
    src_pd = inspect.getsource(worker._publish_done)
    check("959cc F7/F9: the done-marker loop validates the admitted attempt against the fetched queue revision it extends",
          "_claim_admitted_on_fetched_queue(job_id, want=_want" in src_pd
          and "reset --hard refs/remotes/origin/queue" in src_pd, "publish_done source")
    src_pr = inspect.getsource(worker._publish_run)
    # 959dd F9: the substring-order assertion could not see a retry loop that re-pushes without rechecking
    # ownership. The guarantee is behavioural now: the initial check precedes the push, _publish_run hands
    # push_archive a claim-check callable bound to this job's remote claim, and push_archive itself rechecks
    # after each rebase and before every retry push (exercised in test_959dd_worker_findings).
    check("959cc F7/F9/F17: the archive push is fenced against a superseded attempt (initial check + callable)",
          "_claim_still_owned_remote" in src_pr and "still_owned=" in src_pr
          and src_pr.index("_claim_still_owned_remote") < src_pr.index("push_archive(arch,"),
          "publish_run source")
    check("959dd F9: push_archive accepts the claim-check callable and rechecks it twice per retry (after rebase, before push)",
          "still_owned" in inspect.signature(worker.push_archive).parameters
          and inspect.getsource(worker.push_archive).count("still_owned()") == 2, "push_archive source")


@_git_isolated
def test_959cc_worker_findings():
    """959cc: F8 claim/entry binding, F10 incomplete-landed deferral, F14 group-unreaped,
    F15 per-candidate compatibility, F16 deferred-job candidate reconciliation."""
    _fixtures_env()

    # ---- F8: claim admission is bound to the CURRENT queue entry ----
    jid8 = "cc8-job"
    d8b = Path(_test_tmp.mkdtemp())
    o_bus8, o_rq, o_dop, o_pb = worker.BUS, worker.read_queue, worker._done_or_pending, worker.push_bus
    out8 = {}
    try:
        worker.BUS = d8b
        worker._done_or_pending = lambda j: False
        worker.push_bus = lambda *a, **k: True
        worker.read_queue = lambda: [{"id": jid8, "job": "gdelt-fetch --start 3 --end 4"}]
        out8["changed"] = worker.claim({"id": jid8, "job": "gdelt-fetch --start 1 --end 2"})
        out8["written"] = (d8b / "queue" / "claims" / (jid8 + ".json")).exists()
        worker.read_queue = lambda: [{"id": jid8, "job": "gdelt-fetch --start 1 --end 2"}]
        out8["same"] = worker.claim({"id": jid8, "job": "gdelt-fetch --start 1 --end 2"})
        out8["cmd"] = json.loads((d8b / "queue" / "claims" / (jid8 + ".json")).read_text()).get("job")
    finally:
        worker.BUS, worker.read_queue, worker._done_or_pending, worker.push_bus = o_bus8, o_rq, o_dop, o_pb
    check("959cc F8: an entry that kept the id but changed the command is rejected, nothing claimed",
          out8["changed"] is False and not out8["written"], str(out8))
    check("959cc F8: the current entry command is claimed and written (control)",
          out8["same"] is True and out8["cmd"] == "gdelt-fetch --start 1 --end 2", str(out8))

    # ---- F10: a landed INCOMPLETE publication with no progress still defers ----
    jid10 = "cc10-job"
    d10b = Path(_test_tmp.mkdtemp())
    o_js10, o_probe10 = worker.JOB_STATE, worker._gdelt_candidate_probe
    try:
        worker.JOB_STATE = d10b
        c10 = worker._gdelt_candidate_path(jid10)
        c10.parent.mkdir(parents=True, exist_ok=True)
        c10.write_text(json.dumps({"publication_id": "pc1", "done_sha256": "c" * 64}))
        worker._gdelt_candidate_probe = lambda j: ("landed", "unfinished", "tip", 7, "pc1")
        # 959dd F16 (existing test changed): "no progress" means the verified total (7) does not exceed the
        # PRIOR saved total, so the saved high-water mark is seeded at 7 first; a verified total above the
        # saved one is progress (stalls reset, no deferral) and is covered in test_959dd_worker_findings.
        worker._gdelt_progress_path(jid10).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._gdelt_progress_path(jid10), json.dumps({"total": 7, "stalls": 0, "deferred_until": 0}))
        inc = [worker._gdelt_note_incomplete(jid10, 0) for _ in range(worker.GDELT_STALL_LIMIT)][-1]
        # 959de F-7936: re-seed IDENTICALLY (total=7, stalls=0) instead of clearing, so the only
        # variable between the cases is unfinished -> ok.
        worker._write_receipt(worker._gdelt_progress_path(jid10), json.dumps({"total": 7, "stalls": 0, "deferred_until": 0}))
        worker._gdelt_candidate_probe = lambda j: ("landed", "ok", "tip", 7, "pc1")
        fin = [worker._gdelt_note_incomplete(jid10, 0) for _ in range(worker.GDELT_STALL_LIMIT)][-1]
    finally:
        worker.JOB_STATE, worker._gdelt_candidate_probe = o_js10, o_probe10
        _sh.rmtree(d10b, ignore_errors=True)
    check("959cc F10: a landed INCOMPLETE publication with no progress still receives deferred_until",
          inc and inc.get("deferred_until", 0) > 0, str(inc))
    check("959cc F10: ... and its published progress is recorded",
          inc and inc.get("total") == 7, str(inc))
    check("959cc F10: a landed FINAL publication keeps the completion-reconciliation exemption",
          fin and fin.get("deferred_until") == 0, str(fin))

    # ---- F14: a timeout with the group NOT confirmed empty is a retryable no-publish outcome ----
    job = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    def runner_unreaped(cmd):
        e = _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
        e.group_empty = False   # a member survived SIGKILL
        raise e
    res14, _seen14 = _run_capture({"id": "cc14", "job": job}, worker.OUT / "t959cc-14", runner_unreaped)
    check("959cc F14: a surviving filter group is group-unreaped (retryable), not a published timeout",
          res14 == {"gdelt-fetch": "group-unreaped"}, str(res14))
    check("959cc F14: group-unreaped is a no-publish outcome (no resume point, no staged rows)",
          worker._gdelt_no_publish("group-unreaped"), str(worker.GDELT_NO_PUBLISH))
    # 959dd F10: the same timeout over a BOUND checkpoint holding a completed row. group_empty=False must
    # stage NOTHING (zero staging calls); the identical run with group_empty=True must reach staging (the spy
    # sees the valid timeout), so the zero in the first case is not a vacuous result.
    def seeded_runner(group_empty):
        def r_(cmd):
            st_ = Path(_tok(cmd, "--state")); out_ = Path(_tok(cmd, "--out"))
            st_.mkdir(parents=True, exist_ok=True); out_.mkdir(parents=True, exist_ok=True)
            dg_ = worker._gdelt_input_digests()
            (st_ / "config.json").write_text(json.dumps({
                dg_["config.json"][0]: dg_["config.json"][1], "start": "20240501000000",
                "end": "20240501000000", "out": os.path.realpath(str(out_))}))
            (st_ / "done.txt").write_text("f1\n")
            (out_ / "matches.jsonl").write_text(json.dumps({"file": "f1", "stream": "english"}) + "\n")
            e = _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
            e.group_empty = group_empty
            raise e
        return r_
    staged_calls = []
    o_rs = worker._gdelt_reconcile_staged
    def spy_rs(*a_, **k_):
        staged_calls.append(1)
        return o_rs(*a_, **k_)
    worker._gdelt_reconcile_staged = spy_rs
    try:
        res10a, _ = _run_capture({"id": "dd10a", "job": job}, worker.OUT / "t959dd-10a", seeded_runner(False))
        n_unreaped = len(staged_calls)
        res10b, _ = _run_capture({"id": "dd10b", "job": job}, worker.OUT / "t959dd-10b", seeded_runner(True))
        n_empty = len(staged_calls) - n_unreaped
    finally:
        worker._gdelt_reconcile_staged = o_rs
    check("959dd F10: group_empty=False with a bound checkpoint stages nothing and stays group-unreaped",
          n_unreaped == 0 and res10a == {"gdelt-fetch": "group-unreaped"}, str((n_unreaped, res10a)))
    check("959dd F10: the same checkpoint with group_empty=True reaches staging (the spy sees the valid timeout)",
          n_empty >= 1 and res10b.get("gdelt-fetch") == "timeout", str((n_empty, res10b)))

    # ---- F15: per-candidate mode/window compatibility before progress ranking ----
    _ensure_remote()
    win_a = ("20240501000000", "20240501000000")
    win_b = ("20240601000000", "20240601000000")
    _make_archive_run("2026-11-28", "100000", "a", "cc15", "f1\nf2\n", window=win_a)
    _make_archive_run("2026-11-29", "100000", "b", "cc15", "f1\nf2\nf3\n", window=win_b)
    arch15 = worker.ROOT / "archive-push"
    pick15 = worker._gdelt_pick_published(arch15, "cc15", "fixtures", window=win_a)
    check("959cc F15: the compatible lower-progress run wins over a higher-progress run of another window",
          pick15 is not None and pick15[0].endswith("100000__a__cc15"), str(pick15 and pick15[0]))
    mm = None
    try:
        worker._gdelt_pick_published(arch15, "cc15", "fixtures", window=("20240701000000", "20240701000000"))
    except worker.GdeltRestoreMismatch as e:
        mm = str(e)
    check("959cc F15: GdeltRestoreMismatch is raised only when NO candidate is compatible",
          mm is not None and "cc15" in mm, str(mm))
    src_pk = inspect.getsource(worker._gdelt_pick_published_ranked)
    check("959cc F15: compatibility is decided inside the candidate loop, before ranking",
          src_pk.index("_incompat") < src_pk.index("_cands.sort("), "pick source")

    # ---- F16: a deferred job reconciles its retained candidate without acquisition ----
    jid16 = "cc16-job"
    d16 = Path(_test_tmp.mkdtemp())
    o_js16, o_probe16, o_md16, o_att16 = (worker.JOB_STATE, worker._gdelt_candidate_probe,
                                          worker._mark_done, dict(worker._ADMITTED_ATTEMPT))
    out16 = {}
    try:
        worker.JOB_STATE = d16
        cand16 = worker._gdelt_candidate_path(jid16)
        cand16.parent.mkdir(parents=True, exist_ok=True)
        prec16 = worker._gdelt_progress_path(jid16)
        calls = {}
        worker._mark_done = lambda job_, sha, extra=None, attempt=None, recover=False: calls.setdefault("done", (job_["id"], sha)) or True

        # landed final: done now, candidate and progress cleared
        cand16.write_text(json.dumps({"publication_id": "pp1", "done_sha256": "b" * 64}))
        prec16.parent.mkdir(parents=True, exist_ok=True)
        prec16.write_text(json.dumps({"total": 3, "stalls": 3,
                                      "deferred_until": worker.time.time() + 600}))
        worker._gdelt_candidate_probe = lambda j: ("landed", "ok", "tip16", 9, "pp1")
        r = worker._gdelt_reconcile_deferred({"id": jid16, "job": "gdelt-fetch --start 1 --end 2"})
        out16["final"] = (r[0], calls.get("done"), cand16.exists(), prec16.exists())

        # landed incomplete: progress refreshed, candidate kept, never done
        calls.clear()
        cand16.write_text(json.dumps({"publication_id": "pp1", "done_sha256": "b" * 64}))
        worker._gdelt_candidate_probe = lambda j: ("landed", "unfinished", "tip17", 5, "pp1")
        r = worker._gdelt_reconcile_deferred({"id": jid16, "job": "gdelt-fetch --start 1 --end 2"})
        out16["incomplete"] = (r[0], "done" in calls, cand16.exists())

        # absent (verified): the fetch deferral stands, nothing done or cleared
        calls.clear()
        worker._gdelt_candidate_probe = lambda j: ("absent",)
        r = worker._gdelt_reconcile_deferred({"id": jid16, "job": "gdelt-fetch --start 1 --end 2"})
        out16["absent"] = (r[0], "done" in calls, cand16.exists())
    finally:
        worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done = o_js16, o_probe16, o_md16
        worker._ADMITTED_ATTEMPT.clear()
        worker._ADMITTED_ATTEMPT.update(o_att16)
        _sh.rmtree(d16, ignore_errors=True)
    check("959cc F16: a landed FINAL publication completes the deferred job and clears the candidate",
          out16["final"] == ("landed", (jid16, "tip16"), False, False), str(out16))
    check("959cc F16: a landed INCOMPLETE publication refreshes progress but is never done",
          out16["incomplete"] == ("landed", False, True), str(out16))
    check("959cc F16: a verified-absent candidate leaves the fetch deferral untouched",
          out16["absent"] == ("absent", False, True), str(out16))


@_git_isolated
def test_959df_worker_findings():
    """959df (PR #959 review R244): R244-05/09 pick excludes config-less / out-less candidates,
    R244-06 verified-absent claim keeps the recovery record, R244-07 done_streams.txt validation,
    R244-08 missing done ledger is unknown, R244-10 probe returns the producing attempt,
    R244-11 run-path command check."""
    _fixtures_env()
    fixw = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    _ensure_remote()
    win = ("20240501000000", "20240501000000")
    dg = worker._gdelt_input_digests()
    arch = worker.ROOT / "archive-push"
    good_cfg = {"config.json": {"start": win[0], "end": win[1]}}

    # ---- R244-05: a config-less candidate cannot win the progress pick when a window is set ----
    _make_archive_run("2026-11-26", "120000", "a", "df05", "f1\nf2\nf3\n", window=win, config={})
    _make_archive_run("2026-11-27", "120000", "b", "df05", "f1\n", window=win, config=good_cfg)
    pk = worker._gdelt_pick_published(arch, "df05", "fixtures", window=win, digests=dg)
    check("959df R244-05: the config-less higher-progress run is excluded; the compatible lower-progress run wins",
          pk is not None and pk[0].endswith("120000__b__df05"), str(pk and pk[0]))
    _make_archive_run("2026-11-26", "120000", "a", "df05s", "f1\nf2\n", window=win, config={})
    mm = None
    try:
        worker._gdelt_pick_published(arch, "df05s", "fixtures", window=win, digests=dg)
    except worker.GdeltRestoreMismatch as e:
        mm = str(e)
    check("959df R244-05: when every candidate is config-less the pick reports a mismatch (not a doomed restore)",
          mm is not None, str(mm))

    # ---- R244-09: a candidate whose config has no (or an empty) out cannot win the pick ----
    _make_archive_run("2026-11-26", "130000", "a", "df09", "f1\nf2\nf3\n", window=win, config=good_cfg, omit_out=True)
    _make_archive_run("2026-11-27", "130000", "b", "df09", "f1\n", window=win, config=good_cfg)
    pk9 = worker._gdelt_pick_published(arch, "df09", "fixtures", window=win, digests=dg)
    check("959df R244-09: the out-less higher-progress run is excluded; the run with an out binding wins",
          pk9 is not None and pk9[0].endswith("130000__b__df09"), str(pk9 and pk9[0]))
    empty_out = {"config.json": {"start": win[0], "end": win[1], "out": ""}}
    _make_archive_run("2026-11-28", "130000", "c", "df09e", "f1\nf2\n", window=win, config=empty_out)
    _make_archive_run("2026-11-27", "130000", "d", "df09e", "f1\n", window=win, config=good_cfg)
    pk9e = worker._gdelt_pick_published(arch, "df09e", "fixtures", window=win, digests=dg)
    check("959df R244-09: an empty out string is excluded the same way",
          pk9e is not None and pk9e[0].endswith("130000__d__df09e"), str(pk9e and pk9e[0]))

    # ---- R244-06: a verified-absent claim is not 'superseded'; the recovery record stays ----
    jid6 = "df06-job"
    d6, js6 = Path(_test_tmp.mkdtemp()), Path(_test_tmp.mkdtemp())
    o = (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt, worker._publish_done,
         worker._ensure_pub_clone, worker._pub_ok, worker._pub_remote_record, dict(worker._ADMITTED_ATTEMPT))
    pubs = []
    st6 = {"remote": (None, False)}
    try:
        worker._completion_dirs = lambda: [d6]
        worker.JOB_STATE = js6
        worker._remote_claim_attempt = lambda j: st6["remote"]
        worker._publish_done = lambda j, rec, attempts=None, **k: pubs.append(rec) or True
        worker._ensure_pub_clone = lambda: True
        worker._pub_ok = lambda *a, **k: True
        worker._pub_remote_record = lambda rel: (True, None)
        worker._ADMITTED_ATTEMPT[jid6] = "A1"
        worker._mark_done({"id": jid6, "job": fixw}, "sha6")      # queue unreadable: staged receipt, not recovered
        worker._ADMITTED_ATTEMPT.clear()
        rp = d6 / (jid6 + ".json")
        _rec6 = rp.read_text()
        st6["remote"] = (None, True)                               # verified absent: claim reaped
        check("959df R244-06: the remote check reports 'absent', not 'superseded', for a reaped claim",
              worker._claim_still_owned_remote(jid6, want="A1") is False
              and worker._REMOTE_CLAIM_VERDICT.get(jid6) == "absent", str(worker._REMOTE_CLAIM_VERDICT.get(jid6)))
        worker.flush_pending_done()
        # 959dh F8: R244-06's "keep it, publish nothing" left a reaped claim's receipt pending forever.
        # A verified-absent claim is recovered instead: the receipt's own bytes are delivered with
        # allow_absent, so _publish_done still refuses a revision that carries another attempt.
        check("959dh F8: a verified-absent claim recovers the receipt's delivery instead of keeping it forever",
              not rp.exists() and pubs == [_rec6], str((rp.exists(), pubs)))
        st6["remote"] = ("B1", True)                               # a live replacement attempt
        rp.write_text(_rec6)                                       # the same pending receipt, again
        worker._VERIFIED_DONE.discard(jid6)                        # the recovered delivery cleared this gate
        worker.flush_pending_done()
        check("959df R244-06: control: a live replacement claim still drops the receipt without publishing",
              not rp.exists() and len(pubs) == 1, str((rp.exists(), pubs)))
    finally:
        (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt, worker._publish_done,
         worker._ensure_pub_clone, worker._pub_ok, worker._pub_remote_record) = o[:7]
        worker._ADMITTED_ATTEMPT.clear(); worker._ADMITTED_ATTEMPT.update(o[7])
        worker._VERIFIED_DONE.discard(jid6)

    # ---- R244-07: done_streams.txt is validated like the filter does ----
    def ds(content):
        dd = Path(_test_tmp.mkdtemp())
        if content is not None:
            (dd / "done_streams.txt").write_bytes(content)
        return worker._gdelt_retry_ledgers_ok(dd)
    check("959df R244-07: valid stream bindings pass", ds(b"a english\nb translation\n") is True)
    check("959df R244-07: an unrecognised stream value is refused (filter: InvalidStreamValue, exit 75)",
          ds(b"a englis\n") is False)
    check("959df R244-07: a non-UTF-8 complete record is refused (filter: InvalidUtf8Record, exit 75)",
          ds(b"a english\n\xff\n") is False)
    check("959df R244-07: an unterminated bad tail stays eligible", ds(b"a english\nb englis") is True)
    check("959df R244-07: a missing legacy ledger stays eligible", ds(None) is True)
    _make_archive_run("2026-11-26", "140000", "a", "df07", "f1\n", window=win, config=good_cfg,
                      extra_state={"done_streams.txt": "f1 englis\n"})
    run7 = worker._gdelt_pick_published(arch, "df07", "fixtures", window=win)
    st7, out7 = Path(_test_tmp.mkdtemp()) / "st", Path(_test_tmp.mkdtemp()) / "out"
    mm7 = None
    try:
        worker._gdelt_restore_remote(arch, "df07", st7, out7, mode="fixtures", window=win, digests=dg)
    except worker.GdeltRestoreMismatch as e:
        mm7 = str(e)
    check("959df R244-07: restoring a checkpoint with a bad done_streams.txt is refused before install",
          mm7 is not None and not st7.exists(), str(mm7))

    # ---- R244-08: a missing done ledger is unknown (None); present-empty reconciles ----
    dd8 = Path(_test_tmp.mkdtemp())
    check("959df R244-08: a missing done ledger is None (unknown)", worker._gdelt_done_names(dd8, "done.txt") is None)
    (dd8 / "done.txt").write_text("")
    check("959df R244-08: a present-empty ledger is the empty set (authoritative)",
          worker._gdelt_done_names(dd8, "done.txt") == set())
    (dd8 / "done.txt.unreconciled").write_text("")
    check("959df R244-08: the filter's .unreconciled sidecar also means unknown",
          worker._gdelt_done_names(dd8, "done.txt") is None)
    rows = Path(_test_tmp.mkdtemp()) / "matches.jsonl"
    rows.write_text('{"file": "zzz"}\n')
    dst = Path(_test_tmp.mkdtemp()) / "matches.jsonl"
    worker._gdelt_copy_matches_trimmed(rows, dst, worker._gdelt_done_names(Path(_test_tmp.mkdtemp()), "done.txt"))
    check("959df R244-08: staging with a missing done.txt publishes the committed rows, not an empty copy",
          dst.read_text() == '{"file": "zzz"}\n', repr(dst.read_text()))
    dst2 = Path(_test_tmp.mkdtemp()) / "matches.jsonl"
    worker._gdelt_copy_matches_trimmed(rows, dst2, set())
    check("959df R244-08: control: a present-empty done set still drops rows of unmarked files",
          dst2.read_text() == "", repr(dst2.read_text()))

    # ---- R244-10: the probe returns the producing claim attempt; no failable re-read ----
    jid10 = "df10-job"
    worker._gdelt_progress_clear(jid10)
    cp = worker._gdelt_candidate_path(jid10); cp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps({"done_sha256": worker._gdelt_done_digest(b"f1\n"), "status": "ok",
                              "mode": "fixtures", "publication_id": "pid-df10", "claim_attempt": "A-prod"}))
    _make_archive_run("2026-11-26", "150000", "x", jid10, "f1\n", matches="", window=win,
                      manifest={"publication_id": "pid-df10", "tools": {"gdelt-fetch": "ok"},
                                "gdelt_fetch": {"files_done": 1}})
    pr = worker._gdelt_candidate_probe(jid10)
    check("959df R244-10: the landed probe result carries the producing claim attempt",
          pr[0] == "landed" and len(pr) == 6 and pr[5] == "A-prod", str(pr))
    d10 = Path(_test_tmp.mkdtemp())
    o_js, o_probe, o_md = worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done
    calls = []
    try:
        worker.JOB_STATE = d10
        worker._mark_done = lambda job_, sha, extra=None, attempt=None, recover=False: calls.append((sha, attempt, recover)) or True
        c10 = worker._gdelt_candidate_path(jid10); c10.parent.mkdir(parents=True, exist_ok=True)
        c10.write_text("{ not json")      # the re-read would fail
        worker._gdelt_candidate_probe = lambda j: ("landed", "ok", "tipP", 3, "pid-df10", "A-prod")
        worker._gdelt_reconcile_deferred({"id": jid10, "job": fixw})
        check("959df R244-10: a failing candidate re-read cannot turn the completion into attempt=None (uses the probe's attempt)",
              calls == [("tipP", "A-prod", True)], str(calls))
        calls.clear()
        c10.write_text("{ not json")
        worker._gdelt_candidate_probe = lambda j: ("landed", "ok", "tipP", 3, "pid-df10")   # legacy shape
        r10 = worker._gdelt_reconcile_deferred({"id": jid10, "job": fixw})
        check("959df R244-10: legacy probe shape + failed re-read fails CLOSED (nothing marked done, candidate kept)",
              calls == [] and r10 == ("unknown",) and c10.exists(), str((calls, r10)))
    finally:
        worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done = o_js, o_probe, o_md

    # ---- R244-11: the run path checks the command before marking done with a found publication ----
    check("959df R244-11: helper: a recorded job with another command is a mismatch",
          (worker._GDELT_PROBE_JOB.__setitem__("hx", {"id": "hx", "job": "a"}) or worker._gdelt_probe_job_mismatch("hx", "b")) is True)
    check("959df R244-11: helper: the same command, or no recorded job, is not",
          (worker._GDELT_PROBE_JOB.__setitem__("hx", {"id": "hx", "job": "a"}) or worker._gdelt_probe_job_mismatch("hx", "a")) is False
          and worker._gdelt_probe_job_mismatch("hx-unset", "a") is False)
    jid11 = "df11-job"
    worker._gdelt_progress_clear(jid11)
    d11 = Path(_test_tmp.mkdtemp())
    o_pub, o_run, o_md, o_probe, o_js = worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._gdelt_candidate_probe, worker.JOB_STATE
    ran, marked = [], []
    try:
        worker.JOB_STATE = d11
        worker.publish = lambda job, wd, m: "sha-df11"
        worker.run_gdelt_fetch = lambda job, wd: ran.append(1) or {"gdelt-fetch": "ok"}
        worker._mark_done = lambda job_, sha, extra=None, attempt=None, recover=False: marked.append(sha) or True
        c11 = worker._gdelt_candidate_path(jid11); c11.parent.mkdir(parents=True, exist_ok=True)
        c11.write_text(json.dumps({"publication_id": "pid-may", "done_sha256": "b" * 64}))
        june = fixw.replace("20240501000000 --end 20240501000000", "20240601000000 --end 20240601000000")
        def probe_may(j):
            worker._GDELT_PROBE_JOB[j] = {"id": j, "job": fixw}      # May's command produced this publication
            return ("landed", "ok", "tipMAY", 9, "pid-may", "A-may")
        worker._gdelt_candidate_probe = probe_may
        worker._execute({"id": jid11, "job": june})                 # the queue entry is now June's command
        check("959df R244-11: May's publication is NOT marked done for the June entry, and June actually runs",
              "tipMAY" not in marked and ran == [1], str((marked, ran)))
        check("959df R244-11: the stale candidate is dropped", not c11.exists())
        ran.clear(); marked.clear()
        c11b = worker._gdelt_candidate_path(jid11 + "b")
        c11b.write_text(json.dumps({"publication_id": "pid-may", "done_sha256": "b" * 64}))
        def probe_same(j):
            worker._GDELT_PROBE_JOB[j] = {"id": j, "job": fixw}
            return ("landed", "ok", "tipSAME", 9, "pid-may", "A-may")
        worker._gdelt_candidate_probe = probe_same
        worker._execute({"id": jid11 + "b", "job": fixw})
        check("959df R244-11: control: the same command still completes from the landed publication without re-running",
              marked == ["tipSAME"] and ran == [], str((marked, ran)))
    finally:
        worker.publish, worker.run_gdelt_fetch, worker._mark_done, worker._gdelt_candidate_probe, worker.JOB_STATE = o_pub, o_run, o_md, o_probe, o_js


@_git_isolated
def test_959dd_worker_findings():
    """959dd: F9/F14 push_archive claim recheck, F11 stale-digest candidates, F12 deferred verdict records,
    F13 unverifiable-queue receipt, F15 retry-ledger UTF-8, F16 probe progress, F17 deferred reconcile job match,
    F18 group-unreaped retention, F19 producing-claim binding."""
    _fixtures_env()
    fixw = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"

    # ---- F9/F14: push_archive rechecks ownership after each rebase and before every retry push ----
    arch14 = Path(_test_tmp.mkdtemp())
    def run_pa(owned_seq, with_cb=True, push_rc=(1, 0)):
        st = {"pushes": 0, "rebases": 0, "owned_calls": 0}
        def fake_sh(cmd, *a, **k):
            if "rev-parse --show-toplevel" in cmd:
                return _Res(0, str(arch14) + "\n")
            if " push origin archive" in cmd:
                rc = push_rc[min(st["pushes"], len(push_rc) - 1)]
                st["pushes"] += 1
                return _Res(rc)
            if " rebase refs/remotes/origin/archive" in cmd:
                st["rebases"] += 1
                return _Res(0)
            return _Res(0)
        def owned():
            v = owned_seq[min(st["owned_calls"], len(owned_seq) - 1)]
            st["owned_calls"] += 1
            return v
        o_sh = worker.sh
        worker.sh = fake_sh
        try:
            r = worker.push_archive(arch14, still_owned=owned) if with_cb else worker.push_archive(arch14)
        finally:
            worker.sh = o_sh
        return r, st
    r_first, st_first = run_pa([False])
    check("959de ARCH-2/F-3982: a claim lost before the FIRST push blocks that push (no push, False)",
          r_first is False and st_first["pushes"] == 0 and st_first["owned_calls"] == 1, str((r_first, st_first)))
    r_lost, st_lost = run_pa([True, False])
    check("959dd F14: ownership lost after the rebase: no retry push, False, the rebased commit stays local",
          r_lost is False and st_lost["pushes"] == 1 and st_lost["rebases"] == 1, str((r_lost, st_lost)))
    r_ok, st_ok = run_pa([True])
    check("959dd F14: ownership held: the retry push runs, and it was rechecked after the rebase and before the push",
          r_ok is True and st_ok["pushes"] == 2 and st_ok["owned_calls"] == 3, str((r_ok, st_ok)))
    r_late, st_late = run_pa([True, True, False])
    check("959dd F14: ownership lost between the rebase check and the retry push still blocks that push",
          r_late is False and st_late["pushes"] == 1, str((r_late, st_late)))
    r_leg, st_leg = run_pa([], with_cb=False)
    check("959dd F14: without a callable the legacy retry behaviour is unchanged",
          r_leg is True and st_leg["pushes"] == 2, str((r_leg, st_leg)))

    # ---- F13: an unreadable queue stages a receipt (with its attempt) instead of losing the result ----
    jid13 = "dd13-job"
    d13, js13 = Path(_test_tmp.mkdtemp()), Path(_test_tmp.mkdtemp())
    o = (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt, worker._publish_done,
         worker._ensure_pub_clone, worker._pub_ok, worker._pub_remote_record, dict(worker._ADMITTED_ATTEMPT))
    pubs = []
    state13 = {"remote": (None, False)}
    try:
        worker._completion_dirs = lambda: [d13]
        worker.JOB_STATE = js13
        worker._remote_claim_attempt = lambda j: state13["remote"]
        worker._publish_done = lambda j, rec, attempts=None, **k: pubs.append(rec) or True
        worker._ensure_pub_clone = lambda: True
        worker._pub_ok = lambda *a, **k: True
        worker._pub_remote_record = lambda rel: (True, None)
        worker._ADMITTED_ATTEMPT[jid13] = "A1"
        ok13 = worker._mark_done({"id": jid13, "job": fixw}, "sha13")
        rec13 = json.loads((d13 / (jid13 + ".json")).read_text()) if (d13 / (jid13 + ".json")).exists() else None
        check("959dd F13: an unreadable queue stages the receipt with its producing attempt and publishes nothing yet",
              ok13 is False and pubs == [] and rec13 is not None and rec13.get("attempt") == "A1"
              and rec13.get("archive") == "sha13", str((ok13, pubs, rec13)))
        worker.flush_pending_done()
        check("959dd F13: replay while the queue is still unreadable keeps the receipt and publishes nothing",
              pubs == [] and (d13 / (jid13 + ".json")).exists(), str(pubs))
        state13["remote"] = ("B1", True)    # a peer reclaimed the job
        worker.flush_pending_done()
        check("959dd F13: replay after a verified peer reclaim never publishes (a peer's record is never overwritten)",
              pubs == [] and jid13 not in worker._VERIFIED_DONE, str((pubs, jid13 in worker._VERIFIED_DONE)))
        # a fresh receipt for the replay-after-access-returns case
        worker._ADMITTED_ATTEMPT[jid13] = "A1"
        state13["remote"] = (None, False)
        worker._mark_done({"id": jid13, "job": fixw}, "sha13")
        worker._ADMITTED_ATTEMPT.clear()          # a restart: nothing admitted in memory
        state13["remote"] = ("A1", True)
        worker.flush_pending_done()
        check("959dd F13: once queue access returns and the attempt still owns the claim, the receipt is delivered",
              len(pubs) == 1 and json.loads(pubs[0]).get("attempt") == "A1"
              and not (d13 / (jid13 + ".json")).exists(), str((pubs, list(d13.iterdir()))))
    finally:
        (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt, worker._publish_done,
         worker._ensure_pub_clone, worker._pub_ok, worker._pub_remote_record) = o[:7]
        worker._ADMITTED_ATTEMPT.clear(); worker._ADMITTED_ATTEMPT.update(o[7])
        worker._VERIFIED_DONE.discard(jid13)
        _sh.rmtree(d13, ignore_errors=True); _sh.rmtree(js13, ignore_errors=True)

    # ---- F19: completion bound to the PRODUCING claim after a restart (nothing admitted in memory) ----
    jid19 = "dd19-job"
    d19, js19 = Path(_test_tmp.mkdtemp()), Path(_test_tmp.mkdtemp())
    o = (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt, worker._publish_done,
         worker._local_claim_attempt, dict(worker._ADMITTED_ATTEMPT))
    pubs19 = []
    try:
        worker._completion_dirs = lambda: [d19]
        worker.JOB_STATE = js19
        worker._publish_done = lambda j, rec, attempts=None, **k: pubs19.append(rec) or True
        worker._ADMITTED_ATTEMPT.clear()
        worker._local_claim_attempt = lambda j: "B1"          # the peer's claim is now on the bus
        worker._remote_claim_attempt = lambda j: ("B1", True)
        blocked = worker._mark_done({"id": jid19, "job": fixw}, "sha19", attempt="A1")
        legacy = None
        check("959dd F19: after a restart a reclaimed claim blocks the completion named by the PRODUCING attempt",
              blocked is False and pubs19 == [] and not list(d19.glob("*.json")), str((blocked, pubs19)))
        worker._local_claim_attempt = lambda j: "A1"
        worker._remote_claim_attempt = lambda j: ("A1", True)
        owned = worker._mark_done({"id": jid19, "job": fixw}, "sha19", attempt="A1")
        check("959dd F19: ... and the producing attempt, still owning the claim, completes normally",
              owned is True and len(pubs19) == 1, str((owned, pubs19)))
        src_adm = inspect.getsource(worker._gdelt_reconcile_landed)
        check("959dd F19: admission recovery passes the retained claim attempt into the completion check",
              "attempt=rec_claim" in src_adm
              and "_gdelt_reconcile_landed(" in inspect.getsource(
                  worker._gdelt_reconcile_at_admission), "admission source")
    finally:
        (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt, worker._publish_done,
         worker._local_claim_attempt) = o[:5]
        worker._ADMITTED_ATTEMPT.clear(); worker._ADMITTED_ATTEMPT.update(o[5])
        worker._VERIFIED_DONE.discard(jid19)
        _sh.rmtree(d19, ignore_errors=True); _sh.rmtree(js19, ignore_errors=True)

    # ---- F11: stale-digest candidates are excluded before progress ranking ----
    _ensure_remote()
    win = ("20240501000000", "20240501000000")
    dg = worker._gdelt_input_digests()
    stale_cfg = {"config.json": {"start": win[0], "end": win[1], dg["config.json"][0]: "0" * 64}}
    cur_cfg = {"config.json": {"start": win[0], "end": win[1]}}
    _make_archive_run("2026-11-26", "100000", "a", "dd11", "f1\nf2\nf3\n", window=win, config=stale_cfg)
    _make_archive_run("2026-11-27", "100000", "b", "dd11", "f1\n", window=win, config=cur_cfg)
    arch11 = worker.ROOT / "archive-push"
    pk = worker._gdelt_pick_published(arch11, "dd11", "fixtures", window=win, digests=dg)
    check("959dd F11: the compatible lower-progress current-digest run wins over the higher-progress stale-digest run",
          pk is not None and pk[0].endswith("100000__b__dd11"), str(pk and pk[0]))
    pk_old = worker._gdelt_pick_published(arch11, "dd11", "fixtures", window=win)
    check("959dd F11: control: without digests the higher-progress run still ranks first (mode/window filtering unchanged)",
          pk_old is not None and pk_old[0].endswith("100000__a__dd11"), str(pk_old and pk_old[0]))
    _make_archive_run("2026-11-26", "100000", "a", "dd11s", "f1\nf2\n", window=win, config=stale_cfg)
    mm11 = None
    try:
        worker._gdelt_pick_published(arch11, "dd11s", "fixtures", window=win, digests=dg)
    except worker.GdeltRestoreMismatch as e:
        mm11 = str(e)
    check("959dd F11: when every candidate is stale-digest the restore is refused as a mismatch",
          mm11 is not None and "digest" in mm11, str(mm11))

    # ---- 959de F-5309: the exact-config rule is applied BEFORE ranking ----
    dkey_c, dwant_c = dg["config.json"]
    extra_cfg = {"config.json": {"start": win[0], "end": win[1], dkey_c: dwant_c, "extra": 1}}
    good_cfg = {"config.json": {"start": win[0], "end": win[1], dkey_c: dwant_c}}
    _make_archive_run("2026-11-26", "110000", "a", "de53", "f1\nf2\nf3\n", window=win, config=extra_cfg)
    _make_archive_run("2026-11-27", "110000", "b", "de53", "f1\n", window=win, config=good_cfg)
    pk53 = worker._gdelt_pick_published(arch11, "de53", "fixtures", window=win, digests=dg)
    check("959de F-5309: a higher-progress checkpoint with an extra config key is skipped; the compatible lower-progress run wins",
          pk53 is not None and pk53[0].endswith("110000__b__de53"), str(pk53 and pk53[0]))

    # ---- 959de F-8165/F-671/F-9663: the REAL _publish_done binds the attempt (no stub) ----
    class _R2:
        def __init__(self, rc=0, out=""):
            self.returncode, self.stdout, self.stderr = rc, out, ""
    o2 = (worker._ensure_pub_clone, worker._pub_ok, worker._pub_git, worker._pub_remote_record, dict(worker._ADMITTED_ATTEMPT))
    st2 = {"claim": "B1", "listed": True}
    try:
        worker._ADMITTED_ATTEMPT.clear()   # a restart: nothing admitted in memory
        worker._ensure_pub_clone = lambda: True
        worker._pub_ok = lambda *a, **k: True
        def _pg(cmd, timeout=60):
            if cmd.startswith("ls-tree"):
                return _R2(0, "queue/claims/de-job.json\n" if st2["listed"] else "")
            if cmd.startswith("show"):
                return _R2(0, json.dumps({"attempt": st2["claim"]}))
            return _R2(0, "")
        worker._pub_git = _pg
        rec_a1 = json.dumps({"worker": "w", "at": "t", "job": "j", "archive": "a", "id": "de-job", "attempt": "A1"})
        worker._pub_remote_record = lambda rel: (True, rec_a1)   # identical marker already on origin: success if reached
        st2["claim"] = "B1"
        check("959de F-8165: after a restart a B1 reclaim on the fetched queue blocks an A1 done marker (real _publish_done)",
              worker._publish_done("de-job", rec_a1, attempts=1) is False)
        check("959de F-8165: the explicit attempt argument binds the same way",
              worker._publish_done("de-job", rec_a1.replace(', "attempt": "A1"', ""), attempts=1, attempt="A1") is False)
        st2["claim"] = "A1"
        check("959de F-8165 control: no reclaim -> the producing attempt publishes",
              worker._publish_done("de-job", rec_a1, attempts=1) is True)
        # 959df R244-13: FIRST delivery. Origin has no marker yet (True, None), so the write /
        # commit / push path really runs; it must happen exactly for the owning attempt.
        _cmds = []
        _o_ok = worker._pub_ok
        _staged = {}
        def _ok_rec(cmd, timeout=60):
            _w = cmd.split()[0]
            _cmds.append(_w)
            if _w == "add":
                # 959dh F7: capture what `add` actually staged. First delivery is proven by the
                # marker BYTES that were staged and then pushed, not by the word "push".
                try:
                    _staged["bytes"] = (worker.BUS_PUB / "queue/done/de-job.json").read_text()
                except OSError:
                    _staged["bytes"] = None
            return True
        def _pg_first(cmd, timeout=60):
            if cmd.startswith("diff --cached"):
                return _R2(1, "")          # a real staged change
            return _pg(cmd, timeout)
        def _remote_first(rel):
            # absent until OUR push, and then exactly the bytes `add` staged: a path that pushed
            # without staging the done marker leaves this None and cannot pass as a delivery.
            if "push" not in _cmds:
                return (True, None)
            return (True, _staged.get("bytes"))
        worker._pub_ok, worker._pub_git, worker._pub_remote_record = _ok_rec, _pg_first, _remote_first
        st2["claim"] = "A1"
        _ok_first = worker._publish_done("de-job", rec_a1, attempts=1)
        check("959df R244-13: first delivery by the owning attempt runs write, commit and push",
              _ok_first is True and "commit" in _cmds and "push" in _cmds, str((_ok_first, _cmds)))
        check("959dh F7: first delivery is accepted only for the marker bytes the run staged and pushed",
              _staged.get("bytes") == rec_a1, str(_staged))
        _cmds.clear()
        _staged.clear()
        st2["claim"] = "B1"
        _blocked = worker._publish_done("de-job", rec_a1, attempts=1)
        check("959df R244-13: first delivery is refused, with no commit or push, when B1 holds the queue",
              _blocked is False and "commit" not in _cmds and "push" not in _cmds, str((_blocked, _cmds)))
        check("959dh F7: the refused control staged nothing", _staged == {}, str(_staged))
        worker._pub_ok = _o_ok
        worker._pub_git = _pg
        worker._pub_remote_record = lambda rel: (True, rec_a1)
        st2["claim"] = "A1"
        st2["claim"] = "B1"
        rec_legacy = rec_a1.replace(', "attempt": "A1"', "")
        worker._pub_remote_record = lambda rel: (True, rec_legacy)
        check("959de F-671: a legacy attempt-less receipt is the one explicit fail-open case",
              worker._publish_done("de-job", rec_legacy, attempts=1) is True)
        st2["listed"] = False
        worker._pub_remote_record = lambda rel: (True, rec_a1)
        check("959de F-9663: a verified-absent claim is refused for a normal completion",
              worker._publish_done("de-job", rec_a1, attempts=1) is False)
        check("959de F-9663: ... and accepted for admission recovery of the retained attempt",
              worker._publish_done("de-job", rec_a1, attempts=1, allow_absent=True) is True)
        st2["listed"] = True
        st2["claim"] = "B1"
        check("959de F-9663: recovery never completes on behalf of a replacement attempt",
              worker._publish_done("de-job", rec_a1, attempts=1, allow_absent=True) is False)
    finally:
        (worker._ensure_pub_clone, worker._pub_ok, worker._pub_git, worker._pub_remote_record) = o2[:4]
        worker._ADMITTED_ATTEMPT.clear(); worker._ADMITTED_ATTEMPT.update(o2[4])

    # ---- 959de F-7875: an unverifiable remote read never raises ----
    o3 = worker.git_bus
    try:
        def _boom(cmd, timeout=60):
            raise worker.subprocess.TimeoutExpired(cmd, timeout)
        worker.git_bus = _boom
        check("959de F-7875: a git timeout is unverifiable, not an exception",
              worker._remote_claim_attempt("de-job") == (None, False))
        def _null(cmd, timeout=60):
            if cmd.startswith("ls-tree"):
                return _R2(0, "queue/claims/de-job.json\n")
            return _R2(0, "null")
        worker.git_bus = _null
        check("959de F-7875: a JSON null claim is unverifiable, not an AttributeError",
              worker._remote_claim_attempt("de-job") == (None, False))
    finally:
        worker.git_bus = o3
    src_dm = inspect.getsource(worker._gdelt_reconcile_deferred)
    check("959de ARCH-1/F-9736: deferred reconcile passes the retained producing attempt and recovery mode",
          "attempt=_rc" in src_dm and "recover=True" in src_dm, "deferred source")

    # ---- F12 / F17: deferred reconciliation records ----
    jid16 = "dd12-job"
    d12 = Path(_test_tmp.mkdtemp())
    o_js, o_probe, o_md = worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done
    done_calls = []
    try:
        worker.JOB_STATE = d12
        worker._mark_done = lambda job_, sha, extra=None, attempt=None, recover=False: done_calls.append((job_["id"], job_.get("job"), sha)) or True
        cand = worker._gdelt_candidate_path(jid16)
        cand.parent.mkdir(parents=True, exist_ok=True)
        prog = worker._gdelt_progress_path(jid16)
        prog.parent.mkdir(parents=True, exist_ok=True)
        def seed(rec):
            cand.write_text(json.dumps({"publication_id": "pp1", "done_sha256": "b" * 64}))
            worker._write_receipt(prog, json.dumps(rec))
        # incomplete verdict: the verified total (5) is written, the job is not done
        seed({"total": 2, "stalls": 1, "deferred_until": 0})
        worker._gdelt_candidate_probe = lambda j: ("landed", "unfinished", "tip", 5, "pp1")
        worker._gdelt_reconcile_deferred({"id": jid16, "job": fixw})
        rec_i = worker._gdelt_progress_read(jid16)
        check("959dd F12: the incomplete verdict writes the verified total (5) and does not mark the job done",
              rec_i and rec_i.get("total") == 5 and done_calls == [], str((rec_i, done_calls)))
        # absent verdict: the progress record including deferred_until is preserved
        fut = worker.time.time() + 3600
        seed({"total": 3, "stalls": 3, "deferred_until": fut})
        worker._gdelt_candidate_probe = lambda j: ("absent",)
        worker._gdelt_reconcile_deferred({"id": jid16, "job": fixw})
        rec_a = worker._gdelt_progress_read(jid16)
        check("959dd F12: the absent verdict preserves the progress record and its deferral, and keeps the candidate",
              rec_a == {"total": 3, "stalls": 3, "deferred_until": fut} and cand.exists() and done_calls == [], str(rec_a))
        # F17: a landed FINAL publication of a DIFFERENT command must not complete the current entry
        def probe_with_job(pj):
            def p(j):
                worker._GDELT_PROBE_JOB[j] = pj
                return ("landed", "ok", "tipX", 9, "pp1")
            return p
        seed({"total": 3, "stalls": 3, "deferred_until": fut})
        worker._gdelt_candidate_probe = probe_with_job({"id": jid16, "job": fixw.replace("20240501000000 --end 20240501000000", "20240101000000 --end 20240101000000")})
        r17 = worker._gdelt_reconcile_deferred({"id": jid16, "job": fixw})
        check("959dd F17: an archived publication for another command is not marked done for the current entry",
              done_calls == [] and r17 == ("mismatch",), str((done_calls, r17)))
        check("959dd F17: ... the stale candidate and the deferral are dropped so the changed entry is eligible to run",
              not cand.exists() and worker._gdelt_progress_read(jid16) is None
              and not worker._gdelt_deferred(jid16), "state")
        seed({"total": 3, "stalls": 3, "deferred_until": fut})
        worker._gdelt_candidate_probe = probe_with_job({"id": jid16, "job": fixw})
        worker._gdelt_reconcile_deferred({"id": jid16, "job": fixw})
        check("959dd F17: a matching publication still reconciles claimless and clears the candidate",
              done_calls == [(jid16, fixw, "tipX")] and not cand.exists(), str(done_calls))
        # F16: the verified total decides progress BEFORE the high-water mark moves
        seed({"total": 100, "stalls": 2, "deferred_until": 0})
        worker._gdelt_candidate_probe = lambda j: ("landed", "unfinished", "tip", 124, "pp-new")
        r16 = worker._gdelt_note_incomplete(jid16, 0)
        check("959dd F16: a verified total (124) above the prior saved total (100) resets the stall count and writes no deferral",
              r16 and r16.get("total") == 124 and r16.get("stalls") == 0 and r16.get("deferred_until") == 0, str(r16))
        seed({"total": 100, "stalls": 2, "deferred_until": 0})
        worker._gdelt_candidate_probe = lambda j: ("landed", "unfinished", "tip", 100, "pp-same")
        r16b = worker._gdelt_note_incomplete(jid16, 0)
        check("959dd F16: a verified total that stays at 100 keeps the stall and the deferral unchanged",
              r16b and r16b.get("total") == 100 and r16b.get("stalls") == 3 and r16b.get("deferred_until", 0) > 0, str(r16b))
    finally:
        worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done = o_js, o_probe, o_md
        _sh.rmtree(d12, ignore_errors=True)

    # ---- F15: retry ledgers follow the filter's complete-record UTF-8 policy ----
    d15 = Path(_test_tmp.mkdtemp())
    check("959dd F15: missing ledgers are accepted", worker._gdelt_retry_ledgers_ok(d15) is True, "missing")
    for name in ("transient.txt", "absent.txt", "absent_urls.txt"):
        (d15 / name).write_bytes(b"ok\nbad\xff\n")
        bad = worker._gdelt_retry_ledgers_ok(d15)
        (d15 / name).write_bytes(b"ok\nunterminated\xff")
        tail = worker._gdelt_retry_ledgers_ok(d15)
        (d15 / name).unlink()
        check("959dd F15: %s: a complete non-UTF-8 record is rejected, an unterminated tail ignored" % name,
              bad is False and tail is True, str((bad, tail)))
    # publish side: a run that wrote a corrupt ledger is not publishable as a resume point
    def corrupt_runner(c):
        sd = Path(_tok(c, "--state")); sd.mkdir(parents=True, exist_ok=True)
        (sd / "transient.txt").write_bytes(b"n1.gkg.csv.zip\n\xff\xfe\n")
        return _Res(0, "")
    res15, _ = _run_capture({"id": "dd15", "job": fixw}, worker.OUT / "t959dd-15", corrupt_runner)
    check("959dd F15: a corrupt retry ledger makes the run checkpoint-io-failed (nothing published)",
          res15 == {"gdelt-fetch": "checkpoint-io-failed"}, str(res15))
    # restore side: a published checkpoint with a corrupt ledger is rejected before install
    _make_archive_run("2026-11-28", "100000", "c", "dd15r", "f1\n", window=win, config=cur_cfg,
                      extra_state={"absent_urls.txt": "x\n"})
    run15 = worker._gdelt_pick_published(arch11, "dd15r", "fixtures", window=win)
    # rewrite the published ledger bytes with invalid UTF-8 and republish
    rp = worker.ROOT / "archive-push" / run15[0] / "gdelt-state" / "absent_urls.txt"
    rp.write_bytes(b"x y\n\xff\n")
    _git("add", "-A", str(worker.ROOT / "archive-push" / run15[0]), cwd=arch11)
    _git("commit", "-m", "corrupt ledger", cwd=arch11)
    _git("push", "origin", "HEAD:archive", cwd=arch11)
    worker._git_out(arch11, "fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive")
    mm15 = None
    st15, out15 = Path(_test_tmp.mkdtemp()) / "st", Path(_test_tmp.mkdtemp()) / "out"
    try:
        worker._gdelt_restore_remote(arch11, "dd15r", st15, out15, mode="fixtures", window=win, digests=dg)
    except worker.GdeltRestoreMismatch as e:
        mm15 = str(e)
    except Exception as e:  # noqa: BLE001
        mm15 = "other %s: %s" % (type(e).__name__, e)
    check("959dd F15: restoring a checkpoint with a corrupt retry ledger is rejected before install",
          mm15 is not None and "ledger" in mm15 and not st15.exists(), str(mm15))

    # ---- F18: group-unreaped keeps the intent, the writer record and the claim ----
    published18 = []
    jid18 = "dd18-job"
    def run_exec(status):
        o_pub, o_run = worker.publish, worker.run_gdelt_fetch
        worker.publish = lambda job, wd, m: published18.append(job["id"]) or "sha-dd18"
        def _stub_run(job, wd):
            # 959df R244-14: the real run leaves the filter's writer receipt behind
            if status == "group-unreaped":
                _wp = worker._gdelt_writer_path(job["id"])
                _wp.parent.mkdir(parents=True, exist_ok=True)
                _wp.write_text(json.dumps({"pgid": 4242, "job": job["id"]}))
            return {"gdelt-fetch": status}
        worker.run_gdelt_fetch = _stub_run
        try:
            return worker._execute({"id": jid18 + status, "job": fixw}), jid18 + status
        finally:
            worker.publish, worker.run_gdelt_fetch = o_pub, o_run
    r18, id18 = run_exec("group-unreaped")
    check("959dd F18: group-unreaped returns no 'incomplete' outcome (execute() keeps the claim)",
          r18 is None, str(r18))
    check("959dd F18: ... the intent and the pre-publication writer record are retained",
          worker._intent_path(id18).exists() and worker._gdelt_prepub_path(id18).exists(), "intent/prepub")
    check("959df R244-14: ... the writer receipt the run created survives dispatch",
          worker._gdelt_writer_path(id18).exists(), str(worker._gdelt_writer_path(id18)))
    check("959dd F18: ... nothing was published", published18 == [], str(published18))
    r18b, id18b = run_exec("setup-io-failed")
    check("959dd F18: control: another no-publish outcome keeps the retry path (incomplete, intent released)",
          r18b == "incomplete" and not worker._intent_path(id18b).exists(), str((r18b,)))


def test_959bb_worker_findings():
    """959bb: F-959-3 durable completion evidence before the candidate is cleared, F-959-8 the
    spawn token is resolved when Popen raises, F-959-9 a destination write refusal is the
    retryable outcome, F-959-10 a landed candidate is not hidden behind a stall deferral."""
    import errno as _errno

    # ---- F-959-3 ----
    jid = "bb3-job"
    d3 = Path(_test_tmp.mkdtemp())
    o_dirs = worker._completion_dirs
    worker._completion_dirs = lambda: [d3]
    try:
        rec = json.dumps({"worker": "w", "at": "t", "job": "gdelt-fetch --start 1 --end 2",
                          "archive": "sha", "id": jid})
        worker._write_receipt(d3 / (jid + ".json"), rec)
        durable = worker._gdelt_durable_completion(jid)
        # a VISIBLE but invalid receipt (an interrupted or failed write) is not evidence
        (d3 / (jid + ".json")).write_text('{"worker": "w", "id": "%s"' % jid)
        invalid = worker._gdelt_durable_completion(jid)
        # 959cc F6: a quarantined receipt whose bytes WOULD validate under a plain
        # name is still not completion evidence (the old {"bad": 1} fixture never
        # exercised the .corrupt path: those bytes are invalid under any name)
        (d3 / (jid + ".json")).unlink()
        (d3 / (jid + ".json.corrupt")).write_text(rec)
        corrupt = worker._gdelt_durable_completion(jid)
        # control: invalid bytes under the plain name are not evidence either
        (d3 / (jid + ".json.corrupt")).unlink()
        (d3 / (jid + ".json")).write_text('{"bad": 1}')
        invalid_ctrl = worker._gdelt_durable_completion(jid)
    finally:
        worker._completion_dirs = o_dirs
        _sh.rmtree(d3, ignore_errors=True)
    check("959bb F-959-3: a validated, fsynced completion receipt is durable evidence",
          durable is True, str(durable))
    check("959bb F-959-3: a visible but invalid receipt is NOT durable evidence",
          invalid is False, str(invalid))
    check("959cc F6: a quarantined .corrupt receipt is NOT completion evidence, even with valid bytes",
          corrupt is False, str(corrupt))
    check("959cc F6: invalid bytes under the plain name are NOT evidence (control)",
          invalid_ctrl is False, str(invalid_ctrl))
    check("959bb F-959-3: the admission reconcile path uses durable evidence, not visibility",
          "_ok or _gdelt_durable_completion(job_id)" in inspect.getsource(
              worker._gdelt_reconcile_landed)
          and "_gdelt_reconcile_landed(" in inspect.getsource(
              worker._gdelt_reconcile_at_admission), "call site")

    # ---- F-959-8 ----
    d8 = Path(_test_tmp.mkdtemp())
    rec8 = d8 / "writer.json"
    o_popen = _sp.Popen
    o_path = getattr(worker._GROUP_RECORD, "path", None)
    raised = False
    tok = None
    try:
        worker._GROUP_RECORD.path = str(rec8)

        def boom(*a, **k):
            raise OSError(12, "injected spawn failure")

        _sp.Popen = boom
        try:
            worker.sh_group("true")
        except OSError:
            raised = True
        finally:
            _sp.Popen = o_popen
        tok = json.loads(rec8.read_text()).get("token")
    finally:
        worker._GROUP_RECORD.path = o_path
    check("959bb F-959-8: a spawn failure leaves the pre-spawn record in place",
          raised and isinstance(tok, str) and tok, str((raised, tok)))
    check("959bb F-959-8: ... and its token is marked resolved, not left UNKNOWN",
          tok in worker._SPAWN_REAPED, str(tok))
    worker._SPAWN_REAPED.discard(tok)
    _sh.rmtree(d8, ignore_errors=True)

    # ---- F-959-9 ----
    d9 = Path(_test_tmp.mkdtemp())
    src9 = d9 / "src" / "matches.jsonl"
    src9.parent.mkdir()
    src9.write_text('{"a": 1}\n')
    o_copy = worker._gdelt_copy_matches
    out9 = {}

    def deny(src_, dst_, limit=None):
        raise OSError(_errno.EACCES, "injected destination refusal")

    try:
        worker._gdelt_copy_matches = deny
        try:
            worker._gdelt_copy_matches_trimmed(src9, d9 / "matches.jsonl")
            out9["raised"] = None
        except worker._GdeltStagingSpaceError as e:
            out9["raised"] = e
        except OSError as e:
            out9["other"] = e
    finally:
        worker._gdelt_copy_matches = o_copy
        _sh.rmtree(d9, ignore_errors=True)
    check("959bb F-959-9: a destination EACCES is the retryable staging-space outcome",
          isinstance(out9.get("raised"), worker._GdeltDestinationIOError), repr(out9))
    check("959bb F-959-9: the destination outcome is a staging-space error, so callers give "
          "setup-io-failed and quarantine nothing",
          issubclass(worker._GdeltDestinationIOError, worker._GdeltStagingSpaceError),
          str(worker._GdeltDestinationIOError.__mro__))

    # ---- F-959-10 ----
    jid10 = "bb10-job"
    d10 = Path(_test_tmp.mkdtemp())
    o_js, o_probe = worker.JOB_STATE, worker._gdelt_candidate_probe
    try:
        worker.JOB_STATE = d10
        cand = worker._gdelt_candidate_path(jid10)
        cand.parent.mkdir(parents=True, exist_ok=True)
        cand.write_text(json.dumps({"publication_id": "p1", "done_sha256": "a" * 64}))
        worker._gdelt_candidate_probe = lambda j: ("landed", "published-incomplete", "tip", 7)
        recs = [worker._gdelt_note_incomplete(jid10, 0) for _ in range(worker.GDELT_STALL_LIMIT)]
        landed_last = recs[-1]
        # control: no candidate -> the deferral is written exactly as before
        cand.unlink()
        worker._gdelt_candidate_probe = lambda j: ("none",)
        worker._gdelt_progress_clear(jid10)
        recs2 = [worker._gdelt_note_incomplete(jid10, 0) for _ in range(worker.GDELT_STALL_LIMIT)]
        control_last = recs2[-1]
    finally:
        worker.JOB_STATE, worker._gdelt_candidate_probe = o_js, o_probe
        _sh.rmtree(d10, ignore_errors=True)
    check("959bb F-959-10: a landed candidate is not held behind a stall deferral",
          landed_last and landed_last.get("deferred_until") == 0, str(landed_last))
    check("959bb F-959-10: ... and its published progress is recorded",
          landed_last and landed_last.get("total") == 7, str(landed_last))
    check("959bb F-959-10: without a candidate the stall deferral is unchanged",
          control_last and control_last.get("deferred_until", 0) > 0, str(control_last))


def test_959bc_worker_findings():
    """959bc: F-959-3 at the two execute-path clear sites, A2 claim-ownership binding for
    publish/_mark_done, and the A3 concurrency cap."""
    src_exec = inspect.getsource(worker._execute_body)   # both clear sites live here
    check("959bc F-959-3: the execute path clears the candidate on durable evidence",
          src_exec.count("_ok or _gdelt_durable_completion(job[\"id\"])") == 2, "execute source")
    check("959bc F-959-3: ... and no execute-path clear site uses receipt visibility",
          "_receipt_paths(job[\"id\"])" not in src_exec, "execute source")

    # A2: claim ownership binds publication and the done marker
    jid = "bc-a2-job"
    claim = worker.BUS / "queue" / "claims" / (jid + ".json")
    claim.parent.mkdir(parents=True, exist_ok=True)
    o_att = dict(worker._ADMITTED_ATTEMPT)
    out = {}
    try:
        claim.write_text(json.dumps({"worker": "w", "attempt": "ATT-1"}))
        out["no_admission"] = worker._claim_still_owned(jid)          # nothing recorded: fail open
        worker._ADMITTED_ATTEMPT[jid] = "ATT-1"
        out["own"] = worker._claim_still_owned(jid)
        claim.write_text(json.dumps({"worker": "w", "attempt": "ATT-2"}))
        out["reclaimed"] = worker._claim_still_owned(jid)
        claim.unlink()
        out["claim_gone"] = worker._claim_still_owned(jid)            # unreadable is not proof
        claim.write_text(json.dumps({"worker": "w", "attempt": "ATT-2"}))
        # publish and _mark_done both refuse to act for a reclaimed claim
        out["publish"] = worker.publish({"id": jid, "job": "gdelt-fetch --start 1 --end 2"},
                                        worker.OUT / jid, {})
        out["mark_done"] = worker._mark_done({"id": jid, "job": "gdelt-fetch --start 1 --end 2"},
                                             "sha-bc")
        out["receipt"] = bool(worker._receipt_paths(jid))
    finally:
        worker._ADMITTED_ATTEMPT.clear()
        worker._ADMITTED_ATTEMPT.update(o_att)
        claim.unlink(missing_ok=True)
    check("959bc A2: an unrecorded admission fails open", out["no_admission"] is True, str(out))
    check("959bc A2: the admitted attempt still owns the claim", out["own"] is True, str(out))
    check("959bc A2: a claim naming another attempt is not ours", out["reclaimed"] is False, str(out))
    check("959bc A2: an absent claim is not proof of loss", out["claim_gone"] is True, str(out))
    check("959bc A2: publish pushes nothing for a reclaimed claim", not out["publish"], str(out["publish"]))
    check("959bc A2: _mark_done writes no marker for a reclaimed claim",
          out["mark_done"] is False and out["receipt"] is False, str(out))

    # A3: the concurrency cap is bounded
    check("959bc A3: GDELT_MAX_WORKERS is a bounded pool size",
          isinstance(worker.GDELT_MAX_WORKERS, int) and 1 <= worker.GDELT_MAX_WORKERS <= 8,
          str(worker.GDELT_MAX_WORKERS))


def test_1158_f9c_checkpoint_status():
    """Issue #1158 F9-C part 1: a mid-run snapshot publishes as "checkpoint"
    and can never read as budget-exhausted, at the pure function and at the
    publish boundary."""
    # Every status a run can end with, plus the two status sets, plus ok.
    statuses = set(worker.GDELT_INCOMPLETE) | set(worker.GDELT_NO_PUBLISH) | {
        "ok", "budget-exhausted", "timeout-unbound", "unexpected-exit-137"}
    for st in statuses:
        mid = worker.gdelt_published_status(st, mid_run=True)
        assert mid == worker.GDELT_CHECKPOINT_STATUS, (st, mid)
        assert mid != "budget-exhausted", st
        # A finished run keeps its own status, including the incomplete ones.
        assert worker.gdelt_published_status(st) == st, st
    # Default is the finished-run path: no accidental mid-run labelling.
    assert worker.gdelt_published_status("budget-exhausted") == "budget-exhausted"

    # "checkpoint" is publishable (never a no-publish outcome) and is NOT an
    # incomplete/completed attempt, so stall and deferral logic cannot count it.
    assert worker.GDELT_CHECKPOINT_STATUS not in worker.GDELT_NO_PUBLISH
    assert worker.GDELT_CHECKPOINT_STATUS not in worker.GDELT_INCOMPLETE
    assert worker._gdelt_no_publish(worker.GDELT_CHECKPOINT_STATUS) is False

    # The guard at the publish boundary forces the status, it does not trust
    # the caller: a mid-run manifest carrying budget-exhausted is corrected.
    m = worker._gdelt_checkpoint_guard(
        {"checkpoint": True, "tools": {"gdelt-fetch": "budget-exhausted"}})
    assert m["tools"]["gdelt-fetch"] == worker.GDELT_CHECKPOINT_STATUS, m
    # A mid-run manifest with no tools dict at all still gets the status.
    m2 = worker._gdelt_checkpoint_guard({"checkpoint": True})
    assert m2["tools"]["gdelt-fetch"] == worker.GDELT_CHECKPOINT_STATUS, m2
    # A non-dict tools value is replaced rather than raising.
    m3 = worker._gdelt_checkpoint_guard({"checkpoint": True, "tools": "nonsense"})
    assert m3["tools"]["gdelt-fetch"] == worker.GDELT_CHECKPOINT_STATUS, m3
    # A finished-run manifest is untouched.
    fin = {"tools": {"gdelt-fetch": "budget-exhausted"}}
    assert worker._gdelt_checkpoint_guard(fin)["tools"]["gdelt-fetch"] == "budget-exhausted"
    # The marker is the only switch: a truthy "checkpoint" value that is not
    # the string True still counts, and a falsy one does not.
    assert worker._gdelt_checkpoint_guard(
        {"checkpoint": 1, "tools": {"gdelt-fetch": "ok"}})["tools"]["gdelt-fetch"] \
        == worker.GDELT_CHECKPOINT_STATUS
    assert worker._gdelt_checkpoint_guard(
        {"checkpoint": 0, "tools": {"gdelt-fetch": "ok"}})["tools"]["gdelt-fetch"] == "ok"

    # The guard is wired into publish(): the one place a manifest becomes an
    # archived run, so no other publish path can skip it.
    src = inspect.getsource(worker.publish)
    assert "_gdelt_checkpoint_guard(manifest)" in src, src[:400]


def test_1158_f9c_push_timeout_and_parts():
    """Issue #1158 F9-C follow-up: a push killed by its timeout is
    UNCONFIRMED, not failed - the remote decides - and the recovery is recorded
    so a recurring timeout stays countable. Plus the part size that bounds what
    a push has to transfer."""
    # (1) The budget: a real archive push takes minutes, a stuck one must not
    # hold the worker for an hour, and a timeout is a failed ATTEMPT (retried),
    # not an escape from push_archive.
    assert worker.GDELT_PUSH_TIMEOUT_SECONDS == 1800
    assert worker.GDELT_PUSH_RETRY_TIMEOUT_SECONDS == 600
    psrc = inspect.getsource(worker.push_archive)
    assert "GDELT_PUSH_TIMEOUT_SECONDS" in psrc and "GDELT_PUSH_RETRY_TIMEOUT_SECONDS" in psrc
    assert "except subprocess.TimeoutExpired" in psrc, "a timeout is a failed attempt"

    calls = {"push": 0}

    class _R:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_sh(cmd, **kw):
        if "push origin archive" in cmd:
            calls["push"] += 1
            raise worker.subprocess.TimeoutExpired(cmd, kw.get("timeout") or 0)
        return _R()

    orig_sh, orig_own = worker.sh, worker._archive_is_own_worktree
    try:
        worker.sh = fake_sh
        worker._archive_is_own_worktree = lambda arch: True
        assert worker.push_archive("/nonexistent-arch", attempts=2) is False
    finally:
        worker.sh, worker._archive_is_own_worktree = orig_sh, orig_own
    # Two attempts: the timeout did not skip the retry (it used to raise out).
    assert calls["push"] == 2, calls

    # (2) Verification decides a failed push from the remote, and the recovery
    # is recorded DURABLY: the manifest commit is already pushed, so an
    # in-memory field alone would never reach the archive (round 2).
    arch = Path(_TMP) / "f9c-arch"
    (arch / "worker-runs" / "d" / "r").mkdir(parents=True, exist_ok=True)
    orig_cand = worker._archive_candidate_on_remote
    orig_push = worker.push_archive
    try:
        worker.push_archive = lambda *a, **k: True
        worker._archive_candidate_on_remote = lambda *a, **k: True
        m = {}
        assert worker._publish_push_unconfirmed(arch, m, run_rel="worker-runs/d/r") is True
        assert isinstance(m.get("push_timeout_recovered"), str) and m["push_timeout_recovered"], m
        marker = arch / "worker-runs" / "d" / "r" / "push_timeout_recovered.json"
        assert marker.exists(), "the recovery must be durable in the run dir"
        # Not landed: a publication failure, and nothing recorded.
        worker._archive_candidate_on_remote = lambda *a, **k: False
        m2 = {}
        assert worker._publish_push_unconfirmed(arch, m2, run_rel="worker-runs/d/r") is False
        assert "push_timeout_recovered" not in m2, m2
        # A non-dict manifest must not raise.
        worker._archive_candidate_on_remote = lambda *a, **k: True
        assert worker._publish_push_unconfirmed(arch, None, run_rel="worker-runs/d/r") is True
    finally:
        worker._archive_candidate_on_remote = orig_cand
        worker.push_archive = orig_push

    # (3) _archive_candidate_on_remote: REACHABILITY, not tip equality (round
    # 2) - the tip may move past our commit and the publication still landed -
    # and the read retries over a bounded window.
    def _stub(ancestor_rc=0, rev="abc123", raise_on=None, counts=None):
        def fake(cmd, **kw):
            if counts is not None and "merge-base" in cmd:
                counts.append(1)
            if raise_on and raise_on in cmd:
                raise worker.subprocess.TimeoutExpired(cmd, 1)
            r = _R()
            r.returncode = ancestor_rc if "merge-base" in cmd else 0
            r.stdout = rev if "rev-parse" in cmd else ""
            return r
        return fake
    orig_sh = worker.sh
    try:
        worker.sh = _stub(ancestor_rc=0)
        assert worker._archive_candidate_on_remote("/x", window=0, interval=0) is True
        # tip moved on, our commit is NOT an ancestor: not landed
        worker.sh = _stub(ancestor_rc=1)
        assert worker._archive_candidate_on_remote("/x", window=0, interval=0) is False
        # a timing-out read is not proof: retried, then False
        worker.sh = _stub(ancestor_rc=1, raise_on="fetch")
        assert worker._archive_candidate_on_remote("/x", window=0, interval=0) is False
        # no local HEAD at all: nothing to confirm
        worker.sh = _stub(rev="")
        assert worker._archive_candidate_on_remote("/x", window=0, interval=0) is False
        # the window really retries: more than one read inside it
        counts = []
        worker.sh = _stub(ancestor_rc=1, counts=counts)
        worker._archive_candidate_on_remote("/x", window=0.05, interval=0.01)
        assert len(counts) >= 2, counts
    finally:
        worker.sh = orig_sh

    # (3b) A TimeoutExpired from the retry fetch must not escape push_archive.
    def _fetch_timeout(cmd, **kw):
        if "fetch origin archive" in cmd:
            raise worker.subprocess.TimeoutExpired(cmd, 1)
        r = _R()
        r.returncode = 1
        return r
    orig_sh, orig_own = worker.sh, worker._archive_is_own_worktree
    try:
        worker.sh = _fetch_timeout
        worker._archive_is_own_worktree = lambda a: True
        assert worker.push_archive("/x", attempts=2) is False
    finally:
        worker.sh, worker._archive_is_own_worktree = orig_sh, orig_own

    # (3c) The claim-lost branch is not "unconfirmed": the verifier is only
    # reached after a still_owned re-check (round 2).
    psrc = inspect.getsource(worker._publish_run)
    i_check = psrc.index("_claim_still_owned_remote(job[\"id\"])")
    i_verify = psrc.index("_publish_push_unconfirmed(")
    assert i_check < i_verify, "still_owned must be re-checked before verifying"

    # (4) The push-failure path asks the verifier before reporting failure.
    src = inspect.getsource(worker._publish_run)
    assert "_publish_push_unconfirmed(" in src, "a failed push is verified first"

    # (5) Part size: 32 MiB bounds what each push transfers, and splitting is
    # still line-aligned with the whole file absent (parts reassemble).
    assert worker.GDELT_MATCH_PART_BYTES == 32 * 1024 * 1024
    d = Path(_TMP) / "f9c-parts"
    d.mkdir(parents=True, exist_ok=True)
    srcf = d / "in.jsonl"
    rows = ['{"file": "a.gkg.csv.zip", "n": %d}' % i for i in range(40)]
    srcf.write_text("\n".join(rows) + "\n")
    dst = d / "out" / "matches.jsonl"
    dst.parent.mkdir(parents=True, exist_ok=True)
    worker._gdelt_copy_matches(srcf, dst, limit=200)
    parts = sorted(p for p in dst.parent.iterdir() if ".part" in p.name and not p.name.endswith(".json"))
    assert len(parts) > 1, [p.name for p in dst.parent.iterdir()]
    assert not dst.exists(), "the whole file is absent when it is split"
    assert all(p.stat().st_size <= 200 for p in parts), [p.stat().st_size for p in parts]
    joined = b"".join(p.read_bytes() for p in parts).decode()
    assert joined == srcf.read_text(), "parts reassemble to the source, line-aligned"

    # (6) Round 5: the recovery marker is a RECORD, never the candidate. Its own
    # push is checked, and when it does not land HEAD goes back to the run
    # commit, so the caller verifies (and the done record names) the commit that
    # actually carries the run.
    calls = []

    class _R2:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_sh5(cmd, **kw):
        calls.append(cmd)
        return _R2()

    arch5 = Path(_TMP) / "f9c-arch5"
    (arch5 / "worker-runs" / "d" / "r").mkdir(parents=True, exist_ok=True)
    o_sh5, o_push5, o_cand5 = worker.sh, worker.push_archive, worker._archive_candidate_on_remote
    seen_sha = {}
    try:
        worker.sh = fake_sh5
        worker._archive_candidate_on_remote = lambda a, **k: seen_sha.update(k) or True
        worker.push_archive = lambda *a, **k: False          # the marker push fails
        m5 = {}
        assert worker._publish_push_unconfirmed(
            arch5, m5, run_rel="worker-runs/d/r", run_sha="RUNSHA") is True
        assert seen_sha.get("sha") == "RUNSHA", "the run commit is what gets confirmed"
        assert m5.get("push_timeout_recovered_marker") == "unpushed", m5
        assert any("reset --hard RUNSHA" in c for c in calls), calls
        # the marker push landing keeps the marker commit and records it
        calls.clear()
        m6 = {}
        worker.push_archive = lambda *a, **k: True
        assert worker._publish_push_unconfirmed(
            arch5, m6, run_rel="worker-runs/d/r", run_sha="RUNSHA") is True
        assert m6.get("push_timeout_recovered_marker") == "pushed", m6
        assert not any("reset --hard" in c for c in calls), calls
    finally:
        worker.sh, worker.push_archive, worker._archive_candidate_on_remote = o_sh5, o_push5, o_cand5

    # (7) _publish_run resolves the candidate BEFORE the recovery and verifies
    # that commit's reachability, not HEAD (the marker commit moved HEAD).
    psrc5 = inspect.getsource(worker._publish_run)
    assert "run_sha=candidate" in psrc5, "the recovery is given the run commit"
    assert psrc5.index("candidate = sh(") < psrc5.index("_publish_push_unconfirmed("), \
        "the candidate is resolved before the recovery"
    assert "_archive_reaches(" in psrc5, "reachability, not tip equality"

    # (8) _archive_reaches is an ancestor check against the remote tip.
    calls.clear()
    try:
        worker.sh = fake_sh5
        assert worker._archive_reaches("/x", "RUNSHA", "TIP") is True
        assert any("merge-base --is-ancestor RUNSHA TIP" in c for c in calls), calls
        worker.sh = lambda cmd, **kw: type("R", (), {"returncode": 1, "stdout": "", "stderr": ""})()
        assert worker._archive_reaches("/x", "RUNSHA", "TIP") is False
    finally:
        worker.sh = o_sh5


def test_1158_f9c_checkpoint_publisher():
    """Issue #1158 F9-C part 2: the periodic checkpoint publisher.

    A mid-run snapshot publishes as "checkpoint", is trimmed exactly like a
    finished run, is serialised against the final publication by the shared
    lock, and is NEVER completion: every completion decision asks
    gdelt_is_finished_status(), which excludes a checkpoint."""
    import threading

    # (1) The predicate every completion decision now uses.
    assert worker.gdelt_is_finished_status("ok") is True
    assert worker.gdelt_is_finished_status("done-with-failure") is True
    for st in worker.GDELT_INCOMPLETE:
        assert worker.gdelt_is_finished_status(st) is False, st
    assert worker.gdelt_is_finished_status(worker.GDELT_CHECKPOINT_STATUS) is False
    # A legacy publication that records no status keeps its old meaning.
    assert worker.gdelt_is_finished_status(None) is True

    # (2) Wired in: no completion test anywhere still asks GDELT_INCOMPLETE
    # directly, and the final gdelt publication takes the shared lock.
    wsrc = inspect.getsource(worker)
    assert wsrc.count("status not in GDELT_INCOMPLETE") == 1, "the predicate is the one test"
    assert wsrc.count("gdelt_is_finished_status(") >= 5, "every completion site uses it"
    assert "_GDELT_PUBLISH_LOCK" in inspect.getsource(worker._execute_body), "final publish takes the lock"

    root = Path(_TMP) / "f9c-publisher"
    workdir = root / "OUT" / "gdelt-seed-checkpoint"
    state = workdir / "gdelt-state"
    out = workdir / "gdelt-out"
    state.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    (state / "done.txt").write_text("a.gkg.csv.zip\nb.gkg.csv.zip\n")
    (state / "config.json").write_text("{}")
    # Round 2: every piece of restore state must ride in the snapshot, including
    # the ones whose ABSENCE changes meaning (done_streams.txt and the
    # .unreconciled sidecars make reconciliation "unknown", not "reconciled").
    (state / "done_streams.txt").write_text("a.gkg.csv.zip\n")
    (state / "absent_urls.txt").write_text("")
    (state / "macro_done.txt.unreconciled").write_text("")
    (state / "restored-from.json").write_text("{}")
    (workdir / "gdelt").mkdir(parents=True, exist_ok=True)
    (workdir / "gdelt" / "gdelt_fetch.json").write_text('{"mode": "live"}')
    # One row with a marker, one orphan (no completion marker), and an
    # unterminated tail: only the first may be published.
    (out / "matches.jsonl").write_text(
        '{"file": "a.gkg.csv.zip", "n": 1}\n'
        '{"file": "c.gkg.csv.zip", "n": 2}\n'
        '{"file": "a.gkg.csv.zip", "n": 3}')

    # (3) The snapshot: trimmed copy, checkpoint manifest, staged outside the
    # workdir, and the publish call receives the staged directory.
    seen = {}

    def fake_publish(job, results_dir, manifest):
        seen["dir"] = Path(results_dir)
        seen["manifest"] = manifest
        seen["files"] = sorted(p.name for p in Path(results_dir).iterdir())
        # Read inside the call: gdelt_checkpoint_publish removes the stage after.
        seen["staged"] = (Path(results_dir) / "gdelt" / "matches.jsonl").read_text()
        seen["done"] = (Path(results_dir) / "gdelt-state" / "done.txt").read_text()
        seen["state_files"] = sorted(p.name for p in (Path(results_dir) / "gdelt-state").iterdir())
        seen["gdelt_files"] = sorted(p.name for p in (Path(results_dir) / "gdelt").iterdir())
        return "deadbeefcafe"

    sha = worker.gdelt_checkpoint_publish(
        {"id": "gdelt-seed-checkpoint", "job": "gdelt-fetch --start 1 --end 2"},
        workdir, state, out, publish_fn=fake_publish)
    assert sha == "deadbeefcafe", sha
    assert seen["dir"].parent == workdir.parent, seen["dir"]
    assert seen["manifest"]["checkpoint"] is True, seen["manifest"]
    assert seen["manifest"]["tools"]["gdelt-fetch"] == worker.GDELT_CHECKPOINT_STATUS
    assert seen["manifest"]["gdelt_fetch"]["files_done"] == 2, seen["manifest"]
    assert seen["manifest"]["gdelt_fetch"]["matches"] == 1, seen["manifest"]
    assert seen["staged"] == '{"file": "a.gkg.csv.zip", "n": 1}\n', repr(seen["staged"])
    # A plain copy would keep the unterminated tail and the orphan row: the
    # assertion above is the mutation check for both trimming steps.
    assert seen["done"] == "a.gkg.csv.zip\nb.gkg.csv.zip\n", repr(seen["done"])
    # Round 2: each of the restore-state files is IN the staged snapshot.
    for name in ("done_streams.txt", "absent_urls.txt",
                 "macro_done.txt.unreconciled", "restored-from.json"):
        assert name in seen["state_files"], (name, seen["state_files"])
    assert "gdelt_fetch.json" in seen["gdelt_files"], seen["gdelt_files"]
    assert not seen["dir"].exists(), "the staged snapshot is removed after publishing"

    # (4) Nothing to snapshot yet: no publish call at all.
    empty_wd = root / "OUT" / "empty"
    (empty_wd / "gdelt-state").mkdir(parents=True)
    (empty_wd / "gdelt-out").mkdir(parents=True)
    called = []
    assert worker.gdelt_checkpoint_publish(
        {"id": "empty"}, empty_wd, empty_wd / "gdelt-state", empty_wd / "gdelt-out",
        publish_fn=lambda *a: called.append(a) or "x") is None
    assert called == [], called

    # (5) The shared lock: concurrent checkpoint publications never overlap.
    active, peak, lk = [0], [0], threading.Lock()

    def slow_publish(job, results_dir, manifest):
        with lk:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lk:
            active[0] -= 1
        return "sha"

    threads = [threading.Thread(target=worker.gdelt_checkpoint_publish,
                                args=({"id": "t"}, workdir, state, out),
                                kwargs={"publish_fn": slow_publish})
               for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1, peak[0]

    # (6) The loop publishes on its interval, and a failing publication does
    # not end the run: the next interval still tries.
    stop = threading.Event()
    hits = []

    def counting_publish(job, results_dir, manifest):
        hits.append(1)
        if len(hits) == 1:
            raise RuntimeError("boom")
        return "sha"

    th = threading.Thread(target=worker._gdelt_checkpoint_loop,
                          args=({"id": "loop"}, workdir, state, out, stop),
                          kwargs={"interval": 0.02, "publish_fn": counting_publish})
    th.start()
    time.sleep(0.15)
    stop.set()
    th.join(timeout=5)
    assert not th.is_alive(), "the loop stops on the event"
    assert len(hits) >= 2, hits

    # (7) Restore side: a landed CHECKPOINT publication records progress and
    # never completes the job. A finished status still takes the completion
    # path (proved by the mark-done stub raising only when it is reached).
    orig = {n: getattr(worker, n) for n in
            ("_gdelt_note_incomplete", "_gdelt_persist_claim_obligation",
             "_gdelt_release_intent", "_gdelt_hand_off_claim",
             "_gdelt_candidate_clear", "_mark_done")}
    noted = []
    try:
        worker._gdelt_note_incomplete = lambda *a, **k: noted.append(a) or {"total": 1}
        worker._gdelt_persist_claim_obligation = lambda *a, **k: True
        worker._gdelt_release_intent = lambda *a, **k: True
        worker._gdelt_hand_off_claim = lambda *a, **k: True
        worker._gdelt_candidate_clear = lambda *a, **k: None

        def _no_done(*a, **k):
            raise AssertionError("a checkpoint must never be marked done")
        worker._mark_done = _no_done
        r = worker._gdelt_reconcile_landed(
            "job-cp", "gdelt-fetch --start 1 --end 2", "claim-1",
            ("landed", worker.GDELT_CHECKPOINT_STATUS, "tipsha", 12, "pub-1"))
        assert r is not None, r
        assert noted and noted[0][1] == 12, noted
    finally:
        for n, f in orig.items():
            setattr(worker, n, f)

    # (8) Round 2: a checkpoint can never hold the archive against the final
    # publication. Bounded acquisition: with the lock held elsewhere the
    # checkpoint is SKIPPED instead of waiting, and publishes nothing.
    orig_to = worker.GDELT_CHECKPOINT_LOCK_TIMEOUT_SECONDS
    assert worker._GDELT_PUBLISH_LOCK.acquire(blocking=False)
    try:
        worker.GDELT_CHECKPOINT_LOCK_TIMEOUT_SECONDS = 0.05
        called2 = []
        t0 = time.time()
        assert worker.gdelt_checkpoint_publish(
            {"id": "busy"}, workdir, state, out,
            publish_fn=lambda *a: called2.append(a) or "x") is None
        assert time.time() - t0 < 5, "it gave up instead of waiting"
        assert called2 == [], "a busy archive publishes nothing"
    finally:
        worker._GDELT_PUBLISH_LOCK.release()
        worker.GDELT_CHECKPOINT_LOCK_TIMEOUT_SECONDS = orig_to

    # (9) Once the run has stopped, no checkpoint publication is started.
    stop2 = threading.Event()
    stop2.set()
    hits2 = []
    worker._gdelt_checkpoint_loop({"id": "stopped"}, workdir, state, out, stop2,
                                  interval=0.01,
                                  publish_fn=lambda *a: hits2.append(a) or "x")
    assert hits2 == [], hits2

    # (10) The fetch path joins the checkpoint thread with NO timeout and the
    # thread is not a daemon, so the final publication waits for it; the final
    # publication keeps the unbounded acquisition because it must win.
    esrc = inspect.getsource(worker._run_gdelt_fetch)
    assert "_cp_thread.join()" in esrc, "joined without a timeout"
    assert "join(timeout=" not in esrc, "no bounded join"
    assert "daemon=False" in esrc, "not a daemon"
    assert "with _GDELT_PUBLISH_LOCK:" in inspect.getsource(worker._execute_body), \
        "the final publish still takes the lock"



def _main_body():
    test_959at_worker()
    test_959at_9_byte_limit_crossed_over_several_reads()
    test_959as_14_earlier_attempts_candidate_does_not_block_prepub_recovery()
    test_959as_13_15_recovery_needs_a_dead_writer_and_finished_quarantine()
    test_959as_12_unreadable_candidate_is_unknown_not_absent()
    test_959as_11_unreadable_ledger_is_incompatible_not_an_escape()
    test_959ap_11_local_pair_incomplete_has_a_recovery_route()
    test_959ap_10_prepublication_stop_is_recoverable()
    test_959ap_9_unknown_probe_stays_on_reconciliation()
    test_959ap_8_refresh_thread_joined_on_every_outcome()
    test_959ap_7_invalid_utf8_themes_is_setup_failure()
    test_959ap_6_origin_is_one_git_argument()
    test_959ao_11_archive_checkout_before_candidate()
    test_959ao_10_claim_rechecks_queue_membership()
    test_959ao_9_known_completion_skips_reconcile()
    # 959an-2: GDELT_FIXTURE_MASTER_DIR is set by the tests that use it; restore the
    # process environment afterwards so importing or running this suite leaves it as found.
    _prev_fx = os.environ.get("GDELT_FIXTURE_MASTER_DIR")
    try:
        return _main_tests()
    finally:
        if _prev_fx is None:
            os.environ.pop("GDELT_FIXTURE_MASTER_DIR", None)
        else:
            os.environ["GDELT_FIXTURE_MASTER_DIR"] = _prev_fx


def _main_tests():
    test_1158_f9c_checkpoint_status()
    test_1158_f9c_push_timeout_and_parts()
    test_1158_f9c_checkpoint_publisher()
    test_parse_ok()
    test_parse_rejects()
    test_959i_restore_tail_and_records()
    test_959i_swap_order_and_rollback()
    test_959i_dirs_lookup_predecessor()
    test_959i_deferred_and_stall_and_intent()
    test_959j_durability_and_failures()
    test_959j_more_asks()
    test_959k()
    test_959l()
    test_959u_worker()
    test_959y_worker()
    test_959v_archive_rebase_recovery()
    test_959az2_f7_timeout_marks_reaped()
    test_959az2_f5_direct_git_tests_are_isolated()
    test_959cc_remote_claim_fencing()
    test_959cc_worker_findings()
    test_959dd_worker_findings()
    test_959df_worker_findings()
    test_959bb_worker_findings()
    test_959bc_worker_findings()
    test_959v_quarantine_record_identity()
    test_restore_checks_recorded_mode()
    test_restore_is_staged_and_atomic()
    test_new_claim_checks_the_published_snapshot()
    test_parse_rejects_non_ascii_digits()
    test_959m_claim_attempt_identity_f11()
    test_959m_f7_f8_f5()
    test_959m_f6_f9_f10_f12()
    test_959n_worker_findings()
    test_959o_worker_findings()
    test_959aq_13_destructive_recovery_needs_its_own_worktree()
    test_959aq_15_staging_space_keeps_the_checkpoint()
    test_959aq_14_a_tag_cannot_shadow_the_restore_ref()
    test_959aq_16_cross_device_quarantine()
    test_959aq_17_claim_obligation_before_the_intent_goes()
    test_959ar_2_bus_checkouts_are_disposable()
    test_959ar_3_queue_change_inside_the_cleanup_gate()
    test_959ar_4_failed_clone_removes_partial_checkout()
    test_959av_10_staged_clone()
    test_959ar_5_probe_after_clone_reports_absent()
    test_959ar_6_unbound_local_rows_are_refused_before_launch()
    test_959ar_7_master_listing_byte_bound()
    test_959ar_8_setup_cleanup_marker_is_bound_to_the_admitted_intent()
    test_959ar_10_local_receipt_alone_is_not_durable_completion()
    test_959ar_ap13_replacement_injected_at_first_push_boundary()
    test_959p_worker_findings()
    test_959p_f2_split_matches()
    test_959q_findings()
    test_filter_launch_env_is_denylist_filtered()
    test_deferred_unparseable_deadline()
    test_parse_fixtures()
    test_bad_job()
    test_fixtures_run()
    test_live_argv_no_duplicate()
    test_parse_resume_key()
    test_restore_from_dated_dirs()
    test_resume_key_predecessor_and_requeue()
    test_budget_run_not_queue_done_and_complete_is_done()
    test_budget_status_from_filter_output()
    test_master_lists_excluded_from_publish_copy()
    test_timeout_archives_partial_output()
    test_nonzero_exit_log_tail_bounded()
    test_restore_ignores_unpublished_local_residue()
    test_restore_brings_back_predecessor_matches()
    test_restore_brings_back_absent_state()
    test_master_download_failed_publishes_restored_matches()
    test_unfinished_status_from_filter_output()
    test_execute_releases_bus_claim_for_incomplete_run()
    test_1158_incomplete_release_names_the_status()
    test_959af_9_release_uses_admitted_attempt()
    test_959af_6_7_8_10()
    test_959v_timeout_publishable_only_when_window_bound()
    test_timeout_with_truncated_utf8_record()
    test_959am_local_pair_and_progress_idempotence()
    test_959an_policy_report_and_prune()
    test_stuck_incomplete_job_yields_the_lane()
    test_progressing_incomplete_job_resumes_and_is_not_demoted()
    test_progress_total_never_decreases()
    test_download_failure_reports_restored_progress()
    test_absent_counts_as_progress()
    test_sidecar_reports_absent_both_paths()
    test_959au_4_spawn_point_receipt()
    test_959av_13_pgid_null_receipt_resolves()
    test_959av_12_progress_recorded_before_release()
    test_959au_7_failed_publication_counts_one_stall()
    test_959ax_worker_durability_and_probe()
    test_959ax_8_seed_is_git_env_isolated()
    test_959au_6_landed_cleanup_keeps_a_recovery_record()
    test_959aw_recovery_claim_total_and_durable_progress()
    test_959au_5_transient_counts_complete_records_only()
    test_959r_worker_findings()
    test_959s_worker_findings()
    test_959t_worker_f5_f6()
    test_959w_f4_to_f8()
    test_959x_worker_findings()
    test_959z_worker_findings()
    test_959az_worker_findings()
    test_959aa_worker_findings()
    test_959ab_worker_findings()
    test_959ac_worker_findings()
    test_959ad_worker_findings()
    test_959ae_worker_findings()
    test_959ag_publication_recovery_and_restore_point()
    test_959ag_staged_rows_need_completion_markers()
    test_959ah_worker_findings()
    test_959ai_worker_findings()
    test_959ak_job_runs_skip_history_scan()
    test_959akb_worker_findings()
    test_1124_master_listing_malformed_lines()
    test_1131_stale_stall_reset()
    print("\n%d passed" % PASSED)
    return 0

@_git_isolated
def test_959r_worker_findings():
    import subprocess as _subp
    _fixtures_env()
    line = "1 d41d8cd98f00b204e9800998ecf8427e %s\n"
    base = "20240501000000.gkg.csv.zip"
    def mf(*urls):
        f = Path(_test_tmp.mkdtemp()) / "m.txt"
        f.write_text("".join(line % u for u in urls)); return f
    H = "https://data.gdeltproject.org/gdeltv2/"
    win = ("20240501000000", "20240501235959")
    def refused(f, w=win):
        try:
            worker._validate_master_file(f, "t", "english", w); return False
        except ValueError:
            return True
    # F5
    check("959r F5: same in-window basename, different URLs is refused",
          refused(mf(H + base, H + "x/" + base)))
    check("959r F5: http and https of the same entry are equivalent",
          not refused(mf(H + base, "http://data.gdeltproject.org/gdeltv2/" + base)))
    check("959r F5: a conflict outside the window is not refused",
          not refused(mf(H + "20250101000000.gkg.csv.zip", H + "x/20250101000000.gkg.csv.zip")))
    # F6
    live = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    _make_archive_run("2026-11-27", "120000", "x", "r-f6", "A\n", config={"config.json": {"start": "20240501000000"}})
    called = []
    res, _ = _run_capture({"id": "r-f6-n", "job": live + " --resume-from r-f6"}, worker.OUT / "t959r-f6",
                          lambda c: called.append(c) or _Res())
    check("959r F6: a config with exactly one window bound is refused before install",
          res == {"gdelt-fetch": "resume-mode-mismatch"} and not called, str(res))
    # F7
    wd = worker.OUT / "t959r-f7"
    for n in ("gdelt-state", "gdelt-out"):
        (wd / n).mkdir(parents=True, exist_ok=True); (wd / n / "f").write_text(n)
    worker._ensure_durable_dir(worker.JOB_STATE)
    worker._intent_path("r-f7").write_text('{"job": "x"}')   # 959v F5: admission binds the intent
    real_r = os.rename
    def flaky(src, dst, *a, **k):
        if Path(src).name == "gdelt-out":
            raise OSError("boom")
        return real_r(src, dst, *a, **k)
    os.rename = flaky
    try:
        r1 = worker._gdelt_quarantine_checkpoint("r-f7", wd)
    finally:
        os.rename = real_r
    rec = worker.JOB_STATE / "gdelt-quarantine" / "r-f7.pending.json"
    check("959r F7: a partial move reports False and keeps the persisted destination",
          r1 is False and rec.exists() and (wd / "gdelt-out").exists())
    q1 = json.loads(rec.read_text())["qdir"]
    r2 = worker._gdelt_quarantine_checkpoint("r-f7", wd)
    check("959u F4: the record is retained after a confirmed quarantine until the intent is released",
          r2 is True and rec.exists())
    worker._gdelt_drop_quarantine_record("r-f7")
    worker._intent_path("r-f7").unlink(missing_ok=True)
    check("959r F7: the replay finishes into the SAME destination and confirms both gone",
          r2 is True and not rec.exists() and not (wd / "gdelt-state").exists()
          and not (wd / "gdelt-out").exists() and (Path(q1) / "gdelt-state" / "f").exists()
          and (Path(q1) / "gdelt-out" / "f").exists())
    # F4/F7: admission replays a pending quarantine move; the intent is released only after both paths are gone
    jid7 = "t-f7"
    wd7 = worker.OUT / jid7   # 959ac-7: _execute() derives OUT/<job id>
    for n in ("gdelt-state", "gdelt-out"):
        (wd7 / n).mkdir(parents=True, exist_ok=True); (wd7 / n / "f").write_text(n)
    ip7 = worker._intent_path(jid7)
    real_r7 = os.rename
    def flaky7(src, dst, *a, **k):
        if Path(src).name == "gdelt-out":
            raise OSError("boom")
        return real_r7(src, dst, *a, **k)
    os.rename = flaky7
    try:
        # 959ac-7: driven through _execute() with a checkpoint-io-failed run,
        # so the dispatch itself reaches the quarantine and returns its result.
        _o_run7 = worker.run_gdelt_fetch
        worker.run_gdelt_fetch = lambda job, wd: {"gdelt-fetch": "checkpoint-io-failed"}
        try:
            r7a = worker._execute({"id": jid7, "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"})
            r7a = (r7a is None)   # held: dispatch returned None, no retry admitted
        finally:
            worker.run_gdelt_fetch = _o_run7
        blocked_while_broken = worker._done_or_pending(jid7)   # storage still failing: replay cannot finish
    finally:
        os.rename = real_r7
    rec7 = worker.JOB_STATE / "gdelt-quarantine" / (jid7 + ".pending.json")
    q7 = json.loads(rec7.read_text())["qdir"]
    check("959t F4: partial move through dispatch keeps the record and the intent, admission stays blocked",
          r7a is True and rec7.exists() and ip7.exists() and blocked_while_broken is True, str((r7a, ip7.exists(), blocked_while_broken)))
    # prune must keep the pending destination even when it is old and beyond the keep limits
    os.utime(q7, (1, 1))
    worker.prune_gdelt_quarantine()
    check("959t F7: a pending quarantine destination is excluded from retention pruning", Path(q7).exists())
    # storage restored: the NORMAL admission check replays and completes the same quarantine
    blocked_after = worker._done_or_pending(jid7)
    check("959t F4/F7: admission replays into the same destination, both source paths gone, record and intent removed",
          blocked_after is False and not rec7.exists() and not ip7.exists()
          and not (wd7 / "gdelt-state").exists() and not (wd7 / "gdelt-out").exists()
          and (Path(q7) / "gdelt-state" / "f").exists() and (Path(q7) / "gdelt-out" / "f").exists(),
          str((blocked_after, rec7.exists(), ip7.exists())))
    # a later attempt's intent (different identity) is never removed by a stale record
    ip7.write_text('{"job": "x", "attempt": 2}')
    rec7.write_text(json.dumps({"qdir": q7, "workdir": str(wd7), "intent": "stale-identity"}))
    worker._gdelt_replay_quarantine(jid7)
    check("959t F7: a record bound to another intent identity leaves the current intent alone", ip7.exists())
    ip7.unlink(missing_ok=True); rec7.unlink(missing_ok=True)
    # F8
    res, _ = _run_capture({"id": "r-f8", "job": live}, worker.OUT / "t959r-f8",
                          lambda c: (_ for _ in ()).throw(OSError("EMFILE")))
    check("959r F8: a pre-spawn OSError is setup-io-failed, not an escape",
          res == {"gdelt-fetch": "setup-io-failed"}, str(res))
    # F9
    arch = Path(_test_tmp.mkdtemp()) / "a"; arch.mkdir()
    for c in (["init", "-q", "-b", "archive"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        _subp.run(["git", "-C", str(arch)] + c, check=True)
    (arch / "k").write_text("k"); _subp.run(["git", "-C", str(arch), "add", "-A"], check=True)
    _subp.run(["git", "-C", str(arch), "commit", "-qm", "b"], check=True)
    sha = _subp.run(["git", "-C", str(arch), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    ok = worker._publish_clean_residue(arch)
    has = _subp.run(["git", "-C", str(arch), "rev-parse", "-q", "--verify", "refs/unconfirmed/" + sha]).returncode == 0
    check("959r F9: a failed fetch preserves the commit on refs/unconfirmed and reports failure",
          ok is False and has)
    o_sh = worker.sh
    def to_sh(cmd, *a, **k):
        if "fetch origin" in cmd:
            raise _subp.TimeoutExpired(cmd, 1)
        return o_sh(cmd, *a, **k)
    worker.sh = to_sh
    try:
        ok2 = worker._publish_clean_residue(arch)
    finally:
        worker.sh = o_sh
    check("959r F9: a fetch timeout is caught and reports failure", ok2 is False)
    o_root = worker.ROOT
    root3 = Path(_test_tmp.mkdtemp()); (root3 / "archive-push").symlink_to(arch)
    worker.ROOT = root3
    try:
        res3 = worker._publish_run({"id": "r-f9", "job": "x"}, Path(_test_tmp.mkdtemp()), {})
    finally:
        worker.ROOT = o_root
    check("959r F9: publication is blocked while cleanup or the pull is unconfirmed", res3 is False)
    # F1
    blocker = Path(_test_tmp.mkdtemp()) / "afile"; blocker.write_text("x")
    o_out = worker.OUT; worker.OUT = blocker
    jf1 = {"id": "r-f1", "job": live}
    try:
        worker._intent_path("r-f1").unlink(missing_ok=True)
        r_f1 = worker._execute(jf1)
        gone = not worker._intent_path("r-f1").exists()
    finally:
        worker.OUT = o_out
    check("959r F1: a workdir mkdir OSError releases the intent (retryable, not stranded)",
          gone and r_f1 == "incomplete", str((gone, r_f1)))
    # F9b: a failed pull blocks publication even when cleanup succeeds
    o_sh2 = worker.sh
    def pull_sh(cmd, *a, **k):
        if "rev-parse refs/remotes/origin/archive" in cmd:   # 959t F5: tip == HEAD in a remote-less stub
            return o_sh2(cmd.replace("refs/remotes/origin/archive", "HEAD"), *a, **k)
        if "pull --ff-only" in cmd:
            return o_sh2("false", timeout=10)
        if "fetch origin" in cmd or "merge-base --is-ancestor" in cmd \
                or "rev-parse -q --verify refs/remotes" in cmd:
            return o_sh2("true", timeout=10)
        return o_sh2(cmd, *a, **k)
    worker.sh = pull_sh; worker.ROOT = root3
    import io, contextlib
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            res4 = worker._publish_run({"id": "r-f9b", "job": "x"}, Path(_test_tmp.mkdtemp()), {})
    finally:
        worker.sh, worker.ROOT = o_sh2, o_root
    check("959r F9: a failed pull --ff-only blocks publication at the pull step",
          res4 is False and "archive pull failed" in buf.getvalue(), buf.getvalue())
    # F10: the attempt-bound marker is still on disk when the claim release runs
    jr = "r-f10b"; ipr = worker._intent_path(jr); ipr.parent.mkdir(parents=True, exist_ok=True)
    ipr.write_text(json.dumps({"job": "A", "started": "t1"}))
    mpr = worker._gdelt_cleanup_marker(jr); mpr.parent.mkdir(parents=True, exist_ok=True)
    mpr.write_text(json.dumps({"intent": worker._gdelt_intent_identity(jr), "claim_attempt": "att-1"}))
    seen_marker = []
    o_rc2 = worker._release_claim
    worker._release_claim = lambda jid, only_own=False, expect_attempt=False, status=None: seen_marker.append(mpr.exists()) or False
    try:
        worker._gdelt_retry_cleanup(jr)
    finally:
        worker._release_claim = o_rc2
    still = json.loads(mpr.read_text()) if mpr.exists() else None
    check("959r F10: the marker exists during _release_claim and stays as claim_pending after an unconfirmed release",
          seen_marker == [True] and still and still.get("claim_pending") is True, str((seen_marker, still)))
    # F10
    ev = []
    real_fs, real_fd = os.fsync, worker._fsync_dir
    os.fsync = lambda fd: ev.append("file") or real_fs(fd)
    worker._fsync_dir = lambda d: ev.append("dir")
    try:
        mp = Path(_test_tmp.mkdtemp()) / "m.json"
        worker._write_synced(mp, "{}")
    finally:
        os.fsync, worker._fsync_dir = real_fs, real_fd
    check("959r F10: the marker file is fsynced, then its directory", ev == ["file", "dir"] and mp.read_text() == "{}", str(ev))
    j = "r-f10"; mk = worker._gdelt_cleanup_marker(j); mk.parent.mkdir(parents=True, exist_ok=True)
    mk.write_text("{}"); worker._intent_path(j).unlink(missing_ok=True)
    worker._gdelt_release_intent(j, drop_marker=False)
    kept = mk.exists()
    worker._gdelt_release_intent(j)
    check("959r F10: the marker survives an intent release that defers to the claim release, and is dropped otherwise",
          kept and not mk.exists())


class _RespStatus(_RespCL):
    """959z N7: a response that reports an HTTP status."""
    def __init__(self, b, cl, status):
        _RespCL.__init__(self, b, cl)
        self.status = status


def test_959ar_7_master_listing_byte_bound():
    _fixtures_env()
    body = b"123 abc http://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"
    livejob = "gdelt-fetch --start 20240501000000 --end 20240501000000"
    class _Counting(_RespStatus):
        reads = 0
        def read(self, *a, **k):
            _Counting.reads += 1
            return _RespStatus.read(self, *a, **k)
    o_open, o_max = worker.urlopen, worker.GDELT_MASTER_MAX_BYTES
    out = {}
    try:
        worker.GDELT_MASTER_MAX_BYTES = len(body) * 2 + 40
        # declared length over the limit: refused before any body read
        _Counting.reads = 0
        def big_decl(req, timeout=0):
            r = _Counting(_stream_body(req, body), 0, 200)
            r.headers = {"Content-Length": str(worker.GDELT_MASTER_MAX_BYTES + 1)}
            return r
        worker.urlopen = big_decl
        out["declared"] = _run_capture({"id": "ar7-d", "job": livejob}, worker.OUT / "t959ar7-d", lambda c: _Res())[0]
        out["declared_reads"] = _Counting.reads
        # no Content-Length header and a body past the limit: stops while streaming
        worker.urlopen = lambda req, timeout=0: _Counting(_stream_body(req, body) * 5, None, 200)
        out["streamed"] = _run_capture({"id": "ar7-s", "job": livejob}, worker.OUT / "t959ar7-s", lambda c: _Res())[0]
        # control: ordinary size still passes
        worker.urlopen = lambda req, timeout=0: _RespStatus(_stream_body(req, body), 0, 200)
        out["ok"] = _run_capture({"id": "ar7-ok", "job": livejob}, worker.OUT / "t959ar7-ok", lambda c: _Res())[0]
    finally:
        worker.urlopen, worker.GDELT_MASTER_MAX_BYTES = o_open, o_max
    check("959ar-7: a declared length over the limit fails with master-download-failed before any body read",
          out["declared"] == {"gdelt-fetch": "master-download-failed"} and out["declared_reads"] == 0, str(out))
    check("959ar-7: a streamed body past the limit (no header) fails with master-download-failed",
          out["streamed"] == {"gdelt-fetch": "master-download-failed"}, str(out))
    check("959ar-7: control, a listing under the limit passes", out["ok"] == {"gdelt-fetch": "ok"}, str(out))


class _ChunkedResp:
    """959at at-9: a streaming response that returns the given chunks one per read() call,
    whatever size is asked for, and counts the reads. No Content-Length header."""
    def __init__(self, chunks):
        self.chunks, self.reads = list(chunks), 0
        self.headers, self.status = {}, 200
    def read(self, n=-1):
        self.reads += 1
        return self.chunks.pop(0) if self.chunks else b""
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_959at_9_byte_limit_crossed_over_several_reads():
    _fixtures_env()
    livejob = "gdelt-fetch --start 20240501000000 --end 20240501000000"
    body = b"123 abc http://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"
    o_open, o_max = worker.urlopen, worker.GDELT_MASTER_MAX_BYTES
    resp = {}
    try:
        worker.GDELT_MASTER_MAX_BYTES = 100
        # three chunks of 40 bytes: each is under the cap, the running total (120) passes it
        # on the third read. The sentinel chunk after them must never be read.
        def over(req, timeout=0):
            resp["r"] = _ChunkedResp([b"a" * 40, b"b" * 40, b"c" * 40, b"SENTINEL\n"])
            return resp["r"]
        worker.urlopen = over
        res = _run_capture({"id": "at9-over", "job": livejob}, worker.OUT / "t959at9-over", lambda c: _Res())[0]
        reads_over, left_over = resp["r"].reads, list(resp["r"].chunks)
        # control: the same three-read shape, total under the cap, a valid listing: passes
        worker.GDELT_MASTER_MAX_BYTES = len(body) * 2 + 40
        third = len(body) // 3
        def under(req, timeout=0):
            data = _stream_body(req, body)
            resp["u"] = _ChunkedResp([data[:third], data[third:2 * third], data[2 * third:]])
            return resp["u"]
        worker.urlopen = under
        ok = _run_capture({"id": "at9-ok", "job": livejob}, worker.OUT / "t959at9-ok", lambda c: _Res())[0]
    finally:
        worker.urlopen, worker.GDELT_MASTER_MAX_BYTES = o_open, o_max
    check("959at at-9: a body whose chunks are each under the cap but together over it is rejected",
          res == {"gdelt-fetch": "master-download-failed"}, str(res))
    check("959at at-9: rejected on the third read, before the sentinel chunk was read",
          reads_over == 3 and left_over == [b"SENTINEL\n"], str((reads_over, left_over)))
    check("959at at-9: control, a multi-read body under the cap passes", ok == {"gdelt-fetch": "ok"}, str(ok))


class _FrozenTime:
    """A stand-in for the time module inside worker.py: time.time() is fixed, the rest delegates."""
    def __init__(self, t):
        self._t = t
    def time(self):
        return self._t
    def __getattr__(self, name):
        return getattr(time, name)


def test_959at_worker():
    import errno as _errno
    import types as _types
    _fixtures_env()
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"

    # at-6: the Git isolation restores the caller's environment on exit
    os.environ["GIT_CONFIG_GLOBAL"] = "/caller/own/config"
    with _isolated_git_env():
        inside = os.environ.get("GIT_CONFIG_GLOBAL")
    check("959at at-6: inside the suite scope Git config comes from /dev/null", inside == os.devnull, str(inside))
    check("959at at-6: after the scope the caller's GIT_CONFIG_GLOBAL is back",
          os.environ.get("GIT_CONFIG_GLOBAL") == "/caller/own/config")
    os.environ["GIT_CONFIG_GLOBAL"] = os.devnull   # the suite's own value, for the rest of the run

    # at-10: a queue file holding JSON null admits nothing and raises nothing
    bus = Path(_test_tmp.mkdtemp()); (bus / "queue" / "claims").mkdir(parents=True)
    o_bus, o_push = worker.BUS, worker.push_bus
    worker.BUS, worker.push_bus = bus, lambda m: True
    try:
        (bus / "queue" / "queue.json").write_text("null")
        try:
            r_null = worker.claim({"id": "at10-null", "job": "gdelt-fetch"})
        except TypeError as e:
            r_null = "TypeError %s" % e
        (bus / "queue" / "queue.json").write_text('{"id": "at10-ctl"}')
        try:
            r_obj = worker.claim({"id": "at10-ctl", "job": "gdelt-fetch"})
        except TypeError as e:
            r_obj = "TypeError %s" % e
        (bus / "queue" / "queue.json").write_text(json.dumps([{"id": "at10-ctl", "job": "gdelt-fetch"}]))
        o_wca, wrote = worker._write_claim_atomic, []
        worker._write_claim_atomic = lambda pth, txt: wrote.append(Path(pth).name) or o_wca(pth, txt)
        try:
            r_list = worker.claim({"id": "at10-ctl", "job": "gdelt-fetch"})
        finally:
            worker._write_claim_atomic = o_wca
    finally:
        worker.BUS, worker.push_bus = o_bus, o_push
    check("959at at-10: a null queue file on the claim re-read rejects the claim (no TypeError)", r_null is False, str(r_null))
    check("959at at-10: a non-list queue object also rejects it", r_obj is False, str(r_obj))
    check("959at at-10: control, a list that holds the job admits it and writes the claim",
          r_list is True and (bus / "queue" / "claims" / "at10-ctl.json").exists())
    check("959at at-14: claim() writes its record through the atomic writer", wrote == ["at10-ctl.json"], str(wrote))
    # the refresh thread uses it too
    bus = Path(_test_tmp.mkdtemp()); (bus / "queue" / "claims").mkdir(parents=True)
    (bus / "queue" / "claims" / "at14r.json").write_text(json.dumps({"worker": "w", "at": "x", "attempt": "A1"}))
    o_bus, o_exec, o_sec, o_push, o_wca = worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus, worker._write_claim_atomic
    wrote, pushes14 = [], []
    worker.BUS, worker.CLAIM_REFRESH_SECONDS, worker.push_bus = bus, 0.05, lambda m: pushes14.append(m) or True
    worker._write_claim_atomic = lambda pth, txt: wrote.append(Path(pth).name) or o_wca(pth, txt)
    def wait_exec(job):
        dl = time.time() + 10
        while len(pushes14) < 2 and time.time() < dl:
            time.sleep(0.01)
        return None
    worker._execute = wait_exec
    try:
        worker.execute({"id": "at14r", "job": "gdelt-fetch"})
    finally:
        worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus, worker._write_claim_atomic = o_bus, o_exec, o_sec, o_push, o_wca
    check("959at at-14: the claim refresh rewrites the claim through the atomic writer", "at14r.json" in wrote, str(wrote))

    # at-14: the claim is replaced atomically; the temp file is not inside the tree `add -A` stages
    bus = Path(_test_tmp.mkdtemp()); (bus / "queue" / "claims").mkdir(parents=True)
    _disposable_checkout(bus)
    cp = bus / "queue" / "claims" / "at14.json"
    old_txt = json.dumps({"worker": "w", "at": "old", "attempt": "A1"})
    cp.write_text(old_txt)
    snap = {}
    o_bus, o_rep = worker.BUS, os.replace
    def spy_replace(a, b, *x, **k):
        snap["during"] = cp.read_text()                        # what a concurrent `git add -A` would see
        snap["listing"] = sorted(os.listdir(bus / "queue" / "claims"))
        snap["tmp_inside_tree"] = str(a).startswith(str(bus)) and "/.git/" not in str(a)
        return o_rep(a, b, *x, **k)
    worker.BUS = bus
    os.replace = spy_replace
    try:
        worker._write_claim_atomic(cp, json.dumps({"worker": "w", "at": "new", "attempt": "A1"}))
    finally:
        os.replace, worker.BUS = o_rep, o_bus
    check("959at at-14: until the atomic replace the claim still holds the COMPLETE old record",
          snap.get("during") == old_txt, str(snap))
    check("959at at-14: no temp file sits in the claims directory or elsewhere in the work tree",
          snap.get("listing") == ["at14.json"] and snap.get("tmp_inside_tree") is False, str(snap))
    check("959at at-14: afterwards the claim is the new record", json.loads(cp.read_text())["at"] == "new")

    # at-11: restore and candidate reconciliation never fetch through a parent repository
    jid = "at11"
    _make_archive_run("2026-11-27", "100400", "x", jid, "f1\n", matches='{"file": "f1"}\n')
    o_own, o_sh = worker._archive_is_own_worktree, worker.sh
    cmds = []
    def spy_sh(cmd, *a, **k):
        cmds.append(cmd)
        return o_sh(cmd, *a, **k)
    worker._archive_is_own_worktree = lambda arch: False
    worker.sh = spy_sh
    try:
        res, _ = _run_capture({"id": jid, "job": fix}, worker.OUT / "t959at-11", lambda c: _Res())
        restore_fetches = [c for c in cmds if "archive-push" in c and " fetch " in c]
        cmds.clear()
        cand = worker._gdelt_candidate_path("at11-p")
        cand.parent.mkdir(parents=True, exist_ok=True)
        cand.write_text(json.dumps({"done_sha256": "0" * 64, "publication_id": "pub-1"}))
        probe = worker._gdelt_candidate_probe("at11-p")
        probe_fetches = [c for c in cmds if "archive-push" in c and " fetch " in c]
        cand.unlink()
    finally:
        worker._archive_is_own_worktree, worker.sh = o_own, o_sh
    check("959at at-11: restore does not fetch when archive-push is not its own worktree", not restore_fetches, str(restore_fetches))
    check("959at at-11: and the unknown archive result is not a fresh start / success",
          res != {"gdelt-fetch": "ok"}, str(res))
    check("959at at-11: the candidate probe returns unknown without fetching",
          probe == ("unknown",) and not probe_fetches, str((probe, probe_fetches)))

    # at-12: a gap in the matches parts is refused before the joined file is created
    for label, idxs, ok in (("gap 0000+0002", (0, 2), False), ("missing 0000", (1,), False), ("contiguous", (0, 1, 2), True)):
        d = Path(_test_tmp.mkdtemp())
        for i in idxs:
            (d / ("matches.jsonl.part%04d" % i)).write_bytes(("row%d\n" % i).encode())
        try:
            worker._gdelt_join_parts(d, "matches.jsonl")
            err = None
        except RuntimeError as e:
            err = str(e)
        if ok:
            check("959at at-12: %s parts join in order" % label,
                  err is None and (d / "matches.jsonl").read_bytes() == b"row0\nrow1\nrow2\n"
                  and not list(d.glob("*.part*")))
        else:
            check("959at at-12: %s is refused, no joined file, parts untouched" % label,
                  err is not None and not (d / "matches.jsonl").exists()
                  and len(list(d.glob("*.part*"))) == len(idxs), str(err))

    # at-13 (and Moos's aq-15 survivor): which write failures keep the checkpoint
    def runner(cmd):
        (Path(_tok(cmd, "--out")) / "matches.jsonl").write_text('{"a": 1}\n')
        (Path(_tok(cmd, "--state")) / "done.txt").write_text("f1\n")
        return _Res()
    real_wt, o_cp = Path.write_text, worker.shutil.copy2
    def fail_names(*names):
        def wt(self, *a, **k):
            if self.name in names:
                raise OSError(_errno.ENOSPC, "No space left on device")
            return real_wt(self, *a, **k)
        return wt
    Path.write_text = fail_names("gdelt-state-summary.json")
    try:
        res13, _ = _run_capture({"id": "at13-sum", "job": fix}, worker.OUT / "t959at13-sum", runner)
    finally:
        Path.write_text = real_wt
    check("959at at-13: ENOSPC writing gdelt-state-summary.json after staging is report-io-failed, not checkpoint-io-failed",
          res13 == {"gdelt-fetch": "report-io-failed"}, str(res13))
    check("959at at-13: the intact local checkpoint is kept",
          (worker.OUT / "t959at13-sum" / "gdelt-out" / "matches.jsonl").read_text() == '{"a": 1}\n')
    _make_archive_run("2026-11-27", "100500", "x", "at13-md", "f1\n", matches='{"file": "f1"}\n', mode="live",
                      window=("20240501000000", "20240501000000"))
    o_url = worker.urlopen
    def down(req, timeout=300):
        raise OSError("down")
    for target in ("gdelt-fetch.log", "gdelt_fetch.json"):
        worker.urlopen = down
        Path.write_text = fail_names(target)
        try:
            wd = worker.OUT / ("t959at13-md-" + target[:10]); wd.mkdir(parents=True, exist_ok=True)
            res = worker.run_gdelt_fetch({"id": "at13-md", "job": "gdelt-fetch --start 20240501000000 --end 20240501000000"}, wd)
        finally:
            worker.urlopen = o_url
            Path.write_text = real_wt
        check("959at at-13: the master-download failure handler with a failing %s write is report-io-failed" % target,
              res == {"gdelt-fetch": "report-io-failed"}, str(res))
    # Moos: staging ENOSPC combined with a failing log write keeps setup-io-failed (aq-15 reused, no new status)
    def enospc(*a, **k):
        raise OSError(_errno.ENOSPC, "injected")
    worker.shutil.copy2 = enospc
    Path.write_text = fail_names("gdelt-fetch.log")
    try:
        res_c, _ = _run_capture({"id": "at13-combo", "job": fix}, worker.OUT / "t959at13-combo", runner)
    finally:
        worker.shutil.copy2 = o_cp
        Path.write_text = real_wt
    check("959at aq-15 combination: staging ENOSPC plus a failing log write is setup-io-failed",
          res_c == {"gdelt-fetch": "setup-io-failed"}, str(res_c))
    check("959at aq-15 combination: the local checkpoint is untouched",
          (worker.OUT / "t959at13-combo" / "gdelt-out" / "matches.jsonl").read_text() == '{"a": 1}\n')

    # at-15 / at-16: sync order in the quarantine move
    events = []
    o_fd, o_rm, o_ren = worker._fsync_dir, worker.shutil.rmtree, os.rename
    def rec_fd(p):
        events.append(("sync", str(p)))
        return o_fd(p)
    def rec_rm(p, *a, **k):
        events.append(("rm", str(p)))
        return o_rm(p, *a, **k)
    base = Path(_test_tmp.mkdtemp())
    (base / "src").mkdir(); (base / "src" / "f").write_text("leftover")
    (base / "dst").mkdir(); (base / "dst" / "f").write_text("complete")
    worker._fsync_dir, worker.shutil.rmtree = rec_fd, rec_rm
    try:
        worker._gdelt_move_dir(base / "src", base / "dst")
    finally:
        worker._fsync_dir, worker.shutil.rmtree = o_fd, o_rm
    i_sync = events.index(("sync", str(base))) if ("sync", str(base)) in events else -1
    i_rm = events.index(("rm", str(base / "src"))) if ("rm", str(base / "src")) in events else -1
    check("959at at-15: the destination's parent directory is synced BEFORE the replay removes the source",
          0 <= i_sync < i_rm, str(events))
    events.clear()
    base = Path(_test_tmp.mkdtemp())
    (base / "src" / "a" / "b").mkdir(parents=True)
    (base / "src" / "a" / "b" / "f").write_text("deep"); (base / "src" / "top").write_text("t")
    def exdev(a, b, *x, **k):
        if Path(a).name == "src":
            raise OSError(_errno.EXDEV, "cross-device")
        if str(a).endswith(".copying"):
            events.append(("rename", str(a)))
        return o_ren(a, b, *x, **k)
    worker._fsync_dir, worker.shutil.rmtree, os.rename = rec_fd, rec_rm, exdev
    try:
        worker._gdelt_move_dir(base / "src", base / "dst")
    finally:
        worker._fsync_dir, worker.shutil.rmtree, os.rename = o_fd, o_rm, o_ren
    tmp_root = str(base / "dst.copying")
    i_ren = [i for i, e in enumerate(events) if e[0] == "rename"]
    need = [("sync", tmp_root + "/a/b"), ("sync", tmp_root + "/a"), ("sync", tmp_root)]
    pos = [events.index(n) if n in events else 10 ** 6 for n in need]
    check("959at at-16: every copied directory is synced, bottom-up, before the rename that publishes the copy",
          i_ren and pos == sorted(pos) and pos[-1] < i_ren[0], str(events))
    check("959at at-16: the copy arrived intact", (base / "dst" / "a" / "b" / "f").read_text() == "deep" and not (base / "src").exists())

    # at-17: a repeated millisecond never reuses an earlier quarantine directory
    root = Path(_test_tmp.mkdtemp())
    o_t = worker.time
    worker.time = _FrozenTime(1700000000.123)
    try:
        d1 = worker._gdelt_new_qdir(root, "at17")
        (d1 / "keep").write_text("earlier")
        d2 = worker._gdelt_new_qdir(root, "at17")
    finally:
        worker.time = o_t
    check("959at at-17: the same job and millisecond give a NEW empty directory, the earlier one is untouched",
          d1 != d2 and d2.is_dir() and not list(d2.iterdir()) and (d1 / "keep").read_text() == "earlier", str((d1, d2)))
    worker._gdelt_progress_clear("at17")
    qroot = worker.JOB_STATE / "gdelt-quarantine"; qroot.mkdir(parents=True, exist_ok=True)
    old_q = qroot / "at17-1700000000123"
    (old_q / "gdelt-state").mkdir(parents=True); (old_q / "gdelt-state" / "done.txt").write_text("OLD\n")
    (old_q / "gdelt-out").mkdir(); (old_q / "gdelt-out" / "matches.jsonl").write_text("OLD\n")
    def fake_run(job, wd):
        for dn, f in (("gdelt-state", "done.txt"), ("gdelt-out", "matches.jsonl")):
            (Path(wd) / dn).mkdir(parents=True, exist_ok=True); (Path(wd) / dn / f).write_text("NEW\n")
        return {"gdelt-fetch": "checkpoint-io-failed"}
    o_pub, o_run = worker.publish, worker.run_gdelt_fetch
    worker.publish, worker.run_gdelt_fetch = (lambda job, wd, m: "sha"), fake_run
    worker.time = _FrozenTime(1700000000.123)
    try:
        r17 = worker._execute({"id": "at17", "job": fix})
    finally:
        worker.time = o_t
        worker.publish, worker.run_gdelt_fetch = o_pub, o_run
    new_q = [q for q in qroot.glob("at17-*") if q != old_q and q.is_dir()]
    check("959at at-17: a second quarantine in the same millisecond lands in its own directory with the NEW pair intact",
          len(new_q) == 1 and (new_q[0] / "gdelt-state" / "done.txt").read_text() == "NEW\n"
          and (old_q / "gdelt-state" / "done.txt").read_text() == "OLD\n", str((r17, new_q)))

    # at-18: parked recovery replays against the claim recorded at parking, never the current one
    jid = "at18"
    worker._gdelt_progress_clear(jid)
    assert worker._begin_execution({"id": jid, "job": fix})
    ident = worker._gdelt_intent_identity(jid)
    bus = Path(_test_tmp.mkdtemp()); (bus / "queue" / "claims").mkdir(parents=True)
    (bus / "queue" / "claims" / (jid + ".json")).write_text(json.dumps({"worker": os.uname().nodename, "attempt": "B-LIVE"}))
    wd = worker.OUT / jid
    if wd.exists():
        o_rm(wd)
    wd.mkdir(parents=True)
    for suffix in ("@A-PARKED", ""):
        for dn, f in (("gdelt-state", "done.txt"), ("gdelt-out", "matches.jsonl")):
            h = wd / (worker._GDELT_PARK_PREFIX + ident[:12] + "-" + dn + suffix)
            h.mkdir(); (h / f).write_text("parked%s\n" % suffix)
        calls = []
        o_bus, o_relc = worker.BUS, worker._release_claim
        worker.BUS = bus
        worker._release_claim = lambda j, only_own=False, expect_attempt=False, status=None: calls.append(expect_attempt) or True
        try:
            done = worker._gdelt_recover_parked(jid)
        finally:
            worker.BUS, worker._release_claim = o_bus, o_relc
        qd = [q for q in (worker.JOB_STATE / "gdelt-quarantine").glob(jid + "-*") if q.is_dir()]
        label = "recorded attempt" if suffix else "legacy name, no recorded attempt"
        check("959at at-18: parked recovery (%s) completes and the files reach the quarantine" % label,
              done is True and qd and any((q / "gdelt-state" / "done.txt").exists() for q in qd), str((done, qd)))
        if suffix:
            check("959at at-18: only the claim recorded at parking (A-PARKED) is handed off, never the live B-LIVE claim",
                  calls == ["A-PARKED"], str(calls))
        else:
            check("959at at-18: a legacy parked pair releases NO claim (unidentified claim kept)", calls == [], str(calls))
            check("959at at-18: the live claim file is untouched", (bus / "queue" / "claims" / (jid + ".json")).exists())
        for q in qd:
            o_rm(q)
        if suffix:
            assert worker._begin_execution({"id": jid, "job": fix}) or worker._gdelt_intent_identity(jid) is None
            ident = worker._gdelt_intent_identity(jid) or ident


def test_959aa_worker_findings():
    _fixtures_env()
    _ensure_remote()
    dg = worker._gdelt_input_digests()
    win = ("20240501000000", "20240501000000")
    job = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    arch = worker.ROOT / "archive-push"
    def cfgs(out, which):
        d = {}
        if "main" in which:
            d["config.json"] = {"start": win[0], "end": win[1], dg["config.json"][0]: dg["config.json"][1], "out": str(out)}
        if "macro" in which:
            d["macro_config.json"] = {"start": win[0], "end": win[1], dg["macro_config.json"][0]: dg["macro_config.json"][1], "out": str(out)}
        return d
    def mk_runner(which, rows):
        def runner(cmd):
            out = Path(_tok(cmd, "--out")); st = Path(_tok(cmd, "--state"))
            for fn in rows:
                (out / fn).write_text('{"file": "f1"}\n')
            (st / "done.txt").write_text("f1\n")
            if "macro_matches.jsonl" in rows:
                (st / "macro_done.txt").write_text("f1\n")   # 959aj-6: f1 is completed in the macro channel too
            for name, c in cfgs(out, which).items():
                (st / name).write_text(json.dumps(c))
            raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
        return runner
    # N4: macro-only config with a non-empty matches.jsonl is unrestorable, so it must not publish as timeout
    res, _ = _run_capture({"id": "aa-n4a", "job": job}, worker.OUT / "t959aa-n4a",
                          mk_runner(("macro",), ("matches.jsonl", "macro_matches.jsonl")))
    check("959aa N4: matches.jsonl rows with only a macro config are timeout-unbound, not timeout",
          res == {"gdelt-fetch": "timeout-unbound"}, str(res))
    res, _ = _run_capture({"id": "aa-n4b", "job": job}, worker.OUT / "t959aa-n4b",
                          mk_runner(("main",), ("matches.jsonl", "macro_matches.jsonl")))
    check("959aa N4: macro_matches.jsonl rows with only the main config are timeout-unbound",
          res == {"gdelt-fetch": "timeout-unbound"}, str(res))
    # positive: the same runner with both configs publishes as timeout AND the published result restores in a fresh workdir
    wdp = worker.OUT / "t959aa-n4c"
    if wdp.exists():
        _sh.rmtree(wdp)
    res, _ = _run_capture({"id": "aa-n4c", "job": job}, wdp, mk_runner(("main", "macro"), ("matches.jsonl", "macro_matches.jsonl")))
    sha = worker.publish({"id": "aa-n4c", "job": job}, wdp, {"job": job})
    wdr = worker.OUT / "t959aa-n4c-fresh"
    if wdr.exists():
        _sh.rmtree(wdr)
    wdr.mkdir(parents=True)
    got = worker._gdelt_restore_remote(arch, "aa-n4c", wdr / "gdelt-state", wdr / "gdelt-out", mode="fixtures")
    check("959aa N4: with both configs the timeout publishes and restores in a fresh workdir",
          res == {"gdelt-fetch": "timeout"} and bool(sha) and got is not None
          and (wdr / "gdelt-out" / "matches.jsonl").read_text() == '{"file": "f1"}\n'
          and (wdr / "gdelt-out" / "macro_matches.jsonl").exists()
          and (wdr / "gdelt-state" / "done.txt").read_text() == "f1\n", str((res, sha, got)))
    check("959aj-6: the restored macro row is exact and macro_done.txt carries f1",
          (wdr / "gdelt-out" / "macro_matches.jsonl").read_text() == '{"file": "f1"}\n'
          and (wdr / "gdelt-state" / "macro_done.txt").read_text() == "f1\n",
          str(((wdr / "gdelt-out" / "macro_matches.jsonl").read_text(), (wdr / "gdelt-state").iterdir() and sorted(x.name for x in (wdr / "gdelt-state").iterdir()))))
    # the bound check itself (publish and restore agree), without the harness
    sd, od = Path(_test_tmp.mkdtemp()), Path(_test_tmp.mkdtemp())
    (od / "matches.jsonl").write_text("{}\n")
    (sd / "macro_config.json").write_text(json.dumps(cfgs(od, ("macro",))["macro_config.json"]))
    check("959aa N4: _gdelt_state_window_bound is False for rows without their own config",
          worker._gdelt_state_window_bound(sd, *win, digests=dg, out_dir=od) is False)
    (sd / "config.json").write_text(json.dumps(cfgs(od, ("main",))["config.json"]))
    check("959aa N4: and True once the channel's config exists",
          worker._gdelt_state_window_bound(sd, *win, digests=dg, out_dir=od) is True)
    # boundary: an EMPTY (zero-byte) matches.jsonl has no rows, so it does not need config.json
    sd2, od2 = Path(_test_tmp.mkdtemp()), Path(_test_tmp.mkdtemp())
    (od2 / "matches.jsonl").write_text("")
    (sd2 / "macro_config.json").write_text(json.dumps(cfgs(od2, ("macro",))["macro_config.json"]))
    check("959aa N4: an empty matches.jsonl does not require the main config (boundary)",
          worker._gdelt_state_window_bound(sd2, *win, digests=dg, out_dir=od2) is True)

    # N2 (validator): identity comes from the parsed URL path; a fragment that changes it is refused
    def val(lines):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_text(lines)
        try:
            return worker._validate_master_file(tf, "m", None, (win[0], win[1]))
        except ValueError as e:
            return str(e)
    U = "http://data.gdeltproject.org/gdeltv2/"
    A, B = "20240501000000.gkg.csv.zip", "20240501001500.gkg.csv.zip"
    r = val("1 a %s%s#/%s\n" % (U, A, B))
    check("959aa N2: a fragment that makes the apparent name another archive is refused (validator)",
          isinstance(r, str) and "fragment" in r, str(r))
    r = val("1 a %s%s\n2 b %s%s\n" % (U, A, U, B))
    check("959aa N2: plain URLs for A and B stay valid", r == 2, str(r))
    r = val("1 a %sother.txt#/%s\n2 b %s%s\n" % (U, A, U, B))
    check("959aa N2: a fragment hiding an in-window name behind an unrelated path is refused", isinstance(r, str), str(r))
    # N10: an unreadable record directory is "protection unknown" (None); an absent one is empty
    qroot = worker.JOB_STATE / "gdelt-quarantine"
    if qroot.exists():
        _sh.rmtree(qroot)
    check("959aa N10: an absent record directory is an empty set (no records)", worker._gdelt_pending_source_workdirs() == set())
    qroot.mkdir(parents=True)
    wdn = worker.OUT / "t959aa-n10"
    if wdn.exists():
        _sh.rmtree(wdn)
    wdn.mkdir(parents=True); os.utime(wdn, (1, 1))
    (qroot / "aa-n10.pending.json").write_text(json.dumps({"workdir": str(wdn)}))
    check("959aa N10: a readable record protects its workdir", worker._gdelt_pending_source_workdirs() == {str(wdn)})
    # 959ab G: inject the PermissionError at the directory enumeration (chmod 0 does not
    # make the dir unreadable for a root / CAP_DAC_OVERRIDE test process)
    o_iter = Path.iterdir
    def bad_iter(self):
        if self == qroot:
            raise PermissionError(13, "injected: record directory unreadable")
        return o_iter(self)
    Path.iterdir = bad_iter
    try:
        unreadable = worker._gdelt_pending_source_workdirs()
        worker.prune_out()
        kept = wdn.exists()
    finally:
        Path.iterdir = o_iter
    check("959aa N10: an unreadable record directory reports None and prune_out keeps the protected workdir",
          unreadable is None and kept, str((unreadable, kept)))
    _sh.rmtree(qroot, ignore_errors=True); _sh.rmtree(wdn, ignore_errors=True)
    # N9: the pending record outlives the intent release until the claim hand-off is safe
    worker._ensure_durable_dir(worker.JOB_STATE)
    qroot.mkdir(parents=True, exist_ok=True)
    def n9(jid, release_ok, marker_ok):
        rec = qroot / (jid + ".pending.json")
        rec.write_text(json.dumps({"workdir": str(worker.OUT / ("t959aa-" + jid))}))
        o_run, o_q, o_rel, o_ws = worker.run_gdelt_fetch, worker._gdelt_quarantine_checkpoint, worker._release_claim, worker._write_synced
        o_bus, o_sec, o_push = worker.BUS, worker.CLAIM_REFRESH_SECONDS, worker.push_bus
        o_note = worker._gdelt_note_incomplete
        bus = Path(_test_tmp.mkdtemp()); (bus / "queue" / "claims").mkdir(parents=True)
        during = []
        worker.BUS, worker.CLAIM_REFRESH_SECONDS, worker.push_bus = bus, 3600, lambda m: None
        (bus / "queue" / "claims" / (jid + ".json")).write_text(json.dumps({"worker": "w", "at": "x", "attempt": "ATT-" + jid}))
        worker.run_gdelt_fetch = lambda job, wd: {"gdelt-fetch": "checkpoint-io-failed"}
        worker._gdelt_quarantine_checkpoint = lambda j, wd, *_a: True; worker._gdelt_note_incomplete = lambda *a, **k: None
        def rel(j, *a, **k):
            during.append(rec.exists())      # the record must still exist when the claim release runs
            return release_ok
        worker._release_claim = rel
        if not marker_ok:
            def ws(path, text):
                if "cleanup" in str(path) or str(path).endswith(".claim-cleanup.json") or True:
                    raise OSError("marker write failed")
            worker._write_synced = ws
        try:
            out = worker.execute({"id": jid, "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"})
        finally:
            (worker.run_gdelt_fetch, worker._gdelt_quarantine_checkpoint, worker._release_claim, worker._write_synced) = (o_run, o_q, o_rel, o_ws)
            worker.BUS, worker.CLAIM_REFRESH_SECONDS, worker.push_bus = o_bus, o_sec, o_push
            worker._gdelt_note_incomplete = o_note
        left = rec.exists(); rec.unlink(missing_ok=True); worker._intent_path(jid).unlink(missing_ok=True)
        mk = None   # 959ac-8: the cleanup marker that replaced the quarantine record
        try:
            mk = json.loads(worker._gdelt_cleanup_marker(jid).read_text())
        except (OSError, ValueError):
            pass
        worker._gdelt_cleanup_marker(jid).unlink(missing_ok=True)
        return left, during, mk
    left, during, _mk0 = n9("aa-n9a", False, False)
    # 959az2 F11 (existing check changed): with no durable marker the claim obligation cannot be persisted, so the
    # intent is now KEPT and the claim release is never reached (during == []); the record is still retained.
    check("959aa N9: claim release failed AND no durable marker: the pending record is retained", left is True and during == [], str((left, during)))
    left, during, _mk0 = n9("aa-n9b", True, True)
    check("959aa N9: claim release confirmed: the record was still present during the release, then dropped", left is False and during == [True], str((left, during)))
    left, during, mk = n9("aa-n9c", False, True)
    check("959aa N9: release unconfirmed but the cleanup marker is durable: the record is dropped", left is False and during == [True], str((left, during)))
    check("959ac-8: the cleanup marker that replaced the record carries the claim attempt ID",
          mk == {"claim_pending": True, "claim_attempt": "ATT-aa-n9c"}, str(mk))


@_git_isolated
def test_959z_worker_findings():
    import threading
    _fixtures_env()
    _ensure_remote()
    dg = worker._gdelt_input_digests()
    win = ("20240501000000", "20240501000000")
    cfg = {"start": win[0], "end": win[1], dg["config.json"][0]: dg["config.json"][1]}
    # N5: a positive timeout checkpoint needs `out`; a bound config without it is unbound
    base = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    def runner_no_out(cmd):
        out = Path(_tok(cmd, "--out")); st = Path(_tok(cmd, "--state"))
        (out / "matches.jsonl").write_text('{"a": 1}\n'); (st / "done.txt").write_text("f1\n")
        (st / "config.json").write_text(json.dumps(cfg))
        raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
    res, _ = _run_capture({"id": "z-n5a", "job": base}, worker.OUT / "t959z-n5a", runner_no_out)
    check("959z N5: a window-bound timeout config WITHOUT out is timeout-unbound", res == {"gdelt-fetch": "timeout-unbound"}, str(res))
    def runner_out(cmd):
        out = Path(_tok(cmd, "--out")); st = Path(_tok(cmd, "--state"))
        (out / "matches.jsonl").write_text('{"a": 1}\n'); (st / "done.txt").write_text("f1\n")
        (st / "config.json").write_text(json.dumps(dict(cfg, out=str(out))))
        raise _sp.TimeoutExpired(cmd, 7200, output=b"", stderr="")
    res, _ = _run_capture({"id": "z-n5b", "job": base}, worker.OUT / "t959z-n5b", runner_out)
    check("959z N5: the same timeout WITH out is published as timeout", res == {"gdelt-fetch": "timeout"}, str(res))
    # published timeout checkpoint restores into a fresh workdir
    rd = _make_archive_run("2026-11-27", "130000", "x", "z-n5r", "f1\n", config={"config.json": dict(cfg, out="/old/predecessor/out")})
    wd = worker.OUT / "t959z-n5r"
    if wd.exists():
        _sh.rmtree(wd)
    wd.mkdir(parents=True)
    arch = worker.ROOT / "archive-push"
    got = worker._gdelt_restore_remote(arch, "z-n5r", wd / "gdelt-state", wd / "gdelt-out", mode="fixtures")
    c = json.loads((wd / "gdelt-state" / "config.json").read_text()) if got else {}
    check("959z N5: a published timeout checkpoint restores into a fresh workdir with out re-pointed",
          got is not None and c.get("out") == str(wd / "gdelt-out") and (wd / "gdelt-state" / "done.txt").read_text() == "f1\n", str((got, c)))
    # N6: out comparison
    sd = Path(_test_tmp.mkdtemp()); od = Path(_test_tmp.mkdtemp())
    check("959z N6: no config at all is compatible", worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(od))))
    check("959z N6: matching out is compatible", worker._gdelt_local_state_compatible(sd, win, dg, od))
    link = Path(_test_tmp.mkdtemp()) / "lnk"; os.symlink(od, link)
    (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(link))))
    check("959z N6: out compared by realpath (symlink to the same dir)", worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "config.json").write_text(json.dumps(dict(cfg, out=str(od) + "-other")))
    check("959z N6: a different out is incompatible", not worker._gdelt_local_state_compatible(sd, win, dg, od))
    (sd / "config.json").write_text(json.dumps(cfg))
    check("959z N6: a config with no out is incompatible when out_dir is given", not worker._gdelt_local_state_compatible(sd, win, dg, od))
    check("959z N6: out is not compared when no out_dir is given", worker._gdelt_local_state_compatible(sd, win, dg))
    wd = worker.OUT / "t959z-n6"
    if wd.exists():
        _sh.rmtree(wd)
    _local_state(wd, "LOCAL\n")
    (wd / "gdelt-state" / "config.json").write_text(json.dumps(dict(cfg, out="/some/other/out")))
    res, seen = _run_capture({"id": "z-n6", "job": FIXJOB}, wd, lambda c: _Res())
    # 1141: the out-mismatched pair is quarantined and the run continues.
    check("959z N6: an out-mismatched local checkpoint is quarantined, then the run continues",
          res != {"gdelt-fetch": "local-state-mismatch"}
          and (wd / ".gdelt-selfheal.json").exists(), str((res, seen.get("state_text"))))
    # N7: only HTTP 200 is accepted
    body = b"123 abc http://data.gdeltproject.org/gdeltv2/20240501000000.gkg.csv.zip\n"
    livejob = "gdelt-fetch --start 20240501000000 --end 20240501000000"
    o_open = worker.urlopen
    for status, want in ((206, "master-download-failed"), (200, "ok")):
        worker.urlopen = lambda req, timeout=0, _s=status: _RespStatus(_stream_body(req, body), 0, _s)
        try:
            res, _ = _run_capture({"id": "z-n7-%d" % status, "job": livejob}, worker.OUT / ("t959z-n7-%d" % status), lambda c: _Res())
        finally:
            worker.urlopen = o_open
        check("959z N7: master download HTTP %d (matching Content-Length) -> %s" % (status, want), res == {"gdelt-fetch": want}, str(res))
    # N8: claim refresh never rewrites an unreadable claim without its attempt ID
    bus = Path(_test_tmp.mkdtemp()); (bus / "queue" / "claims").mkdir(parents=True)
    o_bus, o_exec, o_sec, o_push = worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus
    pushes = []
    worker.BUS, worker.CLAIM_REFRESH_SECONDS, worker.push_bus = bus, 0.05, lambda m: pushes.append(m)
    # 959aa N8: no bare sleeps. The refresh loop is observed through its own
    # claim read: a wrapper around json.loads (the refresh's parse of the claim
    # text) counts parses per claim text and sets events. Two parses of the SAME
    # state prove one whole refresh iteration finished (no write) before the next began.
    import threading as _th
    parses = {}
    ev_state = {}
    plock = _th.Lock()
    real_loads = json.loads
    def counting_loads(txt, *la, **kw):
        try:
            return real_loads(txt, *la, **kw)
        finally:
            if isinstance(txt, str):
                with plock:
                    parses[txt] = parses.get(txt, 0) + 1
                    for (want, n), ev in ev_state.items():
                        if parses.get(want, 0) >= n:
                            ev.set()
    pre_base = {}    # 959av av-9: parse counts captured BEFORE the job (and its refresh thread) starts
    def wait_parses(text, n, base=None):
        ev = _th.Event()
        with plock:
            base = parses.get(text, 0) if base is None else base
            ev_state[(text, base + n)] = ev
            if parses.get(text, 0) >= base + n:
                ev.set()
        if not ev.wait(10):
            raise AssertionError("refresh loop did not parse the claim state %r %d times" % (text, n))
    def fake_exec(job):
        cp = bus / "queue" / "claims" / (job["id"] + ".json")
        if job["id"].startswith("z-n8-unreadable"):
            saved = cp.read_text()
            wait_parses(saved, 1, base=pre_base[job["id"]])   # count must EXCEED the pre-job baseline (a parse before registration counts)
            # 959at: the refresh now replaces the claim atomically (fsync, rename), so its
            # read-to-write window is wider. Write the unreadable state only right after an
            # iteration FINISHED (its push), so the next read is ~one interval away.
            _p0 = len(pushes)
            _dl = time.time() + 10
            while len(pushes) <= _p0 and time.time() < _dl:
                _th.Event().wait(0.002)
            cp.write_text("{")
            wait_parses("{", 3)              # 959ac-9: the THIRD parse begins only after the second iteration finished (its write, if any, is done)
            seen[job["id"]] = cp.read_text(); cp.write_text(saved)
        else:
            n0 = len(pushes)                 # two completed refresh attempts (each rewrites the claim and pushes)
            deadline = time.time() + 10
            while len(pushes) < n0 + 2 and time.time() < deadline:
                _th.Event().wait(0.005)
            if len(pushes) < n0 + 2:
                raise AssertionError("refresh loop did not complete two attempts on a readable claim")
        return None
    worker._execute = fake_exec
    worker.json.loads = counting_loads
    seen = {}

    def exec_and_join(job):
        # 959am-6: execute() signals the refresh thread to stop but does not join it when
        # the job returns None, so a further refresh could still open and truncate the claim
        # file. Capture this call's refresh threads and join them before anything is read.
        before = {id(x) for x in _th.enumerate()}
        worker.execute(job)
        for x in [x for x in _th.enumerate() if id(x) not in before
                  and getattr(x, "_target", None) is not None and x._target.__name__ == "refresh"]:
            x.join(10)
            if x.is_alive():
                raise AssertionError("refresh thread did not stop for %s" % job["id"])
    try:
        _t1 = json.dumps({"worker": "w", "at": "x", "attempt": "ATT-1"})
        (bus / "queue" / "claims" / "z-n8-unreadable.json").write_text(_t1)
        pre_base["z-n8-unreadable"] = parses.get(_t1, 0)
        exec_and_join({"id": "z-n8-unreadable", "job": "gdelt-fetch"})
        _t2 = json.dumps({"worker": "w", "at": "x"})
        (bus / "queue" / "claims" / "z-n8-unreadable-legacy.json").write_text(_t2)
        pre_base["z-n8-unreadable-legacy"] = parses.get(_t2, 0)
        exec_and_join({"id": "z-n8-unreadable-legacy", "job": "gdelt-fetch"})
        (bus / "queue" / "claims" / "z-n8-ok.json").write_text(json.dumps({"worker": "w", "at": "x", "attempt": "ATT-2"}))
        exec_and_join({"id": "z-n8-ok", "job": "gdelt-fetch"})
        (bus / "queue" / "claims" / "z-n8-legacy.json").write_text(json.dumps({"worker": "w", "at": "x"}))
        exec_and_join({"id": "z-n8-legacy", "job": "gdelt-fetch"})
    finally:
        worker.json.loads = real_loads
        worker.BUS, worker._execute, worker.CLAIM_REFRESH_SECONDS, worker.push_bus = o_bus, o_exec, o_sec, o_push
    check("959z N8: an unreadable claim is left alone by the refresh (not rewritten without its attempt ID)", seen.get("z-n8-unreadable") == "{" and seen.get("z-n8-unreadable-legacy") == "{", str(seen))
    ok = json.loads((bus / "queue" / "claims" / "z-n8-ok.json").read_text()) if (bus / "queue" / "claims" / "z-n8-ok.json").exists() else {}
    check("959z N8: a readable claim is refreshed and keeps its attempt ID", ok.get("attempt") == "ATT-2" and ok.get("at") != "x", str(ok))
    lg = json.loads((bus / "queue" / "claims" / "z-n8-legacy.json").read_text()) if (bus / "queue" / "claims" / "z-n8-legacy.json").exists() else {}
    check("959z N8: a legacy identity-less claim is still refreshed, without inventing an attempt", "attempt" not in lg and lg.get("at") != "x", str(lg))
    # N9: a re-404 at a new URL is progress; an identical pair is not
    sd = Path(_test_tmp.mkdtemp())
    (sd / "absent.txt").write_text("a.gkg.csv.zip\n")
    (sd / "absent_urls.txt").write_text("a.gkg.csv.zip https://x/a.gkg.csv.zip\n")
    n1 = worker._gdelt_absent_count(sd)
    with open(sd / "absent_urls.txt", "a") as f:
        f.write("a.gkg.csv.zip https://x/a.gkg.csv.zip\n")
    n_dup = worker._gdelt_absent_count(sd)
    with open(sd / "absent_urls.txt", "a") as f:
        f.write("a.gkg.csv.zip https://y/a.gkg.csv.zip\n")
    n2 = worker._gdelt_absent_count(sd)
    check("959z N9: absent count is distinct (name, URL) pairs: repeat does not grow, new URL does", (n1, n_dup, n2) == (1, 1, 2), str((n1, n_dup, n2)))
    (sd / "absent.txt").write_text("a.gkg.csv.zip\nlegacy.gkg.csv.zip\n")
    check("959z N9: a legacy basename with no binding still counts", worker._gdelt_absent_count(sd) == 3)
    jid = "z-n9"; worker._gdelt_progress_clear(jid)
    _progress_run(jid, 0, absent=1)
    r2 = worker._gdelt_note_incomplete(jid, worker._gdelt_total_done({"absent_files": 2}))
    check("959z N9: a new absent binding raises the total, so the stall counter resets", r2 and r2["stalls"] == 0, str(r2))
    r3 = worker._gdelt_note_incomplete(jid, worker._gdelt_total_done({"absent_files": 2}))
    check("959z N9: an unchanged count is a stall", r3 and r3["stalls"] == 1, str(r3))
    worker._gdelt_progress_clear(jid)
    # N10: an unreadable pending record defers workdir pruning
    qd = worker.JOB_STATE / "gdelt-quarantine"; qd.mkdir(parents=True, exist_ok=True)
    bad = qd / "z-n10.pending.json"; bad.write_text("{not json")
    wd = worker.OUT / "t959z-n10"
    if wd.exists():
        _sh.rmtree(wd)
    wd.mkdir(parents=True); (wd / "f").write_text("x"); os.utime(wd, (1, 1))
    check("959z N10: _gdelt_pending_source_workdirs reports unknown protection (None)", worker._gdelt_pending_source_workdirs() is None)
    worker.prune_out()
    check("959z N10: an expired workdir is NOT pruned while a pending record is unreadable", wd.exists())
    bad.unlink()
    os.utime(wd, (1, 1))
    worker.prune_out()
    check("959z N10: retention resumes once the record is readable (gone)", not wd.exists())


def test_959az_worker_findings():
    """959az F11-F13 and A1 (review 6105186283)."""
    # F11: manifest written by the split; lost / extra / altered part and a lost split are refused
    def mk(rows):
        d = Path(_test_tmp.mkdtemp())
        src = d / "src.jsonl"; src.write_bytes(b"".join(rows))
        dst = d / "o" / "matches.jsonl"; dst.parent.mkdir()
        worker._gdelt_copy_matches(src, dst, limit=len(rows[0]))
        return dst.parent
    rows = [b'{"a":1}\n', b'{"a":2}\n', b'{"a":3}\n']
    d = mk(rows)
    check("959az F11: the split records a manifest with count 3", json.loads((d / "matches.jsonl.parts.json").read_text())["count"] == 3
          and len(list(d.glob("matches.jsonl.part0*"))) == 3)
    worker._gdelt_join_parts(d, "matches.jsonl")
    check("959az F11: an intact split joins and the manifest goes", (d / "matches.jsonl").read_bytes() == b"".join(rows)
          and not (d / "matches.jsonl.parts.json").exists() and not list(d.glob("*.part*")))
    d = mk(rows); (d / "matches.jsonl.part0002").unlink()
    try:
        worker._gdelt_join_parts(d, "matches.jsonl"); err = None
    except RuntimeError as e:
        err = str(e)
    check("959az F11: a lost trailing part is refused, parts untouched, no joined file", err and "2 of 3" in err
          and not (d / "matches.jsonl").exists() and len(list(d.glob("matches.jsonl.part0*"))) == 2, str(err))
    d = mk(rows); (d / "matches.jsonl.part0001").write_bytes(b'{"a":9}\n')
    try:
        worker._gdelt_join_parts(d, "matches.jsonl"); err = None
    except RuntimeError as e:
        err = str(e)
    check("959az F11: an altered part is refused", err and "digest" in err and not (d / "matches.jsonl").exists(), str(err))
    d = mk(rows)
    for q in d.glob("matches.jsonl.part0*"):
        q.unlink()
    try:
        worker._gdelt_join_parts(d, "matches.jsonl"); err = None
    except RuntimeError as e:
        err = str(e)
    check("959az F11: a manifest with every part gone is refused", err and "0 of 3" in err, str(err))
    d = Path(_test_tmp.mkdtemp()); (d / "matches.jsonl.part0000").write_bytes(b"x\n")
    worker._gdelt_join_parts(d, "matches.jsonl")
    check("959az F11: a legacy split without a manifest still joins", (d / "matches.jsonl").read_bytes() == b"x\n")
    d = Path(_test_tmp.mkdtemp()); (d / "e.jsonl").write_bytes(b"")
    worker._gdelt_copy_matches(d / "e.jsonl", d / "matches.jsonl", limit=10)
    check("959az F11: an empty file is copied whole, no manifest", (d / "matches.jsonl").exists() and not (d / "matches.jsonl.parts.json").exists())
    d = Path(_test_tmp.mkdtemp()); (d / "e.jsonl").write_bytes(b""); (d / "matches.jsonl.parts.json").write_text("{}")
    worker._gdelt_copy_matches(d / "e.jsonl", d / "matches.jsonl", limit=10)
    check("959az F11: a re-copy as a whole file drops the old manifest", not (d / "matches.jsonl.parts.json").exists())
    # F12: invalid saved progress is treated as missing
    for label, rec in (("nonnumeric total", {"total": "unknown", "stalls": 0}), ("nonnumeric stalls", {"total": 5, "stalls": "x"}),
                       ("bool total", {"total": True, "stalls": 0}), ("negative total", {"total": -3, "stalls": 0})):
        jid = "az-f12"; worker._gdelt_progress_clear(jid)
        pp = worker._gdelt_progress_path(jid); pp.parent.mkdir(parents=True, exist_ok=True); pp.write_text(json.dumps(rec))
        r = worker._gdelt_note_incomplete(jid, 124, pub_id="P1")
        check("959az F12: %s is treated as missing (record written, not None)" % label,
              r is not None and r["total"] == 124 and r["stalls"] == 0, str(r))
    jid = "az-f12"; worker._gdelt_progress_clear(jid)
    pp = worker._gdelt_progress_path(jid); pp.parent.mkdir(parents=True, exist_ok=True); pp.write_text(json.dumps({"total": True, "stalls": 0}))
    r = worker._gdelt_note_incomplete(jid, 1)
    check("959az F12: a boolean saved total is missing, so total 1 is progress (not 1 > True)", r and r["stalls"] == 0 and r["total"] == 1, str(r))
    jid = "az-f12"; worker._gdelt_progress_clear(jid)
    pp = worker._gdelt_progress_path(jid); pp.parent.mkdir(parents=True, exist_ok=True); pp.write_text(json.dumps({"total": 10, "stalls": 1}))
    r = worker._gdelt_note_incomplete(jid, 10)
    check("959az F12: a valid record still counts a stall", r and r["stalls"] == 2 and r["total"] == 10, str(r))
    o_wr = worker._write_receipt
    def boom(*a, **k): raise OSError("disk")
    worker._write_receipt = boom
    try:
        r = worker._gdelt_note_incomplete(jid, 99)
    finally:
        worker._write_receipt = o_wr
    check("959az F12: a storage failure still returns None", r is None)
    worker._gdelt_progress_clear(jid)
    # F13: recovery polls with a failing obligation write count ONE stall for the attempt
    fix = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    jid = "az-f13"
    worker._intent_path(jid).parent.mkdir(parents=True, exist_ok=True)
    worker._write_receipt(worker._intent_path(jid), json.dumps({"job": fix, "started": "x"}))
    _d = worker.OUT / jid / "gdelt-state"; _d.mkdir(parents=True, exist_ok=True)
    _f = _d / "done.txt"; _f.write_text("f1\n")
    _od = worker.OUT / jid / "gdelt-out"; _od.mkdir(parents=True, exist_ok=True)
    _t = time.time() - 3600
    os.utime(_f, (_t, _t)); os.utime(_d, (_t, _t)); os.utime(_od, (_t, _t))
    worker._gdelt_candidate_clear(jid); worker._gdelt_progress_clear(jid)
    o_rc, o_lca, o_po = worker._release_claim, worker._local_claim_attempt, worker._gdelt_persist_claim_obligation
    worker._release_claim = lambda j, only_own=False, expect_attempt=False, status=None: True
    worker._local_claim_attempt = lambda j: "cF13"
    worker._gdelt_prepub_mark(jid)
    try:
        worker._gdelt_persist_claim_obligation = lambda j, c: False
        rs = [worker._gdelt_recover_prepub(jid) for _ in range(5)]
        rec = worker._gdelt_progress_read(jid) or {}
        check("959az F13: five polls with a failing obligation write count ONE stall and no deferral",
              all(r == ("unknown",) for r in rs) and rec.get("stalls") == 1 and rec.get("deferred_until") == 0, str((rs, rec)))
        worker._gdelt_persist_claim_obligation = o_po
        r = worker._gdelt_recover_prepub(jid)
        rec = worker._gdelt_progress_read(jid) or {}
        check("959az F13: the recovery then completes with still one stall and no deferral",
              r == ("recovered",) and rec.get("stalls") == 1 and not worker._gdelt_deferred(jid), str((r, rec)))
        # real incomplete runs (distinct publications, no progress) still defer
        worker._gdelt_note_incomplete(jid, 0, pub_id="R2")
        rec = worker._gdelt_note_incomplete(jid, 0, pub_id="R3")
        check("959az F13: repeated stalls from real runs still defer the job", rec and rec["stalls"] == 3 and worker._gdelt_deferred(jid), str(rec))
    finally:
        worker._release_claim, worker._local_claim_attempt, worker._gdelt_persist_claim_obligation = o_rc, o_lca, o_po
        worker._gdelt_progress_clear(jid)
    # A1: worker cap
    base = "gdelt-fetch --start 20260101000000 --end 20260102000000 --workers %d"
    check("959az A1: the cap itself parses", (worker.parse_gdelt_fetch_job(base % worker.GDELT_MAX_WORKERS) or {}).get("workers") == worker.GDELT_MAX_WORKERS)
    check("959az A1: one above the cap is refused", worker.parse_gdelt_fetch_job(base % (worker.GDELT_MAX_WORKERS + 1)) is None)
    check("959az A1: a huge count is refused", worker.parse_gdelt_fetch_job(base % 10**9) is None)
    check("959az A1: 1 parses and 0 is refused", worker.parse_gdelt_fetch_job(base % 1) is not None and worker.parse_gdelt_fetch_job(base % 0) is None)


def test_959az2_f7_timeout_marks_reaped():
    """959az2 F7: sh_group's timeout branch adds the spawn token to _SPAWN_REAPED once the group tests
    empty, and does NOT when the group still tests alive after the SIGKILL poll."""
    import tempfile as _tf
    real_killpg = os.killpg
    def run(probe_empty):
        def fake(pg, sig):
            if sig == 0:
                if probe_empty:
                    raise ProcessLookupError()
                return None
            return real_killpg(pg, sig)
        with _tf.TemporaryDirectory() as d:
            o_path = getattr(worker._GROUP_RECORD, "path", None)
            worker._GROUP_RECORD.path = os.path.join(d, "rec", "group.json")
            o_sleep = worker.time.sleep
            before = len(worker._SPAWN_REAPED)
            raised = False
            os.killpg = fake
            worker.time.sleep = lambda *_: None
            try:
                worker.sh_group("sleep 30", timeout=1)
            except _sp.TimeoutExpired:
                raised = True
            finally:
                os.killpg = real_killpg
                worker.time.sleep = o_sleep
                worker._GROUP_RECORD.path = o_path
            return raised, len(worker._SPAWN_REAPED) - before
    r_empty = run(True)
    r_alive = run(False)
    check("959az2 F7: a timed-out group confirmed empty adds its spawn token to _SPAWN_REAPED", r_empty == (True, 1), str(r_empty))
    check("959az2 F7: a group still alive after the poll is NOT marked reaped", r_alive == (True, 0), str(r_alive))
    try:
        real_killpg(os.getpgid(0), 0)
    except OSError:
        pass


def test_959az2_f5_direct_git_tests_are_isolated():
    """959az2 F5: a git-running test entry point called DIRECTLY (outside main()) runs under
    _isolated_git_env, and the inherited GIT_* variables come back afterwards."""
    saved = os.environ.get("GIT_INDEX_FILE")
    os.environ["GIT_INDEX_FILE"] = "/nonexistent/index"
    try:
        seen = _git_isolated(lambda: (os.environ.get("GIT_INDEX_FILE"), os.environ.get("GIT_CONFIG_GLOBAL")))()
        after = os.environ.get("GIT_INDEX_FILE")
    finally:
        if saved is None:
            os.environ.pop("GIT_INDEX_FILE", None)
        else:
            os.environ["GIT_INDEX_FILE"] = saved
    check("959az2 F5: the wrapped test sees no inherited GIT_INDEX_FILE and the isolated config",
          seen == (None, os.devnull), str(seen))
    check("959az2 F5: the inherited variable is restored after the wrapped test", after == "/nonexistent/index", str(after))
    test_959dh_worker_findings()
    test_959di_superseded_checkpoint()
    test_959_round2_queue_full_ref()
    test_959_round2_mode_only_run_is_not_a_candidate()
    test_959_round2_own_mismatch_tries_predecessor()
    check("959az2 F5: test_restore_from_dated_dirs is wrapped (direct calls are isolated)",
          getattr(test_restore_from_dated_dirs, "__wrapped__", None) is not None)


class _NoUnlinkPath:
    """A Path stand-in whose unlink always fails (a transient EIO on the intent file)."""

    def __init__(self, p):
        object.__setattr__(self, "_p", Path(p))

    def __getattr__(self, n):
        return getattr(object.__getattribute__(self, "_p"), n)

    def unlink(self, missing_ok=False):
        raise OSError(5, "Input/output error")


def test_959dh_worker_findings():
    """959dh (PR #959 review, INS-FIX-959dh): F4 the cleanup retry keeps the marker's recorded
    attempt, F5 prune_out continues past a vanished entry, F6 the picker excludes a run restore
    would refuse, F8 a reaped claim's receipt is recovered, F9 the restore falls through to the
    next-ranked candidate, F10 local checkpoint reuse is bound to the producing mode, F11 the
    candidate carries the admitted claim UUID, F12 an observed landing wins over the absent
    cleanup."""
    fixw = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    win = ("20240501000000", "20240501000000")
    _fixtures_env()

    # ---- F4: a failed cleanup retry keeps the marker's RECORDED attempt ----
    js4 = Path(_test_tmp.mkdtemp())
    jid4 = "dh04-job"
    o_js4, o_lca4, o_ip4 = worker.JOB_STATE, worker._local_claim_attempt, worker._intent_path
    try:
        worker.JOB_STATE = js4
        worker._local_claim_attempt = lambda j: "B1"    # a DIFFERENT local attempt holds the job
        ip4 = js4 / (jid4 + ".intent")
        ip4.write_text(json.dumps({"job": fixw, "attempt": 1}))
        ident4 = worker._gdelt_intent_identity(jid4)
        mp4 = worker._gdelt_cleanup_marker(jid4)
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.write_text(json.dumps({"archive_sha": "sha4", "intent": ident4,
                                   "claim_attempt": "A1"}))
        worker._intent_path = lambda j: _NoUnlinkPath(ip4)   # every unlink fails: 3 tries, then the marker
        worker._gdelt_retry_cleanup(jid4)
        rec4 = json.loads(mp4.read_text())
    finally:
        worker.JOB_STATE, worker._local_claim_attempt, worker._intent_path = o_js4, o_lca4, o_ip4
    check("959dh F4: a failed cleanup retry keeps the marker's recorded attempt, not the current local one",
          rec4.get("claim_attempt") == "A1", str(rec4))

    # ---- F5: prune_out continues past a vanished directory ----
    o_out5, o_rm5 = worker.OUT, worker.shutil.rmtree
    d5 = Path(_test_tmp.mkdtemp())
    try:
        worker.OUT = d5
        a5, b5 = d5 / "dh5-a", d5 / "dh5-b"
        for q in (a5, b5):
            q.mkdir()
            os.utime(q, (1, 1))
        calls5 = {"n": 0}

        def _rm5(path, *a, **k):
            calls5["n"] += 1
            if calls5["n"] == 1:
                raise FileNotFoundError(path)     # the first expired entry vanished
            return o_rm5(path, *a, **k)
        worker.shutil.rmtree = _rm5
        raised5 = None
        try:
            worker.prune_out()
        except Exception as e:   # noqa: BLE001 - the pass must not raise
            raised5 = e
        finally:
            worker.shutil.rmtree = o_rm5
        gone5 = [q.name for q in (a5, b5) if not q.exists()]
    finally:
        worker.OUT = o_out5
    check("959dh F5: the fault fired and the pass continued to remove the other expired directory",
          raised5 is None and calls5["n"] == 2 and len(gone5) == 1,
          str((raised5, calls5, gone5)))

    # ---- F6: a run restore would refuse cannot win the progress pick ----
    _ensure_remote()
    arch6 = worker.ROOT / "archive-push"
    dg6 = worker._gdelt_input_digests()
    _make_archive_run("2026-11-26", "090000", "a", "dh06", "f1\nf2\nf3\n", window=win,
                      config={"config.json": {"start": win[0], "end": win[1]}},
                      macro_config=False, macro="",
                      extra_state={"macro_done.txt": "m1\n"})
    _make_archive_run("2026-11-27", "090000", "b", "dh06", "f1\n", window=win)
    pk6 = worker._gdelt_pick_published(arch6, "dh06", "fixtures", window=win, digests=dg6)
    check("959dh F6: the higher-progress run with macro_done.txt but no macro_config.json is excluded; "
          "the compatible lower-progress run wins",
          pk6 is not None and pk6[0].endswith("090000__b__dh06"), str(pk6 and pk6[0]))
    # and the run the picker excluded really is one restore refuses
    _rp6 = "worker-runs/2026-11-26/090000__a__dh06"
    names6 = [x for x in worker._git_out(
        arch6, "ls-tree", "-r", "--name-only", worker.GDELT_RESTORE_REF,
        _rp6 + "/gdelt-state", _rp6 + "/gdelt/matches.jsonl",
        _rp6 + "/gdelt/macro_matches.jsonl").decode("utf-8", "replace").splitlines() if x]
    mm6 = None
    try:
        worker._gdelt_restore_remote(arch6, "dh06", Path(_test_tmp.mkdtemp()) / "st",
                                     Path(_test_tmp.mkdtemp()) / "out", mode="fixtures",
                                     window=win, digests=dg6,
                                     candidates=[(_rp6, names6)])
    except worker.GdeltRestoreMismatch as e:
        mm6 = str(e)
    except Exception as e:   # noqa: BLE001 - any other failure means the control proved nothing
        mm6 = "other: %r" % (e,)
    check("959dh F6: control: restore refuses that run on its own (so excluding it is not cosmetic)",
          mm6 is not None and "macro_config.json" in mm6, str(mm6))

    # ---- F8: a reaped claim's receipt is recovered, and an exact done record already on origin counts ----
    jid8 = "dh08-job"
    d8, js8 = Path(_test_tmp.mkdtemp()), Path(_test_tmp.mkdtemp())
    o8 = (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt,
          worker._publish_done, worker._ensure_pub_clone, worker._pub_ok,
          worker._pub_remote_record, dict(worker._ADMITTED_ATTEMPT))
    pubs8 = []
    try:
        worker._completion_dirs = lambda: [d8]
        worker.JOB_STATE = js8
        worker._remote_claim_attempt = lambda j: (None, True)      # verified absent: the claim was reaped
        worker._publish_done = lambda j, rec, attempts=None, **k: pubs8.append(k) or True
        worker._ensure_pub_clone = lambda: True
        worker._pub_ok = lambda *a, **k: True
        rec8 = json.dumps({"worker": "w", "at": "t", "job": fixw, "archive": "s8",
                           "id": jid8, "attempt": "A1"})
        rp8 = d8 / (jid8 + ".json")
        rp8.write_text(rec8)
        worker._pub_remote_record = lambda rel: (True, rec8)        # the marker already landed
        worker.flush_pending_done()
        cleared8 = not rp8.exists()
        pubs8_first = list(pubs8)
        worker._VERIFIED_DONE.discard(jid8)
        # the same receipt, origin empty: the recovery path publishes with allow_absent
        rp8.write_text(rec8)
        worker._pub_remote_record = lambda rel: (True, None)
        worker.flush_pending_done()
        published8 = list(pubs8)
    finally:
        (worker._completion_dirs, worker.JOB_STATE, worker._remote_claim_attempt,
         worker._publish_done, worker._ensure_pub_clone, worker._pub_ok,
         worker._pub_remote_record) = o8[:7]
        worker._ADMITTED_ATTEMPT.clear(); worker._ADMITTED_ATTEMPT.update(o8[7])
        worker._VERIFIED_DONE.discard(jid8)
    check("959dh F8: an exact done record already on origin clears a reaped claim's receipt without republishing",
          cleared8 and pubs8_first == [], str((cleared8, pubs8_first)))
    check("959dh F8: with origin empty the reaped claim's receipt is published with allow_absent",
          not rp8.exists() and published8 == [{"attempt": "A1", "allow_absent": True}],
          str((rp8.exists(), published8)))

    # ---- F9: the restore falls through to the next-ranked candidate ----
    arch9 = worker.ROOT / "archive-push"
    dg9 = worker._gdelt_input_digests()
    _make_archive_run("2026-11-28", "090000", "a", "dh09", "f1\n", window=win)
    pick9 = worker._gdelt_pick_published(arch9, "dh09", "fixtures", window=win, digests=dg9)
    o_join9 = worker._gdelt_join_parts

    def _bad_join(d, fn):
        raise RuntimeError("%s has 1 of 2 recorded parts" % fn)
    worker._gdelt_join_parts = _bad_join
    try:
        art9 = None
        try:
            worker._gdelt_restore_candidate(arch9, Path(_test_tmp.mkdtemp()) / "st",
                                            Path(_test_tmp.mkdtemp()) / "out", pick9,
                                            mode="fixtures", window=win, digests=dg9)
        except worker.GdeltArtifactInvalid as e:
            art9 = str(e)
    finally:
        worker._gdelt_join_parts = o_join9
    check("959dh F9: a confirmed part-layout failure is GdeltArtifactInvalid, not a bare RuntimeError",
          art9 is not None and "recorded parts" in art9, str(art9))
    # a Git read error is NOT an artifact failure: it must not fall through
    o_gtf9 = worker._git_out_to_file

    def _bad_git(arch, dest, *a):
        raise RuntimeError("git archive failed")
    worker._git_out_to_file = _bad_git
    try:
        git_err9 = None
        try:
            worker._gdelt_restore_candidate(arch9, Path(_test_tmp.mkdtemp()) / "st",
                                            Path(_test_tmp.mkdtemp()) / "out", pick9,
                                            mode="fixtures", window=win, digests=dg9)
        except worker.GdeltArtifactInvalid:
            git_err9 = "artifact"
        except RuntimeError as e:
            git_err9 = "runtime"
    finally:
        worker._git_out_to_file = o_gtf9
    check("959dh F9: a Git read error stays a Git read error (no fallback on it)", git_err9 == "runtime", str(git_err9))
    # the fall-through itself: an invalid first candidate, the next one wins
    calls9 = []
    o_rc9 = worker._gdelt_restore_candidate

    def _fake_rc(arch, state_dir, out_dir, cand, mode=None, window=None, digests=None):
        calls9.append(cand[0])
        if len(calls9) == 1:
            raise worker.GdeltArtifactInvalid("matches.jsonl has 1 of 2 recorded parts")
        return cand[0]
    worker._gdelt_restore_candidate = _fake_rc
    try:
        got9 = worker._gdelt_restore_remote(arch9, "dh09", Path(_test_tmp.mkdtemp()) / "st",
                                           Path(_test_tmp.mkdtemp()) / "out",
                                           candidates=[("run/a", []), ("run/b", [])])
        allbad9 = None
        def _always_bad(*a, **k):
            raise worker.GdeltArtifactInvalid("nothing restorable")
        worker._gdelt_restore_candidate = _always_bad
        try:
            worker._gdelt_restore_remote(arch9, "dh09", Path(_test_tmp.mkdtemp()) / "st",
                                         Path(_test_tmp.mkdtemp()) / "out",
                                         candidates=[("run/a", [])])
        except worker.GdeltArtifactInvalid as e:
            allbad9 = str(e)
    finally:
        worker._gdelt_restore_candidate = o_rc9
    check("959dh F9: an unusable checkpoint falls through to the next-ranked candidate",
          got9 == "run/b" and calls9 == ["run/a", "run/b"], str((got9, calls9)))
    check("959dh F9: when every candidate is unusable the last artifact error is raised",
          allbad9 == "nothing restorable", str(allbad9))

    # ---- F10: local checkpoint reuse is bound to the producing mode ----
    sd10, od10 = Path(_test_tmp.mkdtemp()), Path(_test_tmp.mkdtemp())
    dg10 = worker._gdelt_input_digests()
    akey, a_sha = dg10["config.json"]
    (sd10 / "config.json").write_text(json.dumps({akey: a_sha, "start": win[0], "end": win[1],
                                                  "out": str(od10)}))
    (od10 / "matches.jsonl").write_text("")
    check("959dh F10: a checkpoint with no recorded mode (legacy) stays compatible",
          worker._gdelt_local_state_compatible(sd10, win, dg10, od10, mode="live") is True)
    worker._write_receipt(sd10 / worker.GDELT_STATE_MODE, json.dumps({"mode": "fixtures"}))
    check("959dh F10: a checkpoint recorded by ANOTHER mode is incompatible",
          worker._gdelt_local_state_compatible(sd10, win, dg10, od10, mode="live") is False)
    check("959dh F10: ... and still compatible for its own mode",
          worker._gdelt_local_state_compatible(sd10, win, dg10, od10, mode="fixtures") is True)
    # a fixtures run records its mode; a live re-queue of the same job does not reuse it
    wd10 = worker.OUT / "t959dh10"
    res10a, _ = _run_capture({"id": "dh10-job", "job": fixw}, wd10, lambda c: _Res())
    mode10 = worker._gdelt_state_mode(wd10 / "gdelt-state")
    _block_http10, _restore10 = _block_urlopen()
    try:
        res10b, _ = _run_capture({"id": "dh10-job",
                                  "job": "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode live"},
                                 wd10, lambda c: _Res())
    finally:
        _restore10()
    check("959dh F10: a fixtures run records its producing mode in the checkpoint",
          mode10 == "fixtures", str(mode10))
    # 1141: the mode-mismatched local pair is no longer reused AND no longer
    # fast-fails: it is quarantined and the run continues as a clean start in
    # the job's own mode (the safety property — never reuse another mode's
    # rows — is unchanged; only the outcome is).
    check("959dh F10: a live re-queue of that job discards the fixtures checkpoint and starts clean",
          res10b != {"gdelt-fetch": "local-state-mismatch"}
          and (wd10 / ".gdelt-selfheal.json").exists()
          and worker._gdelt_state_mode(wd10 / "gdelt-state") == "live",
          str((res10a, res10b,
               (wd10 / ".gdelt-selfheal.json").exists(),
               sorted(x.name for x in wd10.iterdir()),
               worker._gdelt_state_mode(wd10 / "gdelt-state"))))

    # ---- F11: the candidate carries the admitted claim UUID ----
    js11 = Path(_test_tmp.mkdtemp())
    jid11 = "dh11-job"
    o_js11, o_lca11, o_adm11 = worker.JOB_STATE, worker._local_claim_attempt, dict(worker._ADMITTED_ATTEMPT)
    wd11 = Path(_test_tmp.mkdtemp())
    (wd11 / "gdelt-state").mkdir()
    try:
        worker.JOB_STATE = js11
        (js11 / (jid11 + ".intent")).write_text(json.dumps({"job": fixw, "attempt": 1}))
        worker._local_claim_attempt = lambda j: "B1"       # the claim file now names another attempt
        worker._ADMITTED_ATTEMPT.clear()
        worker._ADMITTED_ATTEMPT[jid11] = "A1"             # what this process admitted
        ok11 = worker._gdelt_candidate_retain(jid11, wd11, "ok", "fixtures", "p11")
        rec11 = json.loads(worker._gdelt_candidate_path(jid11).read_text())
        worker._gdelt_candidate_clear(jid11)
        worker._ADMITTED_ATTEMPT[jid11] = None             # admitted with a claim but no UUID captured
        ok11b = worker._gdelt_candidate_retain(jid11, wd11, "ok", "fixtures", "p11b")
        rec11b = worker._gdelt_candidate_path(jid11).exists()
        worker._ADMITTED_ATTEMPT.clear()                   # legacy: never admitted in this process
        ok11c = worker._gdelt_candidate_retain(jid11, wd11, "ok", "fixtures", "p11c")
        rec11c = json.loads(worker._gdelt_candidate_path(jid11).read_text())
    finally:
        worker.JOB_STATE = o_js11
        worker._local_claim_attempt = o_lca11
        worker._ADMITTED_ATTEMPT.clear(); worker._ADMITTED_ATTEMPT.update(o_adm11)
        worker._gdelt_candidate_clear(jid11)
    check("959dh F11: the candidate records the ADMITTED claim UUID, not a fresh read of the claim file",
          ok11 is True and rec11.get("claim_attempt") == "A1", str((ok11, rec11.get("claim_attempt"))))
    check("959dh F11: claimed with no UUID captured -> no record and no push",
          ok11b is False and rec11b is False, str((ok11b, rec11b)))
    check("959dh F11: a job never admitted in this process keeps the legacy claim-file identity",
          ok11c is True and rec11c.get("claim_attempt") == "B1", str((ok11c, rec11c.get("claim_attempt"))))

    # ---- F12: an observed landing before cleanup takes the landed branch ----
    js12 = Path(_test_tmp.mkdtemp())
    jid12 = "dh12-job"
    o12 = (worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done,
           worker._gdelt_persist_claim_obligation, worker._gdelt_release_intent,
           worker._gdelt_hand_off_claim, worker._gdelt_note_incomplete)
    try:
        worker.JOB_STATE = js12
        worker._intent_path(jid12).write_text(json.dumps({"job": fixw, "attempt": 1}))
        cand12 = worker._gdelt_candidate_path(jid12)
        cand12.parent.mkdir(parents=True, exist_ok=True)
        cand12.write_text(json.dumps({"done_sha256": "0" * 64, "status": "ok", "mode": "fixtures",
                                      "publication_id": "p12",
                                      "intent": worker._gdelt_intent_identity(jid12),
                                      "claim_attempt": "A1"}))
        seq12 = []
        marks12 = []

        def _probe12(j):
            seq12.append(len(seq12))
            if len(seq12) == 1:
                return ("absent",)
            return ("landed", "ok", "tip12", 5, "p12", "A1")
        worker._gdelt_candidate_probe = _probe12
        worker._mark_done = lambda job, tip, attempt=None, recover=False: \
            marks12.append((job["id"], tip, attempt, recover)) or True
        worker._gdelt_persist_claim_obligation = lambda j, a: True
        worker._gdelt_release_intent = lambda *a, **k: True
        worker._gdelt_hand_off_claim = lambda j, a: True
        worker._gdelt_note_incomplete = lambda *a, **k: {"total": 0, "stalls": 1}
        res12 = worker._gdelt_reconcile_at_admission(jid12)
        # control: an unverifiable re-probe retains the candidate and the intent
        cand12.write_text(json.dumps({"done_sha256": "0" * 64, "status": "ok", "mode": "fixtures",
                                      "publication_id": "p12",
                                      "intent": worker._gdelt_intent_identity(jid12),
                                      "claim_attempt": "A1"}))
        seq12.clear()

        def _probe12b(j):
            seq12.append(len(seq12))
            return ("absent",) if len(seq12) == 1 else ("unknown",)
        worker._gdelt_candidate_probe = _probe12b
        res12b = worker._gdelt_reconcile_at_admission(jid12)
        kept12 = cand12.exists()
    finally:
        (worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done,
         worker._gdelt_persist_claim_obligation, worker._gdelt_release_intent,
         worker._gdelt_hand_off_claim, worker._gdelt_note_incomplete) = o12
    check("959dh F12: a landing observed before cleanup completes the job instead of clearing the candidate",
          res12 is not None and res12[0] == "landed"
          and marks12 == [(jid12, "tip12", "A1", True)], str((res12, marks12)))
    check("959dh F12: an unverifiable re-probe retains the candidate (no cleanup on an unproven absence)",
          res12b == ("unknown",) and kept12 is True, str((res12b, kept12)))

    # ---- 959di F12 (remainder): a landing seen only by the stall-limit probe is not discarded ----
    js12c = Path(_test_tmp.mkdtemp())
    jid12c = "di12-job"
    o12c = (worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done,
            worker._gdelt_persist_claim_obligation, worker._gdelt_release_intent,
            worker._gdelt_hand_off_claim)
    try:
        worker.JOB_STATE = js12c
        worker._intent_path(jid12c).write_text(json.dumps({"job": fixw, "attempt": 1}))
        cand12c = worker._gdelt_candidate_path(jid12c)
        cand12c.parent.mkdir(parents=True, exist_ok=True)
        cand12c.write_text(json.dumps({"done_sha256": "0" * 64, "status": "ok", "mode": "fixtures",
                                       "publication_id": "p12c",
                                       "intent": worker._gdelt_intent_identity(jid12c),
                                       "claim_attempt": "A1"}))
        # stalls already at GDELT_STALL_LIMIT - 1: the next noted stall runs the stall-limit probe
        worker._gdelt_progress_path(jid12c).parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(worker._gdelt_progress_path(jid12c),
                              json.dumps({"total": 3, "stalls": worker.GDELT_STALL_LIMIT - 1,
                                          "deferred_until": 0}))
        seq12c, marks12c, rel12c = [], [], []

        def _probe12c(j):
            seq12c.append(len(seq12c))
            if len(seq12c) <= 2:    # admission probe and the re-probe both read "absent"
                return ("absent",)
            return ("landed", "ok", "tip12c", 5, "p12c", "A1")   # the stall-limit probe sees the landing
        worker._gdelt_candidate_probe = _probe12c
        worker._mark_done = lambda job, tip, attempt=None, recover=False: \
            marks12c.append((job["id"], tip, attempt, recover)) or True
        worker._gdelt_persist_claim_obligation = lambda j, a: True
        worker._gdelt_release_intent = lambda *a, **k: rel12c.append(a) or True
        worker._gdelt_hand_off_claim = lambda j, a: rel12c.append(("handoff",)) or True
        res12c = worker._gdelt_reconcile_at_admission(jid12c)
        kept12c = cand12c.exists()
    finally:
        (worker.JOB_STATE, worker._gdelt_candidate_probe, worker._mark_done,
         worker._gdelt_persist_claim_obligation, worker._gdelt_release_intent,
         worker._gdelt_hand_off_claim) = o12c
    check("959di F12: a landing seen by the stall-limit probe takes the landed branch",
          res12c is not None and res12c[0] == "landed" and marks12c == [(jid12c, "tip12c", "A1", True)],
          str((res12c, marks12c)))
    check("959di F12: no intent release or claim hand-off while a landing is observed",
          rel12c == [], str(rel12c))
    check("959di F12: stall probe verdict is exposed through landed_out and the default call is unchanged",
          "landed_out" in inspect.signature(worker._gdelt_note_incomplete).parameters,
          str(inspect.signature(worker._gdelt_note_incomplete)))


@_git_isolated
def test_959di_superseded_checkpoint():
    """959di A1: a published run records its producing claim attempt; a run whose producing
    attempt was found superseded after the push is marked, and the restore picker prefers an
    unmarked run over it even when the marked run has more progress."""
    _fixtures_env()
    _ensure_remote()
    arch = worker.ROOT / "archive-push"
    jid = "di-a1"
    _make_archive_run("2026-11-28", "100000", "x", jid, "f1\n",
                      manifest={"publication_id": "good", "claim_attempt": "B"})
    _make_archive_run("2026-11-28", "110000", "x", jid, "f1\nf2\nf3\n",
                      manifest={"publication_id": "stale", "claim_attempt": "A"})
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    p0 = worker._gdelt_pick_published(arch, jid, "fixtures")
    check("959di A1 control: unmarked runs still rank by progress", p0 is not None and "110000" in p0[0], str(p0 and p0[0]))
    o = (worker._claim_still_owned_remote,)
    try:
        worker._REMOTE_CLAIM_VERDICT[jid] = "superseded"
        ok = worker._gdelt_mark_superseded({"id": jid}, "stale")
    finally:
        worker._REMOTE_CLAIM_VERDICT.pop(jid, None)
    _git("fetch", "origin", "+refs/heads/archive:refs/remotes/origin/archive", cwd=arch)
    p1 = worker._gdelt_pick_published(arch, jid, "fixtures")
    check("959di A1: the amendment push succeeds", ok is True, str(ok))
    check("959di A1: a superseded run is not the restore point although it has more progress",
          p1 is not None and "100000" in p1[0], str(p1 and p1[0]))
    ranked = worker._gdelt_pick_published_ranked(arch, jid, "fixtures")
    check("959di A1: the superseded run stays selectable as a last resort (no publication is lost)",
          len(ranked) == 2 and "110000" in ranked[1][0], str([r[0] for r in ranked]))
    check("959di A1: an unknown publication id marks nothing",
          worker._gdelt_mark_superseded({"id": jid}, "nope") is False)


def test_959_round2_queue_full_ref():
    """959 round2 (Major): every publication read of the queue uses the full remote-tracking ref.
    Premise: a tag named `origin/queue` shadows the SHORT name, so a short-name reset/read would
    build the marker commit on the tag's commit and the push would be rejected."""
    repo = Path(_test_tmp.mkdtemp()) / "q"
    repo.mkdir()
    _git("init", "-q", str(repo))
    (repo / "a").write_text("1")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "one", cwd=repo)
    old = _git("rev-parse", "HEAD", cwd=repo).strip()
    (repo / "a").write_text("2")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "two", cwd=repo)
    head = _git("rev-parse", "HEAD", cwd=repo).strip()
    _git("update-ref", "refs/remotes/origin/queue", head, cwd=repo)
    _git("tag", "origin/queue", old, cwd=repo)
    short = _git("rev-parse", "origin/queue", cwd=repo).strip()
    full = _git("rev-parse", "refs/remotes/origin/queue^{commit}", cwd=repo).strip()
    check("959 round2 Major: premise: a tag named origin/queue shadows the short ref name",
          short == old and full == head, str((short, full, old, head)))
    src_pd = inspect.getsource(worker._publish_done)
    src_rr = inspect.getsource(worker._pub_remote_record)
    check("959 round2 Major: the done-marker reset uses the full remote-tracking ref",
          "reset --hard refs/remotes/origin/queue" in src_pd
          and "reset --hard origin/queue" not in src_pd, "publish_done source")
    check("959 round2 Major: the done-record reads (ls-tree/show) use the full remote-tracking ref",
          "refs/remotes/origin/queue" in src_rr
          and "ls-tree origin/queue" not in src_rr and "show origin/queue:" not in src_rr,
          "pub_remote_record source")


def test_959_round2_mode_only_run_is_not_a_candidate():
    """959 round2 (Major): a published run whose state dir holds only gdelt-state/mode.json (a
    fresh run whose master download failed) is not a restore point, so the next attempt does not
    refuse with resume-mode-mismatch."""
    jid = "cr3-mode-only"
    arch = worker.ROOT / "archive-push"
    d = _make_archive_run("2024-06-02", "060000", "cr3", jid, "", config={},
                          extra_state={worker.GDELT_STATE_MODE: json.dumps({"mode": "fixtures"})},
                          published=False, no_matches=True)
    (d / "gdelt-state" / "done.txt").unlink()   # only the mode record, as a failed master download leaves it
    _git("add", "-A", str(d), cwd=arch)
    _git("commit", "-m", "run cr3", cwd=arch)
    _git("push", "origin", "HEAD:archive", cwd=arch)
    got = None
    try:
        got = worker._gdelt_pick_published_ranked(arch, jid, "fixtures")
    except worker.GdeltRestoreMismatch as e:
        got = "mismatch: %s" % e
    check("959 round2 Major: a mode-only run is not a restore point (no resume-mode-mismatch)",
          got == [], str(got))
    check("959 round2 Major: ... and no candidate is offered for it",
          worker._gdelt_pick_published(arch, jid, "fixtures") is None)


def test_959_round2_own_mismatch_tries_predecessor():
    """959 round2 (Major): an incompatible own-ID run must not skip the explicit --resume-from
    predecessor. The same mismatch with no predecessor still refuses."""
    fixjob = "gdelt-fetch --start 20240501000000 --end 20240501000000 --mode fixtures"
    calls, restored = [], []
    o_pick, o_rest = worker._gdelt_pick_published_ranked, worker._gdelt_restore_remote

    def pick(arch_, src, mode, strict=False, window=None, digests=None):
        calls.append(src)
        if src == "cr4-own":
            raise worker.GdeltRestoreMismatch("cr4-own: mode fixtures is not the checkpoint's mode")
        return [("/run/cr4-pred", 0, 0)]

    def rest(arch_, src, st_, out_, **k):
        restored.append(src)

    worker._gdelt_pick_published_ranked, worker._gdelt_restore_remote = pick, rest
    try:
        res, seen = _run_capture({"id": "cr4-own", "job": fixjob + " --resume-from cr4-pred"},
                                 worker.OUT / "t959cr4-pred", lambda c: _Res())
        calls1, restored1 = list(calls), list(restored)
        res2, _seen2 = _run_capture({"id": "cr4-own", "job": fixjob},
                                    worker.OUT / "t959cr4-nopred", lambda c: _Res())
    finally:
        worker._gdelt_pick_published_ranked, worker._gdelt_restore_remote = o_pick, o_rest
    check("959 round2 Major: an own-ID mismatch does not skip the explicit --resume-from predecessor",
          calls1 == ["cr4-own", "cr4-pred"] and restored1 == ["cr4-pred"],
          str((calls1, restored1, res)))
    check("959 round2 Major: ... and the run does not report resume-mode-mismatch",
          (res or {}).get("gdelt-fetch") not in ("resume-mode-mismatch", "resume-predecessor-missing"),
          str(res))
    check("959 round2 Major: boundary: the same mismatch with no predecessor still refuses",
          res2 == {"gdelt-fetch": "resume-mode-mismatch"}, str(res2))


def test_1124_master_listing_malformed_lines():
    """#1124: the live GDELT master listings carry malformed records (a bare
    directory URL with no size and no checksum). list_files skips any line whose
    field count is not 3 and counts an in-window archive name as unresolved work
    (959w F1), so the validator skips the same way and still refuses a malformed
    record that names an in-window archive."""
    H = "https://data.gdeltproject.org/gdeltv2/"
    win = ("20200615000000", "20200615235959")
    def vf(text, w=win):
        tf = Path(_test_tmp.mkdtemp()) / "m.txt"; tf.write_text(text)
        try:
            return worker._validate_master_file(tf, "english", "english", w)
        except ValueError as e:
            return str(e)
    good = "123 abc %s20200615000000.gkg.csv.zip\n" % H
    later = "456 def %s20200615003000.gkg.csv.zip\n" % H
    # the live shape: a bare directory URL, no size, no checksum, between valid records
    r = vf(good + H + "\n" + later)
    check("1124a: a malformed out-of-window record is skipped and the listing passes",
          r == 2, str(r))
    # the same record naming an in-window archive is unresolved work, still refused
    r = vf(good + "123 %s20200615120000.gkg.csv.zip\n" % H)
    check("1124b: a malformed record naming an in-window archive still refuses the listing",
          isinstance(r, str) and "malformed" in r, str(r))
    # boundary mutant: the window's last second is refused, one second past it is skipped
    r_in = vf(good + "123 %s20200615235959.gkg.csv.zip\n" % H)
    r_out = vf(good + "123 %s20200616000000.gkg.csv.zip\n" % H)
    check("1124c: boundary: an in-window name at the window's last second is refused, one second past it is skipped",
          isinstance(r_in, str) and "malformed" in r_in and r_out == 1, str((r_in, r_out)))
    # a wholly malformed listing is still refused (the empty-listing rule)
    r = vf(H + "\n")
    check("1124d: a listing of only malformed records is still refused",
          isinstance(r, str) and "empty master listing" in r, str(r))
    # a skipped record is not counted as a valid entry
    r = vf(good + H + "\n")
    check("1124e: the skipped record is not counted (n counts valid records only)",
          r == 1, str(r))


def test_1131_stale_stall_reset():
    """#1131: stall state binds the admission and the checkout that earned it.
    A deferral earned under a pulled queue entry or older code must not hold a
    fresh attempt: _gdelt_reset_stale_progress clears stalls and deferred_until
    when the entry's `added` is strictly newer than the last progress write or
    the checkout sha changed. total and last_pub are published-work facts and
    survive the reset."""
    jid = "1131-stall"
    from datetime import datetime, timezone
    def seed(rec):
        worker._gdelt_progress_clear(jid)
        pth = worker._gdelt_progress_path(jid)
        pth.parent.mkdir(parents=True, exist_ok=True)
        worker._write_receipt(pth, json.dumps(rec))
    def iso(ts):
        return datetime.fromtimestamp(ts, timezone.utc).isoformat()
    fut = time.time() + 3600
    o_sha = worker.update_checkout_sha
    try:
        # (a) a legacy deferred record (no written_at/sha) plus a fresh admission resets
        seed({"total": 5, "stalls": 3, "deferred_until": fut, "last_pub": "p1"})
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x", "added": iso(time.time())})
        rec = worker._gdelt_progress_read(jid)
        check("1131a: a legacy deferral is reset on re-admission",
              r is True and rec["stalls"] == 0 and rec["deferred_until"] == 0, str((r, rec)))
        check("1131a: total and last_pub survive the reset",
              rec["total"] == 5 and rec["last_pub"] == "p1", str(rec))
        check("1131a: the job is no longer deferred", worker._gdelt_deferred(jid) is False)
        # (b) an admission older than the last write does not reset
        seed({"total": 5, "stalls": 3, "deferred_until": fut, "written_at": 2000.0, "sha": "s1"})
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x", "added": iso(1000.0)})
        rec = worker._gdelt_progress_read(jid)
        check("1131b: an older admission does not reset",
              r is False and rec["stalls"] == 3 and rec["deferred_until"] == fut, str((r, rec)))
        check("1131b: ... and the job stays deferred", worker._gdelt_deferred(jid) is True)
        # (c) boundary mutant: added == written_at does not reset (strictly newer only)
        seed({"total": 5, "stalls": 3, "deferred_until": fut, "written_at": 1000.0, "sha": "s1"})
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x", "added": iso(1000.0)})
        check("1131c: boundary: added == written_at does not reset", r is False, str(r))
        # (d) checkout change resets; same checkout and unknown checkout stand
        seed({"total": 5, "stalls": 3, "deferred_until": fut, "written_at": 4000.0, "sha": "old"})
        worker.update_checkout_sha = lambda: "new"
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x", "added": iso(1000.0)})
        check("1131d: a checkout change resets even without re-admission", r is True, str(r))
        seed({"total": 5, "stalls": 3, "deferred_until": fut, "written_at": 4000.0, "sha": "same"})
        worker.update_checkout_sha = lambda: "same"
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x", "added": iso(1000.0)})
        check("1131d: the same checkout leaves the deferral standing",
              r is False and worker._gdelt_deferred(jid) is True, str(r))
        worker.update_checkout_sha = lambda: ""
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x", "added": iso(1000.0)})
        check("1131d: an unknown current checkout never resets", r is False, str(r))
        # (e) a record with nothing stale is not rewritten (no field migration)
        seed({"total": 7, "stalls": 0, "deferred_until": 0})
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x", "added": iso(time.time())})
        rec = worker._gdelt_progress_read(jid)
        check("1131e: a record with nothing stale is not rewritten",
              r is False and rec == {"total": 7, "stalls": 0, "deferred_until": 0}, str((r, rec)))
        # (f) a progress write stamps written_at and sha
        worker.update_checkout_sha = o_sha
        worker._gdelt_progress_clear(jid)
        worker._gdelt_note_incomplete(jid, 7)
        rec = worker._gdelt_progress_read(jid)
        check("1131f: a progress write stamps written_at and sha",
              rec.get("written_at", 0) > 0 and "sha" in rec, str(rec))
        # (g) no admission stamp and an unknowable checkout leave the deferral standing
        seed({"total": 5, "stalls": 3, "deferred_until": fut})
        worker.update_checkout_sha = lambda: ""
        r = worker._gdelt_reset_stale_progress({"id": jid, "job": "x"})
        check("1131g: no admission and no checkout evidence leaves the deferral standing",
              r is False and worker._gdelt_deferred(jid) is True, str(r))
    finally:
        worker.update_checkout_sha = o_sha
        worker._gdelt_progress_clear(jid)


def main():
    with _isolated_git_env():   # 959at at-6: Git overrides scoped to the suite run
        return _main_body()


if __name__ == "__main__":
    sys.exit(main())
