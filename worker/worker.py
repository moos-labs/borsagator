#!/usr/bin/env python3
"""Borsagator worker agent (issue #33) — local execution mode.

The worker's control bus is the borsagator repo itself:
- Jobs arrive as entries in queue/queue.json on the `queue` branch:
  {"id": "...", "job": "run yahooquery POUL.CA", "added": "<iso>"}
- The worker claims a job by committing queue/claims/<id>.json and
  pushing; a push conflict means another worker won — skip.
- A job that publishes successfully is recorded in
  queue/done/<id>.json (archive commit); done jobs are never
  re-claimed, even after the 6 h claim reclamation (issue #149).
- Results are committed to the `archive` branch under
  worker-runs/<ts>__<job-slug>/ (same tree shape as Actions sweeps).
- queue/heartbeat.json on the `queue` branch is rewritten every cycle
  — liveness is observable from anywhere with repo read access.

No inbound access of any kind: the worker only ever makes outbound
HTTPS calls (GitHub + the data sources the tools themselves use).
LLM/API keys for the tools come from /etc/gator.env (written at
provisioning time); tools whose keys are absent fail their run
honestly and the rest of the job continues.

Issue #66: the worker also owns the clock. The schedule lives as data
in queue/schedule.json on the `queue` branch (Sun–Thu 08:15 Cairo);
every poll cycle the worker checks it and enqueues a deterministic
`sched-<date>` bus job when one is due. The GitHub Actions cron is
only a fallback (staggered to 06:45 UTC, with a skip-check on today's
claim) until the worker schedule has fired correctly twice.

Issue #66 extension (Muhammad, 2026-11-18): ALL scheduling moves to
the worker. The schedule mechanism is generic: an entry is either
the legacy daily form (above) or an interval form (`cadence`:
"hourly" / "interval") with a deterministic per-slot job id
(`<prefix><YYYY-MM-DDTHHMMZ>`), a missed marker per missed slot, and
catch-up: the latest missed slot runs ONCE at the next poll (and the
lateness is marked); older missed slots are marked, never run and
never silently dropped. Two interval entries run the ledger guard
(hourly at :47 UTC, job `ledger-guard`) and its watchdog (every
30 min UTC, job `ledger-watchdog`) that used to be the GitHub
schedules in ledger-guard.yml / ledger-guard-watchdog.yml. Each
GitHub schedule line is retired only after its worker equivalent
has fired correctly twice (counts tracked on issue #66).
"""
import hashlib
import uuid
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from zoneinfo import ZoneInfo

# 959s F5: overall wall deadline (seconds, monotonic) for the whole GDELT
# master-listing download phase; my choice, 30 minutes for two listings.
GDELT_MASTER_DOWNLOAD_DEADLINE_S = 1800
# 959ar-7: ceiling on the bytes written for ONE master listing. This value is a design
# choice, not a measurement: it is not derived from observed listing sizes.
GDELT_MASTER_MAX_BYTES = 2 << 30
ROOT = Path(os.environ.get("GATOR_ROOT", "/opt/gator"))
BUS = ROOT / "bus"            # borsagator clone (token remote), queue branch
# Issue #216: the done-receipt outbox lives OUTSIDE the resettable bus
# checkout, so a receipt survives sync_bus (reset --hard) and restarts
# until its delivery to the bus is VERIFIED. BUS_PUB is a DEDICATED
# publication clone used only for done markers: the general bus clone
# has a live claim-refresh thread during job execution, and git's
# index lock serializes individual commands, not a whole
# fetch/reset/write/add/commit/push transaction - so marker
# publication must not share that clone.
PENDING_DONE = ROOT / "pending-done"
# PR #515 review (#499 follow-up): durable local copies of guard
# envelope records, outside the resettable bus clone (the #216
# pattern) — a record whose bus push was rejected survives
# sync_bus and restarts here until its publication on
# origin/queue is verified.
PENDING_ENVELOPES = ROOT / "pending-envelopes"
# #231: pre-effect intents and fallback completion receipts. This is
# outside both resettable clones, NOT an independent failure domain.
JOB_STATE = ROOT / "job-state"
BUS_PUB = ROOT / "bus-pub"      # dedicated done-marker publication clone
PUSH_ATTEMPTS = 5        # reconcile-and-retry budget at mark time
DRAIN_ATTEMPTS = 3       # smaller budget for the per-cycle drain
RUNNERS = ROOT / "runners"    # public runner clones (anonymous HTTPS)
VENVS = ROOT / "venvs"
OUT = ROOT / "out"
POLL_SECONDS = int(os.environ.get("GATOR_POLL", "300"))
ORG = "moos-labs"
# D2 (issue #65): the worker's code channel. The worker NEVER executes
# main-tip code: it follows the `worker-release` branch, which only
# moves by a reviewed promotion, and only adopts a tip that is a
# fast-forward descendant of the code it already runs. GATOR_PIN_SHA
# is an optional emergency freeze (normally unset): when set, only
# that exact SHA is adopted.
UPDATE_BRANCH = os.environ.get("GATOR_UPDATE_BRANCH", "worker-release")
UPDATE_PIN = os.environ.get("GATOR_PIN_SHA", "")
CODE = ROOT / "release"      # release-branch checkout (was ROOT/"main")
UPDATE_ERROR = None          # last self-update refusal, in heartbeat


def _sha256_file(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except Exception:
        return ""


# Issue #160: the code the RUNNING process loaded, hashed once at
# import. The heartbeat used to report update_checkout_sha() — the
# /opt/gator/release checkout's HEAD — so after a checkout of the new
# tip a failed me.write_bytes / os.execv (swallowed by
# `except Exception: pass`) left the heartbeat claiming the new SHA
# while old code ran. Hashing the file at heartbeat time would still
# lie in that window (a successful write + failed execv leaves new
# bytes on disk under an old process); the import-time hash is the
# bytes this process actually loaded, and a successful execv re-imports
# (and re-hashes) in the new process.
RUNNING_CODE_SHA = _sha256_file(Path(__file__).resolve())


def running_code_sha():
    """SHA-256 of the running worker.py bytes (issue #160)."""
    return RUNNING_CODE_SHA
# Panel round 2 (Gemini review, 2026-11-14): the bus credential must
# never reach a tool's process environment — tools have dumped env in
# debug logs before, and results are pushed to a public archive.
ENV_DENY_FOR_TOOLS = {"GATOR_BUS_URL"}
TICKER_RE = re.compile(r"^[A-Za-z0-9.\-]{1,12}$")   # same as issue #49
JOB_ID_RE = re.compile(r"^[A-Za-z0-9\-]{1,40}$")
STALE_CLAIM_HOURS = 6
OUT_RETENTION_DAYS = 7


def _assert_no_denied(env):
    """Final subprocess-boundary guard (issue #146): a supplied env
    must never carry a denied credential. Fail closed — a caller
    that built the env wrong is a bug, and the leak it would cause
    lands in a publicly archived tool log."""
    leaked = sorted(set(env) & ENV_DENY_FOR_TOOLS)
    if leaked:
        raise AssertionError(
            "refusing to spawn a subprocess with denied env keys: "
            + ", ".join(leaked))


def sh(cmd, cwd=None, env=None, timeout=3600):
    if env is None:
        # Worker-internal calls (git/bus plumbing): the worker's own
        # process env, bus credential included — this is the worker,
        # not a tool.
        e = dict(os.environ)
    else:
        # Issue #146: a supplied env is the COMPLETE subprocess env.
        # The old `e = dict(os.environ); e.update(env)` merged the
        # caller's filtered env back into the full parent env, so the
        # ENV_DENY_FOR_TOOLS filtering in run_tool (which strips
        # GATOR_BUS_URL) was undone at this final boundary and the bus
        # write-credential reached every tool process. Callers that
        # supply env (run_tool, the EGX harvest) already pass a full
        # filtered copy of os.environ, so nothing is lost here.
        _assert_no_denied(env)
        e = dict(env)
    return subprocess.run(cmd, shell=True, cwd=cwd, env=e,
                          capture_output=True, text=True, timeout=timeout)


def sh_bash(cmd, cwd=None, env=None, timeout=3600):
    """Tool templates are written for GitHub Actions, whose shell
    is bash: they use pipefail, source and friends. The worker's
    /bin/sh is dash and rejects those (news-disclosure died with
    'set: Illegal option -o pipefail', exit 2, on 2026-11-14).
    Run tool commands under bash to match Actions semantics."""
    import shlex
    return sh(f"bash -c {shlex.quote(cmd)}", cwd=cwd, env=env,
              timeout=timeout)


import threading as _threading
_GROUP_RECORD = _threading.local()   # 959as-13: .path = where sh_group records the new group


def _proc_starttime(pid):
    """Field 22 of /proc/<pid>/stat (clock ticks since boot), or None when unavailable.
    Lets a recorded pgid be told apart from a reused pid."""
    try:
        raw = Path("/proc/%d/stat" % pid).read_text()
        return int(raw.rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


_SPAWN_ENV = "GATOR_SPAWN_TOKEN"
_SPAWN_REAPED = set()     # tokens whose child was reaped and whose process group tested empty (this process)


def _boot_id():
    """959av av-13: the kernel boot id; a different value means every earlier process is gone."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip() or None
    except OSError:
        return None


def _proc_has_spawn_token(token):
    """959av av-13: True/False when some live process of this user still carries the spawn token in
    its environment (a filter and its descendants inherit it); None when /proc cannot be scanned
    (then the caller must hold)."""
    needle = (_SPAWN_ENV + "=" + token).encode()
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    seen_any = False
    for n in names:
        if not n.isdigit():
            continue
        try:
            with open("/proc/%s/environ" % n, "rb") as f:
                seen_any = True
                if needle in f.read().split(b"\0"):
                    return True
        except OSError:
            continue        # gone, or not ours to read
    return False if seen_any else None


def sh_group(cmd, cwd=None, env=None, timeout=3600):
    """Like sh(), but the child runs in its own session (process
    group) and a timeout kills the WHOLE group before raising
    (issue #446): with shell=True, subprocess.run's timeout kills
    only the shell, so a long-lived child's own subprocesses (a
    harness's runners) would survive against a run directory the
    caller is about to publish. The kill is verified, not assumed
    (issue #450): after SIGTERM the group must test empty, and
    anything left is SIGKILLed. Same env discipline as sh(): a
    supplied env is the COMPLETE subprocess env (#146)."""
    if env is None:
        e = dict(os.environ)
    else:
        _assert_no_denied(env)
        e = dict(env)
    _rec = getattr(_GROUP_RECORD, "path", None)
    if _rec is not None:
        # 959au au-4: the spawn point is recorded BEFORE the spawn. A record with no pgid
        # ("spawning") means a filter may have been launched by this attempt and its group is
        # not known, so recovery (_gdelt_filter_alive) reads it as UNKNOWN, never as "never
        # launched". When this record cannot be written, nothing is launched: the OSError is
        # the caller's retryable setup-io-failed outcome (no filter ran).
        _ensure_durable_dir(Path(_rec).parent)
        # 959av av-13: the pre-spawn record also carries the identity needed to resolve it later if the
        # post-spawn pgid write fails: a spawn token (exported to the child and inherited by its
        # descendants), the boot id (a reboot kills every filter) and the spawning worker's pid and
        # start time (while that worker lives it may still spawn or reap the child).
        _tok = uuid.uuid4().hex
        e[_SPAWN_ENV] = _tok
        _write_receipt(Path(_rec), json.dumps({"pgid": None, "spawning": True, "token": _tok,
                                               "boot": _boot_id(), "spawner": os.getpid(),
                                               "spawner_start": _proc_starttime(os.getpid())}))
    else:
        _tok = None
    try:
        proc = subprocess.Popen(cmd, shell=True, cwd=cwd, env=e,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True,
                                start_new_session=True)
    except BaseException:
        # 959bb F-959-8: no child was launched, so nothing can ever write under this
        # token: mark it resolved before the error propagates. The pre-spawn record
        # stays ("spawning", pgid null), and without this the recovery read
        # (_gdelt_filter_alive) would treat the token as UNKNOWN for good.
        if _tok is not None:
            _SPAWN_REAPED.add(_tok)
        raise
    if _rec is not None:
        # 959as-13: the group leader (pid == pgid) is recorded durably right after the spawn,
        # so recovery can ask whether this process group is still alive after THIS worker
        # process has exited (the group is not signalled when only the worker dies). Best effort
        # now: if this write fails, the pre-spawn record above stays and reads as unknown (au-4).
        try:
            _ensure_durable_dir(Path(_rec).parent)
            _write_receipt(Path(_rec), json.dumps({"pgid": proc.pid,
                                                   "starttime": _proc_starttime(proc.pid)}))
        except (OSError, TypeError, ValueError):
            pass
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        # start_new_session made the child a group leader, so its
        # pid IS the pgid; everything it spawned shares the group.
        out, err = "", ""
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        # Issue #450: the leader being reaped does NOT prove the
        # group is empty — a descendant that ignores SIGTERM and
        # detached its descriptors lets communicate() return while
        # it lives on. Verify the group is gone; SIGKILL whatever
        # remains and poll until it is actually empty (bounded —
        # a zombie member can hold the entry briefly; it is dead,
        # and the poll gives up rather than hanging).
        try:
            os.killpg(proc.pid, 0)
            group_alive = True
        except ProcessLookupError:
            group_alive = False
        group_empty = not group_alive
        if group_alive:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            for _ in range(50):
                try:
                    os.killpg(proc.pid, 0)
                except ProcessLookupError:
                    group_empty = True
                    break
                time.sleep(0.1)
            try:
                out, err = proc.communicate(timeout=5)
            except Exception:
                pass
        if _tok is not None and group_empty:
            _SPAWN_REAPED.add(_tok)     # 959az2 F7: the timeout path confirmed the group empty: nothing can write
        _te = subprocess.TimeoutExpired(cmd, timeout, output=out,
                                        stderr=err)
        # 959cc F14: tell the caller whether the group was CONFIRMED empty; only then
        # may a timed-out checkpoint be staged and published as a resume point.
        _te.group_empty = group_empty
        raise _te
    if _tok is not None:
        try:
            os.killpg(proc.pid, 0)
        except ProcessLookupError:
            _SPAWN_REAPED.add(_tok)     # 959av av-13: child reaped and its group empty: nothing can write
        except OSError:
            pass
    return subprocess.CompletedProcess(cmd, proc.returncode, out,
                                       err)


def now():
    return datetime.now(timezone.utc).isoformat()


def git_bus(*args, timeout=120):
    return sh(f"git -C {BUS} " + " ".join(args), timeout=timeout)


def sync_bus():
    if not BUS.exists():
        url = os.environ["GATOR_BUS_URL"]
        if sh(f"git clone --branch queue --single-branch {url} {BUS}",
              timeout=300).returncode != 0:
            raise RuntimeError("sync_bus: clone failed; refusing stale queue")
    for command, timeout in (("fetch origin queue", 120),
                             ("reset --hard origin/queue", 60)):
        if git_bus(command, timeout=timeout).returncode != 0:
            raise RuntimeError(f"sync_bus: {command} failed; "
                               "refusing stale queue")
    git_bus("config user.email worker@borsagator.local", timeout=30)
    git_bus("config user.name borsagator-worker", timeout=30)
    _remove_stale_queue_tmp()  # issue #1106: reset --hard keeps untracked files


def push_bus(message):
    git_bus("add -A", timeout=60)
    if git_bus("commit -m " + json.dumps(message), timeout=60).returncode != 0:
        return False
    return git_bus("push origin queue", timeout=120).returncode == 0


# --- Issue #216: durable done-marker publication ----------------------
# All publication goes through the dedicated BUS_PUB clone (never the
# general BUS clone, whose claim-refresh thread is live during job
# execution), and a receipt is deleted ONLY after its content is
# verified on origin/queue. _mark_done, flush_pending_done and the
# claim-refresh thread never touch PENDING_DONE or BUS_PUB from more
# than one thread: both callers run on the main loop thread, and the
# refresh thread touches only BUS - that is what makes the fixed
# .tmp name and the fetch/reset/write/add/commit/push sequence safe.


def _fsync_dir(path):
    dfd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def _pub_git(*args, timeout=120):
    return sh(f"git -C {shlex.quote(str(BUS_PUB))} " + " ".join(args),
              timeout=timeout)


def _pub_ok(*args, timeout=120):
    return _pub_git(*args, timeout=timeout).returncode == 0


def _ensure_pub_clone():
    """True only when the dedicated publication clone exists and is
    configured; every git operation status is checked (the temp-dir
    cleanup is best-effort: a failed cleanup makes the next clone
    attempt fail loudly rather than silently). Uses the SAME
    credential mechanism as the general bus clone: GATOR_BUS_URL in
    the worker's own environment takes precedence. When unset or
    empty, BUS's origin remote is used with a warning on stderr (the
    URL is never logged). If neither source is available, returns
    False with a diagnostic. Source selection happens only when
    creating BUS_PUB; an existing clone is checked and reused. The
    credential URL is stored in this clone's config just like in BUS,
    and the clone must be protected the same way. The clone is
    created atomically - cloned into a sibling temp
    dir, then renamed - so a failed clone never leaves a half-created
    BUS_PUB. An existing BUS_PUB that fails a git check is retained
    and reported, never auto-deleted: a transient read/permission
    error is not proof of disposable corruption. Assumes the existing
    deployment invariant of ONE worker process per GATOR_ROOT (the
    general BUS clone already relies on it)."""
    if BUS_PUB.exists():
        if not _pub_ok("rev-parse --git-dir", timeout=30):
            print(f"_ensure_pub_clone: {BUS_PUB} exists but is not a "
                  f"readable git clone; left in place for a human",
                  file=sys.stderr, flush=True)
            return False
    else:
        tmp = BUS_PUB.parent / (BUS_PUB.name + ".tmp-clone")
        if tmp.exists():
            sh(f"rm -rf {shlex.quote(str(tmp))}", timeout=60)
        url = os.environ.get("GATOR_BUS_URL")
        if not url:
            # Follow-up (found by the repo's own test_worker_149): do not
            # fail closed merely because the env var is unset when the
            # bus clone already exists — BUS was cloned from this same
            # URL, so its origin remote is the bus URL (token included,
            # exactly as the env-var path stores it in BUS_PUB's config).
            r = git_bus("remote get-url origin", timeout=30)
            url = r.stdout.strip() if r.returncode == 0 else ""
            if url:
                print("_ensure_pub_clone: WARNING: GATOR_BUS_URL unset or "
                      "empty; using BUS origin remote for publication clone",
                      file=sys.stderr, flush=True)
        if not url:
            print("_ensure_pub_clone: no bus URL (GATOR_BUS_URL unset "
                  "and BUS has no origin remote)",
                  file=sys.stderr, flush=True)
            return False
        if sh(f"git clone --branch queue --single-branch "
              f"{shlex.quote(url)} {shlex.quote(str(tmp))}",
              timeout=300).returncode != 0:
            if tmp.exists():
                sh(f"rm -rf {shlex.quote(str(tmp))}", timeout=60)
            return False
        os.replace(tmp, BUS_PUB)
    if not _pub_ok("config user.email worker@borsagator.local", timeout=30):
        return False
    return _pub_ok("config user.name borsagator-worker", timeout=30)


def _pub_remote_record(rel):
    """Tri-state read of the marker on origin/queue in the publication
    clone (after a successful fetch): (True, content) when present,
    (True, None) when VERIFIED absent, (False, None) when the read
    itself failed. Absence must be proven, never inferred from an
    error: an unreadable existing marker must not authorize an
    overwrite or a receipt deletion (issue #216)."""
    r = _pub_git("ls-tree refs/remotes/origin/queue -- " + shlex.quote(rel), timeout=60)   # 959 review: the full ref, never the short name a tag can shadow
    if r.returncode != 0:
        return (False, None)
    if not r.stdout.strip():
        return (True, None)
    r = _pub_git("show " + shlex.quote(f"refs/remotes/origin/queue:{rel}"), timeout=60)
    if r.returncode != 0:
        return (False, None)
    return (True, r.stdout)


def _write_receipt(path, text):
    """Crash-durable receipt write: temp file in the same directory,
    fsync, atomic os.replace, then fsync the directory so the rename
    itself is durable. A crash leaves either the old receipt or the
    new one, never a partial file. The fixed .tmp name is safe
    because receipts are only ever written from the main loop
    thread (see the section header)."""
    tmp = path.parent / (path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_dir(path.parent)


RECEIPT_KEYS = {"worker", "at", "job", "archive", "id"}

# Last-resort diagnostics only. Production execution first persists an
# intent, so a restart still gates an ambiguous effect if all subsequent
# writes and bus delivery fail. This set alone is not durable.
_UNDELIVERED = set()
# A drain runs after sync_bus, so BUS may not yet contain a marker
# verified during this cycle. Keep that delivery gated until restart;
# the durable bus marker is recovered by startup sync then.
_VERIFIED_DONE = set()


def _intent_path(job_id):
    return JOB_STATE / f"{job_id}.intent"


def _completion_dirs():
    return (PENDING_DONE, JOB_STATE)


def _forget_completion(path, job_id):
    """Only after exact remote verification. Keep the completed receipt
    until intent deletion is durable, so interrupted cleanup can retry."""
    _VERIFIED_DONE.add(job_id)
    try:
        intent = _intent_path(job_id)
        if JOB_STATE.exists():
            intent.unlink(missing_ok=True)
            _fsync_dir(JOB_STATE)
        path.unlink()
        _fsync_dir(path.parent)
    except OSError:
        pass  # durable residue remains safe to replay


def _ensure_durable_dir(path):
    """Persist each newly created ancestor, not just the leaf entry."""
    if not path.exists():
        _ensure_durable_dir(path.parent)
        path.mkdir(exist_ok=True)
    _fsync_dir(path.parent)


_ADMITTED_INTENT = {}   # 959ar-8: job id -> identity of the intent this process admitted


def _begin_execution(job):
    """Write-ahead uncertainty gate, NEVER a done record. Failure to
    establish durability refuses execution. Existing evidence refuses
    re-entry, including direct _execute callers. One worker process per
    ROOT is required, as for the existing fixed receipt temp names."""
    # Issue #391: the missing-key case used to raise KeyError on
    # job["job"] inside the durability try below and was misreported
    # as an intent failure; a non-dict job raised AttributeError on
    # job.get above. Refuse both explicitly, with no intent written.
    if not isinstance(job, dict):
        print("_begin_execution: malformed entry (not an object); "
              "REFUSING execution", file=sys.stderr, flush=True)
        return False
    job_id = str(job.get("id", ""))
    if not JOB_ID_RE.fullmatch(job_id):
        return False
    if "job" not in job:
        print(f"_begin_execution {job_id}: no 'job' key; REFUSING "
              "execution (malformed queue entry)",
              file=sys.stderr, flush=True)
        return False
    if _done_or_pending(job_id):
        return False
    try:
        _ensure_durable_dir(JOB_STATE)
        _write_receipt(_intent_path(job_id), json.dumps(
            {"job": job["job"], "started": now()}))
        # 959ar-8: remember the identity of the intent THIS admission wrote, so a setup
        # cleanup that cannot read the file later still binds its marker to that exact
        # intent (and never to a replacement).
        _ADMITTED_INTENT[job_id] = _gdelt_intent_identity(job_id)
        return True
    except Exception as e:  # noqa: BLE001 - fail closed before effects
        print(f"_begin_execution {job_id}: intent not durable; "
              f"REFUSING execution ({type(e).__name__}: {e})",
              file=sys.stderr, flush=True)
        return False


def _valid_receipt(text, job_id):
    """A receipt is publishable only as a JSON object with string
    worker/at/job/archive/id values under a job-id-safe filename
    (the filename becomes a git path) AND with the id recorded
    inside the receipt equal to the job the filename claims (#233:
    the "job" field holds the job TEXT, not the id, so the literal
    d["job"] == job_id check the issue suggested would reject
    every legitimate receipt - the id is carried in its own field
    instead, and a receipt for job A in file B.json is quarantined
    as .corrupt by flush_pending_done)."""
    if not JOB_ID_RE.match(job_id):
        return False
    try:
        d = json.loads(text)
    except Exception:
        return False
    return (isinstance(d, dict) and d.get("id") == job_id
            and all(isinstance(d.get(k), str) for k in RECEIPT_KEYS))


def _claim_admitted_on_fetched_queue(job_id, want=None, allow_absent=False):
    """959cc F7/F9: True unless an attempt is bound to job_id and the queue revision
    fetched into the publication clone does not carry that exact claim. 959de F-8165/F-671:
    the bound attempt is the explicit `want` (the producing attempt carried by the receipt
    or the retained publication), else this host's admitted attempt.

    LEGACY POLICY (959de F-671, explicit): fail-open ONLY for a legacy attempt-less receipt,
    i.e. when neither a `want` nor an admitted attempt exists (a receipt written before
    receipts carried the producing attempt). Every receipt written now that has a claim-bound
    attempt carries it, so a restart no longer opens the gate. An unreadable claim, a failed
    lookup, an absent claim, or a different attempt is NOT ownership."""
    if not (isinstance(want, str) and want):
        want = _ADMITTED_ATTEMPT.get(job_id)
    if not isinstance(want, str) or not want:
        return True
    rel = f"queue/claims/{job_id}.json"
    lt = _pub_git("ls-tree --name-only refs/remotes/origin/queue -- " + shlex.quote(rel),
                  timeout=60)
    if lt.returncode != 0:
        return False
    if rel not in (lt.stdout or "").split():
        # 959de F-9663: a verified-absent claim is accepted ONLY for admission recovery of the
        # retained producing attempt (the stale claim was reclaimed away before reconciliation);
        # a claim naming a different attempt below is never accepted.
        return bool(allow_absent)   # the fetched queue carries no claim for this job
    cs = _pub_git("show " + shlex.quote(f"refs/remotes/origin/queue:{rel}"), timeout=60)
    if cs.returncode != 0:
        return False
    try:
        return json.loads(cs.stdout).get("attempt") == want
    except (ValueError, AttributeError):
        return False


def _publish_done(job_id, record, attempts=PUSH_ATTEMPTS, attempt=None, allow_absent=False):
    """Issue #216: publish a done marker against a FRESH queue base.
    Every attempt re-fetches and hard-resets the dedicated
    publication clone to origin/queue, and every git exit status is
    checked. A marker already on origin with identical content IS
    successful delivery (a push whose reply was lost, or a manual
    reconcile with the same bytes); a marker with DIFFERENT content
    (manual reconcile, another writer) is never overwritten and the
    receipt never deleted - it stays pending and loud for a human.
    An empty staged diff (diff --cached --quiet exit 0) is
    distinguished from a diff ERROR (exit > 1) and from a real
    staged change (exit 1); only a verified-identical remote record
    closes an empty diff. After a push, delivery is accepted only
    when a fresh fetch shows OUR bytes on origin/queue. Never
    force-pushes. claim() deliberately fails closed on ANY push
    conflict (a competing claim or an unrelated queue write):
    reconcile-retrying there could steal a claim another worker
    legitimately holds, so bounded reconcile-retry belongs only
    here, in done-marker publication."""
    rel = f"queue/done/{job_id}.json"
    # 959de F-8165/F-671: the producing attempt is bound on every try: the explicit argument,
    # else the one recorded inside the receipt; absent both it is a legacy attempt-less receipt.
    _want = attempt if isinstance(attempt, str) and attempt else None
    if _want is None:
        try:
            _ra = json.loads(record).get("attempt")
            _want = _ra if isinstance(_ra, str) and _ra else None
        except (ValueError, AttributeError):
            _want = None
    for attempt in range(attempts):
        try:
            if attempt:
                time.sleep(min(2 ** attempt, 30))
            if not _ensure_pub_clone():
                continue
            if not _pub_ok("fetch origin queue", timeout=120):
                continue
            # 959 review: reset to the same full ref the claim check and the done-record reads use
            if not _pub_ok("reset --hard refs/remotes/origin/queue", timeout=60):
                continue
            # 959cc F7/F9: the marker commit extends THIS fetched queue revision, so
            # the admitted claim attempt is verified against it here, on every
            # attempt (push retries re-fetch and re-check): a superseded attempt
            # never publishes a done marker.
            if not _claim_admitted_on_fetched_queue(job_id, want=_want, allow_absent=allow_absent):
                print(f"_publish_done {job_id}: the fetched queue does not carry this "
                      "worker's admitted claim attempt; the marker is not committed",
                      file=sys.stderr, flush=True)
                return False
            ok_read, remote = _pub_remote_record(rel)
            if not ok_read:
                continue  # cannot prove absence: never risk overwrite
            if remote == record:
                return True  # verified identical on origin
            if remote is not None:
                print(f"_publish_done {job_id}: CONFLICT - the bus "
                      f"already carries a DIFFERENT done record; the "
                      f"receipt stays pending for manual "
                      f"reconciliation", file=sys.stderr, flush=True)
                return False
            p = BUS_PUB / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(record)
            if not _pub_ok("add " + shlex.quote(rel), timeout=60):
                continue
            d = _pub_git("diff --cached --quiet -- " + shlex.quote(rel),
                         timeout=60)
            if d.returncode == 0:
                # Nothing staged although the file was absent from
                # origin: only explainable as an identical marker
                # having landed in the meantime. Verify, never assume.
                if _pub_ok("fetch origin queue", timeout=120):
                    ok_read, remote = _pub_remote_record(rel)
                    if ok_read and remote == record:
                        return True
                continue
            if d.returncode != 1:
                continue  # diff ERROR: retry fresh
            if not _pub_ok("commit -m " + shlex.quote(f"done {job_id}"),
                           timeout=60):
                continue  # commit ERROR (hook/identity/disk): retry
            if not _pub_ok("push origin queue", timeout=120):
                continue  # non-fast-forward or transport: retry fresh
            # Delivery is claimed only after a fresh fetch shows OUR
            # bytes on origin/queue.
            if not _pub_ok("fetch origin queue", timeout=120):
                continue
            ok_read, remote = _pub_remote_record(rel)
            if not ok_read:
                continue  # cannot verify delivery: keep the receipt
            if remote == record:
                return True
            if remote is not None:
                print(f"_publish_done {job_id}: post-push verification "
                      f"found DIFFERENT remote content; the receipt "
                      f"stays pending for manual reconciliation",
                      file=sys.stderr, flush=True)
                return False
        except Exception as e:  # noqa: BLE001 - retry within budget
            print(f"_publish_done {job_id} attempt {attempt + 1}: "
                  f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
    return False


def _receipt_paths(job_id):
    """Any local completion evidence for job_id - a valid pending
    receipt OR a quarantined corrupt one. A corrupt receipt is still
    evidence the job RAN TO COMPLETION here: it must keep blocking
    local re-execution until a human resolves it (issue #216)."""
    return [f for directory in _completion_dirs()
            for f in directory.glob(f"{job_id}.json*")
            if f.suffix in (".json", ".corrupt")]


def _gdelt_durable_completion(job_id):
    """959bb F-959-3: DURABLE completion evidence for job_id, or False.

    _receipt_paths() answers "a receipt file is VISIBLE", and _write_receipt can leave a
    visible file behind while returning False (a failed file fsync or a failed directory
    sync). The GDELT candidate is the only reconcile record of a publication that may not
    have survived a crash, so it is cleared only on evidence that is actually on disk: a
    receipt whose bytes validate AND whose file and directory fsync succeed here. A
    quarantined .corrupt receipt still blocks local re-execution (_done_or_pending), but it
    is not proof of a completed run."""
    for f in _receipt_paths(job_id):
        # 959cc F6: a quarantined .corrupt receipt is NEVER completion evidence, even
        # when its bytes would validate under a plain name: _receipt_paths globs
        # {job_id}.json* (which includes .json.corrupt), so the suffix is excluded
        # here explicitly. It still blocks local re-execution via _done_or_pending.
        if f.suffix == ".corrupt":
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        if not _valid_receipt(text, job_id):
            continue
        try:
            with open(f, "rb") as fh:
                os.fsync(fh.fileno())
            _fsync_dir(f.parent)
        except OSError:
            continue
        return True
    return False


def flush_pending_done(attempts=DRAIN_ATTEMPTS, budget_seconds=300):
    """#216/#231: drain BOTH completion stores after every sync_bus.
    Intents alone are never published. Replay uses the saved completion
    bytes only, never _execute or ledger_publish.py.
    A receipt whose job already has a bus record is deleted only when
    the records are verified identical (a hand-reconcile with the same
    bytes, df1b557f); a differing bus record keeps the receipt pending
    and loud. A receipt that fails validation (unparseable, wrong
    value types, unsafe filename, id mismatching the filename) is
    quarantined to *.corrupt - never
    published, never silently dropped, and it KEEPS blocking local
    re-execution (see _done_or_pending). A remote read that cannot
    prove absence (git error) skips the receipt this cycle rather
    than risk an overwrite. The drain budget is SOFT: it is checked
    between receipts on a monotonic clock, and one in-flight publish
    can overrun it by its own bounded worst case (attempts x git
    timeouts + backoff, potentially several minutes). Under a
    permanent outage or an unresolved conflict, receipts stay pending
    and surfaced indefinitely - they are never silently dropped, but
    delivery is not guaranteed."""
    # Clear in-memory gates whose marker has since reached the bus
    # (e.g. a hand reconcile); the durable done() gate remains.
    for j in [j for j in _UNDELIVERED if done(j)]:
        _UNDELIVERED.discard(j)
    deadline = time.monotonic() + budget_seconds
    receipts = sorted(f for directory in _completion_dirs()
                      for f in directory.glob("*.json"))
    for f in receipts:
        if time.monotonic() > deadline:
            print("flush_pending_done: soft drain budget reached; "
                  "remaining receipts retry next cycle",
                  file=sys.stderr, flush=True)
            break
        job_id = f.stem
        try:
            record = f.read_text()
        except Exception:  # noqa: BLE001 - left in place, still gates
            print(f"flush_pending_done {job_id}: receipt unreadable; "
                  f"left in place (still blocks local re-execution)",
                  file=sys.stderr, flush=True)
            continue
        if not _valid_receipt(record, job_id):
            print(f"flush_pending_done {job_id}: INVALID receipt "
                  f"quarantined as {f.name}.corrupt (still blocks "
                  f"local re-execution)", file=sys.stderr, flush=True)
            try:
                os.replace(f, f.with_suffix(f.suffix + ".corrupt"))
                _fsync_dir(f.parent)
            except OSError:
                pass
            continue
        # 959dd F13: a receipt staged while the queue was unreadable names its producing attempt;
        # replay verifies that attempt still owns the claim. Verified supersede: the peer owns the job,
        # the receipt is dropped without publishing. Unreadable queue: kept for the next cycle.
        try:
            _rdoc = json.loads(record)
            _r_att = _rdoc.get("attempt")
            _r_rec = _rdoc.get("recovered") is True
        except ValueError:
            _r_att, _r_rec = None, False
        except AttributeError:   # 959de: JSON null / non-object receipt cannot name an attempt
            _r_att, _r_rec = None, False
        _reaped = False
        if isinstance(_r_att, str) and _r_att and job_id not in _VERIFIED_DONE:
            try:
                _owned = _claim_still_owned_remote(job_id, want=_r_att, allow_absent=_r_rec)
            except Exception as _e:   # noqa: BLE001 - 959de F-7875: unverifiable, keep draining
                print(f"flush_pending_done {job_id}: ownership check unverifiable "
                      f"({type(_e).__name__}); receipt kept, drain continues",
                      file=sys.stderr, flush=True)
                _REMOTE_CLAIM_VERDICT[job_id] = "unverifiable"
                continue
            if not _owned:
                _verdict = _REMOTE_CLAIM_VERDICT.get(job_id)
                if _verdict == "absent":
                    # 959dh F8 (supersedes the 959df R244-06 no-publish rule): the claim was reaped
                    # and nobody holds the job, so this receipt is both the only record of a
                    # completed archive publication and publishable. It used to be kept forever and
                    # never delivered, and an identical done record already on origin was never
                    # noticed either. Fall through to the delivery path below: it accepts a
                    # verified-absent claim (allow_absent) and _publish_done re-checks the claim on
                    # the revision it commits onto, so a peer that claimed meanwhile still blocks
                    # the marker.
                    _reaped = True
                    print(f"flush_pending_done {job_id}: claim absent on origin/queue (reaped); "
                          "recovering the receipt's delivery", file=sys.stderr, flush=True)
                elif _verdict == "superseded":
                    print(f"flush_pending_done {job_id}: claim superseded; receipt dropped "
                          "without publishing", file=sys.stderr, flush=True)
                    _UNDELIVERED.discard(job_id)
                    _forget_completion(f, job_id)
                    _VERIFIED_DONE.discard(job_id)
                    continue
                else:
                    continue
        try:
            if not (_ensure_pub_clone()
                    and _pub_ok("fetch origin queue", timeout=120)):
                continue  # no remote verdict this cycle
            found, bus_record = _pub_remote_record(
                f"queue/done/{job_id}.json")
        except Exception:  # noqa: BLE001 - no verdict this cycle
            continue
        if not found:
            continue  # cannot prove absence: never risk overwrite
        if bus_record is not None:
            if bus_record == record:
                _UNDELIVERED.discard(job_id)
                _forget_completion(f, job_id)
            else:
                print(f"flush_pending_done {job_id}: bus record differs "
                      f"from the pending receipt; keeping the receipt "
                      f"for manual reconciliation",
                      file=sys.stderr, flush=True)
            continue
        if _publish_done(job_id, record, attempts=attempts,
                         attempt=_r_att if isinstance(_r_att, str) and _r_att else None,
                         allow_absent=(_r_rec or _reaped)):
            _UNDELIVERED.discard(job_id)
            _forget_completion(f, job_id)


QUEUE_ERROR = None  # last queue.json parse error (panel round 3, R3-09)


def heartbeat():
    (BUS / "queue").mkdir(exist_ok=True)
    payload = {"worker": os.uname().nodename, "at": now(),
               "version": "worker-v1",
               # Issue #160: code_sha is the hash of the RUNNING code,
               # not the release checkout's HEAD (update_checkout_sha
               # lies after a failed adopt). checkout_sha keeps the
               # checkout HEAD visible for diagnostics.
               "code_sha": running_code_sha(),
               "code_sha_kind": "sha256-running-bytes",
               "checkout_sha": update_checkout_sha(),
               "update_branch": UPDATE_BRANCH}
    if QUEUE_ERROR:
        # A malformed queue.json must not idle the fleet behind a
        # green heartbeat (INS-R3-09).
        payload["queue_error"] = QUEUE_ERROR
    if UPDATE_ERROR:
        # D2: a refused update must be visible on the bus — stale
        # code is safe code, but silent staleness is not.
        payload["update_error"] = UPDATE_ERROR
    pending = sorted({f.stem for directory in _completion_dirs()
                      for f in directory.glob("*.json")})
    corrupt = sorted({f.name[:-len(".json.corrupt")]
                      for directory in _completion_dirs()
                      for f in directory.glob("*.json.corrupt")})
    if pending:
        payload["pending_done"] = pending
    if corrupt:
        payload["corrupt_done"] = corrupt
    # Issue #391: quarantined malformed queue entries are surfaced
    # here so the skip is observable without another bus push.
    malformed_dir = BUS / "queue" / "malformed"
    malformed = sorted(f.stem for f in malformed_dir.glob("*.json")) \
        if malformed_dir.exists() else []
    if malformed:
        payload["malformed_queue"] = malformed
    # An intent is not completion evidence. It means an attempt may
    # have caused effects. Only completed receipts are auto-replayed.
    uncertain = sorted(f.stem for f in JOB_STATE.glob("*.intent")
                       if f.stem not in pending and f.stem not in corrupt)
    if uncertain:
        payload["uncertain_jobs"] = uncertain
    if _UNDELIVERED:
        # Diagnostic set only; durable intents gate production attempts.
        # Heartbeat delivery itself remains best-effort.
        payload["undelivered_done"] = sorted(_UNDELIVERED)
    (BUS / "queue" / "heartbeat.json").write_text(json.dumps(payload))
    push_bus("heartbeat")


def _write_claim_atomic(path, text):
    """959at at-14: replace a claim record atomically. push_bus() runs `git add -A` on the
    BUS checkout from other threads (the refresh thread, the GDELT publication-failure
    handler), so a plain write_text() truncate-then-write could be staged half-written.
    The complete record is written and fsynced to a temp file that is NOT inside the
    work tree (under BUS/.git when that is a directory, else next to BUS: the same
    filesystem either way, and never staged by `add -A`), then os.replace()d over the
    claim, then the claim directory is synced."""
    path = Path(path)
    gitdir = Path(BUS) / ".git"
    tmpdir = gitdir if gitdir.is_dir() else Path(BUS).parent
    tmp = tmpdir / f"claim-{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        _fsync_dir(path.parent)
    except OSError:
        pass   # the content is already atomically in place; directory durability is best-effort here


def read_queue():
    global QUEUE_ERROR
    q = BUS / "queue" / "queue.json"
    if not q.exists():
        QUEUE_ERROR = None
        return []
    try:
        data = json.loads(q.read_text())
        QUEUE_ERROR = None
        return data
    except Exception as e:
        QUEUE_ERROR = f"{type(e).__name__}: {e}"[:200]
        print(f"read_queue: {QUEUE_ERROR}", file=sys.stderr, flush=True)
        return []


def claimed(job_id):
    return (BUS / "queue" / "claims" / f"{job_id}.json").exists()


def done(job_id):
    """Issue #149: durable completion state. A job is done only when
    its done record exists — written after a successful publish, and
    never reclaimed. Claims are the mutex, not the done-state."""
    return (BUS / "queue" / "done" / f"{job_id}.json").exists()


def _done_or_pending(job_id):
    """#216/#231: local completion evidence OR a pre-effect intent
    blocks re-entry. An intent can be an interrupted/failed attempt,
    NOT proof of completion; it needs reconciliation, never replay
    as done. Such a job must not be re-executed here after
    claim reclamation while that evidence awaits delivery or
    human resolution. Other hosts cannot see this host's outbox:
    while the marker stays undelivered, a peer may still re-run
    after claim reclamation whether or not this host survives - the
    gate protects this host only."""
    _gdelt_retry_cleanup(job_id)
    # 959al-12: a completion receipt already pending for this job belongs to the
    # drain, whose verdict decides. Reconciling here could call _mark_done and
    # overwrite a receipt the drain has not confirmed.
    # 959ao-9: when the queue already records completion (a peer finished the job after
    # this worker's claim expired), do not reconcile this worker's stale candidate: its
    # _mark_done would write a different receipt that the drain keeps as a conflict.
    if not _receipt_paths(job_id) and not done(job_id):
        _gdelt_reconcile_at_admission(job_id)   # 959ag-8
    return (done(job_id) or job_id in _UNDELIVERED
            or job_id in _VERIFIED_DONE
            or _intent_path(job_id).exists()
            or bool(_receipt_paths(job_id)))


def _mark_done(job, archive_sha, extra=None, attempt=None, recover=False):
    """#149/#216/#231: mark completion only AFTER a successful effect.
    First stage exact completion bytes in the primary outbox. If that
    write fails, try JOB_STATE with the same crash-durable write, then
    attempt bus publication regardless. A confirmed staged receipt is
    replayable on restart; it never re-executes the job or publisher.

    Production _execute first persists a write-ahead intent. If BOTH
    completion writes and delivery fail, restart retains that intent:
    the outcome is uncertain, NOT done, and requires reconciliation.
    This deliberately trades automatic retries of interrupted/failed
    attempts for local at-most-once admission. It is not exactly-once
    delivery: loss of local storage, older workers without intents,
    concurrent workers sharing ROOT, and peer-host claim reclamation
    remain outside this local gate's guarantee. JOB_STATE is on the
    same filesystem by default, so fallback writes are NOT assumed
    independent. Never turn an intent alone into a done marker.

    Issue #610 item 4c: `extra` carries optional additional record
    fields (e.g. the superseded markers from _mark_superseded). The
    five RECEIPT_KEYS stay strings; _valid_receipt allows extra
    keys, so a superseded record still validates as a receipt.

    959dd F19: `attempt` is the PRODUCING claim attempt read from a retained publication
    (admission recovery after a restart, when _ADMITTED_ATTEMPT is empty). When given, both
    claim checks bind to it, so a peer's reclaim blocks the done marker after a restart."""
    _ck = {"want": attempt} if isinstance(attempt, str) and attempt else {}
    # 959de F-9663/F-9736: `recover` (admission/deferred reconcile of a retained publication) also
    # accepts a claim that is VERIFIED absent on a fresh queue revision, never one held by another attempt.
    _rk = dict(_ck, allow_absent=True) if (recover and _ck) else _ck
    if not _claim_still_owned(job["id"], **_ck):
        # 959bc A2: a done marker is authoritative for every worker; a worker whose claim a peer
        # reclaimed must not publish one. Nothing is written, so the new owner's run decides.
        print(f"_mark_done: claim-lost for {job['id']} (a peer reclaimed the claim); "
              "no completion marker written", file=sys.stderr, flush=True)
        return False
    _REMOTE_CLAIM_VERDICT.pop(job["id"], None)
    _defer_publish = False
    if not _claim_still_owned_remote(job["id"], **_rk):
        # 959cc F7/F9: the same binding against a FRESH fetch of origin/queue: the
        # local claim file can lag a peer's reclaim while this worker's refresh
        # pushes fail, and a done marker is authoritative for every worker.
        if _REMOTE_CLAIM_VERDICT.pop(job["id"], "superseded") != "unverifiable":
            print(f"_mark_done: remote claim check failed for {job['id']} (superseded on "
                  "origin/queue); no completion marker written",
                  file=sys.stderr, flush=True)
            return False
        # 959dd F13: the queue could not be read (not a verified supersede). The confirmed archive
        # result is staged as a receipt together with its producing attempt and NOT published now;
        # flush_pending_done replays it after queue access returns, verifying that attempt still
        # owns the claim first, so a peer's claim or done record is never overwritten.
        print(f"_mark_done: remote claim for {job['id']} unverifiable; staging the receipt with "
              "its producing attempt, delivery deferred to flush_pending_done",
              file=sys.stderr, flush=True)
        _defer_publish = True
    record_dict = {"worker": os.uname().nodename, "at": now(),
                   "job": job["job"], "archive": archive_sha,
                   "id": job["id"]}
    if extra:
        record_dict.update(extra)
    if recover and _ck:
        record_dict["recovered"] = True   # flush replay accepts a verified-absent claim for this receipt
    # 959de F-671: the producing attempt is recorded on EVERY claim-bound receipt (not only a
    # deferred one), so flush_pending_done and _publish_done bind to it after a restart.
    _att = _ck.get("want") or _ADMITTED_ATTEMPT.get(job["id"])
    if isinstance(_att, str) and _att:
        record_dict["attempt"] = _att
    record = json.dumps(record_dict)
    receipt = None
    for directory in _completion_dirs():
        try:
            _ensure_durable_dir(directory)
            candidate = directory / f"{job['id']}.json"
            _write_receipt(candidate, record)
            receipt = candidate
            break
        except Exception as e:  # noqa: BLE001 - try fallback, then bus
            print(f"_mark_done: RECEIPT WRITE FAILED in {directory} "
                  f"for {job['id']} ({type(e).__name__}: {e})",
                  file=sys.stderr, flush=True)
    if _defer_publish:
        if receipt is None:
            _UNDELIVERED.add(job["id"])
        print(f"_mark_done: delivery deferred for {job['id']}; "
              + (f"receipt retained at {receipt}; replayed each cycle"
                 if receipt is not None else "NO durable receipt; intent retained"),
              file=sys.stderr, flush=True)
        return False
    if _publish_done(job["id"], record, attempt=_att if isinstance(_att, str) and _att else None,
                     allow_absent=bool(recover and _ck)):
        _VERIFIED_DONE.add(job["id"])
        _UNDELIVERED.discard(job["id"])
        if receipt is not None:
            _forget_completion(receipt, job["id"])
        else:
            # No replayable receipt exists, but delivery was verified.
            try:
                _intent_path(job["id"]).unlink(missing_ok=True)
                if JOB_STATE.exists():
                    _fsync_dir(JOB_STATE)
            except OSError:
                pass
        _ADMITTED_ATTEMPT.pop(job["id"], None)   # 959bc A2: the job is done here
        return True
    if receipt is None:
        _UNDELIVERED.add(job["id"])
    print(f"_mark_done: delivery not confirmed for {job['id']}; "
          + (f"receipt retained at {receipt}; replayed each cycle"
             if receipt is not None else
             "NO durable completion receipt; any pre-effect intent "
             "is retained, outcome UNCERTAIN; manual reconciliation"),
          file=sys.stderr, flush=True)
    return False


def _mark_superseded(job, archive_label, superseded_by, reason):
    """Issue #610 item 4c: mark a slot-bound guard/watch job done
    WITHOUT executing it, because a newer slot of the same kind
    supersedes it (T4 spec). Reuses _mark_done — same publication
    path, same receipt staging — with the superseded markers added
    as extra record fields. The done record makes _done_or_pending
    true afterwards, so the skipped job is never re-executed. The
    archive label is the job kind's archive ("ledger-guard" /
    "ledger-watchdog"), matching an executed slot's record shape."""
    print(f"_mark_superseded {job['id']}: skipping, superseded by "
          f"{superseded_by} ({reason})", flush=True)
    return _mark_done(job, archive_label, extra={
        "superseded": True, "superseded_by": superseded_by,
        "reason": reason})


def _malformed_name(job):
    """File stem for a malformed queue entry's quarantine record.
    A usable id names its own record; an entry without one is named
    by a hash of its canonical JSON, so the same entry always maps
    to the same record (and a later valid entry with that id is
    never blocked by it — the record is evidence only, never a
    gate)."""
    job_id = job.get("id") if isinstance(job, dict) else None
    if isinstance(job_id, str) and JOB_ID_RE.fullmatch(job_id):
        return job_id
    try:
        canonical = json.dumps(job, sort_keys=True, default=str)
    except Exception:
        canonical = repr(job)
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:16]
    return f"no-id-{digest}"


def _quarantine_malformed_job(job, reason):
    """Record a malformed queue entry as a named failure and return
    False — never raise. Issue #391: a queue entry without a usable
    id/job must be quarantined / skipped with evidence, never raised
    out of claim() into the cycle. The record lives under
    queue/malformed/ (scanned by nothing — not claims/, so
    reclaim_stale_claims never touches it — and surfaced in the
    heartbeat payload). An already-recorded entry is not re-pushed
    every cycle; a record whose push failed is wiped by the next
    sync_bus reset and re-recorded, so the push is retried."""
    name = _malformed_name(job)
    try:
        record = {"worker": os.uname().nodename, "at": now(),
                  "reason": reason, "entry": job}
        d = BUS / "queue" / "malformed"
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{name}.json"
        if path.exists():
            return False
        path.write_text(json.dumps(record))
        push_bus(f"malformed queue entry skipped {name} ({reason})")
    except Exception as e:  # noqa: BLE001 - a skip record must never raise
        print(f"_quarantine_malformed_job {name}: record failed "
              f"({type(e).__name__}: {e})", file=sys.stderr, flush=True)
    return False


def claim(job):
    # 959de ARCH-3 (operational mitigation, no code gate in this change): claim() has no
    # worker-version or job-kind gate. The 959bb A1 guard that leaves an unplaceable gdelt-fetch
    # job open exists only in this code; a base-revision worker would claim it and publish the
    # terminal unknown-job failure. Drain/isolate old workers before submitting GDELT jobs during
    # promotion or rollback. 959di A2: a capability gate in claim() was reviewed and NOT added: a gate
    # in this code only protects once every worker runs it, and the unsafe actor is the base-revision
    # worker, which has no gate and claims the job anyway. A real fix needs the queue entry to carry a
    # required-capability field that old workers also honour, which they cannot be taught. The
    # operational mitigation above remains the control.
    # Issue #391: a malformed queue entry must be quarantined with
    # evidence, never raised out of claim() into the cycle. Before
    # this guard, job["id"]/job["job"] raised KeyError here — before
    # _execute ever ran, so the #381 job_text() normalization never
    # got a chance — and the cycle-level catch aborted the queue
    # loop, stalling head-of-line on one bad entry. A `job` key
    # that is present but None/non-string is NOT rejected here: #381
    # deliberately routes those through _execute_body, which fails
    # closed with a named unknown-job / invalid-job-type failure.
    if not isinstance(job, dict):
        return _quarantine_malformed_job(job, "not-an-object")
    job_id = job.get("id")
    if not isinstance(job_id, str) or not JOB_ID_RE.fullmatch(job_id):
        return _quarantine_malformed_job(job, "missing-or-invalid-id")
    if "job" not in job:
        return _quarantine_malformed_job(job, "missing-job")
    if _done_or_pending(job_id):
        # Issue #149: a completed job is never claimed again.
        return False
    # 959ao-10: the cycle iterates a queue snapshot read before _done_or_pending, whose
    # cleanup can reset the shared BUS checkout to a newer origin/queue. A job a peer
    # removed since the snapshot must not be claimed or run: re-read the queue NOW, from
    # the current checkout, and claim only a job that is still queued (a fresh read
    # still admits a job the peer's change did not remove; an unreadable queue admits
    # nothing).
    # 959at at-10: read_queue() returns None for a queue file holding JSON null (or any
    # non-list), so the fresh read must be a list before it is iterated; anything else
    # admits nothing instead of raising TypeError out of claim().
    _fresh = read_queue()
    if not isinstance(_fresh, list):
        return False
    # 959cc F8: bind admission to the CURRENT queue entry, not the id alone. If
    # cleanup advanced the BUS snapshot and the fresh entry kept the id but changed
    # the command, claiming with the snapshot entry's command would write and execute
    # a stale command: reject the entry instead.
    _cur = next((_q for _q in _fresh
                 if isinstance(_q, dict) and _q.get("id") == job_id), None)
    if _cur is None or _cur.get("job") != job["job"]:
        return False
    c = BUS / "queue" / "claims"
    c.mkdir(parents=True, exist_ok=True)
    _write_claim_atomic(c / f"{job_id}.json", json.dumps(
        {"worker": os.uname().nodename, "at": now(), "job": job["job"],
         "attempt": uuid.uuid4().hex}))
    return push_bus(f"claim {job_id}")


# --- Issue #66: worker-owned schedule ---------------------------------
# The schedule lives as data on the `queue` branch
# (queue/schedule.json), e.g.:
#   [{"id": "sched-sweep-lite-poul", "job": "sweep-lite POUL.CA market=EGX",
#     "days": ["Sun", "Mon", "Tue", "Wed", "Thu"], "time": "08:15",
#     "tz": "Africa/Cairo"}]
# Every poll cycle run_schedule_check() reads it (the bus was just
# re-synced) and enqueues a deterministic `sched-<YYYY-MM-DD>` job
# when one is due. Cairo observes DST (Egypt reintroduced it in 2023:
# 08:15 Cairo is 06:15 UTC in winter, 05:15 UTC in summer), so the
# fire time is computed with zoneinfo, never a fixed UTC offset —
# and 08:15 is never ambiguous or nonexistent on either 2026
# transition day (both happen at 00:00 local).
SCHEDULE_FILE = "queue/schedule.json"
SCHEDULED_JOB_PREFIX = "sched-"
# A missed fire is caught up only while still pre-open; after this
# Cairo time the worker marks it missed explicitly instead of running
# a post-open sweep on stale prices (the Actions fallback at 06:45
# UTC covers the common worker-down case while it still exists).
SCHEDULE_CATCHUP_HOUR = 9
SCHEDULE_CATCHUP_MINUTE = 30
# Poll is 5 min, so a job enqueued "at 08:15" lands 08:15–08:25
# Cairo; nothing downstream may assume 08:15 sharp.


def _schedule_fire_time(entry, day):
    """The entry's fire time on `day` (a date) in the entry's tz,
    or None if the entry is malformed."""
    try:
        hh, mm = entry["time"].split(":")
        tz = ZoneInfo(entry.get("tz") or "Africa/Cairo")
        return datetime(day.year, day.month, day.day,
                        int(hh), int(mm), tzinfo=tz)
    except Exception:
        return None


def schedule_decision(entry, now_local):
    """Pure decision for one schedule entry at `now_local` (an aware
    datetime already in the entry's tz). Returns "fire" when the
    scheduled time today has passed and the 09:30 Cairo catch-up
    cutoff has not, "missed" when past the cutoff, None when the
    entry does not fire today or has not come due yet."""
    if not entry.get("job") or not entry.get("time"):
        return None
    if now_local.strftime("%a") not in (entry.get("days") or []):
        return None
    fire = _schedule_fire_time(entry, now_local.date())
    if fire is None or now_local < fire:
        return None
    cutoff = now_local.replace(hour=SCHEDULE_CATCHUP_HOUR,
                               minute=SCHEDULE_CATCHUP_MINUTE,
                               second=0, microsecond=0)
    return "fire" if now_local < cutoff else "missed"


def scheduled_job_id(day):
    """Deterministic id for a scheduled firing (the same id the
    Actions fallback's skip-check looks for). One scheduled sweep
    per day by design — the id carries no entry id."""
    return f"{SCHEDULED_JOB_PREFIX}{day.isoformat()}"


# --- Issue #66 extension: generic interval entries --------------------
# A daily entry (no `cadence`, or cadence "daily") keeps the exact
# legacy behaviour above. An interval entry fires on a fixed grid in
# its tz: slots start at `minute` (default 0) plus every
# `every_minutes` minutes ("hourly" is shorthand for every 60).
# Slot ids are deterministic per slot: <prefix><YYYY-MM-DDTHHMMZ>
# in UTC, e.g. guard-2026-11-18T1047Z — they satisfy JOB_ID_RE.
# Catch-up rule (per entry, `grace_minutes` / `catchup_minutes`):
#   age <= grace            -> "fire"    (normal, on-time firing)
#   grace < age <= catchup  -> "catchup" (enqueue ONCE + missed
#                                         marker recording lateness)
#   age > catchup           -> "mark"    (missed marker only)
# Only the LATEST slot of an entry can ever enqueue; older slots in
# the mark window (MARK_WINDOW_SLOTS) are marked, never run — a long
# outage produces markers, not a firing storm. A slot id that is
# already handled (queued / claimed / done) or already marked is
# skipped entirely, so no slot ever runs twice.
MARK_WINDOW_SLOTS = 4


def entry_prefix(entry):
    """Job-id prefix for an entry: explicit `prefix`, else the
    legacy sweep prefix."""
    return entry.get("prefix") or SCHEDULED_JOB_PREFIX


def entry_every_minutes(entry):
    """Slot spacing for an interval entry, or None for a daily
    entry. `cadence: "hourly"` means 60; `cadence: "interval"`
    takes `every_minutes`."""
    cadence = entry.get("cadence")
    if cadence == "hourly":
        return 60
    if cadence == "interval":
        try:
            every = int(entry.get("every_minutes") or 0)
        except (TypeError, ValueError):
            return None
        return every if every > 0 else None
    return None


def slot_start_for(entry, now_local):
    """The most recent slot start <= now_local for an interval
    entry (an aware datetime in the entry's tz), or None."""
    every = entry_every_minutes(entry)
    if not every:
        return None
    try:
        anchor = int(entry.get("minute") or 0)
    except (TypeError, ValueError):
        return None
    from datetime import timedelta
    midnight = now_local.replace(hour=0, minute=0, second=0,
                                 microsecond=0)
    rel = (now_local.hour * 60 + now_local.minute) - anchor
    # Floor division: for a `now` before today's first slot, rel is
    # negative and k = -1 lands on yesterday's last slot — correct.
    return midnight + timedelta(minutes=anchor + (rel // every) * every)


def slot_job_id(entry, slot_local):
    """Deterministic per-slot job id (UTC stamp)."""
    slot_utc = slot_local.astimezone(timezone.utc)
    return f"{entry_prefix(entry)}{slot_utc.strftime('%Y-%m-%dT%H%MZ')}"


def slot_decision(entry, slot_local, now_local):
    """Pure decision for one interval slot: "fire" / "catchup" /
    "mark" per the catch-up rule above; None when the slot is in
    the future or the entry does not run today."""
    days = entry.get("days")
    if days and slot_local.strftime("%a") not in days:
        return None
    if now_local < slot_local:
        return None
    age_min = (now_local - slot_local).total_seconds() / 60
    try:
        grace = float(entry.get("grace_minutes", 10))
        catchup = float(entry.get("catchup_minutes",
                                  (entry_every_minutes(entry) or 60) * 2))
    except (TypeError, ValueError):
        return None
    if age_min <= grace:
        return "fire"
    if age_min <= catchup:
        return "catchup"
    return "mark"


def check_schedule(schedule, handled_ids, missed_job_ids, now_utc):
    """Pure core of the scheduler check. `handled_ids` are job ids
    already in queue.json or claimed; `missed_job_ids` are jobs
    already marked missed. Returns (to_enqueue, to_mark_missed):
    lists of (entry, job_id). A restart mid-cycle, a second worker,
    or a re-run of the check can never double-fire: an id that is
    already handled or already marked is skipped."""
    to_enqueue, to_mark = [], []
    for entry in schedule:
        if not isinstance(entry, dict):
            continue
        try:
            tz = ZoneInfo(entry.get("tz") or "Africa/Cairo")
        except Exception:
            print(f"check_schedule: bad tz {entry.get('tz')!r}; skipping "
                  f"entry {entry.get('id')}", file=sys.stderr, flush=True)
            continue
        now_local = now_utc.astimezone(tz)
        if entry_every_minutes(entry) is None:
            # Legacy daily entry — unchanged behaviour.
            decision = schedule_decision(entry, now_local)
            if decision is None:
                continue
            job_id = scheduled_job_id(now_local.date())
            if job_id in handled_ids:
                continue
            if decision == "fire":
                to_enqueue.append((entry, job_id))
            elif job_id not in missed_job_ids:
                to_mark.append((entry, job_id))
            continue
        # Interval entry (#66 extension): walk the mark window from
        # the latest slot backwards. Only the latest slot may
        # enqueue; a handled or already-marked slot is skipped
        # entirely, so a slot never runs twice.
        from datetime import timedelta
        every = entry_every_minutes(entry)
        latest = slot_start_for(entry, now_local)
        if latest is None:
            continue
        for i in range(MARK_WINDOW_SLOTS):
            slot = latest - timedelta(minutes=i * every)
            job_id = slot_job_id(entry, slot)
            if job_id in handled_ids or job_id in missed_job_ids:
                continue
            if i > 0:
                # Superseded slot: record the miss, never run it.
                to_mark.append((entry, job_id))
                continue
            decision = slot_decision(entry, slot, now_local)
            if decision == "fire":
                to_enqueue.append((entry, job_id))
            elif decision == "catchup":
                to_enqueue.append((entry, job_id))
                to_mark.append((entry, job_id))
            elif decision == "mark":
                to_mark.append((entry, job_id))
    return to_enqueue, to_mark


def load_schedule():
    p = BUS / SCHEDULE_FILE
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text())
    except Exception as e:
        print(f"load_schedule: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return []
    if not isinstance(data, list):
        print("load_schedule: schedule is not a list; ignoring",
              file=sys.stderr, flush=True)
        return []
    return [e for e in data if isinstance(e, dict)]


def _quarantine_non_object_entries(queue):
    """Issue #402: return the dict entries of a raw queue, quarantining
    every non-object entry with evidence first — never silently
    dropped, never fatal to the cycle. A null/string/list entry has
    no .get, so the unguarded `j.get("id", "")` comprehensions in
    run_schedule_check() and run_ledger_watchdog() raised
    AttributeError out of those functions before the #391
    queue-loop quarantine ever ran — and run_schedule_check runs
    at the top of every poll cycle, so the cycle then failed at the
    same point forever with no valid job ever processing. The
    quarantine record (queue/malformed/, raw entry kept) is the
    evidence; the returned list is for id computation only — the
    caller's raw queue is left untouched, so a quarantined entry
    stays in queue.json exactly as the #391 main-loop path leaves
    it (re-quarantine is a no-op once the record exists). A
    queue.json that is not a list at all is quarantined as one
    malformed payload ("queue-not-a-list") and yields no entries.
    Issue #420: main() routes its queue through this helper too,
    so a non-list queue.json is quarantined as one record even
    when no schedule exists (run_schedule_check returns before
    quarantine then) — before #420 the main loop iterated the raw
    payload, raising TypeError on a scalar and quarantining one
    record per char/key on a string/object."""
    if not isinstance(queue, list):
        _quarantine_malformed_job(queue, "queue-not-a-list")
        return []
    entries = []
    for entry in queue:
        if isinstance(entry, dict):
            entries.append(entry)
        else:
            _quarantine_malformed_job(entry, "not-an-object")
    return entries


_QUEUE_TMP_GLOBS = ("queue.json.tmp", "queue.json.*.tmp")


def _remove_stale_queue_tmp():
    """Issue #1106: a run killed between creating the temp file and os.replace leaves it behind; reset --hard
    keeps untracked files and push_bus (git add -A) would stage it. unlink removes a symlink itself, never its
    target. Best-effort: a failure to remove is logged, not raised."""
    qd = BUS / "queue"
    if not qd.is_dir():
        return
    for pat in _QUEUE_TMP_GLOBS:
        for f in qd.glob(pat):
            try:
                os.unlink(f)
            except OSError as e:
                print(f"_remove_stale_queue_tmp {f.name}: {type(e).__name__}: {e}",
                      file=sys.stderr, flush=True)


def _write_queue_atomic(text):
    """Issue #1106: queue.json is replaced, never truncated in place. The temp file is created exclusively
    (mkstemp: O_EXCL, a random name, so a pre-existing file or symlink is never followed) in the same
    directory, fsynced, then os.replace'd onto queue.json; an interrupted or failed write leaves the previous
    queue.json whole and the temp is removed (its name does not end in .json, and push_bus runs git add -A).
    The directory fsync AFTER the replace is durability only: the new queue.json is already in place, so a
    failure there is logged and the caller goes on to push (aborting would let the next sync_bus reset --hard
    drop the unpushed queue)."""
    q = BUS / "queue" / "queue.json"
    _remove_stale_queue_tmp()
    try:
        mode = os.stat(q).st_mode & 0o777
    except OSError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(prefix=q.name + ".", suffix=".tmp", dir=str(q.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), mode)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, q)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:
        _fsync_dir(q.parent)
    except OSError as e:
        print(f"_write_queue_atomic: directory fsync failed after replace ({type(e).__name__}: {e}); "
              "queue.json is in place, durability unconfirmed", file=sys.stderr, flush=True)


def _marker_name(job_id):
    """Issue #1106: marker filename for a job id. The id is percent-encoded (reversibly) so a schedule prefix
    holding a path separator cannot leave the queue directory; ordinary ids (letters, digits, '-') are
    unchanged, so markers written before this encoding keep their names."""
    return "missed-%s.json" % urllib.parse.quote(str(job_id), safe="")


def _missed_job_ids(queue_dir, prefixes):
    """Job ids already marked missed. A marker stem is read back through the same encoding. A stem that already
    starts with a known entry prefix is a full job id and is added as it is; only a legacy suffix-only stem
    (pre-#1106 entries, and the ledger-guard markers that strip "guard-") is expanded over every prefix, as
    before (over-generation is harmless there: check_schedule only matches real slot ids)."""
    missed = set()
    for f in queue_dir.glob("missed-*.json"):
        stem = urllib.parse.unquote(f.name[len("missed-"):-len(".json")])
        missed.add(stem)
        if not any(p and stem.startswith(p) for p in prefixes):
            missed.update(p + stem for p in prefixes)
    return missed


def run_schedule_check(now_override=None):
    """Enqueue due scheduled jobs; mark missed ones explicitly.
    Runs at the top of every poll cycle, right after sync_bus, so
    the queue read is fresh. Note the R6 edge case: while a job is
    executing, no cycle runs — a >24 h job would delay the next
    day's check. The catch-up rule covers the realistic case (a job
    finishing after 08:15 but before 09:30 still fires today; after
    09:30 the miss is marked, never silently skipped), and a sweep
    running past 24 h is itself a failure the heartbeat exposes."""
    schedule = load_schedule()
    if not schedule:
        return
    now_utc = now_override or datetime.now(timezone.utc)
    queue = read_queue()
    if QUEUE_ERROR:
        # A malformed queue.json must never be overwritten with a
        # truncated list — skip the check; the heartbeat already
        # carries the parse error (INS-R3-09).
        print("run_schedule_check: queue.json unreadable; skipping",
              file=sys.stderr, flush=True)
        return
    entries = _quarantine_non_object_entries(queue)
    if not isinstance(queue, list):
        # Issue #402: a non-list queue.json cannot be appended to;
        # the whole payload is already quarantined above, so skip
        # the check rather than crash the cycle.
        print("run_schedule_check: queue.json is not a list; "
              "skipping", file=sys.stderr, flush=True)
        return
    handled = {str(j.get("id", "")) for j in entries}
    claims_dir = BUS / "queue" / "claims"
    if claims_dir.exists():
        handled |= {f.name[:-len(".json")]
                    for f in claims_dir.glob("*.json")}
    done_dir = BUS / "queue" / "done"
    if done_dir.exists():
        # Issue #149 done records also suppress re-enqueue (matters
        # for interval slots, whose ids stay meaningful all day).
        handled |= {f.name[:-len(".json")]
                    for f in done_dir.glob("*.json")}
    # Missed markers (issue #1106): see _marker_name / _missed_job_ids.
    prefixes = {entry_prefix(e) for e in schedule} | {SCHEDULED_JOB_PREFIX}
    missed = _missed_job_ids(BUS / "queue", prefixes)
    to_enqueue, to_mark = check_schedule(schedule, handled, missed,
                                          now_utc)
    for entry, job_id in to_enqueue:
        queue.append({"id": job_id, "job": entry["job"],
                      "added": now()})
        _write_queue_atomic(json.dumps(queue, indent=1))  # no trailing
        # newline: matches the existing queue.json byte style exactly
        push_bus(f"schedule {job_id}")
        print(f"run_schedule_check: enqueued {job_id}: {entry['job']}",
              flush=True)
    enqueued_ids = {job_id for _, job_id in to_enqueue}
    for entry, job_id in to_mark:
        # Issue #1106: the whole job id names the marker. Stripping the
        # entry prefix made every entry on one slot share one file.
        marker = BUS / "queue" / _marker_name(job_id)
        if entry_every_minutes(entry) is None:
            reason = ("scheduled fire missed: worker had not enqueued "
                      "by the 09:30 Cairo catch-up cutoff — no "
                      "post-open sweep; see the Actions fallback run "
                      "or dispatch manually")
        elif job_id in enqueued_ids:
            reason = ("scheduled fire was late: caught up ONCE at the "
                      "next poll and enqueued — this marker records "
                      "the lateness, the job still runs (issue #66 "
                      "extension)")
        else:
            reason = ("scheduled fire missed: slot superseded without "
                      "running (worker down or busy past the catch-up "
                      "window); only the latest slot catches up — "
                      "never silently dropped (issue #66 extension)")
        marker.write_text(json.dumps(
            {"job_id": job_id, "job": entry["job"], "at": now(),
             "worker": os.uname().nodename,
             "reason": reason}, indent=1))
        push_bus(f"missed scheduled job {job_id}")
        print(f"run_schedule_check: marked missed {job_id}", flush=True)


# --- Issue #66 extension: ledger guard + watchdog execution -----------
# The guard job runs scripts/ledger_publish.py in staging mode
# (issue #443): the publisher validates the ledger in a dedicated
# checkout of MAIN and pushes ONE envelope commit — the validated
# ledger outputs (when changed) plus this run's heartbeat, or the
# heartbeat alone when the outputs are unchanged — to a per-run
# branch publish/ledger-<job-id>. The ledger-publish relay
# (.github/workflows/ledger-publish-relay.yml, kicked by the push)
# turns the branch into a PR, executes the required close-gate on
# the candidate commit and merges it; the worker marks the slot
# done only after the envelope's heartbeat is confirmed ON MAIN.
# Before #443 the guard pushed the ledger and the heartbeat
# directly to main; branch protection requires the close-gate
# check, which a worker-pushed commit never carries, so every
# push was declined ("protected branch hook declined") and the
# ledger went stale from 2026-11-20.
# The publisher needs a git checkout of MAIN with a push credential:
# the release checkout (CODE) is an anonymous, detached checkout of
# worker-release and can do neither, so the guard keeps a dedicated
# checkout (ROOT/"main-ledger") cloned from GATOR_BUS_URL — the
# worker PAT is borsagator-only Contents RW, which covers branch
# pushes. D2 guard: the worker never EXECUTES main-tip code — before
# running, the publisher scripts in the main checkout must be
# byte-identical to the reviewed release checkout's copies, or the
# run refuses loudly (and the heartbeat records the refusal).
# The watchdog job runs scripts/ledger_guard_watch.py against that
# heartbeat. The worker PAT has NO Issues permission (Contents RW
# only), so the watchdog cannot file the `ledger-failure` issue
# itself: it runs the script with --signal-out and mirrors the
# would-be signal onto the bus as queue/guard-alert.json; Moos's
# heartbeat/cycle reads the queue branch and files/closes the issue
# from Moos's side. Same reason the guard, on a failed publish,
# writes queue/ledger-failure.json (the publisher's own API signal
# no-ops without an Issues-capable token).
GUARD_CHECKOUT = ROOT / "main-ledger"
GUARD_SCRIPTS = ("scripts/ledger_publish.py", "scripts/ledger.py")
# INS-DEV-004: the watch imports band_calibration for the calibration
# coverage alert, so it joins the D2 byte-identity set.
WATCH_SCRIPTS = (("scripts/ledger_guard_watch.py",
                  "scripts/band_calibration.py") + GUARD_SCRIPTS)
GUARD_LEDGER_REL = "ledger/ledger.json"
GUARD_HEARTBEAT_REL = "ledger/guard-heartbeat.json"
# Issue #443: the publisher subprocess gets the same 1800s bound
# it effectively had, but now under sh_group (the whole process
# group is killed and verified empty on timeout — see
# run_ledger_guard's hang-proofing note) instead of a bare
# subprocess.run whose timeout kills only the publisher process.
GUARD_PUBLISH_TIMEOUT_S = 1800
# Issue #443: after staging, the worker polls main for the run's
# envelope heartbeat (the relay's merge is what lands it). The
# relay normally completes in a few minutes; the bound is generous
# so a slow relay queue never fails a healthy slot, and finite so
# a dead relay cannot hang the guard: on expiry the slot stays
# un-done and the failure is recorded (ledger-failure.json +
# missed-<slot> marker), exactly the #434 refusal shape.
GUARD_CONFIRM_TIMEOUT_S = 1500
GUARD_CONFIRM_POLL_S = 30
# Issue #434: a guard slot counts as "pending execution" only while
# its slot time is within the claim-staleness horizon. queue.json is
# append-only, so a slot that never completed (e.g. the 2026-11-19
# 0647Z slot, still un-done a day later) stays in the queue forever;
# treating it as pending suppressed the watchdog permanently.
GUARD_SLOT_RE = re.compile(
    r"^guard-(\d{4})-(\d{2})-(\d{2})T(\d{2})(\d{2})Z$")


def bus_url_token(url):
    """The credential embedded in a git HTTPS URL, or None. Pure:
    `https://x-access-token:<PAT>@host/...` yields the PAT,
    `https://<PAT>@host/...` yields the PAT, a credential-free URL
    yields None. The value is never logged anywhere."""
    import urllib.parse
    try:
        parts = urllib.parse.urlparse(url or "")
    except Exception:
        return None
    if parts.password:
        return parts.password
    if parts.username and parts.username not in ("git", "x-access-token"):
        return parts.username
    return None


def _guard_env():
    """Environment for first-party guard/watchdog scripts: the bus
    URL is stripped (as for tools) and its credential is re-exposed
    as GH_TOKEN — the name ledger_publish.py / ledger.py read.
    In-process only; never logged, never given to tool runs."""
    env = {k: v for k, v in os.environ.items()
           if k not in ENV_DENY_FOR_TOOLS}
    token = bus_url_token(os.environ.get("GATOR_BUS_URL", ""))
    if token:
        env["GH_TOKEN"] = token
    return env


def _ensure_main_checkout():
    """Clone or refresh the dedicated main checkout for the guard.
    Returns the Path, or None when it cannot be established."""
    if not GUARD_CHECKOUT.exists():
        url = os.environ.get("GATOR_BUS_URL", "")
        if not url:
            return None
        if sh(f"git clone --branch main --single-branch {url} "
              f"{GUARD_CHECKOUT}", timeout=300).returncode != 0:
            return None
        sh(f"git -C {GUARD_CHECKOUT} config user.email "
           f"worker@borsagator.local", timeout=30)
        sh(f"git -C {GUARD_CHECKOUT} config user.name "
           f"borsagator-worker", timeout=30)
    if sh(f"git -C {GUARD_CHECKOUT} fetch origin main",
          timeout=120).returncode != 0:
        return None
    if sh(f"git -C {GUARD_CHECKOUT} reset --hard origin/main",
          timeout=60).returncode != 0:
        return None
    return GUARD_CHECKOUT


def scripts_match(dir_a, dir_b, names):
    """True when every named file is byte-identical in both trees
    (the D2 guard for running main-checkout scripts)."""
    for name in names:
        ha = _sha256_file(Path(dir_a) / name)
        if not ha or ha != _sha256_file(Path(dir_b) / name):
            return False
    return True


def _guard_branch(job_id):
    """The per-run staging branch for a guard job (issue #443).
    Sanitized to a safe ref fragment: job ids are worker/scheduler
    generated, but the queue is data — never let a crafted id
    escape the publish/ledger- namespace or grow ref-illegal
    characters."""
    slug = re.sub(r"[^A-Za-z0-9._-]", "-", str(job_id)).strip(".")
    return "publish/ledger-" + (slug or "run")


def _guard_heartbeat_doc(status, job_id):
    """The heartbeat document for one guard run (the file is issue
    #128's; the watchdog reads only last_run_utc + status)."""
    return {"last_run_utc": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "run_id": job_id,
            "status": status,
            "workflow": "ledger-guard",
            "note": "Written by every completed worker ledger-guard "
                    "run (issue #66 extension; formerly "
                    "ledger-guard.yml); the watchdog pages when "
                    "this is older than 90 minutes."}


BRANCH_PRESENT = "present"
BRANCH_ABSENT = "absent"
BRANCH_UNKNOWN = "unknown"
# Issue #501: the last branch lookup's error, recorded whenever
# the state comes back UNKNOWN (None after a definitive answer).
BRANCH_LOOKUP_ERROR = None


def _branch_state_on_origin(checkout, branch):
    """Tri-state branch lookup (issue #501): (BRANCH_PRESENT,
    None) when refs/heads/<branch> exists on origin;
    (BRANCH_ABSENT, None) when ls-remote succeeds and lists no
    such ref — git's definitive absence answer; (BRANCH_UNKNOWN,
    error) when the lookup itself failed (auth, network, command
    error). A failed lookup is UNKNOWN, never absence: callers
    must fail closed on it, because reading an error as 'branch
    absent' is how a staging push could overwrite an envelope
    it failed to see. The error is also recorded in
    BRANCH_LOOKUP_ERROR."""
    global BRANCH_LOOKUP_ERROR
    try:
        r = sh(f"git -C {checkout} ls-remote origin "
               f"refs/heads/{branch}", timeout=60)
    except Exception as e:
        BRANCH_LOOKUP_ERROR = f"{type(e).__name__}: {e}"
        print(f"_branch_state_on_origin: {BRANCH_LOOKUP_ERROR}",
              file=sys.stderr, flush=True)
        return BRANCH_UNKNOWN, BRANCH_LOOKUP_ERROR
    if r.returncode != 0:
        err = (r.stderr or "").strip() or (r.stdout or "").strip()
        BRANCH_LOOKUP_ERROR = " ".join(err.split())[-200:] \
            or f"ls-remote exited {r.returncode}"
        print(f"_branch_state_on_origin: lookup failed: "
              f"{BRANCH_LOOKUP_ERROR}",
              file=sys.stderr, flush=True)
        return BRANCH_UNKNOWN, BRANCH_LOOKUP_ERROR
    BRANCH_LOOKUP_ERROR = None
    if r.stdout.strip():
        return BRANCH_PRESENT, None
    return BRANCH_ABSENT, None


def _branch_exists_on_origin(checkout, branch):
    """True only when refs/heads/<branch> is POSITIVELY present
    on origin (issue #501 tri-state: see _branch_state_on_origin
    — an errored lookup is not absence and does not read as
    existence either)."""
    state, _ = _branch_state_on_origin(checkout, branch)
    return state == BRANCH_PRESENT


def _stage_guard_heartbeat(checkout, branch, status, job_id,
                           attempt_id=None):
    """Stage a heartbeat-only envelope on the run's staging branch
    (issue #443): the fallback for a publisher that failed or
    refused, so the run still leaves its liveness evidence for
    the relay to land — with a FAILED status, and never with the
    (possibly invalid) ledger outputs the publisher rejected.

    Returns True when the branch carries this run's heartbeat
    afterwards. An already-existing branch is left untouched and
    still counts: if the publisher staged its success envelope
    and then died before reporting, that envelope is the truthful
    record of the run, and overwriting it with a failed heartbeat
    would falsify it (the caller's confirmation reads the status
    off main and reconciles). A failed fetch/reset stops the
    staging — CodeRabbit #440's stacked-commit lesson applies to
    branches too: never commit on top of a state we failed to
    reset. An empty staged diff means the heartbeat is already
    byte-identical to main's (a same-second duplicate run): also
    fine — the caller's confirmation verifies it on main."""
    try:
        state, lookup_err = _branch_state_on_origin(checkout,
                                                    branch)
        if state == BRANCH_UNKNOWN:
            # Issue #501: fail closed — a lookup error is not
            # absence, so no staging push may be attempted on its
            # strength (it could overwrite an envelope this call
            # failed to see). The error is recorded above and in
            # BRANCH_LOOKUP_ERROR.
            print(f"_stage_guard_heartbeat: branch lookup for "
                  f"{branch} failed ({lookup_err}) — failing "
                  "closed, no staging push attempted",
                  file=sys.stderr, flush=True)
            return False
        if state == BRANCH_PRESENT:
            print(f"_stage_guard_heartbeat: {branch} already "
                  "staged — leaving the existing envelope in place",
                  flush=True)
            # Issue #499: persist the expected envelope before
            # confirmation relies on the (deletable) branch.
            # INS-REVIEW-093: a required durable record that
            # cannot be established blocks the handoff — this
            # path must not report success without it.
            # INS-REVIEW-105: adoption is bound to the producing
            # attempt — an existing branch staged by a DIFFERENT
            # attempt (or by an unknown producer) is never
            # adopted or rebound to this attempt, and an
            # unreadable envelope on an existing branch fails
            # closed instead of reporting staged.
            env = _staged_guard_envelope(checkout, branch)
            if env is None:
                print("_stage_guard_heartbeat: the envelope on "
                      "the existing branch could not be read — "
                      "failing closed, not handing off",
                      file=sys.stderr, flush=True)
                return False
            if not _branch_envelope_producer_ok(
                    job_id, env, attempt_id):
                print("_stage_guard_heartbeat: the existing "
                      "branch was not produced by this attempt "
                      "— refusing adoption",
                      file=sys.stderr, flush=True)
                return False
            if _persist_guard_envelope(
                    job_id, branch, env,
                    attempt_id=attempt_id) is None:
                print("_stage_guard_heartbeat: the durable "
                      "envelope record could not be established "
                      "— failing closed, not handing off",
                      file=sys.stderr, flush=True)
                return False
            return True
        if sh(f"git -C {checkout} fetch origin main",
              timeout=120).returncode != 0:
            print("_stage_guard_heartbeat: fetch failed",
                  file=sys.stderr, flush=True)
            return False
        if sh(f"git -C {checkout} reset --hard origin/main",
              timeout=60).returncode != 0:
            print("_stage_guard_heartbeat: reset failed",
                  file=sys.stderr, flush=True)
            return False
        doc = _guard_heartbeat_doc(status, job_id)
        p = Path(checkout) / GUARD_HEARTBEAT_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, indent=2) + "\n")
        sh(f"git -C {checkout} config user.name borsagator-ledger",
           timeout=30)
        sh(f"git -C {checkout} config user.email moos@sherbeeny.com",
           timeout=30)
        sh(f"git -C {checkout} add {GUARD_HEARTBEAT_REL}", timeout=60)
        if sh(f"git -C {checkout} diff --cached --quiet",
              timeout=60).returncode == 0:
            # The envelope is already byte-identical on main;
            # persist it so confirmation has its record (issue
            # #499) even though no branch was created.
            # INS-REVIEW-093: the durable record is a handoff
            # precondition here too — without it (or without a
            # readable ledger tree to record) this path must not
            # report success.
            blobs = _ledger_tree_map(checkout, "HEAD")
            c = sh(f"git -C {checkout} rev-parse HEAD", timeout=60)
            if blobs is None or _persist_guard_envelope(
                    job_id, branch,
                    {"heartbeat": doc, "blobs": blobs,
                     "commit": c.stdout.strip()
                     if c.returncode == 0 else None},
                    attempt_id=attempt_id) is None:
                print("_stage_guard_heartbeat: the durable "
                      "envelope record could not be established "
                      "— failing closed, not handing off",
                      file=sys.stderr, flush=True)
                return False
            return True
        msg = (f"Ledger guard heartbeat {doc['last_run_utc']} "
               f"({status})")
        if sh(f"git -C {checkout} commit -m {json.dumps(msg)}",
              timeout=60).returncode != 0:
            print("_stage_guard_heartbeat: commit failed",
                  file=sys.stderr, flush=True)
            return False
        # Issue #499 + INS-REVIEW-093: persist the expected
        # envelope (heartbeat content, blob hashes, envelope
        # commit) BEFORE the staging push — never after it. The
        # relay may delete this branch at any point after its
        # merge, and the persisted record plus the PR/merge
        # evidence is what confirmation stands on; a required
        # durable record that cannot be established blocks the
        # handoff, so no push is attempted without it.
        blobs = _ledger_tree_map(checkout, "HEAD")
        c = sh(f"git -C {checkout} rev-parse HEAD", timeout=60)
        if blobs is None or _persist_guard_envelope(
                job_id, branch,
                {"heartbeat": doc, "blobs": blobs,
                 "commit": c.stdout.strip()
                 if c.returncode == 0 else None},
                attempt_id=attempt_id) is None:
            print("_stage_guard_heartbeat: the durable envelope "
                  "record could not be established — failing "
                  "closed, no staging push attempted",
                  file=sys.stderr, flush=True)
            return False
        if sh(f"git -C {checkout} push origin "
              f"HEAD:refs/heads/{branch}",
              timeout=120).returncode != 0:
            print("_stage_guard_heartbeat: staging push failed",
                  file=sys.stderr, flush=True)
            return False
        return True
    except Exception as e:
        print(f"_stage_guard_heartbeat: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return False


def _ledger_tree_map(checkout, ref):
    """Map of ledger/** path -> blob sha at `ref`, or None when the
    ref or its ledger tree cannot be read. The envelope's identity
    is its full content (issue #498): the heartbeat alone does not
    prove the validated ledger outputs landed with it."""
    try:
        r = sh(f"git -C {checkout} ls-tree -r {ref} -- ledger/",
               timeout=60)
        if r.returncode != 0:
            return None
        out = {}
        for line in r.stdout.splitlines():
            meta, _, path = line.partition("\t")
            parts = meta.split()
            if len(parts) == 3 and parts[1] == "blob" and path:
                out[path] = parts[2]
        return out
    except Exception as e:
        print(f"_ledger_tree_map: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return None


def _staged_guard_envelope(checkout, branch):
    """The full envelope this attempt staged on the branch: the
    heartbeat doc plus the blob sha of every ledger/** file in the
    staged commit (issue #498), or None when the branch or the
    envelope cannot be read. Confirmation compares main against
    THIS envelope: a same-run-id heartbeat left on main by an
    earlier attempt (its relay merged after that attempt's
    confirmation window expired) must never confirm a later
    attempt whose own envelope did not land — the #434 false-done
    class (PR review finding on #491) — and a heartbeat that
    landed without this attempt's ledger outputs must not confirm
    either."""
    try:
        if sh(f"git -C {checkout} fetch origin {branch}",
              timeout=120).returncode != 0:
            return None
        r = sh(f"git -C {checkout} show "
               f"FETCH_HEAD:{GUARD_HEARTBEAT_REL}", timeout=60)
        if r.returncode != 0:
            return None
        doc = json.loads(r.stdout)
        if not isinstance(doc, dict):
            return None
        blobs = _ledger_tree_map(checkout, "FETCH_HEAD")
        if blobs is None:
            return None
        c = sh(f"git -C {checkout} rev-parse FETCH_HEAD",
               timeout=60)
        commit = c.stdout.strip() if c.returncode == 0 else None
        return {"heartbeat": doc, "blobs": blobs, "commit": commit}
    except Exception as e:
        print(f"_staged_guard_envelope: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return None


def _staged_guard_heartbeat(checkout, branch):
    """The heartbeat doc this attempt staged on the branch (written
    by the publisher, or by the worker's fallback stager), or None
    when the branch or the file cannot be read."""
    env = _staged_guard_envelope(checkout, branch)
    return env["heartbeat"] if env is not None else None


def _guard_envelope_record_path(job_id):
    return BUS / "queue" / "envelopes" / f"{job_id}.json"


def _pending_envelope_path(job_id):
    return PENDING_ENVELOPES / f"{job_id}.json"


def _guard_attempt_id(job_id):
    """The immutable identifier of THIS execution attempt of a
    guard job: the claim record (worker + claim time) written
    when the job was claimed. A reclaim writes a new claim, so a
    re-executed job is a different attempt; the same attempt
    resuming (restart under the same claim) keeps the same id.
    PR #515 review: persisted envelope records are bound to this
    id — exact-content equality proves which content is on main,
    not which attempt produced it, so a later attempt must never
    confirm on an earlier attempt's record. None when no claim
    record can be read (direct/test execution)."""
    try:
        p = BUS / "queue" / "claims" / f"{job_id}.json"
        claim = json.loads(p.read_text())
        worker_name = claim.get("worker")
        at = claim.get("at")
        if worker_name and at:
            return f"{worker_name}@{at}"
    except Exception:
        pass
    return None


def _remote_envelope_record(job_id):
    """The envelope record stored on origin/queue for job_id,
    fetched fresh and read from FETCH_HEAD (never from the
    resettable working tree), or None when it cannot be read
    or parsed."""
    try:
        if git_bus("fetch origin queue",
                   timeout=120).returncode != 0:
            return None
        r = git_bus(f"show "
                    f"FETCH_HEAD:queue/envelopes/{job_id}.json",
                    timeout=60)
        if r.returncode != 0:
            return None
        rec = json.loads(r.stdout)
        return rec if isinstance(rec, dict) else None
    except Exception:
        return None


def _envelope_records_match(a, b):
    """Identity equality of two envelope records (INS-REVIEW-105):
    same job, branch, producing attempt, envelope commit,
    heartbeat content and blob map. persisted_at is metadata,
    not identity."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    return all(a.get(k) == b.get(k) for k in
               ("job_id", "branch", "attempt_id",
                "envelope_commit", "heartbeat", "blobs"))


def _envelope_record_on_remote(job_id, record=None):
    """True when origin/queue verifiably carries the envelope
    record for job_id. With `record` (INS-REVIEW-105) the remote
    copy must EQUAL that exact record — existence of SOME record
    at the path proves nothing: a rejected push can leave an
    earlier attempt's record on the remote under the same job
    id, and existence-only read-back then deleted the newer
    attempt's durable local copy. Without `record`, legacy
    existence semantics (test/direct callers only)."""
    remote = _remote_envelope_record(job_id)
    if remote is None:
        return False
    if record is None:
        return True
    return _envelope_records_match(remote, record)


def _publish_envelope_record(job_id, record=None):
    """Publish the bus copy of an envelope record and VERIFY it
    on origin/queue (PR #515 review). push_bus commits locally
    before pushing, so a rejected push can leave the record
    committed-but-unpushed: the retry therefore also tries a
    bare push, and only a verified read-back counts as
    published. With `record`, the read-back must equal that
    exact record (INS-REVIEW-105) — a different record at the
    same path is not publication of this one. Bounded; returns
    False when publication could not be verified (the durable
    local copy remains)."""
    for _ in range(3):
        try:
            push_bus(f"guard envelope record {job_id}")
        except Exception:
            pass
        if _envelope_record_on_remote(job_id, record):
            return True
        try:
            git_bus("push origin queue", timeout=120)
        except Exception:
            pass
        if _envelope_record_on_remote(job_id, record):
            return True
    return False


def _persist_guard_envelope(job_id, branch, envelope,
                            attempt_id=None):
    """Persist the expected envelope — heartbeat content, blob
    hashes and the envelope commit — on the bus BEFORE
    confirmation relies on it (issue #499). The relay deletes the
    staging branch after a verified merge, so the branch is not
    evidence: the retained record plus the PR/merge evidence is.
    The envelope commit names an immutable git object that stays
    reachable through the merge commit even after the branch is
    gone.

    PR #515 review, two bindings added: the record is bound to
    the attempt that produced it (attempt_id — a later attempt
    of the same job must not confirm on it), and publication is
    durable: a local copy is kept OUTSIDE the resettable bus
    clone (PENDING_ENVELOPES, the #216 pattern) until the exact
    record is verified on origin/queue — a rejected bus push no
    longer silently strands the only copy inside a clone that
    sync_bus resets.

    INS-REVIEW-093 hardens the return contract: the record is
    returned ONLY when the durable local copy was actually
    established. Bus publication stays secondary (best-effort,
    verified opportunistically, retried at load) — but a failed
    DURABLE write returns None, and callers that stage or hand
    off an envelope must not report success without the record:
    the earlier 'persistence must never fail staging' rule let
    a dead durable write plus a failed bus publication still
    report a successful handoff, stranding the envelope with no
    record anywhere."""
    if not isinstance(envelope, dict) \
            or "heartbeat" not in envelope \
            or "blobs" not in envelope:
        return None
    record = {"job_id": str(job_id), "branch": branch,
              "envelope_commit": envelope.get("commit"),
              "heartbeat": envelope["heartbeat"],
              "blobs": envelope["blobs"],
              "attempt_id": attempt_id,
              "persisted_at": now()}
    durable = False
    try:
        lp = _pending_envelope_path(job_id)
        lp.parent.mkdir(parents=True, exist_ok=True)
        lp.write_text(json.dumps(record, indent=1))
        durable = True
    except Exception as e:
        print(f"_persist_guard_envelope (local copy): "
              f"{type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
    try:
        p = _guard_envelope_record_path(job_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(record, indent=1))
        if _publish_envelope_record(job_id, record):
            # Verified on origin/queue as THIS exact record
            # (INS-REVIEW-105) — the durable local copy's job
            # is done. An existence-only read-back is not
            # enough: the remote may carry an earlier attempt's
            # record at this path while this push was rejected.
            try:
                _pending_envelope_path(job_id).unlink(
                    missing_ok=True)
            except Exception:
                pass
    except Exception as e:
        print(f"_persist_guard_envelope: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
    return record if durable else None


def _load_persisted_guard_envelope(job_id, attempt_id=None):
    """The persisted expected envelope for a job (issue #499), or
    None when no record exists or it is malformed. This is the
    confirmation source once the staging branch has been deleted
    (by the relay, or by cleanup) — confirmation must not depend
    on a deletable branch.

    PR #515 review: the record must belong to THIS attempt —
    when attempt_id is given, a record bound to a different
    attempt (an earlier attempt whose envelope landed late) is
    NOT this attempt's evidence and returns None. When the bus
    copy is missing but the durable local copy survives (its
    bus push was rejected earlier), the local copy is used and
    its publication is retried — without rerunning the job."""
    # INS-REVIEW-105: every candidate is validated on its own
    # before it may suppress the other. The bus working copy can
    # be STALE (sync_bus resets the clone to an older committed
    # record) while the durable local copy is this attempt's —
    # reading the bus copy first and applying the attempt check
    # only to the winner hid the valid local record behind the
    # stale one. Candidates: durable local copy first (it lives
    # outside the resettable clone), then the bus copy; the
    # first candidate that is well-formed AND bound to this
    # attempt wins.
    selected = None
    selected_local = False
    for source in ("local", "bus"):
        try:
            p = _pending_envelope_path(job_id) \
                if source == "local" \
                else _guard_envelope_record_path(job_id)
            if not p.exists():
                continue
            cand = json.loads(p.read_text())
        except Exception as e:
            print(f"_load_persisted_guard_envelope ({source}): "
                  f"{type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)
            continue
        if not isinstance(cand, dict) \
                or not isinstance(cand.get("heartbeat"), dict) \
                or not isinstance(cand.get("blobs"), dict):
            continue
        if attempt_id is not None \
                and cand.get("attempt_id") != attempt_id:
            print(f"_load_persisted_guard_envelope: {source} "
                  f"record for {job_id} belongs to attempt "
                  f"{cand.get('attempt_id')}, not this attempt "
                  f"({attempt_id}) — not this attempt's evidence",
                  file=sys.stderr, flush=True)
            continue
        selected = cand
        selected_local = source == "local"
        break
    if selected is None:
        return None
    if selected_local:
        # Retry publication of the surviving copy; the local
        # copy is unlinked only when the remote verifiably
        # carries THIS record (INS-REVIEW-105).
        try:
            p = _guard_envelope_record_path(job_id)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(selected, indent=1))
            if _publish_envelope_record(job_id, selected):
                try:
                    _pending_envelope_path(job_id).unlink(
                        missing_ok=True)
                except Exception:
                    pass
        except Exception as e:
            print(f"_load_persisted_guard_envelope (publish): "
                  f"{type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)
    return selected


def _existing_envelope_record(job_id):
    """The persisted envelope record for a job, whichever copy
    survives (durable local first, then the bus working copy),
    WITHOUT attempt filtering — the producing-attempt evidence
    _branch_envelope_producer_ok validates against. None when
    no well-formed record exists."""
    for path in (_pending_envelope_path(job_id),
                 _guard_envelope_record_path(job_id)):
        try:
            if path.exists():
                rec = json.loads(path.read_text())
                if isinstance(rec, dict) \
                        and isinstance(rec.get("heartbeat"), dict) \
                        and isinstance(rec.get("blobs"), dict):
                    return rec
        except Exception:
            continue
    return None


def _branch_envelope_producer_ok(job_id, env, attempt_id):
    """INS-REVIEW-105: an envelope read from an existing staging
    branch may be adopted by this attempt only when the
    persisted record — written by the producing attempt BEFORE
    its push — proves the branch is this attempt's own work:
    same attempt id AND same envelope commit. A different or
    unknown producer is rejected: exact-content equality proves
    which content is staged, not whose attempt staged it, and
    rebinding an earlier attempt's branch to a later attempt
    rewrites the recovery record under the wrong identity.
    Direct/test execution (attempt_id None) has no claim to
    bind against and keeps the legacy adoption."""
    if attempt_id is None:
        return True
    rec = _existing_envelope_record(job_id)
    if rec is None:
        return False
    return rec.get("attempt_id") == attempt_id \
        and rec.get("envelope_commit") == env.get("commit")


def _guard_envelope_on_main(checkout, job_id, expected=None):
    """The heartbeat doc on origin/main when it is this attempt's
    envelope, else None. Fetch + show, never a push returncode:
    the watchdog reads this file, so this file is what
    confirmation means (issue #434). With `expected` — the full
    envelope this attempt staged, as returned by
    _staged_guard_envelope (a bare heartbeat doc is also accepted
    for callers that only have the doc) — confirmation requires
    FULL expected-content equality (issue #498): the on-main
    heartbeat doc must equal the staged doc in every field, and
    every ledger/** blob of the staged envelope must be present
    on main with the identical blob sha. A bare run_id match, or
    a heartbeat that landed without this attempt's ledger
    outputs, is never sufficient. Run ids are compared as
    strings — the publisher writes LEDGER_RUN_ID verbatim, the
    Actions path historically wrote an int."""
    try:
        if sh(f"git -C {checkout} fetch origin main",
              timeout=120).returncode != 0:
            return None
        r = sh(f"git -C {checkout} show "
               f"origin/main:{GUARD_HEARTBEAT_REL}", timeout=60)
        if r.returncode != 0:
            return None
        live = json.loads(r.stdout)
        if not isinstance(live, dict) \
                or str(live.get("run_id")) != str(job_id):
            return None
        if expected is None:
            return None
        exp_doc = expected.get("heartbeat") \
            if isinstance(expected, dict) else None
        if exp_doc is None and isinstance(expected, dict) \
                and "run_id" in expected:
            exp_doc = expected
        if exp_doc is None or live != exp_doc:
            return None
        blobs = expected.get("blobs") \
            if isinstance(expected, dict) else None
        if blobs is not None:
            live_blobs = _ledger_tree_map(checkout, "origin/main")
            if live_blobs is None:
                return None
            for path, blob_sha in blobs.items():
                if live_blobs.get(path) != blob_sha:
                    return None
            # INS-REVIEW-105: presence of the staged blobs is
            # not the whole envelope — a path the envelope
            # DELETED (present in its base, absent in its tree)
            # must be absent here too. A landing that retains a
            # deleted file kept every staged blob and still is
            # not this envelope; the relay refuses it, and the
            # worker's tip check passed it.
            if _expected_stage_commit(expected):
                manifest = _envelope_manifest(checkout, expected)
                if manifest is None:
                    return None
                _, deleted = manifest
                for path in deleted:
                    if path in live_blobs:
                        return None
        return live
    except Exception as e:
        print(f"_guard_envelope_on_main: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return None


def _expected_stage_commit(expected):
    """The staged envelope's commit, from a branch-read envelope
    ("commit") or a persisted record ("envelope_commit")."""
    if not isinstance(expected, dict):
        return None
    return expected.get("commit") or expected.get("envelope_commit")


def _envelope_manifest(checkout, expected):
    """The staged envelope's change manifest against its
    declared base (its single parent): (changed, deleted)
    ledger/** path sets — changed = added or modified by the
    envelope, deleted = present in the base and absent from the
    envelope's tree. None when the envelope names no commit,
    the commit does not have exactly one parent, or either
    tree cannot be read."""
    try:
        stage = _expected_stage_commit(expected)
        blobs = expected.get("blobs") \
            if isinstance(expected, dict) else None
        if not stage or not isinstance(blobs, dict):
            return None
        r = sh(f"git -C {checkout} rev-list --parents -n 1 "
               f"{stage}", timeout=60)
        if r.returncode != 0:
            return None
        parts = r.stdout.split()
        if len(parts) != 2:
            return None
        base_map = _ledger_tree_map(checkout, parts[1])
        if base_map is None:
            return None
        changed = {p for p, s in blobs.items()
                   if base_map.get(p) != s}
        deleted = {p for p in base_map if p not in blobs}
        return changed, deleted
    except Exception as e:
        print(f"_envelope_manifest: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return None


def _envelope_matches_at(checkout, ref, job_id, expected,
                         deleted):
    """Full envelope equality at one commit: the heartbeat doc
    equals the staged doc (and names this job), every staged
    blob is present with the identical sha, and every manifest
    deletion is absent. Returns the doc, or None."""
    try:
        exp_doc = expected.get("heartbeat")
        blobs = expected.get("blobs")
        d = sh(f"git -C {checkout} show "
               f"{ref}:{GUARD_HEARTBEAT_REL}", timeout=60)
        if d.returncode != 0:
            return None
        doc = json.loads(d.stdout)
        if not isinstance(doc, dict) or doc != exp_doc \
                or str(doc.get("run_id")) != str(job_id):
            return None
        tree = _ledger_tree_map(checkout, ref)
        if tree is None:
            return None
        if any(tree.get(p) != s for p, s in blobs.items()):
            return None
        if any(p in tree for p in deleted):
            return None
        return doc
    except Exception:
        return None


def _guard_envelope_in_main_history(checkout, job_id, expected):
    """Confirm-at-M (PR #515 review, INS-REVIEW-092; landing
    binding hardened by INS-REVIEW-105): full-content equality
    as in _guard_envelope_on_main, evaluated at the commit
    where this envelope WAS main's state — its landing —
    instead of only at the moving tip, so a later envelope
    superseding it does not rewrite this attempt's verdict.

    The landing must be a REAL first-parent landing: either the
    recorded stage commit itself sits on main's first-parent
    chain (main passed through the exact staged tree), or a
    first-parent merge commit M with exactly two parents whose
    second parent IS the recorded stage commit, with M's tree
    carrying the full envelope (doc equality, every blob,
    manifest deletions absent) and no ledger path introduced
    by M outside the envelope's manifest. A stage commit merely
    REACHABLE from main — via a merge whose resulting tree
    dropped, altered or retained-around the payload — is not a
    landing: the previous implementation searched plain
    `git log` (which traverses side parents) and confirmed at
    the side-parent stage commit itself, accepting landings
    the relay had refused. Returns the heartbeat doc, or
    None."""
    try:
        if not isinstance(expected, dict):
            return None
        exp_doc = expected.get("heartbeat")
        blobs = expected.get("blobs")
        stage = _expected_stage_commit(expected)
        if not isinstance(exp_doc, dict) \
                or not isinstance(blobs, dict) or not stage:
            return None
        manifest = _envelope_manifest(checkout, expected)
        if manifest is None:
            return None
        changed, deleted = manifest
        manifest_paths = changed | deleted
        r = sh(f"git -C {checkout} rev-list --first-parent "
               f"--parents -n 400 origin/main", timeout=120)
        if r.returncode != 0:
            return None
        for line in r.stdout.splitlines():
            parts = line.split()
            if not parts:
                continue
            commit, parents = parts[0], parts[1:]
            if commit == stage:
                doc = _envelope_matches_at(
                    checkout, commit, job_id, expected, deleted)
                if doc is not None:
                    return doc
                continue
            if len(parents) != 2 or parents[1] != stage:
                continue
            doc = _envelope_matches_at(
                checkout, commit, job_id, expected, deleted)
            if doc is None:
                continue
            fp_map = _ledger_tree_map(checkout, parents[0])
            m_map = _ledger_tree_map(checkout, commit)
            if fp_map is None or m_map is None:
                continue
            introduced = {p for p in set(fp_map) | set(m_map)
                          if fp_map.get(p) != m_map.get(p)}
            if introduced <= manifest_paths:
                return doc
        return None
    except Exception as e:
        print(f"_guard_envelope_in_main_history: "
              f"{type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return None


def _confirm_guard_envelope(checkout, job_id, branch,
                            timeout_s=None, poll_s=None,
                            attempt_id=None):
    """Poll main for this attempt's envelope heartbeat until the
    relay's merge lands it or the bound expires; returns the
    on-main doc, or None. The expected doc is read back from the
    staging branch (retried while unreadable) and the on-main
    heartbeat must BE that envelope — see
    _guard_envelope_on_main. Bounded by construction — the
    2026-11-22 guard stall (a claimed slot with no outcome for
    over an hour) must never recur on this path. The bounds are
    resolved from the module constants at call time (not bound
    as argument defaults) so tests can shrink them."""
    if timeout_s is None:
        timeout_s = GUARD_CONFIRM_TIMEOUT_S
    if poll_s is None:
        poll_s = GUARD_CONFIRM_POLL_S
    if attempt_id is None:
        attempt_id = _guard_attempt_id(job_id)
    deadline = time.monotonic() + timeout_s
    expected = None
    while True:
        if expected is None:
            staged = _staged_guard_envelope(checkout, branch)
            if staged is not None:
                if not _branch_envelope_producer_ok(
                        job_id, staged, attempt_id):
                    # INS-REVIEW-105: the branch carries another
                    # (or an unknown) attempt's envelope — never
                    # adopt it, and never rebind its record to
                    # this attempt; stand on this attempt's own
                    # persisted record only (loaded below).
                    print(f"_confirm_guard_envelope: the staged "
                          f"branch for {job_id} was not produced "
                          f"by this attempt — refusing adoption",
                          file=sys.stderr, flush=True)
                    staged = None
                elif _persist_guard_envelope(
                        job_id, branch, staged,
                        attempt_id=attempt_id) is None:
                    # Issue #499: persist before confirmation
                    # relies on it — the relay deletes the branch
                    # after its merge, possibly before a later
                    # poll or a worker restart needs the expected
                    # content again. INS-REVIEW-105: a required
                    # persistence failure here fails closed —
                    # the earlier code ignored the None and went
                    # on to confirm an envelope with no durable
                    # record anywhere.
                    print(f"_confirm_guard_envelope: the durable "
                          f"envelope record for {job_id} could "
                          f"not be established — failing closed",
                          file=sys.stderr, flush=True)
                    return None
                else:
                    expected = staged
            if expected is None:
                # Branch already gone (relay merged + deleted, or
                # a restart): stand on the persisted record plus
                # the PR/merge evidence, not the branch. The
                # record must belong to THIS attempt (PR #515
                # review) — an earlier attempt's landed envelope
                # is not this attempt's confirmation.
                expected = _load_persisted_guard_envelope(
                    job_id, attempt_id=attempt_id)
        if expected is not None:
            doc = _guard_envelope_on_main(checkout, job_id,
                                          expected)
            if doc is None:
                # Confirm at M, not only at the tip (PR #515
                # review): a later envelope may already have
                # superseded this one on main — the verdict is
                # read where this envelope landed.
                doc = _guard_envelope_in_main_history(
                    checkout, job_id, expected)
            if doc is not None:
                # PR #515 review: the bound is honoured BEFORE
                # accepting a document — the persist + fetch
                # above can themselves consume the remaining
                # budget, and a pass that started inside the
                # bound must not return success after it.
                if time.monotonic() > deadline:
                    return None
                return doc
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(poll_s, remaining))

def _write_bus_json(rel_name, payload, message):
    """Write one JSON file onto the queue branch (best-effort)."""
    try:
        p = BUS / "queue" / rel_name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, indent=1))
        return push_bus(message)
    except Exception as e:
        print(f"_write_bus_json {rel_name}: {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
        return False


def run_ledger_guard(job):
    """Execute one `ledger-guard` job (issue #443 envelope design).

    Returns True ONLY when the run's envelope heartbeat is
    confirmed on main — the caller then marks the slot done
    (issue #434's done-gate, unchanged). The envelope is staged on
    publish/ledger-<job-id>: by the publisher (validated ledger +
    ok heartbeat, or the heartbeat alone when the ledger is
    unchanged), or — when the publisher fails or refuses — by the
    worker as a failed-status heartbeat-only envelope. The relay
    lands it on main; a slot whose envelope never lands stays
    un-done and is recorded (ledger-failure.json + missed-<slot>
    marker).

    Hang-proofing (2026-11-22 evidence: guard-2026-11-22T0847Z was
    claimed at 08:50:57Z and produced NO outcome for over an hour
    while the same worker completed other jobs — the old bare
    subprocess.run(timeout=...) kills only the publisher process
    on expiry, and a surviving grandchild holding the output
    pipes can block the output collect indefinitely): the
    publisher now runs under sh_group (the whole process group is
    killed and verified empty on timeout), the confirmation wait
    is bounded, every git call carries its own timeout, and ANY
    exit from this function — success, failure, timeout,
    unexpected exception — has either confirmed the heartbeat on
    main or left a durable bus record. Silence is the one outcome
    this function no longer produces."""
    try:
        return _run_ledger_guard(job)
    except Exception as e:
        print(f"run_ledger_guard: unexpected {type(e).__name__}: "
              f"{e}", file=sys.stderr, flush=True)
        try:
            _write_bus_json(
                "ledger-failure.json",
                {"kind": "guard-error", "job_id": job.get("id"),
                 "at": now(), "worker": os.uname().nodename,
                 "detail": f"unexpected {type(e).__name__}: {e}"},
                f"ledger guard error {job.get('id')}")
        except Exception:
            pass
        return False


def _run_ledger_guard(job):
    job_id = job["id"]
    branch = _guard_branch(job_id)
    # PR #515 review: this execution's attempt identity (from
    # the claim record) — envelope records persisted below are
    # bound to it, and confirmation accepts only this attempt's
    # record as fallback evidence.
    attempt_id = _guard_attempt_id(job_id)
    checkout = _ensure_main_checkout()
    if checkout is None:
        print("run_ledger_guard: main checkout unavailable; refusing",
              file=sys.stderr, flush=True)
        _write_bus_json(
            "ledger-failure.json",
            {"kind": "setup-failed", "job_id": job_id,
             "at": now(), "worker": os.uname().nodename,
             "detail": "main checkout unavailable; guard refused"},
            f"ledger guard setup failed {job_id}")
        return False
    if not scripts_match(checkout, CODE, GUARD_SCRIPTS):
        print("run_ledger_guard: publisher scripts on main differ "
              "from the reviewed release copies; refusing to execute "
              "unreviewed code (D2)", file=sys.stderr, flush=True)
        _write_bus_json(
            "ledger-failure.json",
            {"kind": "setup-failed", "job_id": job_id,
             "at": now(), "worker": os.uname().nodename,
             "detail": "publisher scripts on main differ from the "
                       "reviewed release copies (D2); guard "
                       "refused"},
            f"ledger guard setup failed {job_id}")
        # The refusal still leaves its liveness evidence for the
        # relay to land (staged failed heartbeat, confirmed when
        # it lands) — but the slot is NOT done either way: a D2
        # refusal retries after adoption, as before.
        if _stage_guard_heartbeat(checkout, branch, "failed",
                                  job_id, attempt_id=attempt_id):
            _confirm_guard_envelope(checkout, job_id, branch,
                                    attempt_id=attempt_id)
        return False
    env = _guard_env()
    env["LEDGER_RUN_ID"] = str(job_id)
    # INS-REVIEW-093: the publisher establishes the durable
    # envelope record BEFORE its own staging push, in the same
    # pending-envelopes dir and bound to this attempt — so the
    # record exists even when the publisher dies before the
    # capture below, and even when this process dies before
    # writing its own copy.
    env["GATOR_PENDING_ENVELOPES"] = str(PENDING_ENVELOPES)
    if attempt_id is not None:
        env["LEDGER_ATTEMPT_ID"] = attempt_id
    _assert_no_denied(env)
    cmd = shlex.join(
        [sys.executable,
         str(checkout / "scripts" / "ledger_publish.py"),
         "--commit", "--fail-hard",
         "--publish-branch", branch, "--guard-heartbeat"])
    timed_out = False
    detail = ""
    try:
        r = sh_group(cmd, cwd=str(checkout), env=env,
                     timeout=GUARD_PUBLISH_TIMEOUT_S)
        rc = r.returncode
        out, err = r.stdout or "", r.stderr or ""
    except subprocess.TimeoutExpired as e:
        timed_out = True
        rc = -1
        out, err = e.output or "", e.stderr or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
    if out.strip():
        print(out[-2000:], flush=True)
    if err.strip():
        print(err[-2000:], file=sys.stderr, flush=True)
    if timed_out:
        detail = (f"publisher exceeded the "
                  f"{GUARD_PUBLISH_TIMEOUT_S}s guard bound; its "
                  "process group was killed and verified empty "
                  "(issue #443 hang-proofing)")
        _write_bus_json(
            "ledger-failure.json",
            {"kind": "publish-timeout", "job_id": job_id,
             "at": now(), "worker": os.uname().nodename,
             "detail": detail + "; publisher tail: "
                       + (out + err)[-400:]},
            f"ledger publish timed out {job_id}")
    elif rc != 0:
        # The publisher's durable API signal needs an Issues-capable
        # token the worker PAT is not; mirror the failure to the bus
        # for Moos to file (see the section header above).
        detail = (out + err)[-500:]
        _write_bus_json(
            "ledger-failure.json",
            {"kind": "publish-failed", "job_id": job_id,
             "at": now(), "worker": os.uname().nodename,
             "detail": detail},
            f"ledger publish failed {job_id}")
    # PR #515 review (persist-before-handoff): capture the
    # envelope the publisher staged — read back from the REMOTE
    # branch, i.e. the commit the publisher actually pushed and
    # accepted, never the local HEAD — and persist it NOW,
    # before any fallback staging or confirmation. The relay
    # may merge and delete the branch before the worker's first
    # confirmation fetch; without this capture a successful
    # publisher leaves no envelope record, and the worker would
    # skip verification and mark the slot missed even when main
    # contains the exact envelope.
    pub_env = _staged_guard_envelope(checkout, branch)
    if pub_env is not None and _persist_guard_envelope(
            job_id, branch, pub_env,
            attempt_id=attempt_id) is None:
        # INS-REVIEW-093: a required durable record that cannot
        # be established blocks the handoff — no fallback staging
        # and no confirmation may proceed on an envelope whose
        # record does not exist.
        print(f"run_ledger_guard: the durable envelope record "
              f"for {job_id} could not be established — failing "
              "closed, handoff blocked", file=sys.stderr,
              flush=True)
        _write_bus_json(
            "ledger-failure.json",
            {"kind": "envelope-record-failed", "job_id": job_id,
             "at": now(), "worker": os.uname().nodename,
             "detail": "the durable envelope record could not "
                       "be established after the publisher "
                       "staged; handoff blocked (INS-REVIEW-093)"},
            f"ledger envelope record failed {job_id}")
        return False
    if rc != 0:
        # Failed-status heartbeat only — never stage the (possibly
        # invalid) ledger outputs the publisher refused. When the
        # publisher had in fact already staged its envelope before
        # dying, _stage_guard_heartbeat leaves it untouched and the
        # confirmation below reconciles on the on-main status.
        _stage_guard_heartbeat(checkout, branch, "failed", job_id,
                               attempt_id=attempt_id)
    doc = _confirm_guard_envelope(checkout, job_id, branch,
                                  attempt_id=attempt_id)
    if doc is None:
        # Issue #434: the heartbeat is the guard run's archive — a
        # slot whose heartbeat never landed must not read done.
        # Record it on the bus (signal + missed marker) and refuse
        # done; the next hourly slot retries.
        print(f"run_ledger_guard: envelope for {job_id} not "
              f"confirmed on main within "
              f"{GUARD_CONFIRM_TIMEOUT_S}s; refusing done",
              file=sys.stderr, flush=True)
        detail2 = (f"staged envelope on {branch} not confirmed on "
                   f"main after {GUARD_CONFIRM_TIMEOUT_S}s; slot "
                   "not marked done")
        if detail:
            detail2 += f"; publisher outcome: {detail}"
        _write_bus_json(
            "ledger-failure.json",
            {"kind": "envelope-unconfirmed", "job_id": job_id,
             "at": now(), "worker": os.uname().nodename,
             "detail": detail2},
            f"ledger envelope unconfirmed {job_id}")
        suffix = job_id[len("guard-"):] \
            if str(job_id).startswith("guard-") else job_id
        _write_bus_json(
            f"missed-{suffix}.json",
            {"job_id": job_id, "job": "ledger-guard",
             "at": now(), "worker": os.uname().nodename,
             "reason": "guard ran but its envelope heartbeat did "
                       "not land on main via the publish relay — "
                       "slot not marked done; the next hourly "
                       "guard retries (issues #434, #443)"},
            f"missed guard envelope {job_id}")
        return False
    if rc != 0 and str(doc.get("status")) == "ok":
        # The publisher reported failure yet a success envelope
        # landed (it staged, then died before reporting): main is
        # the truth — the publish DID land.
        print(f"run_ledger_guard: publisher rc={rc} but the ok "
              f"envelope for {job_id} is confirmed on main — "
              "counting the publish as landed", flush=True)
    return True


def _guard_slot_time(job_id):
    """Slot UTC of a `guard-YYYY-MM-DDTHHMMZ` id, or None when the
    id does not parse as a guard slot."""
    m = GUARD_SLOT_RE.match(str(job_id))
    if not m:
        return None
    try:
        return datetime(int(m.group(1)), int(m.group(2)),
                        int(m.group(3)), int(m.group(4)),
                        int(m.group(5)), tzinfo=timezone.utc)
    except ValueError:
        return None


def guard_pending_from_bus(queue_ids, claim_ids, done_ids, now=None):
    """Pure: True when a guard slot is queued or claimed but not
    done — the worker-bus equivalent of the watchdog's #156
    pending-Actions-run check. Issue #434: only a slot whose slot
    time is within the claim-staleness horizon (STALE_CLAIM_HOURS)
    counts. queue.json is append-only, so a slot that never
    completed stays listed forever — the old set-only rule read the
    2026-11-19 0647Z slot as "pending" a full day later and
    suppressed every watchdog page while the heartbeat went stale
    (1547Z/1647Z/1747Z, 2026-11-20). A slot older than the horizon
    is stale evidence, not a pending execution, and must not
    suppress the page. A future-dated slot is not pending either
    (CodeRabbit #440: a negative age passed the horizon check, so
    an injected future id would suppress the page — the scheduler
    never produces one). An id that does not parse as a guard slot
    is not pending either (fail-safe towards paging, matching the
    watch script's unknown-pending rule)."""
    if now is None:
        now = datetime.now(timezone.utc)
    live = (set(queue_ids) | set(claim_ids)) - set(done_ids)
    for job_id in live:
        if not str(job_id).startswith("guard-"):
            continue
        slot = _guard_slot_time(job_id)
        if slot is None:
            continue
        age = (now - slot).total_seconds()
        if 0 <= age < STALE_CLAIM_HOURS * 3600:
            return True
    return False


def _mirror_calibration_alert(job, cal_out):
    """INS-DEV-004: mirror the watch's calibration decision onto the
    bus as queue/calibration-alert.json (same reason as the guard
    alert: the worker PAT cannot file issues, Moos's side does).
    A missing signal file means the check was "unknown" (ledger
    unreadable): nothing is written and an existing alert stays.
    An unreadable file or a failed push returns False so the watch
    job is not marked done and the next watch retries. Runs before
    the guard decision so a suppressed guard page never hides a
    calibration alert."""
    try:
        payload = json.loads(Path(cal_out).read_text())
    except FileNotFoundError:
        return True
    except Exception as e:
        print(f"run_ledger_watchdog: calibration signal unreadable "
              f"for {job['id']}: {e}; refusing done",
              file=sys.stderr, flush=True)
        return False
    if payload and payload.get("action") == "create":
        if not _write_bus_json(
                "calibration-alert.json",
                {"state": "alert", "at": now(),
                 "worker": os.uname().nodename, "job_id": job["id"],
                 "signal": payload},
                f"calibration alert {job['id']}"):
            print(f"run_ledger_watchdog: calibration-alert push "
                  f"failed for {job['id']}; refusing done",
                  file=sys.stderr, flush=True)
            return False
        return True
    alert = BUS / "queue" / "calibration-alert.json"
    if alert.exists():
        try:
            cur = json.loads(alert.read_text())
        except Exception:
            cur = {}
        if cur.get("state") == "alert":
            if not _write_bus_json(
                    "calibration-alert.json",
                    {"state": "recovered", "at": now(),
                     "worker": os.uname().nodename,
                     "job_id": job["id"],
                     "reason": (payload or {}).get(
                         "reason", "no cell outside tolerance")},
                    f"calibration recovered {job['id']}"):
                print(f"run_ledger_watchdog: calibration-recovered "
                      f"push failed for {job['id']}; refusing done",
                      file=sys.stderr, flush=True)
                return False
    return True


def run_ledger_watchdog(job):
    """Execute one `ledger-watchdog` job: run the watchdog script
    against the main checkout's heartbeat file, with the pending
    state taken from the bus, and mirror its signal decision to
    queue/guard-alert.json (the worker PAT cannot file issues —
    see the section header). Returns True only when the check ran
    AND any signal decision reached the bus. Issue #434: the old
    code returned True whenever the script had run, ignoring
    whether the alert push landed — a watch job could read done
    while its page never reached the bus, exactly like the guard
    slots it watches. A failed alert/recovery write now returns
    False, so the watch job stays un-done and the next half-hour
    watch retries the page."""
    checkout = _ensure_main_checkout()
    if checkout is None:
        print("run_ledger_watchdog: main checkout unavailable",
              file=sys.stderr, flush=True)
        return False
    if not scripts_match(checkout, CODE, WATCH_SCRIPTS):
        print("run_ledger_watchdog: watchdog scripts on main differ "
              "from the reviewed release copies; refusing (D2)",
              file=sys.stderr, flush=True)
        return False
    # Issue #402: read_queue() returns the raw parsed list, so a
    # non-object entry raised AttributeError here before the
    # watchdog ran; quarantine with evidence, never crash.
    queue_ids = [str(j.get("id", "")) for j in
                 _quarantine_non_object_entries(read_queue())]
    claims_dir = BUS / "queue" / "claims"
    claim_ids = [f.name[:-len(".json")] for f in
                 claims_dir.glob("*.json")] if claims_dir.exists() else []
    done_dir = BUS / "queue" / "done"
    done_ids = [f.name[:-len(".json")] for f in
                done_dir.glob("*.json")] if done_dir.exists() else []
    pending = guard_pending_from_bus(queue_ids, claim_ids, done_ids)
    out = OUT / f"{job['id']}-signal.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # Issue #434: a stale signal-out from an earlier run must not
    # masquerade as this run's decision — remove it first, so a
    # payload present afterwards was written by this run.
    out.unlink(missing_ok=True)
    cal_out = OUT / f"{job['id']}-calibration-signal.json"
    cal_out.unlink(missing_ok=True)
    env = _guard_env()
    _assert_no_denied(env)
    r = subprocess.run(
        [sys.executable,
         str(checkout / "scripts" / "ledger_guard_watch.py"),
         "--heartbeat", str(checkout / GUARD_HEARTBEAT_REL),
         "--guard-pending", "yes" if pending else "no",
         "--ledger", str(checkout / GUARD_LEDGER_REL),
         "--calibration-signal-out", str(cal_out),
         "--signal-out", str(out)],
        cwd=checkout, env=env, capture_output=True, text=True,
        timeout=600)
    if r.stdout.strip():
        print(r.stdout[-2000:], flush=True)
    if r.stderr.strip():
        print(r.stderr[-2000:], file=sys.stderr, flush=True)
    if r.returncode != 0:
        print(f"run_ledger_watchdog: watch script exited "
              f"{r.returncode} for {job['id']}; refusing done",
              file=sys.stderr, flush=True)
        return False
    if not _mirror_calibration_alert(job, cal_out):
        return False
    try:
        payload = json.loads(out.read_text())
    except FileNotFoundError:
        payload = None
    except Exception as e:
        # CodeRabbit #440: only a missing file is the designed
        # no-signal suppression. An existing but unreadable or
        # malformed signal file must NOT read as suppression — the
        # page it carried would be dropped silently. Refuse done;
        # the next half-hour watch retries.
        print(f"run_ledger_watchdog: signal file unreadable for "
              f"{job['id']}: {e}; refusing done",
              file=sys.stderr, flush=True)
        return False
    if payload is None:
        # The script exited 0 without writing a payload: the only
        # designed path is the #156 suppression (stale heartbeat
        # with a guard run pending — deliberately no signal file,
        # see test_cli_stale_pending_suppresses_signal_dry_run).
        # That is a legitimate no-signal outcome, not a failure:
        # the check ran, nothing was due to be paged.
        print(f"run_ledger_watchdog: guard run pending for "
              f"{job['id']} — page suppressed, check done",
              flush=True)
        return True
    if payload and payload.get("action") == "create":
        if not _write_bus_json(
                "guard-alert.json",
                {"state": "dead", "at": now(),
                 "worker": os.uname().nodename, "job_id": job["id"],
                 "signal": payload},
                f"guard alert {job['id']}"):
            print(f"run_ledger_watchdog: guard-alert push failed "
                  f"for {job['id']}; refusing done",
                  file=sys.stderr, flush=True)
            return False
    else:
        # Fresh or suppressed: if an alert is on the bus, flip it to
        # recovered so Moos's side closes the signal issue.
        alert = BUS / "queue" / "guard-alert.json"
        if alert.exists():
            try:
                cur = json.loads(alert.read_text())
            except Exception:
                cur = {}
            if cur.get("state") == "dead":
                if not _write_bus_json(
                        "guard-alert.json",
                        {"state": "recovered", "at": now(),
                         "worker": os.uname().nodename,
                         "job_id": job["id"],
                         "reason": (payload or {}).get(
                             "reason", "heartbeat fresh")},
                        f"guard recovered {job['id']}"):
                    print(f"run_ledger_watchdog: guard-recovered "
                          f"push failed for {job['id']}; refusing done",
                          file=sys.stderr, flush=True)
                    return False
    return True


def _ensure_update_checkout():
    """D2: the code checkout is the release branch, never main tip.
    Full clone, not --depth 1 — the fast-forward guard in
    self_update needs history (a shallow clone has no ancestry
    to check). Incremental fetches after the first are cheap."""
    if not CODE.exists():
        sh(f"git clone --branch {UPDATE_BRANCH} --single-branch "
           f"https://github.com/{ORG}/borsagator {CODE}", timeout=300)
    return CODE


def update_checkout_sha():
    """Issue #390: the checkout HEAD is diagnostics only (#382) —
    a failed lookup must never become a job failure. sh() raises
    subprocess.TimeoutExpired on a timeout and OSError when git is
    missing, so an unguarded call here raises out of every call
    site — including the manifest-creation site in _execute_body,
    which runs after intent persistence and would block publish +
    done, leaving the job uncertain. Return "" on any lookup
    failure so publication proceeds with code_sha intact; the
    lookup stays bounded by its 30s timeout. (self_update is the
    one exception: it fails closed on "" — see its own guard —
    because adopting a tip with no known running revision would
    skip the D2 ancestry check.)"""
    try:
        r = sh(f"git -C {CODE} rev-parse HEAD", timeout=30)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def registry():
    # D2: templates come from the release-branch checkout that
    # self_update maintains — never main tip, never the low-trust
    # queue branch (INS-R3-02). No pull here: self_update runs
    # first each cycle and is the only place the checkout moves.
    _ensure_update_checkout()
    return json.loads((CODE / "registry" / "tools.json").read_text())


def job_text(job):
    """Issue #381: the queue's `job` field is untrusted input —
    normalize it to a string before any .split()/.lower() call.
    A missing, None, or non-string value becomes "" (an empty job
    string): the #371 fail-closed branch then records a named
    failure instead of raising AttributeError after intent
    persistence. Non-string values are rejected explicitly with
    their own named failure in _execute_body; this helper only
    ever feeds parsing and dispatch, never the manifest —
    manifest["job"] keeps the raw queued value as evidence."""
    if not isinstance(job, dict):
        return ""
    value = job.get("job")
    return value if isinstance(value, str) else ""


def parse_job(job, reg):
    """Reuse the orchestrator's grammar, minimally: run/category/
    sweep-lite/sweep, sequential only (the worker is one machine —
    the COMMANDS race cannot happen here)."""
    tools = {t["id"]: t for t in reg["tools"] if t.get("status") == "active"}
    # Issue #381: the job string is untrusted queue input — a None
    # (or non-string) job used to crash here (None.split()) after
    # intent persistence. Treat it as an empty job string: the
    # caller fails closed on the empty plan.
    parts = (job if isinstance(job, str) else "").split()
    if not parts:
        return []
    kind = parts[0]
    if kind == "run" and len(parts) >= 3:
        sel = [(parts[1], parts[2])]
    elif kind == "category" and len(parts) >= 3:
        sel = [(t, parts[2]) for t, v in tools.items()
               if v.get("category") == parts[1]]
    elif kind in ("sweep", "sweep-lite") and len(parts) >= 2:
        sel = [(t, parts[1]) for t, v in tools.items()
               if kind == "sweep" or v.get("category") != "agent"]
        # Issue #66 (R4): honour the orchestrator's trailing filters,
        # exactly as scripts/orchestrate.py applies them — market=EGX /
        # market=US / no-agent. Without this a worker sweep-lite runs
        # 29 tools; with market=EGX it must run the same 14 the
        # Actions sweep runs. An unknown filter fails closed (empty
        # plan, like the orchestrator's exit 2) — a wrong sweep must
        # never run silently.
        for tok in parts[2:]:
            if tok.startswith("market="):
                mkt = tok.split("=", 1)[1].upper()
                sel = [(t, tk) for t, tk in sel
                       if mkt in [m.upper()
                                  for m in tools[t].get("markets", [])]]
            elif tok == "no-agent":
                sel = [(t, tk) for t, tk in sel
                       if tools[t].get("category") != "agent"]
            else:
                return []
    else:
        return []
    # Panel round 2: a job string reaches shell command templates via
    # {ticker}; only registry tool ids and allowlisted tickers pass.
    return [(t, tk) for t, tk in sel
            if t in tools and TICKER_RE.match(tk)]


def classify_empty_plan(job):
    """Issue #381: WHY parse_job returned [] for this job string.
    The #371 `unknown-job` status is one umbrella over distinct
    causes — the manifest keeps that single status (test_worker_371
    pins it) and records this cause beside it, so a deliberately
    rejected selection is distinguished in the record from unknown
    syntax instead of conflated under it:
      "empty-job" — no job text at all ("" / whitespace / None).
      "unknown-syntax" — the kind token is not a known job kind,
        or a known kind is missing its arguments.
      "invalid-selection" — known kind, well-formed arguments, but
        the selection/filter emptied the plan (unknown tool id or
        category, a filter token parse_job rejects, a market= with
        no matching tool, a ticker the registry grammar refuses).
    The cause is derived from the grammar alone, never from the
    registry, so it stays truthful even when the registry is stale."""
    parts = (job if isinstance(job, str) else "").split()
    if not parts:
        return "empty-job"
    kind = parts[0]
    if kind not in ("run", "category", "sweep", "sweep-lite"):
        return "unknown-syntax"
    if kind in ("run", "category") and len(parts) < 3:
        return "unknown-syntax"
    if kind in ("sweep", "sweep-lite") and len(parts) < 2:
        return "unknown-syntax"
    return "invalid-selection"


def run_tool(tool, ticker, template, ref=None, repo_name=None):
    # D2 (issue #65): a tool runs ONLY at its registry-pinned SHA.
    # No pull of the runner's branch tip, no fallback to tip: an
    # unreachable ref fails the tool loudly ("ref-unavailable") and
    # the job continues without it — unreviewed code never runs
    # with the keys in its environment. The repo comes from the
    # registry, not the tool id (financial-roberta's repo is
    # roberta-sentiment-runner; the old id-derived URL could never
    # clone it).
    repo = RUNNERS / tool
    # Issue #147: clear the previous run's results BEFORE any early
    # return. A ref failure (ref-unpinned / clone-failed /
    # ref-unavailable) used to return while the old results/ was
    # still in place, and _execute then archived those stale files
    # as the current run's (probe 003: byte-identical CSV/log/
    # summary under a ref-unavailable manifest). The clear is a
    # no-op when the repo/results do not exist yet.
    results = repo / "results"
    sh(f"rm -rf {results}", timeout=60)
    if not ref or not re.fullmatch(r"[0-9a-f]{40}", ref):
        return "ref-unpinned", ""
    url = f"https://github.com/{ORG}/{repo_name or tool + '-runner'}"
    if not repo.exists():
        if sh(f"git clone --depth 1 {url} {repo}",
               timeout=600).returncode != 0:
            return "clone-failed", ""
    # Fetch exactly the pinned commit (GitHub serves arbitrary SHAs
    # for public repos): shallow first, full fetch as fallback.
    if sh(f"git -C {repo} fetch --depth 1 origin {ref}",
          timeout=180).returncode != 0:
        if sh(f"git -C {repo} fetch origin {ref}",
              timeout=180).returncode != 0:
            return "ref-unavailable", ""
    if sh(f"git -C {repo} checkout {ref}",
          timeout=120).returncode != 0:
        return "ref-unavailable", ""
    # Issue #158: the venv must match the PINNED ref's requirements,
    # not whatever it contained when it was first created. Deps used
    # to install only inside `if not py.exists()`, so a promoted ref
    # that changed requirements.txt reused stale deps, and the
    # venv/pip return codes were unchecked — a failed install still
    # ran the tool against wrong/missing deps. The venv now records
    # the sha256 of the requirements it was built from; any change
    # recreates the venv and reinstalls (a full recreate, so a dep
    # REMOVED from requirements.txt disappears too), and a venv/pip
    # failure fails the tool loudly (venv-failed / deps-failed) with
    # the tool never run. A failed install leaves no marker, so the
    # next run retries. A venv built by the old code has no marker,
    # so it is rebuilt on its next run.
    venv = VENVS / tool
    py = venv / "bin" / "python"
    req = repo / "requirements.txt"
    req_sha = _sha256_file(req) if req.exists() else ""
    marker = venv / ".gator-requirements-sha"
    installed_sha = marker.read_text().strip() if marker.is_file() else ""
    if not py.exists() or installed_sha != req_sha:
        if venv.exists():
            sh(f"rm -rf {venv}", timeout=60)
        if sh(f"python3 -m venv {venv}",
              timeout=300).returncode != 0:
            return "venv-failed", "python3 -m venv failed"
        if not py.exists():
            # A zero rc that produced no interpreter is a failed
            # venv all the same — never run the tool against the
            # system python with the venv's PATH prefix missing.
            return "venv-failed", ("python3 -m venv returned 0 but "
                                   "no interpreter at " + str(py))
        if req.exists():
            r = sh(f"{venv}/bin/pip install -q -r {req}", timeout=1800)
            if r.returncode != 0:
                return "deps-failed", (r.stdout + r.stderr)[-4000:]
        marker.write_text(req_sha)
    cmd = template.replace("{ticker}", ticker).replace(
        "{date}", datetime.now(timezone.utc).date().isoformat())
    env = {k: v for k, v in os.environ.items()
           if k not in ENV_DENY_FOR_TOOLS}
    env.update({"PATH": f"{venv}/bin:" + os.environ["PATH"],
                "VIRTUAL_ENV": str(venv)})
    if tool == "news-disclosure" and ticker.upper().endswith(".CA"):
        hp = ensure_harvest(ticker.upper().split(".")[0])
        if hp is not None:
            env["EGX_HARVEST_FILE"] = str(hp)
    r = sh_bash(cmd, cwd=repo, env=env, timeout=3600)
    status = "ok" if r.returncode == 0 else f"exit-{r.returncode}"
    return status, (r.stdout + r.stderr)[-4000:]


# Issue #1158 F9-C follow-up: a push of a multi-GB archive run takes minutes,
# not seconds. 300 s killed pushes that the server then completed anyway (the
# 15:45:57Z failure: the commit landed about nine minutes after the client gave
# up). The first attempt gets a budget that covers a real push; the retries stay
# short so a genuinely stuck push cannot hold the worker for an hour.
GDELT_PUSH_TIMEOUT_SECONDS = 1800
GDELT_PUSH_RETRY_TIMEOUT_SECONDS = 600


def push_archive(arch, attempts=3, still_owned=None):
    """Push the archive clone with bounded fetch+rebase retry
    (issue #67, R5: a dropped merge push is a sweep with no digest
    and no ensemble, invisible until the watch). The local commit
    is a single fleet+merge commit, so a rebase replay is safe; a
    conflicting rebase aborts and the push fails loudly. Returns
    True on success.

    959dd F14: still_owned is an optional claim-check callable. It is re-evaluated after
    each successful rebase and before every retry push; a False result returns False with
    the rebased commit left local, so a superseded attempt cannot publish while a peer
    holds the job. The caller keeps its own check before the initial push."""
    for attempt in range(1, attempts + 1):
        if still_owned is not None and not still_owned():   # 959de ARCH-2/F-3982: also before the FIRST push
            print("push_archive: claim lost or unverifiable before the retry push; "
                  "the rebased commit stays local", flush=True)
            return False
        _push_timeout = (GDELT_PUSH_TIMEOUT_SECONDS if attempt == 1
                         else GDELT_PUSH_RETRY_TIMEOUT_SECONDS)
        # Issue #1158 F9-C follow-up: a TIMEOUT is a failed attempt, not an
        # escape. It used to raise out of here, skipping the retry and the
        # still_owned re-checks entirely.
        try:
            if sh(f"git -C {arch} push origin archive",
                  timeout=_push_timeout).returncode == 0:
                return True
        except subprocess.TimeoutExpired:
            print(f"push_archive: push timed out after {_push_timeout}s "
                  f"(attempt {attempt})", flush=True)
        if attempt == attempts:
            break
        print(f"push_archive: push failed (attempt {attempt}); "
              f"fetching and rebasing", flush=True)
        # Round 2: a TimeoutExpired from the retry fetch must not escape; the
        # caller still has its own remote confirmation to run.
        try:
            if sh(f"git -C {arch} fetch origin archive",
                  timeout=180).returncode != 0:
                return False
        except subprocess.TimeoutExpired:
            print("push_archive: retry fetch timed out", flush=True)
            return False
        if not _archive_is_own_worktree(arch):
            return False   # 959aq-13: never rebase a parent repository
        try:
            rebased = sh(f"git -C {arch} rebase refs/remotes/origin/archive",
                         timeout=180).returncode == 0
        except subprocess.TimeoutExpired:
            # 959v F6: sh() raises on timeout. The rebase may be half done
            # (detached HEAD, rebase state on disk): abort it best-effort and
            # report failure; _publish_clean_residue verifies the rest.
            rebased = False
        if not rebased:
            try:
                sh(f"git -C {arch} rebase --abort", timeout=60)
            except subprocess.TimeoutExpired:
                pass
            return False
        if still_owned is not None and not still_owned():
            print("push_archive: claim lost or unverifiable after the rebase; "
                  "the rebased commit stays local", flush=True)
            return False
    return False


def _archive_is_own_worktree(arch):
    """959aq-13: True only when `git -C arch` resolves to a worktree whose top level IS
    the archive-push directory. An ordinary directory inside someone else's checkout
    resolves to the PARENT repository, and the destructive recovery steps (rebase --abort,
    checkout, reset --hard, clean) would then run against it."""
    try:
        r = sh(f"git -C {shlex.quote(str(arch))} rev-parse --show-toplevel", timeout=60)
    except subprocess.TimeoutExpired:
        return False
    if r.returncode != 0:
        return False
    top = (r.stdout or "").strip()
    return bool(top) and os.path.realpath(top) == os.path.realpath(str(arch))


def _archive_head_attached(arch):
    """959v F6: True when HEAD is attached to the local archive branch."""
    r = sh(f"git -C {arch} symbolic-ref -q HEAD", timeout=60)
    return r.returncode == 0 and (r.stdout or "").strip() == "refs/heads/archive"


def _publish_push_unconfirmed(arch, manifest, run_rel=None, run_sha=None):
    """A failed push is UNCONFIRMED, not failed: decide it from the remote.

    Returns True when the candidate commit is reachable from the remote archive
    tip. The recovery is RECORDED, not normalised away: in the run manifest for
    the caller, and - because the manifest commit is already pushed by the time
    this runs, so an in-memory field would never reach the archive - in a
    push_timeout_recovered.json marker inside the run dir, committed and pushed
    separately. A push that keeps timing out is a capacity signal that has to be
    countable from the archive; the marker is a record, never the candidate, so
    its own push outcome is checked and reported rather than assumed."""
    if not _archive_candidate_on_remote(arch, sha=run_sha):
        return False
    stamp = now()
    if isinstance(manifest, dict):
        manifest["push_timeout_recovered"] = stamp
    if run_rel:
        try:
            marker = Path(arch) / run_rel / "push_timeout_recovered.json"
            marker.write_text(json.dumps({"at": stamp}))
            sh(f"git -C {arch} add -- {shlex.quote(str(marker))}", timeout=60)
            committed = sh(
                f"git -C {arch} commit -q -m "
                f"{shlex.quote('publish: push timeout recovered')}", timeout=120)
            state = "commit-failed"
            if committed.returncode == 0:
                # Round 5: the marker's own push is CHECKED, and its outcome
                # decides where HEAD ends. The marker is a record, never the
                # candidate: if it does not land, HEAD must go back to the run
                # commit, or the caller would verify (and name in the done
                # record) a local-only commit the remote never received.
                state = "pushed" if push_archive(arch) else "unpushed"
                if state == "unpushed" and isinstance(run_sha, str) and run_sha:
                    back = sh(f"git -C {arch} reset --hard "
                              f"{shlex.quote(run_sha)}", timeout=60)
                    if back.returncode != 0:
                        print("publish: the recovery marker did not land and HEAD "
                              "could not be returned to the run commit", flush=True)
            if isinstance(manifest, dict):
                manifest["push_timeout_recovered_marker"] = state
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"publish: could not record the push-timeout recovery: "
                  f"{type(exc).__name__}: {exc}", flush=True)
    print("publish: the push reported failure but the candidate is reachable "
          "from the remote archive tip; recording push_timeout_recovered and "
          "treating the publication as landed", flush=True)
    return True


# Round 2: the server can move the ref minutes after the client gives up (the
# 15:45:57Z case: about nine minutes), so confirmation is a bounded WINDOW, not
# a single read.
GDELT_PUSH_CONFIRM_WINDOW_SECONDS = 600
GDELT_PUSH_CONFIRM_INTERVAL_SECONDS = 30


def _archive_candidate_on_remote(arch, fetch_timeout=180, window=None,
                                 interval=None, sha=None):
    """True when the archive checkout's HEAD is REACHABLE from the remote tip.

    Issue #1158 F9-C follow-up, round 2: reachability, not tip equality - the
    remote tip can legitimately move past this commit (another worker publishes
    a run), and the publication still landed. The read is retried over a bounded
    confirmation window because the server may finish the pack and move the ref
    long after the client was killed. A failed fetch, an unreadable remote or a
    timeout is NOT proof either way, so the loop retries and finally returns
    False, leaving the caller's unconfirmed-publication recovery in charge.

    Round 5: `sha` names the commit to confirm. HEAD is no longer the candidate
    by the time the recovery runs (the recovery marker is a commit on top of it,
    and a marker push that fails leaves HEAD where it was), so the caller passes
    the run commit it resolved before the recovery instead of re-reading HEAD."""
    window = GDELT_PUSH_CONFIRM_WINDOW_SECONDS if window is None else window
    interval = GDELT_PUSH_CONFIRM_INTERVAL_SECONDS if interval is None else interval
    deadline = time.time() + window
    while True:
        landed = False
        try:
            if isinstance(sha, str) and sha:
                local = sha
            else:
                rev = sh(f"git -C {arch} rev-parse HEAD", timeout=30)
                local = (rev.stdout or "").strip() if rev.returncode == 0 else ""
            if not local:
                return False
            try:
                sh(f"git -C {arch} fetch origin archive", timeout=fetch_timeout)
            except subprocess.TimeoutExpired:
                pass                      # the next round retries the read
            anc = sh(f"git -C {arch} merge-base --is-ancestor {local} "
                     "refs/remotes/origin/archive", timeout=60)
            landed = anc.returncode == 0
        except subprocess.TimeoutExpired:
            landed = False
        if landed:
            return True
        if time.time() >= deadline:
            return False
        time.sleep(interval)


def _archive_tree_has(arch, sha, expected):
    """Verify the tree at ``sha`` in the archive checkout holds every
    (relpath, local_path) pair at the exact content: the blob SHA
    recorded in the tree must equal ``git hash-object`` of the local
    file. A changed HEAD alone proves nothing (issue #257) — this
    proves the run's bytes are in the commit. Returns True only
    when every expected file matches."""
    for rel, local in expected:
        tree = sh(f"git -C {arch} ls-tree {sha} -- {rel}",
                  timeout=60)
        if tree.returncode != 0:
            print(f"publish: verify: ls-tree failed for {rel}",
                  flush=True)
            return False
        parts = tree.stdout.split()
        if len(parts) < 3:
            print(f"publish: verify: {rel} absent from tree "
                  f"{sha[:12]}", flush=True)
            return False
        blob = parts[2]
        hashed = sh(f"git -C {arch} hash-object {local}",
                    timeout=60)
        if hashed.returncode != 0:
            print(f"publish: verify: hash-object failed for "
                  f"{local}", flush=True)
            return False
        if hashed.stdout.strip() != blob:
            print(f"publish: verify: {rel} blob mismatch "
                  f"(tree {blob[:12]} != local "
                  f"{hashed.stdout.strip()[:12]})", flush=True)
            return False
    return True


def _publish_harvest_attachments(results_dir, arch):
    """Issue #279: copy harvested attachment PDFs next to the stable
    harvest pointer (harvest/<CODE>.json) so an item's pointer
    "attachments/<NewsID>.pdf" resolves inside the archive. The same
    files also ride the wholesale results copy into worker-runs/; this
    copy is what makes the pointer usable from harvest/<CODE>.json.
    Only safe .pdf filenames are copied; anything else is skipped,
    never renamed. Returns the number of files copied (0 when the
    harvester stored none — older harvests have no attachments dir).
    """
    src = Path(results_dir) / "egx-harvest" / "results" / "attachments"
    if not src.is_dir():
        return 0
    dest = Path(arch) / "harvest" / "attachments"
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted(src.iterdir()):
        if not f.is_file() or f.suffix.lower() != ".pdf":
            continue
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", f.name):
            continue
        (dest / f.name).write_bytes(f.read_bytes())
        n += 1
    return n


def _publish_clean_residue(arch):
    """959p F10: put the persistent archive-push checkout back to its HEAD
    (unstage, drop tracked edits, remove untracked files) after a failed
    publish, so a later job's `git add -A` cannot stage this job's partial
    run. A local commit that already exists stays (HEAD keeps it). Returns
    True when the checkout is clean afterwards."""
    if not Path(arch).exists():
        return True
    if not _archive_is_own_worktree(arch):
        print(f"publish: {arch} is not its own git worktree; refusing destructive "
              f"cleanup", flush=True)
        return False
    # 959q F7: a push whose reply was lost may have landed. Observe the
    # remote afresh, keep an unconfirmed local commit on its own ref, and
    # only then move the branch off it.
    target = "HEAD"
    fetch_ok = True
    attached_ok = True
    keep_head = False
    try:
        # 959v F6: an interrupted rebase (push_archive timed out mid-rebase)
        # is recovered first; abort is a harmless failure when none is
        # running. A HEAD still detached afterwards keeps its commit on a
        # ref, then the checkout returns to the local archive branch.
        sh(f"git -C {arch} rebase --abort", timeout=60)
        # 959az2 F8: a checkout on ANOTHER named branch is not a detached HEAD: the forced checkout and
        # reset below would discard its unstaged edits. Only detached HEAD (or the archive branch) proceeds.
        _sr = sh(f"git -C {arch} symbolic-ref -q HEAD", timeout=60)
        _cur = (_sr.stdout or "").strip() if _sr.returncode == 0 else ""
        if _cur and _cur != "refs/heads/archive":
            print(f"publish: {arch} is on {_cur}, not the archive branch; refusing destructive "
                  f"cleanup", flush=True)
            return False
        if not _archive_head_attached(arch):
            det = sh(f"git -C {arch} rev-parse HEAD", timeout=60)
            dsha = (det.stdout or "").strip() if det.returncode == 0 else ""
            # 959w F4: the checkout only runs once the detached commit is
            # resolved AND preserved on its own ref (same rule as 959t F5).
            # Otherwise HEAD stays on the unconfirmed commit, nothing is
            # reset onto another commit, and cleanup reports failure.
            if dsha and sh(f"git -C {arch} update-ref refs/unconfirmed/{dsha} {dsha}",
                           timeout=60).returncode == 0:
                sh(f"git -C {arch} checkout -q -f archive", timeout=120)
                attached_ok = _archive_head_attached(arch)
            else:
                attached_ok = False
                keep_head = True
        head = sh(f"git -C {arch} rev-parse HEAD", timeout=60)
        sha = (head.stdout or "").strip() if head.returncode == 0 else ""
        if sha:     # 959w F4: an empty sha names no commit to preserve
            # 959r F9: a failed or timed-out fetch means the remote could not
            # be observed. The local commit is then preserved on its own ref
            # (never dropped) and cleanup reports failure, which blocks the
            # next publication until a retry succeeds.
            fetch_ok = sh(
                f"git -C {arch} fetch origin +refs/heads/archive:refs/remotes/origin/archive",
                timeout=180).returncode == 0
            has_remote = fetch_ok and sh(
                f"git -C {arch} rev-parse -q --verify refs/remotes/origin/archive",
                timeout=60).returncode == 0
            landed = has_remote and sh(
                f"git -C {arch} merge-base --is-ancestor {sha} refs/remotes/origin/archive",
                timeout=60).returncode == 0
            if not fetch_ok:
                sh(f"git -C {arch} update-ref refs/unconfirmed/{sha} {sha}",
                   timeout=60)
            elif has_remote and not landed:
                if sh(f"git -C {arch} update-ref refs/unconfirmed/{sha} {sha}",
                      timeout=60).returncode == 0:
                    target = "refs/remotes/origin/archive"
                else:
                    # 959t F5: the unconfirmed commit could not be
                    # preserved; never reset onto it as if cleanup worked.
                    fetch_ok = False
    except subprocess.TimeoutExpired:
        fetch_ok = False
    if keep_head:
        target = "HEAD"     # 959w F4: never reset off an unpreserved commit
    try:
        ok = sh(f"git -C {arch} reset -q --hard {target}", timeout=120).returncode == 0
        ok = sh(f"git -C {arch} clean -fdq", timeout=120).returncode == 0 and ok
    except subprocess.TimeoutExpired:
        ok = False
    try:
        attached_ok = attached_ok and _archive_head_attached(arch)
    except subprocess.TimeoutExpired:
        attached_ok = False
    ok = ok and fetch_ok and attached_ok
    if not ok:
        print("publish: residue cleanup failed", flush=True)
    return ok


_STD_URLOPEN = urlopen   # 959y F12: the real urlopen; tests replace the module name


def _gdelt_url_name(url):
    """959ax ax-9: the file name a URL identifies, from its parsed PATH (the filter's url_name rule);
    None when the URL cannot be parsed."""
    try:
        return urlsplit(url).path.rsplit("/", 1)[-1]
    except ValueError:
        return None


class _ApprovedRedirects(HTTPRedirectHandler):
    """959y F12: follow a redirect only to HTTPS on the approved host. 959ax ax-9: and only to the
    SAME file name as the requested URL on every hop (as the filter's handler does), so a master
    listing cannot be replaced by another listing on the same host."""
    def __init__(self, host):
        self.host = host

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlsplit(newurl)
        if p.scheme != "https" or p.netloc != self.host:
            raise HTTPError(req.full_url, code, "redirect to a disallowed URL refused",
                            headers, fp)
        _nn = _gdelt_url_name(newurl)
        if _nn != _gdelt_url_name(req.full_url):
            raise HTTPError(req.full_url, code, "redirect to a different file refused",
                            headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _urlopen_approved(req, host, timeout):
    """urlopen that validates every redirect hop against `host`. When the
    module-level urlopen name has been replaced (tests, the call seam), that
    function is called as before and the final URL it reports is checked."""
    if urlopen is _STD_URLOPEN:
        return build_opener(_ApprovedRedirects(host)).open(req, timeout=timeout)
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
            _fn = _gdelt_url_name(fu)
            if _fn != _gdelt_url_name(req.full_url):   # 959ax ax-9: same file name only
                r.close()
                raise HTTPError(req.full_url, 0, "redirected to a different file", None, None)
    return r



def _archive_url():
    """959y F11: the URL the archive checkout is cloned from: GATOR_BUS_URL,
    else the bus checkout's origin remote (the same fallback
    _ensure_pub_clone uses; BUS was cloned from that URL). "" when neither
    exists. The URL is never logged."""
    url = os.environ.get("GATOR_BUS_URL")
    if url:
        return url
    try:
        r = git_bus("remote get-url origin", timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _archive_clone_cmd(url, arch):
    """959ap-6: the archive clone as ONE shell command whose origin and destination
    are each a single git argument (a local mirror path may contain spaces)."""
    return ("git clone --branch archive --single-branch "
            f"{shlex.quote(str(url))} {shlex.quote(str(arch))}")


def _archive_clone_staged(url, arch):
    """959av av-10: clone the archive into a sibling STAGING directory, verify it, and only then
    rename it to `arch`. A hard stop during the clone (kill, power loss) can leave a partial
    directory, but it is the staging one: it is removed before every attempt and never seen by the
    "does archive-push exist" checks, so the real path is either absent or a verified clone.
    Verified = its own worktree, HEAD attached to `archive`, and HEAD resolves to a commit.
    An existing `arch` is never touched here. True when `arch` exists afterwards."""
    stage = arch.parent / (arch.name + ".staging")
    shutil.rmtree(stage, ignore_errors=True)
    try:
        if sh(_archive_clone_cmd(url, stage), timeout=900).returncode != 0:
            return False
        q = shlex.quote(str(stage))
        if not (_archive_is_own_worktree(stage) and _archive_head_attached(stage)
                and sh(f"git -C {q} rev-parse --verify -q HEAD^{{commit}}", timeout=60).returncode == 0):
            return False
        if arch.exists():
            return True      # another process published first: keep it, drop ours (finally)
        os.rename(str(stage), str(arch))
        return True
    except (subprocess.TimeoutExpired, OSError):
        return False
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _gdelt_ensure_archive_checkout():
    """959ao-11: True when the persistent archive-push checkout exists, cloning it from
    the configured archive origin when it is missing. False when there is no origin or the
    clone or its verification fails. 959av av-10: the clone goes to a staging path and is
    renamed into place only after it verifies, so archive-push is never a partial clone;
    a hard stop can only leave the staging directory, which every attempt removes first."""
    arch = ROOT / "archive-push"
    if arch.exists():
        return True
    url = _archive_url()
    if not url:
        return False
    return _archive_clone_staged(url, arch) and arch.exists()


def publish(job, results_dir, manifest):
    """959p F10: every failure path (False return or exception) leaves no
    uncommitted run directory in the archive checkout.
    959bc A2: nothing is pushed for a job whose claim a peer has reclaimed."""
    # Issue #1158 F9-C part 1: a mid-run snapshot always publishes as
    # "checkpoint", never as the run's own status (see _gdelt_checkpoint_guard).
    manifest = _gdelt_checkpoint_guard(manifest)
    arch = ROOT / "archive-push"
    if not _claim_still_owned(job["id"]):
        print(f"publish: claim-lost for {job['id']} (a peer reclaimed the claim); "
              "nothing published", flush=True)
        return None
    if not _claim_still_owned_remote(job["id"]):
        # 959cc F7/F9: admission validated the LOCAL claim; the remote queue is the
        # authority a superseding peer writes, so validate the admitted attempt
        # against a fresh fetch before anything is published.
        print(f"publish: remote claim check failed for {job['id']} (superseded on "
              "origin/queue or unverifiable); nothing published", flush=True)
        return None
    try:
        res = _publish_run(job, results_dir, manifest)
    except BaseException:
        _publish_clean_residue(arch)
        raise
    if not res:
        _publish_clean_residue(arch)
    return res


def _archive_reaches(arch, rev, remote_sha):
    """True when `rev` is reachable from `remote_sha` in the archive checkout.

    Round 5: the remote tip is not always our commit even when the publication
    landed - another worker can publish on top of it, and this run's own
    recovery marker lands as a commit on top of the run. Reachability is the
    property that means "this run is on the archive"; tip equality is not.
    """
    try:
        if sh(f"git -C {arch} cat-file -e {shlex.quote(remote_sha)}^{{commit}}",
              timeout=30).returncode != 0:
            sh(f"git -C {arch} fetch origin archive", timeout=180)
        r = sh(f"git -C {arch} merge-base --is-ancestor {shlex.quote(rev)} "
               f"{shlex.quote(remote_sha)}", timeout=60)
    except subprocess.TimeoutExpired:
        return False
    return r.returncode == 0


def _publish_run(job, results_dir, manifest):
    arch = ROOT / "archive-push"
    if not arch.exists():
        url = _archive_url()
        if not url:
            # 959y F11: no URL and no checkout: a failed publication (the
            # caller's unconfirmed-publication recovery keeps the intent
            # retryable), never a KeyError.
            print("publish: no archive URL (GATOR_BUS_URL unset and BUS has "
                  "no origin remote)", flush=True)
            return False
        # Issue #257: sh() never raises — an unchecked clone failure
        # used to fall through and commit against whatever was on
        # disk. Every copy/add/commit step below is enforced the
        # same way; any failure is a publish failure, loud on the bus.
        if not _archive_clone_staged(url, arch):     # 959av av-10: staged, verified, then renamed
            print("publish: archive clone failed", flush=True)
            return False
        # The bus clone gets its identity in sync_bus; this clone needs
        # its own — without it every commit fails silently (found by
        # the w2 self-test, 2026-11-14: claimed, ran, never published).
        sh(f"git -C {arch} config user.email worker@borsagator.local",
           timeout=30)
        sh(f"git -C {arch} config user.name borsagator-worker", timeout=30)
    else:
        # 959r F9: an interrupted earlier cleanup is retried first, and the
        # checkout must verifiably sit on the fresh remote branch before
        # anything is staged; otherwise publication is blocked.
        try:
            if not _publish_clean_residue(arch):
                print("publish: residue cleanup unconfirmed", flush=True)
                return False
            if sh(f"git -C {arch} pull --ff-only", timeout=180).returncode != 0:
                print("publish: archive pull failed", flush=True)
                return False
            # 959t F5: HEAD must EQUAL the refreshed archive tip; a
            # checkout merely ahead of it would carry an unconfirmed commit.
            _h = sh(f"git -C {arch} rev-parse HEAD", timeout=60)
            _t = sh(f"git -C {arch} rev-parse refs/remotes/origin/archive",
                    timeout=60)
            if (_h.returncode != 0 or _t.returncode != 0
                    or (_h.stdout or "").strip() != (_t.stdout or "").strip()):
                print("publish: checkout not based on remote archive", flush=True)
                return False
            # 959v F6: and attached to the local archive branch before any
            # run is staged.
            if not _archive_head_attached(arch):
                print("publish: checkout HEAD not attached to archive", flush=True)
                return False
        except subprocess.TimeoutExpired:
            print("publish: archive refresh timed out", flush=True)
            return False
    # Identity is needed for the commit below however this checkout
    # was created. publish() set it only on its own clone, so a
    # checkout made by anything else (a harness clone, a fresh worker
    # image, a manual clone) committed nothing — and because sh()
    # never raises, publish still returned the old HEAD as if it had
    # published. Ensure it here, every run; git config is idempotent.
    sh(f"git -C {arch} config user.email worker@borsagator.local",
       timeout=30)
    sh(f"git -C {arch} config user.name borsagator-worker", timeout=30)
    # INS-R3-01: the slug reaches shell strings below — reduce it to
    # a safe alphabet so a crafted job string cannot inject commands
    # ($(…), backticks, ;) into the publish step, which runs even
    # for jobs that failed parsing. Issue #381: job_text() — a None
    # (or non-string) job used to crash here (.lower()) after the
    # #371 branch had already decided to publish the failure.
    slug = re.sub(r"[^a-z0-9]+", "-", job_text(job).lower()).strip("-")[:60]
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d/%H%M%S")
    dest = arch / "worker-runs" / f"{ts}__{slug}__{job['id']}"
    # Issue #257: copy failures used to ride on silently (sh() never
    # raises) and the commit then archived a partial run.
    # 959p F10: the run is BUILT in a staging directory outside the archive
    # checkout and moved into worker-runs/ only after the copy, the exclusion
    # steps and the manifest write succeeded; a failure leaves nothing in the
    # checkout.
    import tempfile
    stage = Path(tempfile.mkdtemp(prefix="publish-stage-",
                                  dir=str(Path(results_dir).parent)))
    try:
        # 959v F3: gdelt-out/ is excluded from the staging copy itself (it
        # was copied in full and stripped afterwards); the local copy under
        # results_dir stays intact and the canonical parts ride in gdelt/.
        # 959w F5: the batched `-exec ... +` form makes find exit non-zero
        # when ANY cp invocation fails; with `\\;` a failed cp was lost and
        # a partial stage went on to be committed.
        if sh(f"find {results_dir} -mindepth 1 -maxdepth 1 "
              f"! -name gdelt-out ! -name '.gdelt-restore-*' "
              f"-exec cp -r -t {stage} {{}} +",
              timeout=300).returncode != 0:
            print(f"publish: fleet copy to {dest} failed", flush=True)
            return False
        # Issue #67: the merge stages under results_dir/_merge_out — it
        # is not a fleet result and must not ride into worker-runs/.
        # 959q F9: gdelt-out/ (the filter --out) duplicates the gdelt/ copies;
        # strip it from the published copy only, never from results_dir.
        if sh(f"rm -rf {stage}/gdelt-out", timeout=60).returncode != 0:
            print("publish: gdelt-out strip failed", flush=True)
            return False
        if sh(f"rm -rf {stage}/_merge_out", timeout=60).returncode != 0:
            print("publish: _merge_out strip failed", flush=True)
            return False
        # 959m F5: an abandoned gdelt restore stage (rollback evidence, kept
        # locally under the workdir) is not a fleet result; strip it from the
        # published copy only, never from results_dir.
        if _strip_restore_stages(stage) != 0:
            print("publish: gdelt restore-stage strip failed", flush=True)
            return False
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=1))
        # 959s F4: ts is a 1-second wall clock; a same-second republication
        # would make `mv stage dest` nest the stage inside the old dest and
        # leave the old manifest in place. Refuse instead.
        if dest.exists():
            print(f"publish: {dest} already exists; refusing to publish over it",
                  flush=True)
            return False
        if sh(f"mkdir -p {dest.parent} && mv {stage} {dest}",
              timeout=300).returncode != 0:
            print(f"publish: moving the staged run to {dest} failed", flush=True)
            return False
    finally:
        sh(f"rm -rf {stage}", timeout=60)
    # Issue #67: a merged sweep rides the SAME commit as its fleet
    # (one commit, one push): copy the merge's sweeps/ tree to the
    # archive root alongside worker-runs/.
    merge_out = Path(results_dir) / "_merge_out"
    if merge_out.is_dir():
        if sh(f"cp -r {merge_out}/. {arch}/",
              timeout=300).returncode != 0:
            print("publish: merge_out copy failed", flush=True)
            return False
    # maybe_compile fail-closed handoff: an unvalidated model that
    # could neither be quarantined nor removed locally (read-only
    # tree) must NOT publish; the hook recorded the path to drop
    # plus cleanup_failed evidence in the run manifest. The
    # compiler's own #161 ".quarantined" artifact is a local
    # inspection file — the Actions wiring archives only
    # report-model.json / compile_error.txt — so it is excluded here
    # too: unvalidated model bytes never ride the archive under a
    # renamed file. Independently of the handoff, EVERY non-compiled
    # outcome (refused/error) with a valid sweep_dir drops that
    # sweep's exact report-model.json — the wholesale copy never
    # deletes, so a previous commit's model at the same path would
    # otherwise survive a refusal (false green) — and a compiled
    # outcome drops a previous commit's stale compile_error.txt.
    # Removal is direct pathlib, never a shell string;
    # the only removable paths are the recorded sweep's
    # report-model.json (when the hook recorded suppress_model) and
    # its .quarantined sibling; and a removal that cannot be verified
    # REFUSES the publish (truthful False, fleet held for the cycle
    # report) rather than letting an unchecked model ride a green
    # commit.
    compile_block = manifest.get("compile") \
        if isinstance(manifest, dict) else None
    if not isinstance(compile_block, dict):
        compile_block = {}
    sweep_rel = compile_block.get("sweep_dir")
    suppress = compile_block.get("suppress_model")
    status = compile_block.get("status")
    valid_sweep = isinstance(sweep_rel, str) and sweep_rel \
        and not sweep_rel.startswith("/") \
        and all(part not in ("", ".", "..")
                for part in sweep_rel.split("/"))
    if suppress is not None and not valid_sweep:
        print(f"publish: refusing: suppress_model {suppress!r} "
              f"recorded without a valid sweep_dir", flush=True)
        return False
    if suppress is not None and status == "compiled":
        # contradictory evidence: a compiled outcome never records
        # suppress_model — refusing beats guessing which to trust.
        print(f"publish: refusing: status 'compiled' with "
              f"suppress_model {suppress!r} recorded", flush=True)
        return False
    drop = []
    if valid_sweep:
        drop.append(f"{sweep_rel}/report-model.json.quarantined")
        if status == "compiled":
            # the compiler clears the LOCAL stale marker on success
            # (#161 _clear_error_marker); the archive side is ours:
            # a previous commit's refusal marker at this path must
            # not sit next to the new model.
            drop.append(f"{sweep_rel}/compile_error.txt")
        elif status in ("refused", "error"):
            # cp never deletes: without this drop, a PREVIOUS
            # commit's report-model.json at the same sweep path
            # survives the wholesale _merge_out copy and the tree
            # keeps a model the compiler refused or never produced
            # — a false green. Every non-compiled outcome drops the
            # exact model path, not only cleanup-failure handoffs.
            drop.append(f"{sweep_rel}/report-model.json")
    if suppress is not None:
        if suppress != f"{sweep_rel}/report-model.json":
            print(f"publish: refusing: suppress_model {suppress!r} "
                  f"is not the recorded sweep's report-model.json",
                  flush=True)
            return False
        if suppress not in drop:
            drop.append(suppress)
    # Issue #69: maybe_render fail-closed handoff, mirroring the
    # compile one above. The wholesale _merge_out copy never
    # deletes, so a previous commit's report twins at the same
    # sweep path would otherwise survive a render refusal (a false
    # green: a report beside a refused model). Every non-rendered
    # outcome drops the exact twins; a rendered outcome drops a
    # previous commit's stale render_error.txt. A suppress_render
    # list (twins the hook could not remove locally) must name
    # exactly this sweep's twins, and a rendered outcome never
    # records one — contradictory evidence refuses the publish.
    render_block = manifest.get("render") \
        if isinstance(manifest, dict) else None
    if not isinstance(render_block, dict):
        render_block = {}
    render_rel = render_block.get("sweep_dir")
    render_status = render_block.get("status")
    suppress_render = render_block.get("suppress_render")
    render_valid = isinstance(render_rel, str) and render_rel \
        and not render_rel.startswith("/") \
        and all(part not in ("", ".", "..")
                for part in render_rel.split("/"))
    if suppress_render is not None and not render_valid:
        print(f"publish: refusing: suppress_render {suppress_render!r} "
              f"recorded without a valid sweep_dir", flush=True)
        return False
    if suppress_render is not None and render_status == "rendered":
        print(f"publish: refusing: status 'rendered' with "
              f"suppress_render {suppress_render!r} recorded",
              flush=True)
        return False
    if render_valid:
        if render_status == "rendered":
            drop.append(f"{render_rel}/render_error.txt")
        elif render_status in ("refused", "error", "skipped"):
            drop.append(f"{render_rel}/report.html")
            drop.append(f"{render_rel}/report.md")
    if suppress_render is not None:
        if not isinstance(suppress_render, list) or sorted(
                suppress_render) != sorted(
                [f"{render_rel}/report.html",
                 f"{render_rel}/report.md"]):
            print(f"publish: refusing: suppress_render "
                  f"{suppress_render!r} is not the recorded sweep's "
                  f"report twins", flush=True)
            return False
        for rel in suppress_render:
            if rel not in drop:
                drop.append(rel)
    arch_resolved = arch.resolve()
    for rel in drop:
        target = arch / rel
        try:
            if arch_resolved not in target.resolve().parents:
                print(f"publish: refusing: {rel} escapes the "
                      f"archive checkout", flush=True)
                return False
            if target.is_symlink() or target.is_file():
                target.unlink()
            if target.exists():
                print(f"publish: refusing: could not remove {rel} "
                      f"from the archive checkout", flush=True)
                return False
        except OSError as exc:
            print(f"publish: refusing: cannot exclude {rel}: "
                  f"{exc}", flush=True)
            return False
    # Issue #91: keep a stable pointer to the newest harvest per EGX
    # code at harvest/<CODE>.json on this branch. GitHub Actions
    # runs have no local harvest, so fetch_feed.py fetches the
    # pointer from the public repo; worker-runs/ keeps the full
    # timestamped history. Sources: a successful harvest-egx job's
    # own output, or the harvest-pointer/ stash _execute leaves
    # when a news run used the local harvest cache.
    ptr_src = []
    # Issue #348: tokenize on whitespace exactly like the #346 F9
    # fix did for top30-enumerate (and like run_harvest's own
    # .split()), so a leading-space harvest job refreshes the
    # pointer instead of silently skipping it. Issue #381: job_text()
    # — the unguarded .split() here used to crash on a non-string
    # job (the `(job["job"] or "")` guard only covers None/empty).
    if job_text(job).split()[:1] == ["harvest-egx"]:
        parts = job_text(job).split()
        code = parts[1].upper().replace(".CA", "") if len(parts) > 1 else ""
        cand = results_dir / "egx-harvest" / "results" / "disclosures.json"
        if manifest.get("tools", {}).get("egx-harvest") == "ok" \
                and TICKER_RE.match(code) and cand.exists():
            ptr_src.append((code, cand))
    stash = results_dir / "harvest-pointer"
    if stash.is_dir():
        for f in sorted(stash.glob("*.json")):
            ptr_src.append((f.stem.upper(), f))
        copied = dest / "harvest-pointer"
        if copied.exists():
            sh(f"rm -rf {copied}", timeout=60)  # plumbing, not a result
    if ptr_src:
        hdir = arch / "harvest"
        hdir.mkdir(parents=True, exist_ok=True)
        for code, src in ptr_src:
            (hdir / f"{code}.json").write_bytes(src.read_bytes())
        # Issue #279: attachments captured by this harvest ride next
        # to the pointer so item["attachments"] paths resolve. A
        # harvest with no attachments dir copies nothing (0).
        n_att = _publish_harvest_attachments(results_dir, arch)
        print(f"publish: harvest attachments copied: {n_att}",
              flush=True)
    # Commit message via a file: job text never enters a shell string.
    msg_file = arch / ".commit-msg"
    msg_file.write_text(f"worker run {job['id']}: {job['job']}\n")
    # Issue #257: add and commit are enforced separately (sh() never
    # raises). A commit failure is a publish failure — except the
    # legitimate already-published retry: "nothing to commit" with a
    # clean tree means this exact run is already committed, and the
    # verification below must prove its bytes in the remote tree
    # rather than accepting an arbitrary unchanged HEAD.
    already_published = False
    if sh(f"git -C {arch} add -A", timeout=120).returncode != 0:
        print("publish: git add failed", flush=True)
        msg_file.unlink(missing_ok=True)
        return False
    if sh(f"git -C {arch} commit -F {msg_file}",
          timeout=120).returncode != 0:
        st = sh(f"git -C {arch} status --porcelain", timeout=60)
        if st.returncode != 0 or st.stdout.strip():
            print("publish: git commit failed (tree not clean)",
                  flush=True)
            msg_file.unlink(missing_ok=True)
            return False
        print("publish: nothing to commit — verifying the run is "
              "already published", flush=True)
        already_published = True
    msg_file.unlink(missing_ok=True)
    # Issue #149: success returns the archive commit SHA (the done
    # record's target); failure returns False. Callers use truthiness.
    # 959cc F7/F9: fence the archive push. The commit exists locally now and the
    # entry-time check alone is insufficient (a peer can reclaim the job while this
    # worker runs): re-validate the admitted attempt against a fresh fetch of
    # origin/queue so a superseded attempt cannot commit to the shared archive.
    if not _claim_still_owned_remote(job["id"]):
        print(f"publish: remote claim check failed for {job['id']} before the archive "
              "push (superseded or unverifiable); the commit stays local", flush=True)
        return False
    pushed = push_archive(arch, still_owned=lambda: _claim_still_owned_remote(job["id"]))   # 959dd F14
    if not pushed:
        # Issue #1158 F9-C follow-up: a failed push is UNCONFIRMED, not failed.
        # git push can be killed by its own timeout while the server finishes
        # the pack and moves the ref, so ask the remote once whether this
        # commit is there before reporting a publication failure (that is what
        # happened at 15:45:57Z: a "publish failed" marker for a commit that
        # was on origin/archive minutes later).
        # Only a push that was ATTEMPTED can be unconfirmed. A claim-lost False
        # means nothing was pushed, so there is nothing to confirm and the
        # publication must fail here rather than adopt someone else's commit.
        if not _claim_still_owned_remote(job["id"]):
            print(f"publish: push failed for {job['id']} and the claim is no "
                  "longer ours; nothing to confirm", flush=True)
            return False
        # Round 5: resolve the candidate BEFORE the recovery. The recovery can
        # add a marker commit on top of it, and a marker push that fails leaves
        # HEAD wherever the attempt left it, so HEAD is not the candidate once
        # the recovery has run.
        candidate = sh(f"git -C {arch} rev-parse HEAD",
                       timeout=30).stdout.strip()
        if not candidate:
            print("publish: could not resolve candidate SHA", flush=True)
            return False
        if not _publish_push_unconfirmed(
                arch, manifest, run_rel=str(dest.relative_to(arch)),
                run_sha=candidate):
            return False
        rev = candidate
    else:
        # Issue #257: resolve the candidate SHA AFTER the push (a rebase
        # retry replays the commit under a new SHA), confirm it reached
        # the remote archive branch, and verify the expected run/sweep
        # files AND hashes in that commit's tree. An unresolved SHA, a
        # remote tip that does not reach the candidate, or any tree
        # mismatch is a publish failure — a commit failure + up-to-date
        # push can never again file a done record naming a commit without
        # the run.
        rev = sh(f"git -C {arch} rev-parse HEAD",
                 timeout=30).stdout.strip()
    if not rev:
        print("publish: could not resolve candidate SHA", flush=True)
        return False
    remote = sh(f"git -C {arch} ls-remote origin archive",
                timeout=60)
    if remote.returncode != 0:
        print("publish: ls-remote failed", flush=True)
        return False
    remote_sha = remote.stdout.split()[0] if remote.stdout.split() \
        else ""
    if not remote_sha:
        print("publish: remote archive has no HEAD", flush=True)
        return False
    # Round 5: reachability, not tip equality. The remote tip is not always
    # this run's commit even when the publication landed: another worker can
    # publish on top, and this run's own recovery marker lands as a commit on
    # top of the run.
    if remote_sha != rev and not _archive_reaches(arch, rev, remote_sha):
        print(f"publish: remote archive HEAD {remote_sha[:12]} does not reach "
              f"candidate {rev[:12]}", flush=True)
        return False
    expected = [(f"{dest.relative_to(arch)}/manifest.json",
                 dest / "manifest.json")]
    if isinstance(manifest, dict):
        render_block = manifest.get("render") or {}
        render_rel = render_block.get("sweep_dir") \
            if isinstance(render_block, dict) else None
        if isinstance(render_block, dict) \
                and render_block.get("status") == "rendered" \
                and isinstance(render_rel, str) and render_rel:
            for f in render_block.get("files") or []:
                if not isinstance(f, dict) or "path" not in f:
                    continue
                expected.append((
                    f"{render_rel}/{f['path']}",
                    Path(results_dir) / "_merge_out" / render_rel
                    / f["path"]))
            expected.append((
                f"{render_rel}/manifest.json",
                Path(results_dir) / "_merge_out" / render_rel
                / "manifest.json"))
    if not _archive_tree_has(arch, rev, expected):
        print("publish: remote tree verification failed", flush=True)
        return False
    if already_published:
        print(f"publish: already-published retry verified at "
              f"{rev[:12]}", flush=True)
    return rev


def run_harvest(job, workdir):
    """Issue #47: EGX disclosure harvest — a borsagator-side script
    (kept current by self_update's main checkout) driven in its own
    playwright venv, with a persistent Chromium profile on the box."""
    # Issue #381: job_text() — only reached after the harvest-egx
    # dispatch matched a string, but never trust a bare .split()
    # on untrusted queue input twice.
    parts = job_text(job).split()
    code = parts[1] if len(parts) > 1 else ""
    if not TICKER_RE.match(code.replace(".CA", "")):
        return {"egx-harvest": "bad-code"}
    py, _venv_ready = _ensure_egx_playwright_venv()
    script = CODE / "worker" / "egx_harvest.py"
    run_dir = workdir / "egx-harvest"
    run_dir.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ENV_DENY_FOR_TOOLS}
    cmd = f"{py} {script} {code}"
    if Path("/usr/bin/xvfb-run").exists():
        cmd = f"xvfb-run -a -s '-screen 0 1366x768x24' {cmd}"
    r = sh(cmd, cwd=run_dir, env=env, timeout=3600)
    (workdir / "egx-harvest.log").write_text((r.stdout + r.stderr)[-4000:])
    return {"egx-harvest": "ok" if r.returncode == 0
            else f"exit-{r.returncode}"}


# --- Issue #328: worker entry point for the live top-30 enumeration ---
# The #283 stage-2 tooling (scripts/top30_enumerate.py) is merged and
# probe/fixture-validated only. The live run — filter-semantics
# validation + fixed-window enumeration + corpus capture — needs the
# worker and its TSPD-trusted browser profile (this VM cannot reach
# EGX). Before this issue there was no worker route to run it:
# parse_job returns [] for any other job string, so a queued
# `top30-enumerate ...` job ran an empty plan and published an empty
# run as done. The entry point below dispatches in _execute_body
# before parse_job (the harvest-egx pattern) and runs the enumerator
# CLI in the same playwright venv the harvest uses.
#
# Scope: the entry point only. Issue #346 F2 wired the
# enumerator's live fetcher through the TSPD-trusted browser
# session (--transport profile; scripts/top30_enumerate.py
# ProfileFetcher). What is still unverified live: the profile
# session has never completed a real enumeration against EGX —
# no profile-backed live run has been observed, and the §2
# filter-semantics validation protocol (docs/top30-enumeration.md
# §2) has not run. A live run whose requests meet challenge shells therefore
# records source_challenge named failures per listing and an honest
# enumeration_closed=False — the entry point never converts that
# into a success. The browser-fetcher upgrade + §2 validation are
# follow-up work, not claimed here. Corpus capture
# (capture_document) is likewise a later stage: the enumerator's
# live mode enumerates; the ledger it writes carries per-document
# corpus states (not_captured until capture runs) and this entry
# point archives exactly that ledger — it never presents
# collection-only output as a ready corpus or a complete/pass
# verdict.
TOP30_WINDOW_START = "2026-08-19"
TOP30_WINDOW_END = "2026-11-19"
TOP30_MODES = ("live", "probe", "fixtures")
TOP30_ENUMERATOR_TIMEOUT = 7200  # 31 listings x pagination; the
# claim-refresh thread in execute() keeps the claim alive past 6 h.
TOP30_TERMINAL_STATES = ("empty", "exhausted", "count_reconciled",
                         "duplicate_page")
TOP30_CORPUS_STATES = ("not_captured", "archived", "partial",
                       "failed")


def _ensure_egx_playwright_venv():
    """Shared playwright venv for the EGX harvest and the top-30
    enumeration: the venv python + installed Chromium. Returns
    (py, ready); ready is False when no interpreter exists after
    the ensure attempt. run_harvest keeps its historical unchecked
    behaviour (it ignores ready); run_top30_enumerate fails closed
    on not ready."""
    venv = VENVS / "egx-harvest"
    py = venv / "bin" / "python"
    if not py.exists():
        sh(f"python3 -m venv {venv}", timeout=300)
        sh(f"{venv}/bin/pip install -q playwright", timeout=1200)
    marker = venv / ".browser-installed"
    if not marker.exists():
        sh(f"{py} -m playwright install chromium", timeout=1800)
        marker.write_text(now())
    return py, py.exists()


def _egx_profile_dir():
    """The persistent Chromium profile the harvester uses
    (worker/egx_harvest.py PROFILE): the TSPD trust anchor. A live
    enumeration without it would only collect challenge shells."""
    return ROOT / "egx-profile"


def parse_top30_job(job):
    """Parse a `top30-enumerate` job string into a plan dict, or
    None when the string is not a top30 job / malformed. Grammar:
    `top30-enumerate [--mode live|probe|fixtures]
    [--fixtures DIR]`. Unknown tokens fail closed (None) — a job
    the worker does not understand must never run. `--mode
    fixtures` needs its fixture dir named, and `--fixtures` is
    only meaningful with it: a fixtures run archives SIMULATED
    pages, labelled mode=fixtures in the ledger, so it can never
    pass as a live run — it exists so the entry point itself can be
    verified end to end on the worker without EGX contact.
    NOTE: parse_job (the registry grammar) still returns [] for
    this string — the registry has no enumeration tool. Dispatch
    happens in _execute_body before parse_job, like harvest-egx."""
    # Issue #381: isinstance, not `or ""` — the old guard only
    # covered None/empty; a non-string truthy value crashed .split().
    parts = (job if isinstance(job, str) else "").split()
    if not parts or parts[0] != "top30-enumerate":
        return None
    plan = {"kind": "top30-enumerate", "mode": "live",
            "fixtures": None}
    i = 1
    while i < len(parts):
        tok = parts[i]
        if tok == "--mode" and i + 1 < len(parts) \
                and parts[i + 1] in TOP30_MODES:
            plan["mode"] = parts[i + 1]
            i += 2
        elif tok == "--fixtures" and i + 1 < len(parts):
            plan["fixtures"] = parts[i + 1]
            i += 2
        else:
            return None
    if plan["mode"] == "fixtures" and not plan["fixtures"]:
        return None  # fixtures mode needs its fixture dir named
    if plan["mode"] != "fixtures" and plan["fixtures"]:
        return None  # --fixtures only with --mode fixtures
    return plan


def _gdelt_valid_ts(val):
    """959x F7: a 14-digit ASCII GDELT timestamp that is a real calendar
    time (YYYYMMDDHHMMSS): month 1-12, a day that exists (leap years
    included), hour 0-23, minute and second 0-59."""
    if not re.fullmatch(r"[0-9]{14}", val):
        return False
    try:
        datetime.strptime(val, "%Y%m%d%H%M%S")
    except ValueError:
        return False
    return True


def parse_gdelt_fetch_job(job):
    """Parse a `gdelt-fetch` job string into a plan dict, or None
    when the string is not a gdelt-fetch job / malformed. Grammar:
    `gdelt-fetch --start YYYYMMDDHHMMSS --end YYYYMMDDHHMMSS
    [--budget-seconds N] [--workers N] [--mode live|fixtures]
    [--resume-from JOBID]`.
    --start and --end are REQUIRED, 14-digit GDELT datetimes, and
    start must be <= end, else the parser returns None (fail closed).
    --budget-seconds default 0 (unlimited, matching the filter script
    default), --workers default 6. --mode fixtures labels the run
    mode=fixtures in the manifest so it can never pass as a live run;
    live mode is the default. --resume-from names the predecessor job
    id whose latest published run supplies the restored filter state
    (without it a run resumes from its own job id); the id must match
    [A-Za-z0-9][A-Za-z0-9._-]{0,127}, else None (fail closed).
    Unknown tokens fail closed (None).
    NOTE: parse_job (the registry grammar) still returns [] for this
    string — the registry has no gdelt-fetch tool. Dispatch happens in
    _execute_body before parse_job, like harvest-egx / top30-enumerate.
    """
    # Issue #381: isinstance, not `or ""` — the old guard only
    # covered None/empty; a non-string truthy value crashed .split().
    parts = (job if isinstance(job, str) else "").split()
    if not parts or parts[0] != "gdelt-fetch":
        return None
    plan = {"kind": "gdelt-fetch", "start": None, "end": None,
            "budget_seconds": 0, "workers": 6, "mode": "live",
            "resume_from": None}
    i = 1
    while i < len(parts):
        tok = parts[i]
        if tok == "--start" and i + 1 < len(parts):
            val = parts[i + 1]
            if not _gdelt_valid_ts(val):
                return None
            plan["start"] = val
            i += 2
        elif tok == "--end" and i + 1 < len(parts):
            val = parts[i + 1]
            if not _gdelt_valid_ts(val):
                return None
            plan["end"] = val
            i += 2
        elif tok == "--budget-seconds" and i + 1 < len(parts):
            try:
                plan["budget_seconds"] = int(parts[i + 1])
            except ValueError:
                return None
            if plan["budget_seconds"] < 0:
                return None   # 959n F7: negative is refused (0 stays unlimited)
            i += 2
        elif tok == "--workers" and i + 1 < len(parts):
            try:
                plan["workers"] = int(parts[i + 1])
            except ValueError:
                return None
            if plan["workers"] > GDELT_MAX_WORKERS:
                return None   # 959az A1
            i += 2
        elif tok == "--mode" and i + 1 < len(parts) \
                and parts[i + 1] in ("live", "fixtures"):
            plan["mode"] = parts[i + 1]
            i += 2
        elif tok == "--resume-from" and i + 1 < len(parts):
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}",
                                parts[i + 1]):
                return None
            plan["resume_from"] = parts[i + 1]
            i += 2
        else:
            return None
    if plan["start"] is None or plan["end"] is None:
        return None
    if plan["start"] > plan["end"]:
        return None
    if plan["workers"] < 1:
        return None
    return plan


def build_top30_required_cells(manifest):
    """Required universe (issue #283 gates re-check schema addition): one cell per manifest issuer x event type — FAIT/
    FAITA is ONE issuer, so its two listings form one cell per
    type, not two. The count is derived from the live manifest
    (35 issuers x 3 types = 105 cells after the 2026-11-26 T1/T2
    round). Returns (cells_doc, cells); cells_doc carries the
    versioned sha256 the later runner consumes as
    `required_cells`."""
    issuers = [i["issuer"] for i in manifest.get("issuers", [])]
    types = list(manifest.get("event_types", []))
    cells = [{"issuer": iss, "event_type": t,
              "cell_id": "%s:%s" % (iss, t)}
             for iss in issuers for t in types]
    canon = json.dumps(cells, sort_keys=True, ensure_ascii=False)
    doc = {"schema_version": 1, "issue": 283,
           "manifest_base_commit": manifest.get("base_commit"),
           "manifest_frozen_at": manifest.get("frozen_at"),
           "window": {"start": TOP30_WINDOW_START,
                      "end": TOP30_WINDOW_END, "inclusive": True},
           "event_types": types, "issuer_count": len(issuers),
           "count": len(cells), "cells": cells,
           "sha256": hashlib.sha256(canon.encode("utf-8")).hexdigest()}
    return doc, cells


def _is_sha256_hex(value):
    """True when value is a 64-char lowercase hex digest — the only
    shape hashlib.sha256(...).hexdigest() ever produces."""
    return isinstance(value, str) \
        and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _validate_top30_ledger(ledger, manifest, mode):
    """Fail-closed validation of an enumerator ledger against the
    frozen manifest and the #283 gates re-check flags (issue #328).
    Returns (ok, reasons). An honest failure ledger PASSES — named
    failures + enumeration_closed False is the correct outcome of
    a blocked run. A DISHONEST ledger fails: a closure claim over
    failed routes, a missing route, FAITA defaulted or omitted, a
    clipped body presented as a full hash, or any complete/pass
    verdict claimed from collection-only output. Issue #346 adds:
    the collection summary must reconcile against the records
    (F4), route provenance must match the frozen manifest (F5),
    the route set is frozen and duplicate route records are
    rejected (F6), and an archived body needs a real 64-hex hash
    (F8). Issue #352 adds: attribution is required on every
    validated document record (F5 — a record without listing /
    ISIN is unresolved provenance, never vouched for), and
    source_document_id must be unique within each issuer (F4 —
    a repeated id under one issuer inflates the reconciled
    totals). Issue #357 F2: a non-empty string
    source_document_id is required on every validated document
    record — a missing, empty, or non-string id is a named
    validation failure, never an exception and never silently
    skipped. Never raises on malformed input: every defect is a
    reason, not a crash."""
    reasons = []
    if not isinstance(ledger, dict):
        return False, ["ledger is not a JSON object"]
    if not isinstance(manifest, dict):
        return False, ["manifest is not a JSON object"]
    if ledger.get("schema_version") != 1:
        reasons.append("ledger schema_version is not 1: %r"
                       % (ledger.get("schema_version"),))
    window = ledger.get("window")
    if not isinstance(window, dict) \
            or window.get("start") != TOP30_WINDOW_START \
            or window.get("end") != TOP30_WINDOW_END:
        reasons.append("window is not the frozen %s -> %s"
                       % (TOP30_WINDOW_START, TOP30_WINDOW_END))
    if ledger.get("mode") != mode:
        reasons.append("ledger mode %r != requested mode %r"
                       % (ledger.get("mode"), mode))
    mref = ledger.get("manifest")
    # Issue #346 F7: mref may be a string/list (malformed input) —
    # never call .get on it unless it is a dict; the validator's
    # never-raises contract covers the reason line too.
    mref_commit = mref.get("base_commit") \
        if isinstance(mref, dict) else None
    if not isinstance(mref, dict) \
            or mref_commit != manifest.get("base_commit"):
        reasons.append("ledger manifest base_commit %r != frozen "
                       "manifest %r"
                       % (mref_commit, manifest.get("base_commit")))
    coll = ledger.get("collection")
    if not isinstance(coll, dict):
        reasons.append("collection missing")
        coll = {}
    else:
        for key in ("enumerated", "archived", "missing",
                    "enumeration_closed", "pagination_complete"):
            if coll.get(key) is None:
                reasons.append("collection %s not supplied" % key)
        for key in ("enumerated", "archived"):
            v = coll.get(key)
            if v is not None and (not isinstance(v, int)
                                  or isinstance(v, bool) or v < 0):
                reasons.append("collection %s must be a non-negative "
                               "int: %r" % (key, v))
        if not isinstance(coll.get("missing"), list) \
                or not all(isinstance(m, str)
                           for m in (coll.get("missing") or [])):
            reasons.append("collection missing must be a list of "
                           "strings")
        for key in ("enumeration_closed", "pagination_complete"):
            if coll.get(key) is not None \
                    and not isinstance(coll.get(key), bool):
                reasons.append("collection %s must be a boolean: %r"
                               % (key, coll.get(key)))
    # Per-listing coverage: every manifest route must be present.
    # Issue #346 F5/F6: the frozen route set is enforced both ways
    # — a listing record's ISIN must equal the manifest ISIN for
    # its code (never defaulted to another listing's ISIN), an unknown code
    # is rejected, a code recorded under the wrong issuer is
    # rejected, and a duplicate route record is rejected instead
    # of silently collapsing into `seen`.
    expected = {}       # code -> manifest ISIN
    route_issuer = {}   # code -> manifest issuer
    manifest_issuers = set()
    for iss in manifest.get("issuers", []) or []:
        if not isinstance(iss, dict):
            continue
        if iss.get("issuer"):
            manifest_issuers.add(iss["issuer"])
        for lst in iss.get("listings", []) or []:
            if isinstance(lst, dict) and lst.get("code"):
                expected[lst["code"]] = lst.get("isin")
                route_issuer[lst["code"]] = iss.get("issuer")
    seen = {}
    issuers = ledger.get("issuers")
    if not isinstance(issuers, list):
        reasons.append("issuers is not a list")
        issuers = []
    for irec in issuers:
        if not isinstance(irec, dict):
            continue
        if irec.get("issuer") not in manifest_issuers:
            reasons.append("issuer %r is not in the frozen manifest"
                           % (irec.get("issuer"),))
        for lrec in irec.get("listings", []) or []:
            if not isinstance(lrec, dict) or not lrec.get("code"):
                continue
            code = lrec["code"]
            if code in seen:
                reasons.append("duplicate listing route %s: recorded "
                               "more than once" % code)
                continue
            seen[code] = lrec
            if code not in expected:
                reasons.append("listing route %s is not in the "
                               "frozen manifest" % code)
                continue
            if lrec.get("isin") != expected[code]:
                reasons.append("listing route %s carries ISIN %r but "
                               "the frozen manifest records %r"
                               % (code, lrec.get("isin"),
                                  expected[code]))
            if route_issuer.get(code) != irec.get("issuer"):
                reasons.append("listing route %s is recorded under "
                               "issuer %r but belongs to %r in the "
                               "frozen manifest"
                               % (code, irec.get("issuer"),
                                  route_issuer.get(code)))
    for code in expected:
        if code not in seen:
            reasons.append("listing route %s missing from ledger"
                           % code)
    # Issue #346 F4: reconcile the summary against the records it
    # summarizes. `enumerated` is the count of issuer-level
    # documents (the enumerator dedupes FAIT/FAITA shared ids at
    # the issuer level, so listing-level documents are NOT summed
    # — they would double-count). `archived` is the count of
    # documents whose corpus status is archived.
    # Issue #352 (settled interface): `collection.missing` is a
    # list of frozen ROUTE codes for routes that could not be
    # enumerated — never document IDs, and never manufactured:
    # the producer emits missing=[] and evidences blocked/failed
    # routes in the listing/failure records (e.g. FAITA's B-02
    # named failure), so no later consumer may read missing as
    # an exhaustive ledger of unarchived documents. Every entry
    # must still be a frozen route code; an invented id is
    # neither an expected document nor a route.
    doc_total = 0
    archived_total = 0
    for irec in issuers:
        if not isinstance(irec, dict):
            continue
        docs = irec.get("documents")
        if not isinstance(docs, list):
            continue
        # Issue #352 F4: source_document_id must be unique WITHIN
        # each issuer. The producer dedupes within an issuer, so
        # a repeated id under one issuer inflates the reconciled
        # totals. Uniqueness is per issuer only — one announcement
        # may legitimately appear through different issuers'
        # searches, so cross-issuer sharing is NOT rejected.
        # Issue #357 F2: identity is REQUIRED on every validated
        # document record before it can be counted as a unique
        # document — a missing, empty, or non-string id is a
        # named validation failure, never an exception (the
        # never-raises contract) and never silently skipped:
        # #352 only tracked string ids, so unidentified records
        # bypassed the uniqueness check entirely while still
        # satisfying the reconciled counts. The producer always
        # emits ids (top30_enumerate.py emits them at discovery),
        # so honest ledgers are unaffected. An unidentified record
        # still counts toward the totals (same precedent as #352
        # F5 attribution: the failure is the named reason, not a
        # cascade of count mismatches) — it just never enters the
        # per-issuer identity set.
        seen_ids = set()
        for d in docs:
            if not isinstance(d, dict):
                continue
            doc_total += 1
            sid = d.get("source_document_id")
            if not isinstance(sid, str) or not sid:
                reasons.append("document under issuer %s has "
                               "source_document_id %r, not a "
                               "non-empty string (identity required "
                               "on every validated document record)"
                               % (irec.get("issuer"), sid))
            else:
                if sid in seen_ids:
                    reasons.append("duplicate source_document_id "
                                   "%r within issuer %s"
                                   % (sid, irec.get("issuer")))
                seen_ids.add(sid)
            corp = d.get("corpus")
            if isinstance(corp, dict) \
                    and corp.get("status") == "archived":
                archived_total += 1
    if isinstance(coll.get("enumerated"), int) \
            and not isinstance(coll.get("enumerated"), bool):
        if coll["enumerated"] != doc_total:
            reasons.append("collection enumerated=%d but the ledger "
                           "carries %d issuer-level document(s)"
                           % (coll["enumerated"], doc_total))
    if isinstance(coll.get("archived"), int) \
            and not isinstance(coll.get("archived"), bool):
        if coll["archived"] != archived_total:
            reasons.append("collection archived=%d but %d document(s) "
                           "have corpus status archived"
                           % (coll["archived"], archived_total))
    if isinstance(coll.get("enumerated"), int) \
            and not isinstance(coll.get("enumerated"), bool) \
            and isinstance(coll.get("archived"), int) \
            and not isinstance(coll.get("archived"), bool):
        if coll["archived"] > coll["enumerated"]:
            reasons.append("collection archived=%d exceeds "
                           "enumerated=%d"
                           % (coll["archived"], coll["enumerated"]))
    if isinstance(coll.get("missing"), list):
        for m in coll["missing"]:
            if isinstance(m, str) and m not in expected:
                reasons.append("collection missing entry %r is not a "
                               "frozen route (expected documents / "
                               "routes only)" % m)
    # FAITA: a named blocked route (B-02), never enumerated under
    # another listing's ISIN and never silently omitted. This rule
    # applies ONLY while the frozen manifest carries no FAITA ISIN
    # (B-02 open); once the ISIN is verified (T1, 2026-11-26:
    # EGS60322C012), FAITA enumerates like any other listing and
    # no B-02 named failure is required or expected.
    faita = seen.get("FAITA")
    if expected.get("FAITA") is None:
        if faita is None:
            reasons.append("FAITA route missing (B-02 named failure "
                           "required)")
        elif faita.get("enumeration_status") == "enumerated":
            reasons.append("FAITA enumerated despite missing ISIN "
                           "(B-02: never default to the FAIT ISIN)")
        elif not any(isinstance(f, dict)
                     and f.get("kind") == "B-02-missing-isin"
                     for f in faita.get("failures", []) or []):
            reasons.append("FAITA carries no B-02-missing-isin named "
                           "failure")
    # enumeration_closed honesty: closed only with zero failures,
    # every route at an evidenced terminal state, pagination done.
    failures = ledger.get("failures")
    if not isinstance(failures, list):
        reasons.append("failures is not a list")
        failures = []
    if coll.get("enumeration_closed"):
        if failures:
            reasons.append("enumeration_closed=True with %d named "
                           "failure(s)" % len(failures))
        for code, lrec in seen.items():
            if lrec.get("terminal_state") not in TOP30_TERMINAL_STATES:
                reasons.append("enumeration_closed=True but %s "
                               "terminal_state=%r is not evidenced"
                               % (code, lrec.get("terminal_state")))
            # Issue #340: the closure check above only looked at
            # the TOP-LEVEL failures list. A hand-built ledger can
            # clear that list and set every terminal_state while
            # a route still carries a named listing-level failure
            # (variant A: FAITA's B-02). Closure requires zero
            # failures at BOTH levels, and no blocked route.
            lfails = lrec.get("failures")
            if lfails:
                if isinstance(lfails, list):
                    reasons.append("enumeration_closed=True but %s "
                                   "carries %d named listing-level "
                                   "failure(s)"
                                   % (code, len(lfails)))
                else:
                    reasons.append("enumeration_closed=True but %s "
                                   "listing failures is not a list: "
                                   "%r" % (code, lfails))
            if lrec.get("enumeration_status") == "blocked":
                reasons.append("enumeration_closed=True but %s "
                               "enumeration_status is blocked"
                               % code)
        if not coll.get("pagination_complete"):
            reasons.append("enumeration_closed=True but "
                           "pagination_complete is not True")
    # Corpus honesty per document: a clipped body is never a full
    # hash; archived requires a full hash; partial requires the
    # clipped label. Collection-only output claims no verdict.
    for irec in issuers:
        if not isinstance(irec, dict):
            continue
        for doc in irec.get("documents", []) or []:
            if not isinstance(doc, dict):
                continue
            # Issue #352 F5: attribution is REQUIRED on every
            # validated document record. The #346 fix checked a
            # document's listing/ISIN only when the record carried
            # them, so stripping listing and/or isin bypassed every
            # provenance check while the document still counted
            # toward the validated totals. The producer always
            # attributes documents (top30_enumerate.py emits
            # listing + isin at discovery, including not_captured
            # records), so a record without attribution is not an
            # honest incomplete ledger — it is unresolved
            # provenance, and it fails here rather than being
            # vouched for. A document's listing must be a route of
            # its own issuer and never a blocked route; its ISIN
            # must be present and match the manifest ISIN for that
            # listing.
            dlisting = doc.get("listing")
            if dlisting is None:
                reasons.append("document %s has no listing "
                               "attribution (validated records must "
                               "name a frozen route)"
                               % (doc.get("source_document_id"),))
            elif dlisting not in expected:
                reasons.append("document %s claims listing %r, "
                               "not a frozen route"
                               % (doc.get("source_document_id"),
                                  dlisting))
            elif route_issuer.get(dlisting) \
                    != irec.get("issuer"):
                reasons.append("document %s claims listing %s, "
                               "not a route of issuer %s"
                               % (doc.get("source_document_id"),
                                  dlisting, irec.get("issuer")))
            elif expected[dlisting] is None:
                reasons.append("document %s claims blocked route "
                               "%s (no verified ISIN)"
                               % (doc.get("source_document_id"),
                                  dlisting))
            elif doc.get("isin") is None:
                reasons.append("document %s claims listing %s but "
                               "carries no ISIN (provenance "
                               "required)"
                               % (doc.get("source_document_id"),
                                  dlisting))
            elif doc.get("isin") != expected[dlisting]:
                reasons.append("document %s carries ISIN %r for "
                               "listing %s but the frozen "
                               "manifest records %r"
                               % (doc.get("source_document_id"),
                                  doc.get("isin"), dlisting,
                                  expected[dlisting]))
            corp = doc.get("corpus")
            if not isinstance(corp, dict):
                reasons.append("document %s has no corpus record"
                               % (doc.get("source_document_id"),))
                continue
            st, kind = corp.get("status"), corp.get("body_hash_kind")
            if st not in TOP30_CORPUS_STATES:
                reasons.append("document %s corpus status %r is not "
                               "a known state"
                               % (doc.get("source_document_id"), st))
            if st == "archived" and kind != "full":
                reasons.append("document %s archived with "
                               "body_hash_kind=%r (a clipped body "
                               "is never a full-document hash)"
                               % (doc.get("source_document_id"), kind))
            if st == "archived" and not corp.get("body_sha256"):
                reasons.append("document %s archived with no "
                               "body_sha256"
                               % (doc.get("source_document_id"),))
            if st == "partial" and kind != "clipped-body-sha256":
                reasons.append("document %s partial with "
                               "body_hash_kind=%r (must be "
                               "clipped-body-sha256)"
                               % (doc.get("source_document_id"), kind))
            # Issue #346 F8: an archived body needs a real 64-hex
            # sha256 — a 2-char or non-hex string is not a hash.
            # Any body_sha256 present on any corpus record must be
            # 64-hex too. Attachment accounting is a named later
            # step, not validated here: link_found entries carry
            # no hash until the corpus runner fetches the PDF
            # (docs/top30-enumeration.md §9), so only the record
            # shape is checked.
            sha = corp.get("body_sha256")
            if sha and not _is_sha256_hex(sha):
                reasons.append("document %s has body_sha256=%r (must "
                               "be 64 hex chars when present)"
                               % (doc.get("source_document_id"), sha))
            atts = corp.get("attachments")
            if atts is not None and (not isinstance(atts, list)
                    or not all(isinstance(a, dict) for a in atts)):
                reasons.append("document %s attachments is not a list "
                               "of records"
                               % (doc.get("source_document_id"),))
    for key in ("complete", "verdict", "passed",
                "evaluation_complete"):
        if key in ledger:
            reasons.append("ledger claims %r from collection-only "
                           "output (gold/scorer verdicts are later "
                           "stages)" % key)
    return (not reasons), reasons


def run_top30_enumerate(job, workdir):
    """Issue #328: run scripts/top30_enumerate.py for one
    `top30-enumerate` job, in the egx-harvest playwright venv, and
    validate the ledger fail-closed before it can be archived.
    The ledger + frozen required-cells file + validation record
    land under workdir/top30/ and ride the archive publish.
    Returns {"top30-enumerate": status}:
      ok — the enumerator ran and the ledger passed validation.
        enumeration_closed may still be False: an honest failure
        ledger (challenge shells, blocked FAITA, unreachable EGX)
        is a successful entry-point run, not a job failure.
      bad-job — the job string is not a top30-enumerate job.
      manifest-missing / venv-failed / profile-missing /
      ledger-missing / ledger-unparseable / exit-N /
      validation-failed — named failures; the evidence written so
        far still archives, so the failure is inspectable.
    Live mode requires the persistent Chromium profile: the run's
    premise is the TSPD-trusted profile, and without it the run
    would only collect challenge shells. The live fetch itself
    runs through that profile session (--transport profile); the
    profile is the transport, not just a prerequisite check
    (issue #346 F2). Probe/fixtures modes never touch EGX and
    need no profile."""
    # Issue #381: job_text() — only reached after the dispatch
    # matched a string, but parse_top30_job must never see a raw
    # untrusted value.
    plan = parse_top30_job(job_text(job))
    run_dir = Path(workdir) / "top30"
    run_dir.mkdir(parents=True, exist_ok=True)
    if plan is None:
        return {"top30-enumerate": "bad-job"}
    manifest_path = CODE / "evaluation" / "top30_manifest.json"
    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — named failure, not a crash
        (run_dir / "top30-enumerate.log").write_text(
            "manifest load failed: %s: %s\n"
            % (type(e).__name__, e))
        return {"top30-enumerate": "manifest-missing"}
    cells_doc, _cells = build_top30_required_cells(manifest)
    (run_dir / "top30_required_cells.json").write_text(
        json.dumps(cells_doc, indent=1, ensure_ascii=False),
        encoding="utf-8")
    py, venv_ready = _ensure_egx_playwright_venv()
    if not venv_ready:
        (run_dir / "top30-enumerate.log").write_text(
            "playwright venv not ready: no interpreter at %s\n" % py)
        return {"top30-enumerate": "venv-failed"}
    if plan["mode"] == "live" and not _egx_profile_dir().is_dir():
        (run_dir / "top30-enumerate.log").write_text(
            "live mode requires the persistent Chromium profile at "
            "%s (created by a harvest run); refusing to enumerate "
            "without it\n" % _egx_profile_dir())
        return {"top30-enumerate": "profile-missing"}
    script = CODE / "scripts" / "top30_enumerate.py"
    out_path = run_dir / "top30_expected_docs.json"
    cmd = [str(py), str(script), "--mode", plan["mode"],
           "--manifest", str(manifest_path),
           "--out", str(out_path)]
    if plan["fixtures"]:
        cmd += ["--fixtures", plan["fixtures"]]
    if plan["mode"] == "live":
        # Issue #346 F2: live enumeration fetches through the
        # persistent Chromium profile session, not plain HTTP.
        # Probe/fixtures modes keep their existing transports.
        cmd += ["--transport", "profile", "--profile",
                str(_egx_profile_dir())]
    env = {k: v for k, v in os.environ.items()
           if k not in ENV_DENY_FOR_TOOLS}
    # shlex.quote each part: the fixtures dir comes from the job
    # string and must never reach a shell unquoted (INS-R3-01).
    r = sh(" ".join(shlex.quote(c) for c in cmd), cwd=run_dir,
           env=env, timeout=TOP30_ENUMERATOR_TIMEOUT)
    (run_dir / "top30-enumerate.log").write_text(
        (r.stdout + r.stderr)[-4000:])
    if r.returncode != 0:
        return {"top30-enumerate": "exit-%d" % r.returncode}
    if not out_path.exists():
        return {"top30-enumerate": "ledger-missing"}
    try:
        ledger = json.loads(out_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — named failure, not a crash
        (run_dir / "top30-enumerate.log").write_text(
            "ledger unparseable: %s: %s\n" % (type(e).__name__, e))
        return {"top30-enumerate": "ledger-unparseable"}
    ok, reasons = _validate_top30_ledger(ledger, manifest,
                                         plan["mode"])
    coll = ledger.get("collection") \
        if isinstance(ledger.get("collection"), dict) else {}
    validation = {
        "job": job["job"], "mode": plan["mode"],
        "transport": {"live": "profile", "probe": "http",
                      "fixtures": "fixtures"}[plan["mode"]],
        "enumerator": "scripts/top30_enumerate.py",
        "ledger": "top30/top30_expected_docs.json",
        "required_cells": "top30/top30_required_cells.json",
        "required_cells_sha256": cells_doc["sha256"],
        "required_cells_count": cells_doc["count"],
        "enumeration_closed": coll.get("enumeration_closed"),
        "pagination_complete": coll.get("pagination_complete"),
        "enumerated": coll.get("enumerated"),
        "failures": len(ledger.get("failures") or [])
        if isinstance(ledger.get("failures"), list) else None,
        "valid": ok, "reasons": reasons,
        "validated_at": now(),
    }
    (run_dir / "top30-validation.json").write_text(
        json.dumps(validation, indent=1, ensure_ascii=False),
        encoding="utf-8")
    if not ok:
        return {"top30-enumerate": "validation-failed"}
    return {"top30-enumerate": "ok"}


GDELT_RESTORE_REF = "refs/remotes/origin/archive"   # 959aq-14: full ref; a tag named origin/archive cannot shadow it


def _git_out(arch, *args):
    r = subprocess.run(["git", "-C", str(arch), *args],
                       capture_output=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("git %s failed" % args[0])
    return r.stdout


def _git_out_to_file(arch, dest, *args):
    """959n F9: run git and stream its stdout to a file (no in-memory copy
    of a checkpoint-sized tar)."""
    with open(dest, "wb") as out:
        r = subprocess.run(["git", "-C", str(arch), *args], stdout=out,
                           stderr=subprocess.PIPE, timeout=300)
    if r.returncode != 0:
        raise RuntimeError("git %s failed" % args[0])


class GdeltRestoreRollbackFailed(Exception):
    """A restore failed AND the previous snapshot could not be put back;
    the staging directory (with the backups) is preserved."""


def _truncate_tail_bytes(path):
    """Drop a trailing partial line (no final LF) from a staged copy, the
    same byte-based recovery the filter applies (0x0A never occurs inside a
    UTF-8 multi-byte sequence). The dropped record belongs to a file not yet
    marked done (matches are written before the done marker), so it is
    replayed. Returns the bytes removed."""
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


def _makedirs_durable(path):
    """makedirs that fsyncs every directory it CREATED and each one's
    parent (the parent holds the new entry). Errors propagate."""
    path = Path(os.path.abspath(str(path)))
    created = []
    p = path
    while not p.is_dir():
        created.append(p)
        if p.parent == p:
            break
        p = p.parent
    path.mkdir(parents=True, exist_ok=True)
    for d in created:
        _fsync_dir(d)
        _fsync_dir(d.parent)


class GdeltRestoreMismatch(Exception):
    """The predecessor run recorded a different mode than this job."""


class GdeltArtifactInvalid(Exception):
    """959dh F9: a published run's STORED ARTIFACT is confirmed unusable (a manifest-listed part
    is missing or altered, an archive does not carry the files the tree lists). Distinct from a
    GdeltRestoreMismatch (the run is not for this job) and from a Git read error (the run may be
    fine): only this class lets the restore fall through to the next-ranked candidate."""


GDELT_BINDING = "restored-from.json"
# 959dh F10: the mode that produced this local checkpoint. Written once per state dir and never
# overwritten, so a re-queued job of another mode cannot reuse (or relabel) the checkpoint.
GDELT_STATE_MODE = "mode.json"


# 959az A1: upper bound for --workers (thread pool and download batch).
# 959bc A3: lowered from 32. Each archive operation can hold one whole decompressed ZIP member,
# so this cap and the filter's aggregate member budget (scripts/gdelt_gkg_filter.py) are the two
# bounds on total memory; 8 concurrent operations is well inside the budget.
GDELT_MAX_WORKERS = 8
# Issue #1158 F9-C follow-up: parts are split deterministically from the start
# of the file, so unchanged earlier parts are identical blobs that git does
# not transfer; the part whose tail grew is what every run re-sends. At 90 MiB
# that tail dominated the archive push (about nine minutes at the observed
# uplink). 32 MiB bounds a push to roughly one new part plus one tail part
# while staying far inside GitHub's 100 MiB per-file limit.
GDELT_MATCH_PART_BYTES = 32 * 1024 * 1024
_GDELT_PART_RE = re.compile(r"^(matches\.jsonl|macro_matches\.jsonl)\.part(\d{4})$")
# 959az F11: the split records its expected part count and per-part SHA-256 in
# <name>.parts.json next to the parts, so a lost trailing part (still a consecutive
# sequence) is detected before restore and at finalization.
_GDELT_PARTS_MANIFEST_RE = re.compile(r"^(matches\.jsonl|macro_matches\.jsonl)\.parts\.json$")


def _gdelt_check_parts_manifest(dirpath, fn):
    """959az F11: verify <fn>.partNNNN against <fn>.parts.json when the manifest exists.
    Raises RuntimeError on a missing, extra or altered part. A directory with no manifest
    (a legacy split, or a whole file) is not checked here."""
    import hashlib
    dirpath = Path(dirpath)
    mp = dirpath / (fn + ".parts.json")
    if not mp.exists():
        return
    try:
        m = json.loads(mp.read_text())
        count, digs = m["count"], m["sha256"]
        ok = (isinstance(count, int) and not isinstance(count, bool) and count >= 1
              and isinstance(digs, list) and len(digs) == count
              and all(isinstance(d, str) for d in digs))
    except (ValueError, KeyError, TypeError, OSError):
        ok = False
    if not ok:
        raise RuntimeError("%s parts manifest is invalid" % fn)
    found = sorted(q.name for q in dirpath.glob(fn + ".part[0-9][0-9][0-9][0-9]"))
    want = ["%s.part%04d" % (fn, i) for i in range(count)]
    if found != want:
        raise RuntimeError("%s has %d of %d recorded parts" % (fn, len(found), count))
    for i, name in enumerate(want):
        h = hashlib.sha256()
        with open(dirpath / name, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
        if h.hexdigest() != digs[i]:
            raise RuntimeError("%s differs from its recorded digest" % name)


def _gdelt_drop_parts(dirpath, fn):
    for q in Path(dirpath).glob(fn + ".part[0-9][0-9][0-9][0-9]"):
        q.unlink()
    (Path(dirpath) / (fn + ".parts.json")).unlink(missing_ok=True)


def _gdelt_terminated_markers(raw):
    """959ai-7/8: the completed-file markers of a done ledger given as BYTES:
    the non-blank lines that end with LF. An unterminated tail (a stop
    mid-append) is not a completed file; the filter's own loader truncates it.
    One parser for completion counts, staged-row reconciliation and restore
    ranking, so the three can never disagree."""
    cut = raw.rfind(b"\n")
    if cut < 0:
        return []
    return [l.strip() for l in raw[:cut + 1].decode("utf-8", "replace").split("\n") if l.strip()]


_GDELT_RETRY_LEDGERS = ("absent.txt", "absent_urls.txt", "transient.txt")


def _gdelt_retry_ledgers_ok(state_dir):
    """959dd F15: the filter's complete-record UTF-8 policy (read_retry_ledger) applied to the three
    retry ledgers of a state directory: every LF-terminated record must decode as strict UTF-8
    (an unterminated tail is ignored, a missing ledger is accepted). False means the filter would
    reject this state with safe=0, so it must be neither published as a resume point nor restored."""
    for n in _GDELT_RETRY_LEDGERS:
        try:
            raw = (Path(state_dir) / n).read_bytes()
        except FileNotFoundError:
            continue
        except OSError:
            return False   # unreadable: not publishable as a resume point
        raw = raw[:raw.rfind(b"\n") + 1]
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            return False
    return _gdelt_streams_ledger_ok(state_dir)


def _gdelt_streams_ledger_ok(state_dir):
    """959df R244-07: the filter's done_streams.txt rules, applied at publication and restore.
    A complete (LF-terminated) record must be UTF-8 (else InvalidUtf8Record, exit 75), and a
    two-token record's stream must be english or translation (else InvalidStreamValue, exit 75).
    A missing legacy ledger and an unterminated tail stay eligible, as in the filter. False
    means the filter would exit safe=0 before acquisition on every attempt."""
    try:
        raw = (Path(state_dir) / "done_streams.txt").read_bytes()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    raw = raw[:raw.rfind(b"\n") + 1]
    for rec in raw.split(b"\n")[:-1]:
        try:
            parts = rec.decode("utf-8").split()
        except UnicodeDecodeError:
            return False
        if len(parts) == 2 and parts[1] not in ("english", "translation"):
            return False
    return True


def _gdelt_distinct_terminated(path):
    """959au au-5: the number of DISTINCT complete records in an append ledger such as
    transient.txt: _gdelt_terminated_markers() first (an unterminated final line is an
    interrupted append and is not a record), then dedup; 0 when the file is absent."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return 0
    return len(set(_gdelt_terminated_markers(raw)))


def _gdelt_count_markers(path):
    """959ah-8: completed-file markers in a done ledger: only newline-TERMINATED
    non-blank lines count (see _gdelt_terminated_markers); 0 when the file is
    absent."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return 0
    return len(_gdelt_terminated_markers(raw))


def _gdelt_done_names(state_dir, done_fn):
    """959ag-10 / 959ai-7: the set of completed archive names in state_dir/done_fn
    (None when the marker file is absent: unknown, never reconciled): LF-terminated markers only, as the
    filter reads done.txt and as _gdelt_count_markers counts. The local
    checkpoint file itself is left unchanged for the filter to repair."""
    p = Path(state_dir) / done_fn
    # 959df R244-08: a MISSING ledger is unknown, not empty. Returning set() made every staged
    # row an orphan (the staged copy was published empty). None means "do not reconcile" (the
    # worker-side equivalent of the filter's ledger_missing guard); _gdelt_copy_matches_trimmed
    # already skips reconciliation for done_names=None. The filter's `.unreconciled` sidecar
    # (959df R244-02: the ledger was missing on an earlier resume) means the same thing.
    if (Path(str(p) + ".unreconciled")).exists():
        return None
    try:
        return set(_gdelt_terminated_markers(p.read_bytes()))
    except FileNotFoundError:
        return None


def _gdelt_reconcile_staged(path, done_names):
    """959ag-10: the filter's reconcile_orphan_rows rule applied to a STAGED
    copy: drop every row whose string `file` is not in done_names (the filter
    writes rows BEFORE the marker, so a row can lack one). Unparseable lines and
    non-string identities are kept. Returns the number of rows dropped."""
    dropped = 0
    tmp = str(path) + ".rec"
    with open(path, "rb") as f, open(tmp, "wb") as out:
        for raw in f:
            try:
                nm = json.loads(raw.decode("utf-8")).get("file")
            except (ValueError, AttributeError):
                nm = None
            if isinstance(nm, str) and nm not in done_names:
                dropped += 1
                continue
            out.write(raw)
    os.replace(tmp, path)
    return dropped


class _GdeltStagingSpaceError(OSError):
    """959aq aq-15: the staging area or the publication destination ran out of space
    (ENOSPC or EDQUOT). The failure is confined to the scratch copy: the local checkpoint
    is intact and safe to reuse, so the callers return the retryable no-publish status
    (setup-io-failed, nothing quarantined) instead of checkpoint-io-failed."""


class _GdeltDestinationIOError(_GdeltStagingSpaceError):
    """959bb F-959-9: the publication DESTINATION refused the write (EACCES, EROFS or EIO).
    Nothing is wrong with the local checkpoint - the staged copy is read-only work and the
    checkpoint is untouched - so this is the same retryable no-publish outcome as a full
    staging area (setup-io-failed, nothing quarantined), never checkpoint-io-failed. The
    source-side errors keep their old meaning (a checkpoint problem)."""


def _gdelt_copy_matches_trimmed(src, dst, done_names=None):
    """959aq aq-15: an ENOSPC/EDQUOT while staging or copying raises
    _GdeltStagingSpaceError (an OSError subclass); every other OSError, and a
    non-UTF-8 line, keeps its old meaning (source or checkpoint problem).
    """
    import errno as _errno
    try:
        return _gdelt_copy_matches_trimmed_inner(src, dst, done_names)
    except _GdeltStagingSpaceError:
        raise
    except OSError as e:
        if getattr(e, "errno", None) in (_errno.ENOSPC, getattr(_errno, "EDQUOT", _errno.ENOSPC)):
            raise _GdeltStagingSpaceError(e.errno, "staging space: %s" % e) from e
        raise


def _gdelt_copy_matches_trimmed_inner(src, dst, done_names=None):
    """959af-8: stage a copy of `src`, drop an unterminated last record from the
    STAGED copy only (the local checkpoint keeps it for the filter's own
    recovery), copy the staged file to `dst` and return its line count.
    959ag-10: with `done_names` (a set), rows whose archive has no completion
    marker are dropped from the staged copy too, before copying and counting."""
    import tempfile
    _tmpd = tempfile.mkdtemp(prefix=".gdelt-stage-")
    try:
        _stg = Path(_tmpd) / Path(src).name
        shutil.copy2(src, _stg)
        _truncate_tail_bytes(_stg)
        if done_names is not None:
            _gdelt_reconcile_staged(_stg, done_names)
        # 959an-3/5: ONE malformed-record policy for publication and restore.
        # Restore rejects a checkpoint with a complete line that is not UTF-8
        # (it decodes lines outside its JSON handler), so such a checkpoint is
        # never published: a UnicodeDecodeError (a ValueError) fails the copy and
        # the caller's no-publish path applies. Valid UTF-8 that is not JSON
        # (for example "not json") is preserved by both paths. An unterminated
        # tail was already trimmed above, before this check.
        with open(_stg, "rb") as _vf:
            for _raw in _vf:
                _raw.decode("utf-8")
        try:
            _gdelt_copy_matches(_stg, dst)
        except OSError as e:
            # 959bb F-959-9: only the DESTINATION write is classified here; the source read
            # above keeps its meaning. A permission/read-only/I-O refusal on the publication
            # destination is retryable setup I/O, not a damaged local checkpoint.
            import errno as _errno
            if getattr(e, "errno", None) in (_errno.EACCES, _errno.EROFS, _errno.EIO):
                raise _GdeltDestinationIOError(
                    e.errno, "destination write: %s" % e) from e
            raise
        with open(_stg, "rb") as _sf:
            return sum(1 for _ in _sf)
    finally:
        shutil.rmtree(_tmpd, ignore_errors=True)


def _gdelt_copy_matches(src, dst, limit=None):
    """959p F2: copy a matches file into the run dir. A file over `limit`
    bytes is written as line-aligned parts (<name>.partNNNN, each at most
    `limit` bytes unless a single line is longer) so no committed file
    exceeds the repository's size limit; the whole file is then absent.
    Any earlier copy or parts of the same name are removed first."""
    limit = GDELT_MATCH_PART_BYTES if limit is None else limit
    src, dst = Path(src), Path(dst)
    dst.unlink(missing_ok=True)
    _gdelt_drop_parts(dst.parent, dst.name)
    if src.stat().st_size <= limit:
        shutil.copy2(src, dst)
        return
    import hashlib
    idx, size, out, digs, h = 0, 0, None, [], None
    try:
        with open(src, "rb") as f:
            for line in f:
                if out is None or (size and size + len(line) > limit):
                    if out is not None:
                        out.close()
                        digs.append(h.hexdigest())
                    out = open(dst.parent / ("%s.part%04d" % (dst.name, idx)), "wb")
                    h = hashlib.sha256()
                    idx += 1
                    size = 0
                out.write(line)
                h.update(line)
                size += len(line)
    finally:
        if out is not None:
            out.close()
    if out is not None:
        digs.append(h.hexdigest())
        (dst.parent / (dst.name + ".parts.json")).write_text(
            json.dumps({"count": len(digs), "sha256": digs}))


def _gdelt_join_parts(dirpath, fn):
    """Reassemble <fn>.partNNNN files (in order) into <fn> and remove them."""
    dirpath = Path(dirpath)
    parts = sorted(dirpath.glob(fn + ".part[0-9][0-9][0-9][0-9]"))
    if not parts:
        if (dirpath / (fn + ".parts.json")).exists():
            # 959az F11: a manifest with every part gone is a lost split, not an empty file
            _gdelt_check_parts_manifest(dirpath, fn)
        return
    if (dirpath / fn).exists():
        raise RuntimeError("both %s and its parts are present" % fn)
    _gdelt_check_parts_manifest(dirpath, fn)   # 959az F11
    # 959at at-12: a gap (part0000 and part0002 without part0001) would join the surviving
    # parts into a valid-looking file that has lost rows. Require 0000, 0001, ... with no
    # gap before the joined file is created (the parts _gdelt_copy_matches writes are
    # consecutive from 0000).
    for _want, _q in enumerate(parts):
        if _q.name != "%s.part%04d" % (fn, _want):
            raise RuntimeError("%s parts are not consecutive from part0000 (missing part%04d)"
                               % (fn, _want))
    with open(dirpath / fn, "wb") as o:
        for q in parts:
            with open(q, "rb") as f:
                shutil.copyfileobj(f, o, 1 << 20)
    for q in parts:
        q.unlink()
    (dirpath / (fn + ".parts.json")).unlink(missing_ok=True)


def _gdelt_job_runs(arch, src_id):
    """Every published run dir for src_id on the fetched origin/archive tree
    (worker-runs/DATE/RUN__<job-id>), oldest first in PUBLICATION order."""
    def ls(path):
        raw = _git_out(arch, "ls-tree", "--name-only", GDELT_RESTORE_REF,
                       path.rstrip("/") + "/")
        return [x for x in raw.decode("utf-8", "replace").splitlines() if x]

    runs = []
    for date_path in ls("worker-runs"):
        for run_path in ls(date_path):
            name = run_path.rsplit("/", 1)[-1]
            if name.rsplit("__", 1)[-1] == src_id:
                runs.append(run_path)
    # 959s F8: order by PUBLICATION order on the fetched origin/archive (the
    # commit that first added each run, oldest first, topological so no
    # commit timestamp is consulted), never by the clock-derived date dir
    # and HHMMSS run name, which a stepped-back publisher clock or a
    # midnight date dir would misorder. Runs the log does not show fall
    # back to name order, before the logged ones.
    order = {}
    # 959ak (959-10): with fewer than two runs there is no order to establish,
    # so the history scan (git log over all of worker-runs) is skipped.
    if len(runs) >= 2:
        # A failed history read with several candidates must not fall back to
        # clock-derived names (it could pick an older run) (959t F9): it
        # propagates so the caller reports archive-check-failed.
        log = _git_out(arch, "log", "--topo-order", "--reverse", "--format=",
                       "--name-only", "--diff-filter=A", GDELT_RESTORE_REF,
                       "--", "worker-runs")
        for line in log.decode("utf-8", "replace").splitlines():
            parts = line.split("/")
            if len(parts) >= 3 and parts[0] == "worker-runs":
                order.setdefault("/".join(parts[:3]), len(order))
    runs.sort(key=lambda p: (p in order, order.get(p, 0),
                             p.split("/")[-2], p.split("/")[-1]))
    return runs


def _gdelt_run_progress(arch, run_path):
    """959ag-9: completed archives of a published run: the non-blank lines of
    its gdelt-state/done.txt plus macro_done.txt (0 when a file is absent)."""
    n = 0
    for fn in ("done.txt", "macro_done.txt"):
        _ref = "%s/gdelt-state/%s" % (run_path, fn)
        try:
            raw = _git_out(arch, "show", "%s:%s" % (GDELT_RESTORE_REF, _ref))
        except RuntimeError:
            # 959aj-7: only a VERIFIED-missing marker file scores zero. A file
            # the tree lists but git show cannot read propagates (the pick
            # fails, archive-check-failed direction) instead of scoring zero
            # and losing the restore ranking.
            _listed = _git_out(arch, "ls-tree", "--name-only", GDELT_RESTORE_REF, _ref)
            if _listed.decode("utf-8", "replace").strip():
                raise
            continue
        n += len(_gdelt_terminated_markers(raw))   # 959ai-8: terminated markers only
    return n


GDELT_SUPERSEDED_MARKER = "superseded.json"


def _gdelt_pick_published_ranked(arch, src_id, mode, strict=False, window=None, digests=None):
    """The PUBLISHED runs for src_id on the fetched origin/archive tree
    (worker-runs/DATE/RUN__<job-id>, with a gdelt-state dir), as a list of
    (run_path, names) BEST FIRST, or [] when there is none. The run's recorded mode
    (gdelt/gdelt_fetch.json) must equal `mode`: a different recorded mode
    raises GdeltRestoreMismatch, so a live job never restores fixture
    state (or the reverse). A run with no recorded mode is accepted for
    the job's own id (same plan) and rejected when strict (a
    --resume-from predecessor).
    959dh F9: the whole ranking is returned so a candidate whose stored artifact turns out to be
    unusable can fall through to the next one; _gdelt_pick_published keeps the single-best shape
    every other caller uses."""
    runs = _gdelt_job_runs(arch, src_id)
    # 959ag-9: restore-point selection by checkpoint PROGRESS. Completed-file
    # sets are append-only, so a stale attempt whose publication landed late
    # (it is the newest run) must not displace a run with more completed
    # files for the same job. The most progressed run wins; a tie goes to the
    # latest published one. No publication is ever blocked: only the restore
    # point differs.
    _cands = []
    _incompat = None   # 959cc F15: the latest incompatible state-bearing run, for the refusal
    for run_path in reversed(runs):
        files = _git_out(arch, "ls-tree", "-r", "--name-only",
                         GDELT_RESTORE_REF, run_path + "/gdelt-state",
                         *[run_path + "/gdelt/" + n for n in
                           ("matches.jsonl", "macro_matches.jsonl")])
        names = [x for x in files.decode("utf-8", "replace").splitlines() if x]
        names += [x for x in _git_out(arch, "ls-tree", "--name-only",
                                      GDELT_RESTORE_REF, run_path + "/gdelt/"
                                      ).decode("utf-8", "replace").splitlines()
                  if x and (_GDELT_PART_RE.match(x.rsplit("/", 1)[-1])
                            or _GDELT_PARTS_MANIFEST_RE.match(x.rsplit("/", 1)[-1]))]
        # 959cr-3: the mode record is not checkpoint state (a fresh run writes it
        # before the download), so a mode-only run is not a restore point; counting
        # it made such a run "state-bearing" and reported resume-mode-mismatch
        # against a run that holds no checkpoint at all.
        if not any(n.startswith(run_path + "/gdelt-state/")
                   and n.rsplit("/", 1)[-1] != GDELT_STATE_MODE for n in names):
            continue
        # 959cc F15: mode/window compatibility is decided for EACH candidate here
        # (its gdelt_fetch.json is read during the loop) and incompatible runs are
        # excluded BEFORE progress ranking. Previously only the progress winner was
        # checked, so a higher-progress run of another window/mode won and the job
        # raised resume-mode-mismatch although a compatible lower-progress run
        # existed.
        # 959ah-4: only a VERIFIED-absent sidecar (the tree listing succeeds and
        # does not name it) is a legacy run with no recorded mode. A failed read or
        # an unparseable sidecar raises, so the pick fails (archive-check-failed
        # direction) and the mode and window gates are never skipped on a read error.
        recorded = None
        rec_window = None
        _sc = "%s/gdelt/gdelt_fetch.json" % run_path
        _listed = _git_out(arch, "ls-tree", "--name-only", GDELT_RESTORE_REF, _sc)
        if _listed.decode("utf-8", "replace").strip():
            raw = _git_out(arch, "show", "%s:%s" % (GDELT_RESTORE_REF, _sc))
            rec = json.loads(raw.decode("utf-8"))
            if not isinstance(rec, dict):
                raise ValueError("gdelt_fetch.json of %s is not an object" % run_path)
            if isinstance(rec.get("mode"), str):
                recorded = rec["mode"]
            if "start" in rec and "end" in rec:
                rec_window = (str(rec["start"]), str(rec["end"]))
        # 959m F9: a predecessor that recorded a different window must not
        # be restored (its matches would be published under the current
        # plan's bounds if the filter never starts to refuse it).
        if window is not None and rec_window is not None \
                and rec_window != (str(window[0]), str(window[1])):
            _incompat = (run_path, "window", rec_window)
            continue
        if (recorded is not None and recorded != mode) or \
                (recorded is None and strict):
            _incompat = (run_path, "mode", recorded)
            continue
        if digests:
            # 959dd F11: a candidate whose recorded aliases/themes digest differs from the current
            # inputs is excluded BEFORE progress ranking, the same test _gdelt_restore_remote applies
            # (GdeltRestoreMismatch), so a stale-digest top run cannot block a compatible lower-progress
            # run. An absent config is skipped per channel here (restore allows a row-less channel without one); R244-05 below handles "no config at all".
            _stale = None
            _cfgs_seen = 0
            for _cfg, (_dkey, _dwant) in digests.items():
                _cp = "%s/gdelt-state/%s" % (run_path, _cfg)
                if not _git_out(arch, "ls-tree", "--name-only", GDELT_RESTORE_REF, _cp
                                ).decode("utf-8", "replace").strip():
                    continue
                _cfgs_seen += 1
                _c = json.loads(_git_out(arch, "show", "%s:%s" % (GDELT_RESTORE_REF, _cp)).decode("utf-8"))
                if isinstance(_c, dict) and _c.get(_dkey) != _dwant:
                    _stale = (_cfg, _dkey)
                    break
                if isinstance(_c, dict) and (not isinstance(_c.get("out"), str) or not _c.get("out")):
                    # 959df R244-09: _gdelt_restore_remote refuses any present config without a
                    # nonempty string `out` (GdeltRestoreMismatch, and the caller picks only one
                    # candidate). The ranking must exclude it too, or it can win on progress and
                    # block a compatible lower-progress run. (A valid saved `out` is rebound.)
                    _stale = (_cfg, "out")
                    break
                if window is not None and isinstance(_c, dict):
                    # 959de F-5309: the SAME exact-config rule _gdelt_restore_remote applies after the
                    # out rebind (no extra keys, exact digest/start/end, no coercion), so a higher-progress
                    # checkpoint with an extra key is excluded here and the compatible lower-progress run wins.
                    _exp_cfg = {_dkey: _dwant, "start": str(window[0]), "end": str(window[1])}
                    if _gdelt_config_base(_cfg, _c) != _exp_cfg \
                            or not _gdelt_geo_version_ok(_cfg, _c):   # 1141
                        _stale = (_cfg, "config")
                        break
            if _stale is None and window is not None and _cfgs_seen == 0:
                # 959df R244-05: with a job window the restore refuses a checkpoint that has no
                # window-bound config at all ("no window-bound config.json"), and the caller
                # picks exactly one candidate. A config-less run must not win the progress pick.
                _stale = ("config.json", "missing")
            if _stale is not None:
                _incompat = (run_path, "digest", _stale)
                continue
        # 959dh F6: _gdelt_restore_remote refuses a channel that lists completed files without its
        # own config (a non-empty macro_done.txt with no macro_config.json, and the company
        # channel's mirror). The caller picks ONE candidate, so a run restore would refuse must not
        # win on progress: apply the same per-channel rule BEFORE ranking and let a compatible
        # lower-progress run be selected. The listing above already names every state file, so this
        # costs a read only for a channel whose config is missing.
        _no_cfg = None
        for _cfg, _done in (("config.json", "done.txt"),
                            ("macro_config.json", "macro_done.txt")):
            if "%s/gdelt-state/%s" % (run_path, _cfg) in names:
                continue
            _dp = "%s/gdelt-state/%s" % (run_path, _done)
            if _dp not in names:
                continue
            if _git_out(arch, "show", "%s:%s" % (GDELT_RESTORE_REF, _dp)
                        ).decode("utf-8", "replace").split():
                _no_cfg = (_cfg, _done)
                break
        if _no_cfg is not None:
            _incompat = (run_path, "channel", _no_cfg)
            continue
        # 959di A1: a run whose producing attempt was found superseded after its push carries a
        # marker (_gdelt_mark_superseded). It is demoted below every unmarked run, never dropped.
        _sup = bool(_git_out(arch, "ls-tree", "--name-only", GDELT_RESTORE_REF,
                             run_path + "/" + GDELT_SUPERSEDED_MARKER).decode("utf-8", "replace").strip())
        _cands.append((_gdelt_run_progress(arch, run_path), run_path, names, _sup))
    if not _cands:
        # 959cc F15: GdeltRestoreMismatch is raised only when state-bearing runs
        # EXIST but none is compatible; no published runs at all stays the None
        # (no restore point) case.
        if _incompat is not None:
            _rp, _kind, _val = _incompat
            if _kind == "window":
                raise GdeltRestoreMismatch(
                    "predecessor %s recorded window %s..%s, job window %s..%s"
                    % (_rp, _val[0], _val[1], window[0], window[1]))
            if _kind == "digest":
                raise GdeltRestoreMismatch(
                    "predecessor %s %s (%s) differs from the current filter input digest"
                    % (_rp, _val[0], _val[1]))
            if _kind == "channel":
                raise GdeltRestoreMismatch(
                    "predecessor %s lists completed files in %s but has no %s"
                    % (_rp, _val[1], _val[0]))
            raise GdeltRestoreMismatch(
                "predecessor %s recorded mode %r, job mode %r"
                % (_rp, _val, mode))
        return []
    # 959ag-9 ranking, then 959dh F9: equal progress keeps the publication order above (newest
    # first), exactly as the single-best pick chose it.
    _cands.sort(key=lambda c: (c[3], -c[0]))   # 959di A1: unmarked first, then progress
    return [(c[1], c[2]) for c in _cands]


def _gdelt_pick_published(arch, src_id, mode, strict=False, window=None, digests=None):
    """The best-ranked published run for src_id (see _gdelt_pick_published_ranked), or None."""
    _ranked = _gdelt_pick_published_ranked(arch, src_id, mode, strict=strict,
                                           window=window, digests=digests)
    return _ranked[0] if _ranked else None


def _gdelt_mark_superseded(job, publication_id):
    """959di A1: best-effort amendment after a publication. publish() fences the push with a claim
    check, but a peer can still reclaim between that check and the push landing, and the archive
    branch cannot be updated atomically with the queue branch. The caller re-checks the claim
    after the push; when it was superseded, the run of publication_id gets a marker commit that
    _gdelt_pick_published_ranked demotes. Returns True when the marker is on the remote archive.
    A failure (or an unverifiable claim, which the caller never marks) leaves the run unmarked:
    the pre-existing R244-A1 bounds (done marker bound to the producing attempt) still hold."""
    arch = ROOT / "archive-push"
    try:
        if not isinstance(publication_id, str) or not publication_id:
            return False
        hit = None
        for mf in sorted((arch / "worker-runs").glob("*/*__%s/manifest.json" % job["id"])):
            try:
                if json.loads(mf.read_text()).get("publication_id") == publication_id:
                    hit = mf.parent
            except (OSError, ValueError, AttributeError):
                continue
        if hit is None:
            return False
        (hit / GDELT_SUPERSEDED_MARKER).write_text(json.dumps(
            {"publication_id": publication_id, "job": job["id"], "at": now(),
             "reason": "producing claim attempt superseded after the push"}))
        rel = str(hit.relative_to(arch))
        if (sh("git -C %s add -- %s" % (arch, shlex.quote(rel)), timeout=60).returncode != 0
                or sh("git -C %s commit -m %s" % (arch, shlex.quote("mark superseded " + hit.name)),
                      timeout=60).returncode != 0
                or not push_archive(arch)):
            _publish_clean_residue(arch)
            return False
        return True
    except Exception:   # noqa: BLE001 - best effort, never raised into the publish path
        try:
            _publish_clean_residue(arch)
        except Exception:   # noqa: BLE001
            pass
        return False


def _gdelt_binding(state_dir):
    """The published run the local checkpoint was restored from, or None."""
    try:
        d = json.loads((Path(state_dir) / GDELT_BINDING).read_text())
        return d.get("run") if isinstance(d, dict) else None
    except Exception:
        return None


def _gdelt_state_mode(state_dir):
    """959dh F10: the mode recorded for this local checkpoint, or None when the record is absent
    (a legacy checkpoint written before the record existed). Raises OSError/ValueError when the
    record is present but unreadable: only absence is legacy, so a corrupt record is never
    silently treated as "no record" and overwritten."""
    p = Path(state_dir) / GDELT_STATE_MODE
    try:
        raw = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    d = json.loads(raw)
    if not isinstance(d, dict) or not isinstance(d.get("mode"), str) or not d.get("mode"):
        raise ValueError("%s carries no mode" % GDELT_STATE_MODE)
    return d["mode"]


def _fsync_tree(root):
    """fsync every regular file under root, then every directory under it
    (children first) and root itself."""
    root = str(root)
    for dp, dns, fns in os.walk(root, topdown=False):
        for fn in fns:
            fp = os.path.join(dp, fn)
            if os.path.islink(fp):
                continue
            fd = os.open(fp, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        _fsync_dir(dp)


def _gdelt_input_digests():
    """959w F6: the digests the filter itself computes from its inputs
    (gdelt_gkg_filter.run_fetch / load_themes), keyed by channel config
    file name -> (field, sha256). An unreadable input raises OSError."""
    aliases = CODE / "evaluation" / "gdelt_alias_table.csv"
    themes = CODE / "evaluation" / "gdelt_macro_themes.csv"
    a_sha = hashlib.sha256(aliases.read_bytes()).hexdigest()
    try:
        with open(themes, newline="", encoding="utf-8") as f:
            t_sha = hashlib.sha256(f.read().encode("utf-8")).hexdigest()
    except UnicodeError as e:
        # 959ap-7: invalid UTF-8 in the themes file is an unreadable input like a
        # missing one: OSError, so every caller takes its retryable setup-failure
        # path (setup-io-failed) instead of escaping with the intent left in place.
        raise OSError(f"unreadable themes input (not valid UTF-8): {e}") from e
    return {"config.json": ("aliases_sha256", a_sha),
            "macro_config.json": ("themes_sha256", t_sha)}


# 1141: the filter writes macro_config.json with geo_evidence_version and has
# its own resume rule for it (scripts/gdelt_gkg_filter.py:1269-1273 writes it,
# :1296-1310 compares modulo it and regenerates when the saved version is
# older). The worker's comparisons mirror that rule exactly.
GDELT_GEO_EVIDENCE_VERSION = 1   # scripts/gdelt_gkg_filter.GEO_EVIDENCE_VERSION


def _gdelt_config_base(name, c, keep_out=False):
    """1141: the part of a state config compared for compatibility. `out` is
    set aside unless keep_out (the callers check it by realpath or rebind it
    before the exact match), and the macro channel's geo_evidence_version is
    set aside too — its own rule is _gdelt_geo_version_ok. Any OTHER extra
    key still refuses, so 959ac-10's exactness is preserved."""
    skip = set() if keep_out else {"out"}
    if name == "macro_config.json":
        skip.add("geo_evidence_version")
    return {k: v for k, v in c.items() if k not in skip}


def _gdelt_geo_version_ok(name, c):
    """1141: mirror scripts/gdelt_gkg_filter.py:1296-1310 — a saved macro
    config whose geo_evidence_version is at or below the filter's current
    version is acceptable (an older or absent one takes the filter's own
    regeneration path: it clears macro_done.txt and replays); a NEWER one is
    refused by the filter and is incompatible here. The english channel
    carries no such field."""
    if name != "macro_config.json":
        return True
    v = c.get("geo_evidence_version", 0)
    # the filter compares the raw JSON value against its own int (a string or
    # float version never equals it and is refused as a config mismatch), so
    # only a real int is accepted here.
    if isinstance(v, bool) or not isinstance(v, int):
        return False
    return v <= GDELT_GEO_EVIDENCE_VERSION


def _gdelt_local_state_compatible(state_dir, window, digests, out_dir=None, mode=None):
    """959x F8: True when every config present in the local checkpoint
    carries the job window and the current input digest. Unreadable or
    malformed config is incompatible. No config at all is compatible (the
    filter binds a fresh one); that case is only reached with no rows.
    959z N6: with out_dir given, every present config's `out` must also
    resolve (os.path.realpath) to that output directory, the one the filter
    binds; the filter refuses any other out, and that refusal would be
    published as done. A config with no string `out` is incompatible.
    959dh F10: with mode given, a checkpoint that records ANOTHER producing mode is incompatible
    (the same state/output directories are reused per job id, so a job re-queued with a different
    mode would otherwise resume the other mode's rows). An absent record is a legacy checkpoint and
    stays compatible; an unreadable one is incompatible."""
    if mode is not None:
        try:
            _pm = _gdelt_state_mode(state_dir)
        except (OSError, ValueError):
            return False
        if _pm is not None and _pm != mode:
            return False
    found = True
    for name, (dkey, dwant) in digests.items():
        cp = Path(state_dir) / name
        if not cp.exists():
            # 959ap-3: a channel whose ledger lists completed archives but which has
            # no bound config is not reusable: the filter refuses to bind a NEW config
            # over a completion ledger, and dispatch would publish that refusal as
            # done. A fresh channel (no ledger, or an empty one) is still compatible.
            _marks = Path(state_dir) / ("macro_done.txt" if name == "macro_config.json" else "done.txt")
            try:
                if _marks.read_text(encoding="utf-8", errors="replace").split():
                    return False
            except FileNotFoundError:
                pass
            except OSError:
                # 959as-11: an unreadable ledger is unknown compatibility (False, like an
                # unreadable config), so the callers' no-publish statuses are produced
                # instead of an OSError escaping; only a missing ledger is the empty channel.
                return False
            continue
        try:
            c = json.loads(cp.read_text())
            if not isinstance(c, dict):
                return False
            # 959ac-10: exact comparison, no string coercion: a config with
            # JSON-number bounds is refused by the filter, so it is not
            # compatible here either.
            if (c.get("start"), c.get("end")) != \
                    (str(window[0]), str(window[1])):
                return False
            if c.get(dkey) != dwant:
                return False
            # 959ad-6: the WHOLE config must equal the expected one (window,
            # digest) once the permitted `out` normalisation is set aside
            # (out is checked below, by realpath and the _rebind_out rule), so
            # an extra key cannot pass here and then be refused by the filter.
            if _gdelt_config_base(name, c) != \
                    {dkey: dwant, "start": str(window[0]), "end": str(window[1])}:
                return False
            if not _gdelt_geo_version_ok(name, c):   # 1141
                return False
            if out_dir is not None:
                co = c.get("out")
                if not isinstance(co, str) or not co or \
                        os.path.realpath(co) != os.path.realpath(str(out_dir)):
                    return False
                # 959ab H: mirror the filter's _rebind_out rule: a non-canonical
                # saved out (through a symlink) with completed files listed is
                # refused by the filter, so it is incompatible here too.
                if os.path.realpath(co) != os.path.normpath(co):
                    marks = Path(state_dir) / ("macro_done.txt" if name == "macro_config.json" else "done.txt")
                    try:
                        # 959az2 F9: only LF-terminated records count (the filter's _ledger_has_marks rule); an
                        # unterminated final fragment is ignored. Bytes: an undecodable record still counts.
                        _mb = marks.read_bytes()
                        if _mb[:_mb.rfind(b"\n") + 1].split():
                            return False
                    except FileNotFoundError:
                        pass
        except (OSError, ValueError):
            return False
    return found


def _gdelt_local_pair_incomplete(state_dir, out_dir):
    """959am-8: True when a done ledger lists completed archives but its output
    file does not exist (company: done.txt needs matches.jsonl; macro:
    macro_done.txt needs macro_matches.jsonl). A present zero-byte file is a
    complete pair. An unreadable ledger raises OSError (the caller refuses)."""
    for ledger, outf in (("done.txt", "matches.jsonl"),
                         ("macro_done.txt", "macro_matches.jsonl")):
        try:
            listed = bool((Path(state_dir) / ledger).read_text(
                encoding="utf-8", errors="replace").split())
        except FileNotFoundError:
            listed = False
        if listed and not (Path(out_dir) / outf).exists():
            return True
    return False


def _gdelt_unbound_rows(state_dir, out_dir):
    """959ar-6: True when a channel's local match file holds rows but its own config is
    missing. The filter refuses to bind such rows, and that refusal would be published and
    the unfinished job marked done. An empty (or absent) unbound channel stays eligible
    to initialise. An unreadable file counts as unbound (refuse, publish nothing)."""
    for fn, cfg in (("matches.jsonl", "config.json"),
                    ("macro_matches.jsonl", "macro_config.json")):
        try:
            mp = Path(out_dir) / fn
            populated = mp.exists() and mp.stat().st_size > 0
        except OSError:
            return True
        if populated and not (Path(state_dir) / cfg).exists():
            return True
    return False


def _gdelt_restore_remote(arch, src_id, state_dir, out_dir, mode=None,
                          strict=False, picked=None, window=None,
                          digests=None, candidates=None):
    """Restore the best published run for src_id into state_dir / out_dir as ONE snapshot,
    falling through to the next-ranked candidate when a candidate's stored artifact is confirmed
    unusable (see _gdelt_restore_candidate and GdeltArtifactInvalid).

    959dh F9: a manifest-listed part missing from the highest-ranked checkpoint used to raise a
    RuntimeError that the caller's generic handler turned into archive-check-failed, although a
    compatible lower-ranked checkpoint was restorable. Only GdeltArtifactInvalid falls through: a
    GdeltRestoreMismatch (refused before install), a Git read error and an unconfirmed rollback
    still stop the restore."""
    if candidates is None:
        if picked is not None:
            candidates = [picked]
        else:
            candidates = _gdelt_pick_published_ranked(arch, src_id, mode, strict=strict,
                                                      window=window, digests=digests)
    if not candidates:
        return None
    _invalid = None
    for _cand in candidates:
        try:
            return _gdelt_restore_candidate(arch, state_dir, out_dir, _cand,
                                            mode=mode, window=window, digests=digests)
        except GdeltArtifactInvalid as e:
            _invalid = e
            print(f"_gdelt_restore_remote: checkpoint {_cand[0]} is unusable ({e}); "
                  "trying the next ranked candidate", file=sys.stderr, flush=True)
    raise _invalid


def _gdelt_restore_candidate(arch, state_dir, out_dir, picked, mode=None,
                             window=None, digests=None):
    """Restore ONE published run (picked = (run_path, names)) into state_dir / out_dir.

    State records files as done, so the matches
    for those files must come back with it or the published output would
    omit them. The restore is STAGED: everything is extracted into a
    scratch directory, validated (every listed file extracted, every
    state config and every matches line parses), and only then swapped
    in by directory rename. Any failure discards the scratch directory
    and leaves the previous state_dir / out_dir untouched. The restored
    config.json / macro_config.json bind the state to the predecessor's
    absolute --out path; only that "out" field is re-pointed at this
    run's out_dir (aliases/themes hash and the start/end window stay as
    restored, a different window still refuses). A restored-from.json
    in the state records which published run this checkpoint represents.
    Returns the run path, or None when nothing was published."""
    import tarfile
    import tempfile
    if picked is None:
        return None
    run_path, names = picked
    state_dir, out_dir = Path(state_dir), Path(out_dir)
    # 959ae-7: abspath does not resolve symlinks, and the filter binds the
    # realpath. Resolve the parent and append the leaf the swap will install,
    # so the restored config's out matches the canonical path the
    # compatibility check and the filter use.
    out_abs = os.path.join(os.path.realpath(str(out_dir.parent)), out_dir.name)
    stage = Path(tempfile.mkdtemp(prefix=".gdelt-restore-",
                                  dir=str(state_dir.parent)))
    keep_stage = False
    try:
        st_stage, out_stage = stage / "state", stage / "out"
        st_stage.mkdir()
        out_stage.mkdir()
        tar_path = stage / "archive.tar"
        _git_out_to_file(arch, tar_path, "archive", "--format=tar",
                         GDELT_RESTORE_REF, *names)
        want, got = set(), set()
        with tarfile.open(tar_path) as tf:
            for m in tf.getmembers():
                if not m.isfile() or m.name not in names:
                    continue
                rel = m.name[len(run_path) + 1:]
                if ".." in Path(rel).parts:
                    continue
                if rel.startswith("gdelt-state/"):
                    dst = st_stage / rel[len("gdelt-state/"):]
                else:
                    dst = out_stage / rel[len("gdelt/"):]
                dst.parent.mkdir(parents=True, exist_ok=True)
                # 959n F9: stream the member to disk (no second in-memory copy).
                with tf.extractfile(m) as src_f, open(dst, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f, 1 << 20)
                got.add(m.name)
        tar_path.unlink()   # scratch, never part of the installed snapshot
        want = {n for n in names if ".." not in Path(n).parts}
        if got != want:
            # 959dh F9: the archive does not carry the files its own tree lists: this candidate's
            # artifact is unusable (not a Git read error - the git command succeeded), so the
            # restore may fall through to the next-ranked candidate.
            raise GdeltArtifactInvalid("restore incomplete: %d of %d files"
                                       % (len(got), len(want)))
        for fn in ("matches.jsonl", "macro_matches.jsonl"):
            try:
                _gdelt_join_parts(out_stage, fn)
            except RuntimeError as e:
                # 959dh F9: a missing/altered/gapped part set is a confirmed artifact failure of
                # THIS candidate, never a reason to abandon every candidate.
                raise GdeltArtifactInvalid(str(e)) from e
        cfg_bounds = []
        for cfg_name in ("config.json", "macro_config.json"):
            cp = st_stage / cfg_name
            if cp.exists():
                c = json.loads(cp.read_text())
                if not isinstance(c, dict):
                    raise RuntimeError("restored %s is not an object" % cfg_name)
                if not isinstance(c.get("out"), str) or not c.get("out"):
                    # 959x F0: the filter refuses any config that differs
                    # from {digest, start, end, out}; a snapshot whose config
                    # lacks `out` could never resume. Reject before install
                    # (a compatible config only has its `out` rebound below).
                    raise GdeltRestoreMismatch(
                        "restored %s carries no out path" % cfg_name)
                if window is not None and ("start" in c) != ("end" in c):
                    # 959r F6: exactly one bound is not a window: it would
                    # slip past the check below (bounds recorded only when
                    # both exist). Reject before installing the snapshot;
                    # both absent stays the legacy sidecar fallback.
                    raise GdeltRestoreMismatch(
                        "restored %s carries exactly one window bound"
                        % cfg_name)
                if digests and cfg_name in digests:
                    # 959w F6: a same-window checkpoint built from other
                    # aliases/themes files must not install; the filter would
                    # refuse it later and the run would publish the refusal.
                    dkey, dwant = digests[cfg_name]
                    if c.get(dkey) != dwant:
                        raise GdeltRestoreMismatch(
                            "restored %s %s differs from the current filter "
                            "input digest" % (cfg_name, dkey))
                if window is not None and "start" in c and "end" in c:
                    # 959n F8: a checkpoint for another window must never be
                    # installed (the handler could publish it under THIS
                    # plan's bounds when the filter never runs to refuse it).
                    # 959ac-10: the raw values; a number is not the string
                    # the filter's config holds.
                    cfg_bounds.append((c["start"], c["end"]))
                elif window is not None:
                    # 959y F10: a config that omits both bounds contributes no
                    # window, and the filter would not refuse it; with a job
                    # window every present config must carry it, whatever its
                    # sibling provides.
                    raise GdeltRestoreMismatch(
                        "restored %s carries no window bounds" % cfg_name)
                c["out"] = out_abs
                if window is not None and digests and cfg_name in digests:
                    # 959y F10: after the out rebind the config must be the
                    # exact object the filter expects (digest, window, out).
                    dkey, dwant = digests[cfg_name]
                    exp = {dkey: dwant, "start": str(window[0]),
                           "end": str(window[1]), "out": out_abs}
                    if _gdelt_config_base(cfg_name, c, keep_out=True) != exp \
                            or not _gdelt_geo_version_ok(cfg_name, c):   # 1141
                        # 959ac-10: exact, no coercion
                        raise GdeltRestoreMismatch(
                            "restored %s differs from the config the filter "
                            "expects for this job" % cfg_name)
                cp.write_text(json.dumps(c, indent=1))
        if window is not None:
            want_w = (str(window[0]), str(window[1]))
            if any(b != want_w for b in cfg_bounds):
                raise GdeltRestoreMismatch(
                    "restored config window %s differs from job window %s..%s"
                    % (sorted({repr(b) for b in cfg_bounds}), want_w[0], want_w[1]))
            if not cfg_bounds:
                # 959u F3: a checkpoint with no window-bound config cannot be
                # resumed (the filter refuses to bind existing rows without a
                # config), and the published sidecar window is metadata, not
                # a substitute for config.json. Reject before installing.
                raise GdeltRestoreMismatch(
                    "restored checkpoint %s has no window-bound config.json "
                    "for window %s..%s" % (run_path, want_w[0], want_w[1]))
        # 959u F3: every channel that carries rows needs its own config,
        # whether or not a window was given.
        for fn, cfg_name, done_fn in (
                ("matches.jsonl", "config.json", "done.txt"),
                ("macro_matches.jsonl", "macro_config.json", "macro_done.txt")):
            mp = out_stage / fn
            if (st_stage / cfg_name).exists():
                continue
            if mp.exists() and mp.stat().st_size > 0:
                raise GdeltRestoreMismatch(
                    "restored checkpoint %s has %s rows but no %s"
                    % (run_path, fn, cfg_name))
            # 959ad-7: a channel with completion-marker entries needs its
            # config even when its matches file is zero bytes: the filter
            # refuses done entries without a config.
            dp = st_stage / done_fn
            if mp.exists() and dp.exists() \
                    and dp.read_text(encoding="utf-8").split():
                raise GdeltRestoreMismatch(
                    "restored checkpoint %s lists completed files in %s but has no %s"
                    % (run_path, done_fn, cfg_name))
        # 959ac-11: completed-file markers need their matches file. A
        # checkpoint with done names and no matches file would make the filter
        # skip those archives and silently omit their matches. A PRESENT
        # zero-byte file is a legitimate zero-row channel and is accepted.
        for done_fn, fn in (("done.txt", "matches.jsonl"),
                            ("macro_done.txt", "macro_matches.jsonl")):
            dp = st_stage / done_fn
            if dp.exists() and dp.read_text(encoding="utf-8").split() \
                    and not (out_stage / fn).exists():
                raise GdeltRestoreMismatch(
                    "restored checkpoint %s lists completed files in %s but has no %s"
                    % (run_path, done_fn, fn))
        for fn in ("matches.jsonl", "macro_matches.jsonl"):
            mp = out_stage / fn
            if mp.exists():
                # An interrupted tail is repaired on the staged copy first;
                # a complete malformed record still rejects the snapshot.
                # Records are LF-delimited bytes (str.splitlines() would
                # also split on U+2028 inside a valid record).
                _truncate_tail_bytes(mp)
                # 959n F9: validate record by record (binary file iteration
                # splits on LF only, like the old split(b"\n")), never the
                # whole file as a list.
                # 959aj-3: ONE contract for a complete malformed line: it is
                # KEPT verbatim (the filter's reconcile rule, and the staged
                # copy the timeout branch publishes keeps it too), so a
                # published run is always restorable. The restore therefore
                # no longer rejects a snapshot for such a line.
                with open(mp, "rb") as mf:
                    for rec in mf:
                        if rec.strip():
                            _txt = rec.decode("utf-8")   # non-UTF-8 is corruption: raises
                            try:
                                json.loads(_txt)
                            except ValueError:
                                pass   # a complete malformed line is kept
        if not _gdelt_retry_ledgers_ok(st_stage):
            # 959dd F15: a complete retry-ledger record that is not UTF-8 would be rejected by the
            # filter (safe=0) after installing; reject before the swap.
            raise GdeltRestoreMismatch(
                "restored checkpoint %s has a retry ledger or done_streams.txt the filter would "
                "reject (non-UTF-8 complete record or unrecognised stream value)"
                % run_path)
        (st_stage / GDELT_BINDING).write_text(
            json.dumps({"run": run_path, "mode": mode}))
        # Durability BEFORE the swap: fsync every restored match file, the
        # config/binding files, and each staged directory. Otherwise a host
        # crash can persist the binding and done.txt while the match bytes
        # are lost; the next run would skip the restore and the filter would
        # skip every file in done, silently omitting those matches.
        _fsync_tree(stage)
        # Commit: swap both directories; undo the first if the second fails.
        # The old state moves aside FIRST (a missing state forces a fresh
        # restore), the new OUTPUT is installed BEFORE the new state, so the
        # binding/done markers never exist without their matches.
        prev_st = stage / "prev-state"
        prev_out = stage / "prev-out"
        moved_st = moved_out = installed_out = installed_st = False
        try:
            if state_dir.exists():
                os.rename(state_dir, prev_st)
                moved_st = True
            if out_dir.exists():
                os.rename(out_dir, prev_out)
                moved_out = True
            os.rename(out_stage, out_dir)
            installed_out = True
            # 959m F6: persist the output install BEFORE the state install, so
            # a power loss cannot keep done.txt + binding without the matches.
            _fsync_dir(str(out_dir.parent))
            os.rename(st_stage, state_dir)
            installed_st = True
            # Every parent directory that gained or lost an entry.
            for d in {str(state_dir.parent), str(out_dir.parent), str(stage)}:
                _fsync_dir(d)
        except Exception:
            try:
                # Undo in reverse install order. The NEW state moves aside
                # first: a non-empty state_dir would make the rename of the
                # previous state over it fail. Output is installed before
                # state, so it is moved aside after the state.
                if installed_st and state_dir.exists():
                    os.rename(state_dir, st_stage)
                if installed_out and out_dir.exists():
                    os.rename(out_dir, out_stage)
                if moved_out:
                    os.rename(prev_out, out_dir)
                if moved_st:
                    os.rename(prev_st, state_dir)
                for d in {str(state_dir.parent), str(out_dir.parent), str(stage)}:
                    _fsync_dir(d)   # the rollback itself must be durable
            except Exception as e2:
                keep_stage = True   # the backups stay on disk
                # Rollback unconfirmed: whatever sits in state_dir may be the
                # new snapshot paired with the wrong output. Invalidate local
                # reuse (binding and done markers) so the next attempt
                # restores from the archive instead of skipping the restore.
                for fn in (GDELT_BINDING, "done.txt", "macro_done.txt"):
                    try:
                        (state_dir / fn).unlink(missing_ok=True)
                    except OSError:
                        pass
                raise GdeltRestoreRollbackFailed(str(stage)) from e2
            raise
        return str(run_path)
    finally:
        if not keep_stage:
            shutil.rmtree(stage, ignore_errors=True)


def _gkg_unfinished(out_text):
    """Count from the filter's last `gkg-filter-status unfinished=N
    absent=M` line; 0 when the line is absent (older filter)."""
    hits = re.findall(r"^gkg-filter-status unfinished=(\d+) absent=\d+\s*$",
                      out_text or "", re.M)
    return int(hits[-1]) if hits else 0


def run_gdelt_fetch(job, workdir):
    """Run a `gdelt-fetch` job: download the two real GDELT master
    lists and invoke scripts/gdelt_gkg_filter.py with the configured
    date range. Returns {"gdelt-fetch": status}. The master lists
    (about 270 MB, over GitHub's 100 MiB file limit) live in a
    temporary directory OUTSIDE workdir, so publish()'s copy of
    workdir can never carry them; the directory is removed on every
    return path.
    """
    import tempfile
    try:
        master_dir = Path(tempfile.mkdtemp(prefix="gdelt-master-"))
    except OSError:
        # 959n F10: nothing was touched yet; a retryable no-publish outcome
        # through execute()'s retry path instead of an escaping OSError.
        return {"gdelt-fetch": "setup-io-failed"}
    try:
        return _run_gdelt_fetch(job, workdir, master_dir)
    finally:
        shutil.rmtree(master_dir, ignore_errors=True)


# Incomplete = archived for resume but NOT queue-done. master-download-failed
# is transient (network) and is incomplete on purpose: marking it done would
# lose the job. "unfinished" = the filter left files neither done nor absent.
# Unknown resume state: nothing is published and the claim is released.
GDELT_NO_PUBLISH = ("archive-check-failed", "restore-rollback-failed",
                    "checkpoint-io-failed", "setup-io-failed",
                    "timeout-unbound",   # 959v F7
                    "master-download-unbound",   # 959x F6
                    # 959ad-4: master download failed AND the state/out pair is
                    # one restore refuses (done marks without their matches
                    # file): publishing it would make dispatch mark the job done
                    # from an unrestorable checkpoint. Distinct code (a design
                    # choice of mine): plain master-download-failed stays the
                    # publishable, retry-eligible outcome for a restorable pair.
                    "master-download-failed-unrestorable",
                    "summary-unreadable",   # 959ad-11
                    "local-state-mismatch",      # 959y F8
                    # 959am-8: a local-only checkpoint (no published snapshot to
                    # restore) lists completed archives without their matches
                    # file; the filter would skip them and publish an empty
                    # output. Nothing is published; a retry can restore.
                    "local-pair-incomplete",
                    # 959an-6: only the report write failed; the local checkpoint
                    # is safe and is kept (not quarantined) for the retry.
                    "report-io-failed",
                    # 959av av-11: the filter refused a legacy checkpoint (completed archive with no
                    # saved stream) until the operator migrates it. Nothing is published and the job
                    # is NOT done: the checkpoint is kept and the job stays open for a retry after
                    # migration (stall deferral applies). Other refusals stay terminal ("refused").
                    "checkpoint-migration-required",
                    "fixture-master-missing",    # 959ah-7
                    # 959o F7: the fetch never ran, so there is nothing to
                    # publish and the job is NOT done. Both are retryable with
                    # stall deferral: a missing predecessor may appear (archive
                    # lag); a mode mismatch needs the operator, and the stall
                    # limit defers it instead of publishing or marking done.
                    "resume-predecessor-missing", "resume-mode-mismatch",
                    # 1141 part C: free space below the restore + day footprint
                    # before anything is written. Retryable with stall deferral.
                    "disk-preflight-failed",
                    # 959cc F14: the filter group survived SIGTERM/SIGKILL on timeout, so a
                    # member could still write a checkpoint after a staging read: nothing is
                    # staged or published and no resume point is recorded; the job is retried.
                    "group-unreaped")
# 959o F4: any non-zero filter exit that is neither the checkpoint-I/O code
# nor an explicit refusal (SIGKILL 137, -9, a crash exit 1, an argparse exit 2)
# is "unexpected-exit-N": retryable, never published, never marked done.
GDELT_UNEXPECTED_PREFIX = "unexpected-exit-"


def _gdelt_no_publish(status):
    return status in GDELT_NO_PUBLISH or (
        isinstance(status, str) and status.startswith(GDELT_UNEXPECTED_PREFIX))


# 959o U1: the filter's checkpoint-error record, parsed from STDOUT only, one
# complete (newline-terminated) line, anchored at the line start. The LAST such
# record decides; no record means not safe.
_GDELT_CK_RE = re.compile(r"^gkg-filter-checkpoint-error safe=([01])(?: .*)?$")


def _gdelt_last_checkpoint_record(stdout_text):
    text = stdout_text or ""
    lines = text.split("\n")
    if not text.endswith("\n"):
        lines = lines[:-1]        # an unterminated trailing line is not a complete record
    last = None
    for line in lines:
        m = _GDELT_CK_RE.match(line)
        if m:
            last = m.group(1)
    return last


def _gdelt_migration_refusal_marked(stdout_text):
    """959av av-11: the filter's distinct legacy-checkpoint-migration refusal marker, one complete
    line. Only this marker maps to the no-publish, retryable outcome; the generic refusal stays terminal."""
    text = stdout_text or ""
    lines = text.split("\n")
    if not text.endswith("\n"):
        lines = lines[:-1]
    return "gkg-filter-migration-refusal" in lines


def _gdelt_refusal_marked(stdout_text):
    text = stdout_text or ""
    lines = text.split("\n")
    if not text.endswith("\n"):
        lines = lines[:-1]
    return "gkg-filter-refusal" in lines
GDELT_INCOMPLETE = ("budget-exhausted", "timeout", "unfinished",
                    "master-download-failed", "checkpoint-io-incomplete")

# Issue #1158 F9-C (part 1): a mid-run snapshot publishes as a CHECKPOINT,
# never as the run's own status. "budget-exhausted" means "this attempt used
# its whole budget and stopped"; a checkpoint published every 20 minutes
# inside a live run must never say that, or no reader can tell a finished
# window from a snapshot taken inside one.
GDELT_CHECKPOINT_STATUS = "checkpoint"


def gdelt_published_status(status, mid_run=False):
    """The status a published run manifest records.

    mid_run=True is a snapshot taken while the fetch is still running: the
    published status is ALWAYS GDELT_CHECKPOINT_STATUS, whatever the run's own
    status is (budget-exhausted included). mid_run=False passes the run's
    status through unchanged.
    """
    if mid_run:
        return GDELT_CHECKPOINT_STATUS
    return status


def _gdelt_checkpoint_guard(manifest):
    """Issue #1158 F9-C part 1: enforce the checkpoint rule where a manifest
    becomes an archived run.

    A manifest that declares itself a mid-run snapshot (manifest["checkpoint"]
    truthy) has its gdelt-fetch status FORCED to GDELT_CHECKPOINT_STATUS. It is
    a force, not a check: a caller that forgot to set the status, or set the
    run's own status by mistake, still cannot archive a checkpoint that reads
    as budget-exhausted. A manifest without the marker is returned unchanged.
    """
    if not isinstance(manifest, dict) or not manifest.get("checkpoint"):
        return manifest
    tools = manifest.get("tools")
    if not isinstance(tools, dict):
        tools = {}
        manifest["tools"] = tools
    tools["gdelt-fetch"] = GDELT_CHECKPOINT_STATUS
    return manifest

# Issue #1158 F9-C (part 2): PERIODIC CHECKPOINT PUBLICATION.
#
# A long gdelt-fetch window publishes nothing until it ends, so a run that
# dies or overruns its push leaves the archive at the previous window. The
# publisher below archives a mid-run snapshot every GDELT_CHECKPOINT_INTERVAL
# seconds. Three rules make that safe:
#   - the snapshot carries the CHECKPOINT status (part 1's guard forces it),
#     so it can never read as a finished attempt;
#   - a published checkpoint is a RESUME POINT, never completion: every
#     completion decision asks gdelt_is_finished_status(), which excludes it;
#   - checkpoint publication and the final publication share _GDELT_PUBLISH_LOCK,
#     because both drive the one archive-push checkout.
GDELT_CHECKPOINT_INTERVAL_SECONDS = 20 * 60
# A checkpoint must never hold the archive against the FINAL publication: it
# acquires the shared lock with a bound and skips that checkpoint loudly when
# the lock is busy. The final publication acquires unbounded - it must win.
GDELT_CHECKPOINT_LOCK_TIMEOUT_SECONDS = 60
_GDELT_PUBLISH_LOCK = _threading.Lock()


def gdelt_is_finished_status(status):
    """True only for a published run status that COUNTS AS A FINISHED attempt.

    An incomplete status is not finished (it is a resume point), and neither is
    GDELT_CHECKPOINT_STATUS: a checkpoint is a snapshot taken inside a live run,
    so treating it as completion would mark a job done while its window is still
    being fetched. Any other status keeps the meaning it had before this rule,
    including a legacy run that records none."""
    return status not in GDELT_INCOMPLETE and status != GDELT_CHECKPOINT_STATUS


def _gdelt_checkpoint_manifest(state_dir, out_dir, counts):
    """The manifest a mid-run snapshot publishes: the checkpoint marker plus
    the counts as of the snapshot. publish()'s guard forces the status, and it
    is set here too so a reader of the staged copy sees the same value."""
    tools = {"gdelt-fetch": gdelt_published_status(GDELT_CHECKPOINT_STATUS,
                                                   mid_run=True)}
    return {"checkpoint": True,
            "worker": os.uname().nodename,
            "started": now(),
            "tools": tools,
            "gdelt_fetch": counts}


def _gdelt_checkpoint_stage(workdir, state_dir, out_dir):
    """Stage one mid-run snapshot under workdir's parent (never inside workdir,
    so publish()'s own staging and the final run copy never see it).

    The match files are copied through the SAME trimming the final publish uses
    (_gdelt_copy_matches_trimmed with _gdelt_done_names), so a checkpoint drops
    an unterminated tail and rows whose archive has no completion marker exactly
    as a finished run would. Returns (stage_dir, manifest), or (None, None) when
    there is nothing to publish yet (no match rows and no done markers)."""
    state_dir = Path(state_dir)
    out_dir = Path(out_dir)
    done = _gdelt_count_markers(state_dir / "done.txt") \
        if (state_dir / "done.txt").exists() else 0
    macro_done = _gdelt_count_markers(state_dir / "macro_done.txt") \
        if (state_dir / "macro_done.txt").exists() else 0
    stage = None
    try:
        stage = Path(tempfile.mkdtemp(prefix="gdelt-checkpoint-",
                                      dir=str(Path(workdir).parent)))
        state_copy = stage / "gdelt-state"
        state_copy.mkdir(parents=True, exist_ok=True)
        # Round 2: the full restore state, not a subset. done_streams.txt and the
        # .unreconciled sidecars decide whether the filter may skip completed
        # archives at all (a missing sidecar is "unknown", not "reconciled"), so a
        # checkpoint without them is not a faithful resume point. absent_urls.txt
        # and the restored-from binding are part of the same state.
        for name in ("config.json", "macro_config.json", "mode.json",
                     "done.txt", "macro_done.txt", "absent.txt",
                     "transient.txt", GDELT_BINDING, "done_streams.txt",
                     "absent_urls.txt", "done.txt.unreconciled",
                     "macro_done.txt.unreconciled"):
            src = state_dir / name
            if src.exists():
                shutil.copyfile(src, state_copy / name)
        gdir = stage / "gdelt"
        gdir.mkdir(parents=True, exist_ok=True)
        # The run's own sidecar (mode/window record) rides next to the match
        # files in a published run, so a checkpoint carries it too: without it a
        # restore cannot tell which window the snapshot belongs to.
        sidecar = Path(workdir) / "gdelt" / "gdelt_fetch.json"
        if sidecar.exists():
            shutil.copyfile(sidecar, gdir / "gdelt_fetch.json")
        counts = {"files_done": done, "macro_files_done": macro_done,
                  "status": GDELT_CHECKPOINT_STATUS}
        rows = 0
        for fn, dfn in (("matches.jsonl", "done.txt"),
                        ("macro_matches.jsonl", "macro_done.txt")):
            src = out_dir / fn
            if not src.exists():
                continue
            n = _gdelt_copy_matches_trimmed(src, gdir / fn,
                                            _gdelt_done_names(state_dir, dfn))
            rows += n
            if fn == "matches.jsonl":
                counts["matches"] = n
            else:
                counts["macro_matches"] = n
        counts.setdefault("matches", 0)
        counts.setdefault("macro_matches", 0)
        if not rows and not done and not macro_done:
            shutil.rmtree(stage, ignore_errors=True)
            return None, None
        manifest = _gdelt_checkpoint_manifest(state_dir, out_dir, counts)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=1))
        return stage, manifest
    except BaseException:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        raise


def gdelt_checkpoint_publish(job, workdir, state_dir, out_dir, publish_fn=None):
    """Publish ONE mid-run checkpoint. Returns the archive SHA, or None when
    there was nothing to snapshot or the publication failed. It never marks the
    job done and never touches the run's own workdir state: the final
    publication and the completion path own both."""
    stage, manifest = _gdelt_checkpoint_stage(workdir, state_dir, out_dir)
    if stage is None:
        return None
    try:
        # Bounded acquisition: when the final publication (or another checkpoint)
        # holds the archive, this checkpoint is SKIPPED, loudly, and the run keeps
        # fetching. Waiting here would let a checkpoint hold up the run's own end.
        if not _GDELT_PUBLISH_LOCK.acquire(timeout=GDELT_CHECKPOINT_LOCK_TIMEOUT_SECONDS):
            print(f"gdelt-checkpoint {job.get('id')}: archive busy for "
                  f"{GDELT_CHECKPOINT_LOCK_TIMEOUT_SECONDS}s; this checkpoint is "
                  "skipped, the next interval retries", flush=True)
            return None
        try:
            return (publish_fn or publish)(job, stage, manifest)
        finally:
            _GDELT_PUBLISH_LOCK.release()
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _gdelt_checkpoint_loop(job, workdir, state_dir, out_dir, stop_event,
                           interval=None, publish_fn=None):
    """Publish a checkpoint every `interval` seconds until stop_event is set.
    A failed checkpoint publication is logged and the loop continues: the run
    is still in flight and the next interval may succeed."""
    interval = GDELT_CHECKPOINT_INTERVAL_SECONDS if interval is None else interval
    while not stop_event.wait(interval):
        if stop_event.is_set():   # the run finished while we waited
            return
        try:
            sha = gdelt_checkpoint_publish(job, workdir, state_dir, out_dir,
                                           publish_fn=publish_fn)
            print(f"gdelt-checkpoint {job.get('id')}: "
                  f"{'published ' + sha[:12] if sha else 'nothing to publish'}",
                  flush=True)
        except Exception as exc:   # noqa: BLE001 - the run must keep fetching
            print(f"gdelt-checkpoint {job.get('id')}: publish failed: "
                  f"{type(exc).__name__}: {exc}", flush=True)


def _gdelt_state_window_bound(state_dir, start, end, digests=None, out_dir=None,
                              check_done_pairs=True):
    """959v F7: True only when the state dir holds a readable config.json or
    macro_config.json and every config present carries this job's window.
    959y F13: and every config present carries the CURRENT input digest
    (aliases for config.json, themes for macro_config.json); an unreadable
    input or a missing/mismatched digest is not bound."""
    if digests is None:
        try:
            digests = _gdelt_input_digests()
        except OSError:
            return False
    if not _gdelt_local_state_compatible(state_dir, (start, end), digests,
                                         out_dir):
        return False
    bounds = []
    for name in ("config.json", "macro_config.json"):
        cp = Path(state_dir) / name
        if not cp.exists():
            continue
        try:
            c = json.loads(cp.read_text())
            bounds.append((str(c["start"]), str(c["end"])))
        except (OSError, ValueError, KeyError, TypeError):
            return False
    # 959aa N4: restore (959u F3) requires every channel that carries rows
    # to have its OWN config, so the publish side requires the same: a
    # non-empty matches.jsonl needs config.json, a non-empty
    # macro_matches.jsonl needs macro_config.json. Otherwise a macro-only
    # state would publish as timeout and be unrestorable.
    if out_dir is not None:
        for fn, cfg_name in (("matches.jsonl", "config.json"),
                             ("macro_matches.jsonl", "macro_config.json")):
            try:
                mp = Path(out_dir) / fn
                has_rows = mp.exists() and mp.stat().st_size > 0
            except OSError:
                return False
            if has_rows and not (Path(state_dir) / cfg_name).exists():
                return False
    # 959ae-8: the restore rule per channel (959ad-7 / 959ac-11): completion
    # markers need the channel's config AND its matches file (a present
    # zero-byte matches file is fine when the config is valid). Applied here so
    # every publication check refuses what restore would refuse, including the
    # timeout path. check_done_pairs=False leaves the case to the master-failure
    # caller, whose own check returns its distinct -unrestorable code.
    for done_fn, cfg_name, fn in ((
            ("done.txt", "config.json", "matches.jsonl"),
            ("macro_done.txt", "macro_config.json", "macro_matches.jsonl"))
            if check_done_pairs else ()):
        try:
            dp = Path(state_dir) / done_fn
            if not (dp.exists() and dp.read_text(encoding="utf-8").split()):
                continue
            if not (Path(state_dir) / cfg_name).exists():
                return False
            if out_dir is not None \
                    and not (Path(out_dir) / fn).exists():
                return False
        except (OSError, ValueError):
            return False
    return bool(bounds) and all(b == (str(start), str(end)) for b in bounds)


GDELT_CHECKPOINT_IO_RC = 75   # scripts/gdelt_gkg_filter.CHECKPOINT_IO_EXIT


GDELT_ALLOWED_HOST = "data.gdeltproject.org"   # scripts/gdelt_gkg_filter.ALLOWED_HOST


def _gdelt_entry_stream(base):
    """GDELT listing identifier: translation archives are named
    <ts>.translation.gkg.csv.zip, English ones <ts>.gkg.csv.zip."""
    return "translation" if base.endswith(".translation.gkg.csv.zip") else "english"


def _validate_master_file(path, label="", stream=None, window=None):
    """Validate a downloaded master list line by line (no full read into
    memory): non-empty, UTF-8, every non-blank line `size md5 url`.
    959p F4: when `stream` ("english" or "translation") is given, every
    recognisable GKG entry must belong to that stream, so a swapped listing
    is refused. This is separate from the window check (a valid listing
    with no entries in the window still passes).
    959r F5: when `window` (start, end 14-digit timestamps) is given, two
    entries with the same in-window basename and different EFFECTIVE urls
    (http normalised to https, as fetch() does) are refused, so the job
    stays on the download retry path instead of reaching the filter's
    marked refusal after a publish. Equivalent http/https duplicates pass.
    1124: a record that is not `size md5 url` is skipped the way list_files
    skips it (959w F1) when it names no in-window archive, because the live
    listings carry such lines (a bare directory URL, years out of window). A
    malformed record that DOES name an in-window archive is unresolved work
    and still refuses the listing."""
    n = gkg = 0
    eff_by_base = {}
    with open(path, "rb") as f:
        for raw in f:
            line = raw.decode("utf-8")
            if not line.strip():
                continue
            fld = line.split()
            if len(fld) != 3 or not fld[0].isdigit() or "/" not in fld[2]:
                # 1124: the live listings carry malformed records (a bare
                # directory URL with no size and no checksum). list_files skips
                # any line whose field count is not 3 and records an in-window
                # archive name as unresolved work (959w F1), so a malformed
                # record out of window is skipped here too; one that names an
                # in-window archive still refuses the listing.
                _inwin = False
                if window is not None:
                    for _tok in fld:
                        try:
                            _mb = urlsplit(_tok).path.rsplit("/", 1)[-1]
                        except ValueError:
                            _mb = _tok.split("#", 1)[0].split("?", 1)[0].rsplit("/", 1)[-1]
                        _mt = _mb.split(".")[0]
                        if (_mb.endswith(".gkg.csv.zip") and _mt.isdigit()
                                and len(_mt) == 14
                                and str(window[0]) <= _mt <= str(window[1])):
                            _inwin = True
                            break
                if _inwin:
                    raise ValueError(
                        "master listing has a malformed record for an "
                        "in-window archive: %s" % label)
                continue
            n += 1
            # A recognisable GKG archive entry (any date, so a valid master
            # whose entries all fall outside the window still passes):
            # <14-digit timestamp>.<...>.gkg.csv.zip, as list_files selects.
            # 959aa N2: the identity comes from the parsed URL PATH (what
            # fetch() requests), as in the filter. A '#' fragment or '?' tail
            # that makes the text after the last slash look like a GKG name
            # (or hides the path's own name) is refused.
            # 959ah-5: the filter's misplaced-archive check. An in-window archive
            # URL in the size or checksum field means the record is malformed
            # (the filter counts it unresolved and returns unfinished forever),
            # so it is refused at validation.
            if window is not None:
                for _tok in fld[:2]:
                    try:
                        _tb = urlsplit(_tok).path.rsplit("/", 1)[-1]
                    except ValueError:
                        _tb = _tok.split("#", 1)[0].split("?", 1)[0].rsplit("/", 1)[-1]
                    _tt = _tb.split(".")[0]
                    if (_tb.endswith(".gkg.csv.zip") and _tt.isdigit() and len(_tt) == 14
                            and str(window[0]) <= _tt <= str(window[1])):
                        raise ValueError(
                            "master listing has an archive URL in the size or "
                            "checksum field: %s" % label)
            _raw = fld[2].rsplit("/", 1)[-1]
            try:
                _pu = urlsplit(fld[2])
                base = _pu.path.rsplit("/", 1)[-1]
                _ref_base = base   # the fragment-refusal check keeps its own input
            except ValueError:
                # 959ag-6: the unparseable-URL fallback strips the query and
                # fragment from the FULL URL first, then takes the basename (the
                # filter's url_name order), so a query ending in /x is not the name.
                base = fld[2].split("#", 1)[0].split("?", 1)[0].rsplit("/", 1)[-1]
                _ref_base = _raw   # as before: the fragment check does not fire here
            # 959af-6: a trailing "#/" leaves _raw empty, so the parsed basename
            # decides: a recognised GKG name carrying any fragment is refused.
            _gkg_named = (_ref_base.endswith(".gkg.csv.zip")
                          and _ref_base.split(".")[0].isdigit())
            if "#" in fld[2] and (_raw != _ref_base) and \
                    (_raw.split("#")[0] != "" or _gkg_named) and \
                    (_raw.split(".")[0].isdigit() or base.endswith(".gkg.csv.zip")
                     or "gkg.csv.zip" in _raw or _gkg_named):
                raise ValueError(
                    "master listing entry has a fragment that changes its "
                    "apparent identity: %s" % label)
            ts = base.split(".")[0]
            if base.endswith(".gkg.csv.zip") and ts.isdigit() and len(ts) == 14:
                # 959m F7: only an entry fetch() will accept counts (scheme
                # http/https and the GDELT host); a bare path does not.
                u = urlsplit(fld[2])
                if not (u.scheme in ("http", "https")
                        and u.netloc == GDELT_ALLOWED_HOST):
                    # 959q F2: a GKG entry fetch() would refuse (bare path,
                    # other host or scheme) stays in the listing the filter
                    # reads and would raise mid-run: refuse the listing.
                    raise ValueError(
                        "master listing entry is not an http(s) %s URL: %s"
                        % (GDELT_ALLOWED_HOST, label))
                if True:
                    if stream is not None and _gdelt_entry_stream(base) != stream:
                        raise ValueError(
                            "master listing entry belongs to the %s stream, "
                            "expected %s: %s" % (_gdelt_entry_stream(base), stream, label))
                    gkg += 1
                    if window is not None and \
                            str(window[0]) <= ts <= str(window[1]):
                        # 959ai-10: the filter rejects EVERY fragment on an in-window
                        # GKG URL, so refuse it here from the parsed path whatever
                        # the text after the last slash looks like (a fragment that
                        # repeats the archive basename made _raw == _ref_base and
                        # slipped past the check above). Without the fragment the
                        # same URL stays accepted.
                        if "#" in fld[2]:
                            raise ValueError(
                                "master listing entry has a fragment on an in-window "
                                "archive URL: %s" % label)
                        eff = _gdelt_eff_url(fld[2])   # 959ac-12: the filter's normalisation
                        if eff_by_base.setdefault(base, eff) != eff:
                            raise ValueError(
                                "master listing names %s twice with "
                                "different URLs: %s" % (base, label))
    if n == 0:
        raise ValueError("empty master listing: %s" % label)
    if gkg == 0:
        raise ValueError("master listing has no GKG archive entries: %s" % label)
    return n


def _gdelt_eff_url(url):
    """959ac-12: the URL the filter's fetch() actually requests, the same
    normalisation as gdelt_gkg_filter.eff_url (the scheme is compared
    case-insensitively and http is upgraded to https), so a listing that
    repeats one archive as HTTPS:// and https:// is one effective URL. A test
    pins this copy against the filter's function."""
    try:
        sch = urlsplit(url).scheme
    except ValueError:
        return url
    if sch in ("http", "https") and url[:len(sch)].lower() == sch:
        return "https" + url[len(sch):]
    return url


# 1141 part B: the pre-download outcomes that mean the LOCAL pair itself is
# unusable (stale for this job, or half-swapped by a failed restore), where a
# clean re-initialisation is the truthful recovery. The refusals that encode a
# deliberate safety decision about a PUBLISHED run stay refusals: a mode/window
# mismatch on the job's own run or an operator's --resume-from predecessor, an
# unreadable archive (continuing could publish a stale checkpoint over a newer
# one) and a missing predecessor (the archive may still catch up).
GDELT_SELF_HEAL_STATUSES = ("local-state-mismatch", "restore-rollback-failed")
# 1141 part C: preflight footprint. A max day is 192 slots x 10 MB (cycle-1
# sample max 8.9 MB); the two master listings measured ~270 MB.
GDELT_DAY_FOOTPRINT_BYTES = 192 * 10 * 1024 * 1024
GDELT_MASTER_LIST_BYTES = 300 * 1024 * 1024


def _gdelt_picked_id(picked):
    return picked[0] if picked else None


def _gdelt_self_heal(job_id, state_dir, out_dir, status, picked_id):
    """1141 part B: quarantine the local state/output pair aside (evidence is
    kept, never silently deleted), re-initialise both empty, reset the
    progress baseline, and let the run continue as a truthful fresh start
    (done.txt begins empty and lists only what the re-run re-processes).
    Loop guard: ONE heal per (status, picked) signature, recorded in a marker
    beside the state dir; a repeat of the same signature returns None so the
    caller takes the classic fast-fail — a deterministically unrestorable
    checkpoint must not re-download its whole listing every cycle."""
    if status not in GDELT_SELF_HEAL_STATUSES:
        return None
    state_dir, out_dir = Path(state_dir), Path(out_dir)
    marker = state_dir.parent / ".gdelt-selfheal.json"
    try:
        prev = json.loads(marker.read_text()) if marker.exists() else None
    except (OSError, ValueError):
        prev = None
    if isinstance(prev, dict) and prev.get("job") == job_id \
            and prev.get("status") == status and prev.get("picked") == picked_id:
        return None
    ts = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    try:
        for d in (state_dir, out_dir):
            if d.exists():
                d.rename(d.parent / (d.name + ".quarantine-" + ts))
        _makedirs_durable(state_dir)
        _makedirs_durable(out_dir)
        marker.write_text(json.dumps({"job": job_id, "status": status,
                                      "picked": picked_id, "at": ts}))
        # the re-run starts from nothing: reset the progress baseline so its
        # catch-up counts as progress instead of a fourth no-progress strike.
        _pp = _gdelt_progress_path(job_id)
        _pp.parent.mkdir(parents=True, exist_ok=True)
        _write_receipt(_pp, json.dumps({"total": 0, "stalls": 0,
                                        "deferred_until": 0}))
    except OSError:
        return None
    print("gdelt-fetch: self-heal after %s: state/output quarantined "
          "(gdelt-state.quarantine-%s, gdelt-out.quarantine-%s), "
          "re-initialised clean" % (status, ts, ts), flush=True)
    return True


def _gdelt_artifact_bytes(arch, picked):
    """1141 part C: best-effort byte size of a picked candidate's published
    artifact (the restore stages a copy of it). Any read failure is 0 — the
    preflight then measures against the day footprint alone."""
    if not picked:
        return 0
    try:
        run_path, names = picked
        out = _git_out(arch, "ls-tree", "-r", "--long", GDELT_RESTORE_REF,
                       "--", run_path)
        want = set(names)
        total = 0
        for line in out.decode("utf-8", "replace").splitlines():
            fld = line.split(None, 4)
            if len(fld) == 5 and fld[4] in want and fld[3].isdigit():
                total += int(fld[3])
        return total
    except Exception:   # noqa: BLE001 - a sizing failure must not block a run
        return 0


def _gdelt_disk_preflight(state_dir, master_dir, arch=None, picked=None):
    """1141 part C: before any restore or download, clear stale scratch from
    crashed/prior runs (staged restores beside the state dir, master-list
    tempdirs except THIS run's) and require free space for the candidate's
    staging copy plus one max day's downloads plus the two master listings.
    Returns the distinct status "disk-preflight-failed" on genuine shortage,
    None otherwise."""
    parent = Path(state_dir).parent
    for stage in parent.glob(".gdelt-restore-*"):
        if not stage.is_dir():
            continue
        # 1143: a stage holding a failed restore's previous checkpoint is
        # EVIDENCE, not scratch (the rollback kept prev-state/prev-out there and
        # _gdelt_self_heal quarantined only the canonical pair). Move it out of
        # the .gdelt-restore-* namespace — the same idiom as the self-heal
        # quarantine — so no later preflight deletes it. Ordinary stale stages
        # stay on the removal path.
        if (stage / "prev-state").exists() or (stage / "prev-out").exists():
            try:
                stage.rename(parent / (".gdelt-kept" + stage.name[len(".gdelt"):]))
                continue
            except OSError:
                pass
        shutil.rmtree(stage, ignore_errors=True)
    try:
        import tempfile as _tf
        tmp = Path(_tf.gettempdir())
        current = os.path.realpath(str(master_dir)) if master_dir is not None else None
        for d in tmp.glob("gdelt-master-*"):
            if not d.is_dir():
                continue
            if current is not None and os.path.realpath(str(d)) == current:
                continue
            shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass
    required = (_gdelt_artifact_bytes(arch, picked)
                + GDELT_DAY_FOOTPRINT_BYTES + GDELT_MASTER_LIST_BYTES)
    try:
        free = shutil.disk_usage(str(parent)).free
    except OSError:
        return None   # an unreadable mount takes the existing setup-io path
    if free < required:
        return "disk-preflight-failed"
    return None


def _run_gdelt_fetch(job, workdir, master_dir):
    # Issue #381: job_text() — never feed raw untrusted job text.
    plan = parse_gdelt_fetch_job(job_text(job))
    run_dir = Path(workdir) / "gdelt"
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return {"gdelt-fetch": "setup-io-failed"}
    if plan is None:
        return {"gdelt-fetch": "bad-job"}

    start = plan["start"]
    end = plan["end"]
    mode = plan["mode"]
    workers = plan["workers"]
    budget = plan["budget_seconds"]

    # State/out dirs are fixed so re-queued jobs resume.
    state_dir = Path(workdir) / "gdelt-state"
    out_dir = Path(workdir) / "gdelt-out"
    try:
        _makedirs_durable(state_dir)
        _makedirs_durable(out_dir)
        # 959m F8: the workdir entry itself lives in its parent (OUT).
        _fsync_dir(str(Path(workdir).parent))
    except OSError:
        # Setup failed before any checkpoint was touched: a no-publish,
        # retryable outcome through execute()'s retry path.
        return {"gdelt-fetch": "setup-io-failed"}

    # (c) Restore the previous run's state AND match output from the
    # REMOTE archive branch only. The local archive-push checkout can
    # carry residue from a failed publish() (commit or push failed, run
    # dir left behind), so it is never enumerated: candidates come from
    # the fetched origin/archive tree, and a successor on another
    # checkout sees exactly what a published run left.
    # A local done.txt no longer skips the remote check: another worker may
    # have advanced the same job. The local checkpoint is bound
    # (restored-from.json) to the published run it represents; the fast
    # path is kept only when that is still the latest compatible run.
    mismatch = None
    picked = None   # 1141: the self-heal signature names the candidate it healed past
    missing_pred = False
    rollback_failed = False
    lookup_failed = False
    arch = ROOT / "archive-push"
    url = _archive_url()   # 959y F11: env, else the bus checkout's origin
    archive_configured = arch.exists() or bool(url)
    fetched = False
    for _attempt in range(2):   # one retry of the archive lookup
        try:
            if not arch.exists() and url:
                _archive_clone_staged(url, arch)     # 959av av-10: staged, verified, then renamed
            if arch.exists():
                # 959at at-11: a plain directory inside a developer checkout resolves to the
                # PARENT repository; fetching there would read the parent's origin/archive.
                # An archive that is not its own worktree is an unknown archive result
                # (the lookup-failed path), never a missing checkpoint.
                if not _archive_is_own_worktree(arch):
                    fetched = False
                else:
                    fr = sh(f"git -C {shlex.quote(str(arch))} fetch origin "
                            "+refs/heads/archive:refs/remotes/origin/archive",
                            timeout=180)
                    fetched = (fr.returncode == 0)
        except Exception:
            fetched = False
        if fetched:
            break
    if plan["resume_from"] and not archive_configured:
        # 959q F1: an explicit --resume-from predecessor cannot be looked up
        # without an archive: never run it as a silent fresh start.
        lookup_failed = True
    if archive_configured and not fetched:
        # Unknown resume state: never continue (and publish a possibly
        # stale checkpoint over a newer one). Fresh starts stay valid only
        # when a SUCCESSFUL lookup finds no checkpoint, or no archive is
        # configured at all.
        lookup_failed = True
    if fetched:
        try:
            # The job's OWN published run wins (a same-id retry resumes
            # itself); the --resume-from predecessor is only the fallback
            # when the job has no published run yet, and its recorded
            # mode must be present and equal to this job's.
            try:
                try:
                    _pk_dg = _gdelt_input_digests()   # 959dd F11: stale-digest runs are not candidates
                except OSError:
                    _pk_dg = None   # unreadable inputs: the existing digest handling below reports it
                # 959dh F9: the whole ranking is taken here so the restore can fall through to the
                # next-ranked candidate when the best one's stored artifact is unusable.
                # 959cr-4: an incompatible OWN run is recorded but no longer skips the explicit
                # --resume-from predecessor: the operator named a restore point for this plan, and
                # the own run was only ever preferred, not required. A predecessor that restores
                # clears the recorded mismatch; one that is itself incompatible or absent keeps it.
                src, picked, _cands = job["id"], None, []
                try:
                    src, _cands = job["id"], _gdelt_pick_published_ranked(
                        arch, job["id"], mode, window=(start, end), digests=_pk_dg)
                    picked = _cands[0] if _cands else None
                except GdeltRestoreMismatch as e:
                    mismatch = str(e)
                    _cands = []
                if picked is None and plan["resume_from"]:
                    src = plan["resume_from"]
                    _cands = _gdelt_pick_published_ranked(arch, src, mode,
                                                          strict=True,
                                                          window=(start, end), digests=_pk_dg)
                    picked = _cands[0] if _cands else None
                    if picked is None:
                        missing_pred = True
                    else:
                        mismatch = None
            except GdeltRestoreMismatch as e:
                mismatch = str(e)
                picked, _cands = None, []
            if picked is not None:
                # 959af-7: a completed marker alone is not a checkpoint; the
                # matches file (zero bytes is valid) must exist with it.
                local = ((state_dir / "done.txt").exists()
                         and (out_dir / "matches.jsonl").exists())
                # 959ah-6: the macro channel's mirror of the rule above. A
                # non-empty macro_done.txt needs macro_matches.jsonl too, or the
                # filter skips those files and starts an EMPTY macro file.
                if local:
                    try:
                        _md = state_dir / "macro_done.txt"
                        _macro_listed = _md.exists() and bool(_md.read_text(errors="replace").split())
                    except OSError:
                        _macro_listed = True
                    if _macro_listed and not (out_dir / "macro_matches.jsonl").exists():
                        local = False
                    # 959ai-9: the channel configs are part of the checkpoint too,
                    # per channel, mirroring the matches rule: a surviving marker
                    # file without its config makes the filter refuse a rebind or
                    # trust old markers under a fresh config. Restore instead.
                    if local and not (state_dir / "config.json").exists():
                        local = False
                    if local and _macro_listed and not (state_dir / "macro_config.json").exists():
                        local = False
                # 959x F8: the binding is only a run id. The local config
                # pair must still match the job window and the current
                # input digests, or the filter refuses it later and the
                # refusal is published and marked done. A stale local pair
                # falls through to the published snapshot, whose restore
                # applies the same checks (mismatch: no publish).
                # 959dh F10: the local checkpoint must also have been produced by THIS mode.
                if local and not _gdelt_local_state_compatible(
                        state_dir, (start, end), _gdelt_input_digests(),
                        out_dir, mode=mode):
                    local = False
                if not (local and _gdelt_binding(state_dir) == picked[0]):
                    # 1141 part C: stale scratch is cleared and room for the
                    # staging copy + one max day + the master listings is
                    # required BEFORE any restore write.
                    _pf = _gdelt_disk_preflight(state_dir, master_dir,
                                                arch=arch, picked=picked)
                    if _pf:
                        try:
                            (run_dir / "gdelt-fetch.log").write_text(
                                "%s: free space below the restore + day "
                                "footprint, nothing published\n" % _pf)
                        except OSError:
                            pass
                        return {"gdelt-fetch": _pf}
                    _gdelt_restore_remote(arch, src, state_dir, out_dir,
                                          mode=mode, picked=picked,
                                          window=(start, end),
                                          digests=_gdelt_input_digests(),
                                          candidates=_cands)
        except GdeltRestoreRollbackFailed:
            rollback_failed = True
        except GdeltRestoreMismatch as e:
            # 959n F8: refused BEFORE install; nothing published.
            mismatch = str(e)
        except Exception:
            # ANY other failure in this block (the pick, an explicit
            # --resume-from lookup after the own-ID lookup bound picked, or
            # the staged restore) is an unknown resume state: continuing
            # with unchanged local state could publish it as the newest
            # checkpoint.
            lookup_failed = True
    if rollback_failed or lookup_failed:
        status = ("restore-rollback-failed" if rollback_failed
                  else "archive-check-failed")
        # 1141: a rollback failure means the local pair could not be replaced;
        # quarantine it and continue as a clean fresh start instead of burning
        # a stall strike. An unreadable ARCHIVE (lookup_failed) is not healed:
        # continuing could publish a stale checkpoint over a newer one.
        if rollback_failed and _gdelt_self_heal(
                job["id"], state_dir, out_dir, status, _gdelt_picked_id(picked)):
            pass
        else:
            try:   # 959p F3: diagnostics are best-effort, the status always returns
                (run_dir / "gdelt-fetch.log").write_text(
                    "%s: not continuing, nothing published\n" % status)
            except OSError:
                pass
            return {"gdelt-fetch": status}
    if mismatch or missing_pred:
        status = ("resume-mode-mismatch" if mismatch
                  else "resume-predecessor-missing")
        try:   # 959p F3: best-effort, original no-publish status always returns
            (run_dir / "gdelt-fetch.log").write_text(
                "%s: %s\n" % (status, mismatch or plan["resume_from"]))
        except OSError:
            pass
        return {"gdelt-fetch": status}

    # 959dh F10: bind the local checkpoint to the MODE that produced it. state_dir/out_dir are
    # fixed per job id so a re-queued job resumes, but nothing recorded which mode wrote them, so a
    # job re-queued with another mode (fixtures -> live, or the reverse) reused the other mode's
    # checkpoint and its rows. The record is written ONCE and never overwritten: a checkpoint
    # already bound to a different mode is refused by the check below (local-state-mismatch,
    # nothing published) instead of being relabelled for the new mode.
    try:
        _state_mode = _gdelt_state_mode(state_dir)
    except (OSError, ValueError):
        _state_mode = _UNSET   # unreadable record: the compatibility check below refuses
    if _state_mode is None:
        try:
            _write_receipt(Path(state_dir) / GDELT_STATE_MODE, json.dumps({"mode": mode}))
        except OSError:
            return {"gdelt-fetch": "setup-io-failed"}

    # 959y F8: whatever state_dir holds NOW (a restored snapshot, a kept local
    # checkpoint, or a local-only one when no run was published) must match
    # the job window and the current input digests BEFORE any download or the
    # filter: the filter refuses a stale pair and that refusal would be
    # published and marked done. Fresh starts (no config) stay valid.
    try:
        _local_ok = _gdelt_local_state_compatible(
            state_dir, (start, end), _gdelt_input_digests(), out_dir, mode=mode)
        _local_err = None
    except OSError as e:
        _local_ok, _local_err = False, e
    if _local_ok and _gdelt_unbound_rows(state_dir, out_dir):
        _local_ok = False   # 959ar-6: no published pair was restored over the unbound rows
    if not _local_ok:
        status = "setup-io-failed" if _local_err else "local-state-mismatch"
        # 1141: a stale local checkpoint (window/digest/config mismatch) is
        # quarantined and the run restarts from clean state; an I/O error
        # reading it is not healed (the mount is the problem).
        if not _local_err and _gdelt_self_heal(
                job["id"], state_dir, out_dir, status, _gdelt_picked_id(picked)):
            # the fresh pair carries no mode record: bind it to THIS run's mode
            try:
                _write_receipt(Path(state_dir) / GDELT_STATE_MODE,
                               json.dumps({"mode": mode}))
            except OSError:
                return {"gdelt-fetch": "setup-io-failed"}
        else:
            try:
                (run_dir / "gdelt-fetch.log").write_text(
                    "%s: local checkpoint does not match the job window or the "
                    "current inputs, nothing published\n" % status)
            except OSError:
                pass
            return {"gdelt-fetch": status}

    # 1141 part C: the same preflight on the no-restore path (fresh start or
    # a kept local checkpoint) before any download.
    _pf = _gdelt_disk_preflight(state_dir, master_dir)
    if _pf:
        try:
            (run_dir / "gdelt-fetch.log").write_text(
                "%s: free space below the day footprint, nothing published\n" % _pf)
        except OSError:
            pass
        return {"gdelt-fetch": _pf}

    # (a) Download master lists (live mode only)
    master_path = None
    trans_path = None
    if mode == "live":
        master_path = master_dir / "masterfilelist.txt"
        trans_path = master_dir / "masterfilelist-translation.txt"
        # 959s F5: ONE deadline over the whole master-download phase (both
        # listings, every read), on the monotonic clock. urlopen's timeout
        # bounds a single blocking read only.
        master_deadline = time.monotonic() + GDELT_MASTER_DOWNLOAD_DEADLINE_S
        try:
            for url, dest, mstream in [
                ("https://data.gdeltproject.org/gdeltv2/masterfilelist.txt",
                 master_path, "english"),
                ("https://data.gdeltproject.org/gdeltv2/masterfilelist-translation.txt",
                 trans_path, "translation"),
            ]:
                req = Request(url, headers={"User-Agent": "gdelt-fetch/1.0"})
                try:
                    # 959t F8: connection setup is bounded by what is left of
                    # the same absolute deadline, not a fresh 300 s.
                    _left = master_deadline - time.monotonic()
                    if _left <= 0:
                        raise TimeoutError(
                            "master download exceeded the overall "
                            "%ds deadline" % GDELT_MASTER_DOWNLOAD_DEADLINE_S)
                    with _urlopen_approved(req, GDELT_ALLOWED_HOST, min(300, _left)) as r, open(dest, "wb") as out:
                        # 959z N7: only HTTP 200 is a complete listing; a 206
                        # Partial Content whose Content-Length matches its
                        # partial body would pass the byte-count check below.
                        # Raised before any body byte is read. A response
                        # object with no status (a test double) is not
                        # checked.
                        _status = getattr(r, "status", None)
                        if _status is None and callable(getattr(r, "getcode", None)):
                            _status = r.getcode()
                        if _status is not None and _status != 200:
                            raise ValueError(
                                "master download HTTP %s, not 200" % _status)
                        # 959q F6: count the bytes written and compare with
                        # the declared Content-Length when present.
                        got = 0
                        # 959ar-7: an oversized DECLARED length is refused before any
                        # body read or write.
                        try:
                            _decl0 = r.headers.get("Content-Length")
                        except Exception:
                            _decl0 = None
                        if _decl0 is not None and str(_decl0).strip().isdigit() \
                                and int(str(_decl0).strip()) > GDELT_MASTER_MAX_BYTES:
                            raise ValueError(
                                "master download declares %s bytes, over the %d limit"
                                % (_decl0, GDELT_MASTER_MAX_BYTES))
                        while True:
                            if time.monotonic() > master_deadline:
                                raise TimeoutError(
                                    "master download exceeded the overall "
                                    "%ds deadline" % GDELT_MASTER_DOWNLOAD_DEADLINE_S)
                            chunk = r.read(1 << 20)
                            # 959t F8: the deadline is re-checked AFTER the
                            # read, before EOF or data is accepted.
                            if time.monotonic() > master_deadline:
                                raise TimeoutError(
                                    "master download exceeded the overall "
                                    "%ds deadline" % GDELT_MASTER_DOWNLOAD_DEADLINE_S)
                            if not chunk:
                                break
                            got += len(chunk)
                            if got > GDELT_MASTER_MAX_BYTES:
                                raise ValueError(
                                    "master download passed the %d byte limit"
                                    % GDELT_MASTER_MAX_BYTES)
                            out.write(chunk)
                        declared = None
                        try:
                            declared = r.headers.get("Content-Length")
                        except Exception:
                            declared = None
                        if declared is not None and str(declared).strip().isdigit() \
                                and int(str(declared).strip()) != got:
                            raise ValueError(
                                "master download truncated: %d of %s bytes"
                                % (got, declared))
                    _validate_master_file(dest, url, mstream, (start, end))
                except BaseException:
                    dest.unlink(missing_ok=True)   # never leave a bad listing
                    raise
        except Exception:
            # named failure status. Restored matches belong to the
            # restored done state, so they are copied into the run dir
            # on this path too, or the published run would count files
            # done without their matches.
            # 959n F11: the copy, counter reads and sidecar writes are
            # checkpoint I/O; an OSError here is a no-publish retryable
            # outcome, not an escape from the handler.
            # 959x F6: master-download-failed is archived as the newest
            # resume point, and restore refuses a state with no bound config
            # (a timed-out first attempt can leave only config.json.tmp).
            # Same guard as the timeout path: a state dir that holds files
            # but no window-bound config is never published.
            try:
                # 959dh F10: the mode record is not checkpoint state (a fresh run writes it
                # before the download); counting it here turned every master-download failure
                # into master-download-unbound.
                _st_has_files = state_dir.is_dir() and any(
                    p.name != GDELT_STATE_MODE for p in state_dir.iterdir())
            except OSError:
                _st_has_files = True
            if _st_has_files and not _gdelt_state_window_bound(
                    state_dir, start, end, out_dir=out_dir,
                    check_done_pairs=False):
                try:
                    (run_dir / "gdelt-fetch.log").write_text(
                        "master-download-unbound: state has no window-bound "
                        "config, nothing published\n")
                except OSError:
                    pass
                return {"gdelt-fetch": "master-download-unbound"}
            if not _gdelt_retry_ledgers_ok(state_dir):
                return {"gdelt-fetch": "checkpoint-io-failed"}   # 959dd F15
            # 959ad-4: the restore-side completed-file-to-matches rule, applied
            # BEFORE anything is written for publication.
            try:
                for _dn, _mn, _cn in (("done.txt", "matches.jsonl", "config.json"),
                                      ("macro_done.txt", "macro_matches.jsonl",
                                       "macro_config.json")):
                    _dp = state_dir / _dn
                    # 959ae-8: completion markers need the channel's config
                    # too (an empty matches file is fine when the config is valid).
                    if _dp.exists() and _dp.read_text(encoding="utf-8").split() \
                            and not ((out_dir / _mn).exists()
                                     and (state_dir / _cn).exists()):
                        try:
                            (run_dir / "gdelt-fetch.log").write_text(
                                "master-download-failed-unrestorable: %s lists "
                                "completed files but %s is missing, nothing "
                                "published\n" % (_dn, _mn))
                        except OSError:
                            pass
                        return {"gdelt-fetch": "master-download-failed-unrestorable"}
            except (OSError, ValueError):
                return {"gdelt-fetch": "checkpoint-io-failed"}
            try:
                _mf_staged = {}
                for fn, _dfn in (("matches.jsonl", "done.txt"),
                                 ("macro_matches.jsonl", "macro_done.txt")):
                    if (out_dir / fn).exists():
                        # 959af-8: the same staged trim as the timeout path: a
                        # partial tail is dropped from the staged copy only.
                        # 959ag-10: and only rows with a completion marker stay.
                        _mf_staged[fn] = _gdelt_copy_matches_trimmed(
                            out_dir / fn, run_dir / fn,
                            _gdelt_done_names(state_dir, _dfn))
                    else:
                        (run_dir / fn).unlink(missing_ok=True)   # no stale copy
                        _gdelt_drop_parts(run_dir, fn)
                # 959ai-11: a previous attempt's state summary must not survive in
                # the run dir (publish() copies it next to this attempt's counts).
                # 959at at-13: the unlink and the log/sidecar writes below are REPORT
                # writes made after staging finished: a failure there is
                # report-io-failed (the intact checkpoint is kept for the retry), not
                # checkpoint-io-failed (which quarantines it).
                _rep_failed = False
                try:
                    (run_dir / "gdelt-state-summary.json").unlink(missing_ok=True)
                    (run_dir / "gdelt-fetch.log").write_text(
                        "master-download-failed\n")
                except OSError:
                    _rep_failed = True
                # Report the RESTORED progress, not 0: the progress record
                # (_gdelt_note_incomplete) must not see this failure as a
                # drop to zero files done.
                def _nonblank(p):
                    p = Path(p)
                    if not p.exists():
                        return 0
                    return len([l for l in p.read_text(errors="replace").splitlines()
                                if l.strip()])

                def _distinct(p):
                    # 959au au-5: only LF-terminated records count (an unterminated final line
                    # is an interrupted append), then the distinct names
                    return _gdelt_distinct_terminated(p)

                def _rawlines(p):
                    p = Path(p)
                    if not p.exists():
                        return 0
                    with open(p, "rb") as f:
                        return sum(1 for _ in f)
                _sidecar = json.dumps({
                    "start": start, "end": end, "mode": mode,
                    "files_done": _gdelt_count_markers(state_dir / "done.txt"),          # 959ah-8
                    "macro_files_done": _gdelt_count_markers(state_dir / "macro_done.txt"),
                    "absent_files": _gdelt_absent_count(state_dir),
                    "transient_files": _distinct(state_dir / "transient.txt"),
                    # 959ag-7: the counts of what was staged for the archive
                    # (trimmed and reconciled), zero when the source is absent.
                    "matches": _mf_staged.get("matches.jsonl", 0),
                    "macro_matches": _mf_staged.get("macro_matches.jsonl", 0),
                    "error": "master-download-failed",
                }, indent=1)
                try:
                    (run_dir / "gdelt_fetch.json").write_text(_sidecar)
                except OSError:
                    _rep_failed = True
                if _rep_failed:
                    return {"gdelt-fetch": "report-io-failed"}
                return {"gdelt-fetch": "master-download-failed"}
            except _GdeltStagingSpaceError as _e:
                # 959aq aq-15: scratch space only; the local checkpoint is intact. Retry,
                # keep the pair, quarantine nothing, publish nothing.
                try:
                    (run_dir / "gdelt-fetch.log").write_text(
                        "setup-io-failed: staging space ran out (%s), the local checkpoint "
                        "is kept, nothing published\n" % _e)
                except OSError:
                    pass
                return {"gdelt-fetch": "setup-io-failed"}
            except (OSError, ValueError):   # 959an-3/5: a non-UTF-8 complete line is a ValueError
                return {"gdelt-fetch": "checkpoint-io-failed"}

    # (b) Run filter script — build argv ONCE: script path appears exactly
    # once; master flags are added only in the matching mode, then shared
    # flags follow (--budget-seconds only when > 0).
    # 959am-8: the marker/output pairing is checked on EVERY path that reuses
    # local state, including the local-only one (no archive snapshot was found
    # to restore). A present zero-byte matches file is a complete pair.
    try:
        _pair_bad = _gdelt_local_pair_incomplete(state_dir, out_dir)
    except OSError:
        # 959ap-11: a ledger that cannot be READ is not a confirmed missing match
        # file. Retry non-destructively (nothing is quarantined for this status).
        try:
            (run_dir / "gdelt-fetch.log").write_text(
                "setup-io-failed: a completion ledger could not be read, nothing published\n")
        except OSError:
            pass
        return {"gdelt-fetch": "setup-io-failed"}
    if _pair_bad:
        try:
            (run_dir / "gdelt-fetch.log").write_text(
                "local-pair-incomplete: completed archives are listed without "
                "their matches file, nothing published\n")
        except OSError:
            pass
        return {"gdelt-fetch": "local-pair-incomplete"}

    script = CODE / "scripts" / "gdelt_gkg_filter.py"
    aliases = CODE / "evaluation" / "gdelt_alias_table.csv"
    themes = CODE / "evaluation" / "gdelt_macro_themes.csv"
    cmd = [sys.executable, str(script)]
    if mode == "live":
        cmd += ["--master", str(master_path),
                "--master-translation", str(trans_path)]
    elif mode == "fixtures":
        cmd += ["--offline"]   # 959q F10: fixture mode never downloads
        fx = os.environ.get("GDELT_FIXTURE_MASTER_DIR")
        if not fx:
            # 959ai-12: fixture mode without a configured master directory would
            # launch --offline with no masters; the filter's marked refusal could
            # then be published and the job marked done, so configuring the
            # directory later could not retry that job ID. Same named no-publish
            # outcome as a missing master file (959ah-7), BEFORE launch.
            print("gdelt-fetch: GDELT_FIXTURE_MASTER_DIR is not configured", flush=True)
            return {"gdelt-fetch": "fixture-master-missing"}
        if fx:
            # 959al-8: absolute, resolved master paths: the filter runs with
            # another cwd, so a relative value could name a different file.
            fxp = Path(fx).resolve()
            m = fxp / "masterfilelist.txt"
            mt = fxp / "masterfilelist-translation.txt"
            # 959ah-7: with the directory configured, BOTH master files must be
            # there. A missing one is a named, retryable no-publish outcome; it
            # is never a silent single-channel run that could finish ok, and
            # never the argparse exit 2.
            _missing = [x.name for x in (m, mt) if not x.exists()]
            if _missing:
                print("gdelt-fetch: fixture master file(s) missing in %s: %s"
                      % (fx, ", ".join(_missing)), flush=True)
                return {"gdelt-fetch": "fixture-master-missing"}
            cmd += ["--master", str(m), "--master-translation", str(mt)]
    cmd += ["--aliases", str(aliases),
            "--themes", str(themes),
            "--start", start, "--end", end,
            "--state", str(state_dir),
            "--out", str(out_dir),
            "--workers", str(workers)]
    if budget and budget > 0:
        cmd += ["--budget-seconds", str(budget)]

    timed_out = False
    try:
        # The queue write credential must never reach a tool process:
        # same denylist-filtered env as the neighbouring tool launches.
        filter_env = {k: v for k, v in os.environ.items()
                      if k not in ENV_DENY_FOR_TOOLS}
        _GROUP_RECORD.path = str(_gdelt_writer_path(job["id"]))
        # Issue #1158 F9-C part 2: a snapshot every GDELT_CHECKPOINT_INTERVAL_SECONDS
        # while the filter runs, so a window that dies or overruns its push leaves
        # a resume point in the archive instead of nothing.
        _cp_stop = _threading.Event()
        _cp_thread = _threading.Thread(
            target=_gdelt_checkpoint_loop,
            args=(job, workdir, state_dir, out_dir, _cp_stop),
            name="gdelt-checkpoint", daemon=False)
        _cp_thread.start()
        try:
            r = sh_group(" ".join(shlex.quote(c) for c in cmd), cwd=str(CODE),
                         env=filter_env, timeout=7200)
        finally:
            # Joined with NO timeout: the final publication must wait for a
            # checkpoint publication to finish rather than race it for the
            # archive. That wait is bounded by the checkpoint's own bounded lock
            # acquisition plus push_archive's timeouts, not by an arbitrary join
            # deadline that could leave the thread running against the archive.
            _cp_stop.set()
            _cp_thread.join()
            _GROUP_RECORD.path = None
        rc = r.returncode
        stdout_text = r.stdout or ""
        out_text = stdout_text + (r.stderr or "")
    except OSError:
        # 959r F8: Popen failed before the child started (EMFILE, ENOMEM,
        # missing shell). No checkpoint file was touched by a filter run:
        # a retryable no-publish outcome, so the restored checkpoint is not
        # quarantined and the intent is released by the no-publish path.
        return {"gdelt-fetch": "setup-io-failed"}
    except subprocess.TimeoutExpired as e:
        # 959cc F14: only a group CONFIRMED empty takes the timed-out staging/publish
        # path: a member surviving SIGKILL could complete a checkpoint write after the
        # staging read, so anything else is a retryable no-publish outcome (no match
        # rows staged, no done markers, no resume point published). sh_group always
        # marks its TimeoutExpired with group_empty; an exception without the mark is
        # a test double simulating the legacy killed-group timeout, not a survivor.
        if not getattr(e, "group_empty", True):
            return {"gdelt-fetch": "group-unreaped"}
        # sh_group killed the whole process group; keep going so the
        # partial output is copied, summarised and archived.
        timed_out = True
        rc = None
        def _txt(v):
            return v.decode("utf-8", "replace") if isinstance(v, bytes) \
                else (v or "")
        stdout_text = _txt(e.output)
        out_text = stdout_text + _txt(e.stderr)

    # 959m F10: classify an UNSAFE checkpoint exit (rc 75 without
    # safe=1) BEFORE copying or re-reading any checkpoint file, so an
    # unreadable absent.txt cannot raise ahead of the quarantine/retry path.
    # 959o U1: ONE parsed result (last complete anchored record on stdout
    # only) feeds both guards; no valid record means not safe.
    ck_safe = _gdelt_last_checkpoint_record(stdout_text)
    refused = (not timed_out and rc == 1 and _gdelt_refusal_marked(stdout_text))
    migration_refused = refused and _gdelt_migration_refusal_marked(stdout_text)   # 959av av-11
    # 959o F4: an unexpected non-zero exit (signal, crash, anything that is
    # not 0, the checkpoint-I/O code or a marked refusal) is unsafe too.
    unexpected_exit = (not timed_out and rc not in (0, GDELT_CHECKPOINT_IO_RC)
                       and not refused)
    # 959ak-b ak-4: a COMPLETE safe=0 record is honoured on the timeout path
    # too: a timed-out filter that reported its checkpoint unsafe takes the
    # same quarantine/retry route as a rc-75 safe=0 exit.
    unsafe_exit = ((not timed_out and rc == GDELT_CHECKPOINT_IO_RC
                    and ck_safe != "1") or unexpected_exit
                   or (timed_out and ck_safe == "0"))
    read_failed = False
    _summary_write_failed = False   # 959at at-13
    staging_space = False   # 959aq aq-15
    files_done = macro_files_done = absent_files = transient_files = 0
    matches = macro_matches = 0
    if not unsafe_exit:
        try:
            # (d) Copy filter outputs into workdir so publish() archives them.
            # Do NOT copy raw GKG zips (script doesn't keep them).
            # 959ae-9: a timed-out filter can leave an unterminated last
            # record. Stage the copy, drop that partial tail from the STAGED
            # copy only (the local checkpoint keeps it for the filter's own
            # recovery), and publish and count only complete records.
            _staged_lines = {}
            for fn, _dfn in (("matches.jsonl", "done.txt"),
                             ("macro_matches.jsonl", "macro_done.txt")):
                src = out_dir / fn
                if src.exists():
                    # 959ag-10: only rows whose archive has a completion marker
                    _staged_lines[fn] = _gdelt_copy_matches_trimmed(
                        src, run_dir / fn, _gdelt_done_names(state_dir, _dfn))
                else:
                    (run_dir / fn).unlink(missing_ok=True)   # no stale copy
                    _gdelt_drop_parts(run_dir, fn)

            # state summary
            done_txt = state_dir / "done.txt"
            macro_done_txt = state_dir / "macro_done.txt"
            if done_txt.exists():
                files_done = _gdelt_count_markers(done_txt)   # 959ah-8
            if macro_done_txt.exists():
                macro_files_done = _gdelt_count_markers(macro_done_txt)   # 959ah-8
            absent_files = _gdelt_absent_count(state_dir)   # 959z N9
            transient_txt = state_dir / "transient.txt"
            if transient_txt.exists():
                # DISTINCT files that have failed transiently at least once: a new
                # file's first failure is progress (the filter moved on to files not
                # yet attempted), a repeat failure of the same file is not.
                transient_files = _gdelt_distinct_terminated(transient_txt)   # 959au au-5

            def _lines(p):
                p = Path(p)
                if not p.exists():
                    return 0
                # Binary: a timed-out filter can leave a truncated multibyte
                # UTF-8 record, which must not raise before the status is set.
                with open(p, "rb") as f:
                    return sum(1 for _ in f)

            matches = _staged_lines.get("matches.jsonl", 0)
            macro_matches = _staged_lines.get("macro_matches.jsonl", 0)

            # state config
            state_summary = {}
            cfg = state_dir / "config.json"
            if cfg.exists():
                try:
                    state_summary = json.loads(cfg.read_text())
                except Exception:
                    state_summary = {}

            # Copy state summary into workdir.
            # 959at at-13: staging and every read are done; a failure of THIS write is a
            # report write failure, not a checkpoint failure. It is deferred to the report
            # try below, which returns report-io-failed (keeps the intact pair) unless the
            # checkpoint itself is unsafe.
            try:
                (run_dir / "gdelt-state-summary.json").write_text(
                    json.dumps({"files_done": files_done,
                                "macro_files_done": macro_files_done,
                                "absent_files": absent_files,
                                "matches": matches,
                                "macro_matches": macro_matches,
                                "config": state_summary}, indent=1))
            except OSError:
                _summary_write_failed = True

        except (OSError, ValueError) as _e:
            # Checkpoint or report not readable/copied: never publish it as
            # progress; the retryable no-publish outcome applies.
            read_failed = True
            staging_space = isinstance(_e, _GdeltStagingSpaceError)   # 959aq aq-15
            files_done = macro_files_done = absent_files = 0
            transient_files = matches = macro_matches = 0

    # (f) Progress log
    log_line = f"start={start} end={end} files_done={files_done} matches={matches} macro_matches={macro_matches}\n"
    # Determine status. A budget-limited run (the filter prints
    # "budget exhausted; rerun to resume") and a timeout are INCOMPLETE:
    # the caller archives them but must not mark the queue job done.
    if staging_space:
        # 959aq aq-15: only the scratch copy failed for lack of space; the synced local
        # checkpoint is intact. Retryable, no publish, and dispatch keeps the pair.
        status = "setup-io-failed"
    elif read_failed:
        # 959m F10 / 959n F12: the checkpoint or report could not be
        # read/copied, so it is never published as progress (retryable, no
        # publish). Checked BEFORE timed_out: a timeout plus a read failure
        # must not publish (timeout is in GDELT_INCOMPLETE, hence archived).
        status = "checkpoint-io-failed"
    elif timed_out and ck_safe == "0":
        status = "checkpoint-io-failed"   # 959ak-b ak-4: unsafe checkpoint, nothing published
    elif timed_out:
        # 959v F7: "timeout" is archived as the newest resume point, and the
        # restore side refuses a checkpoint with no window-bound config
        # (959u F3). Publish a timeout only when setup established the
        # window-bound config; otherwise nothing is published (retryable, the
        # next attempt resumes from the last valid snapshot or starts fresh).
        status = ("timeout" if _gdelt_state_window_bound(
            state_dir, start, end, out_dir=out_dir) else "timeout-unbound")
    elif rc == GDELT_CHECKPOINT_IO_RC:
        # Retryable checkpoint I/O failure (distinct from deterministic
        # refusals, which stay "exit-1"). Incomplete only when the filter
        # reports the checkpoint safe to reuse; otherwise nothing is
        # published and the job is retried.
        status = ("checkpoint-io-incomplete" if ck_safe == "1"
                  else "checkpoint-io-failed")
    elif migration_refused:
        status = "checkpoint-migration-required"    # 959av av-11: no publish, job stays open
    elif refused:
        status = "refused"     # deliberate refusal (explicit stdout marker): terminal
    elif rc != 0:
        status = "%s%d" % (GDELT_UNEXPECTED_PREFIX, rc)   # retryable
    elif "budget exhausted" in out_text:
        status = "budget-exhausted"
    elif _gkg_unfinished(out_text) > 0:
        status = "unfinished"
    else:
        status = "ok"
    if not _gdelt_no_publish(status) and not _gdelt_retry_ledgers_ok(state_dir):
        # 959dd F15: a retry ledger with a complete non-UTF-8 record is never published as a resume
        # point (a fresh worker restoring it would hit the filter's safe=0 rejection)
        status = "checkpoint-io-failed"
    if status != "ok":
        log_line += "status=%s\n" % status
        # bounded tail of the filter's stdout+stderr for diagnosis
        log_line += "--- filter output tail (max 4000 chars) ---\n" \
            + out_text[-4000:] + "\n"
    try:
        if _summary_write_failed:
            raise OSError("959at at-13: gdelt-state-summary.json could not be written")
        (run_dir / "gdelt-fetch.log").write_text(log_line)

        # Sidecar: runner writes workdir/gdelt/gdelt_fetch.json; the dispatch
        # branch reads it into manifest['gdelt_fetch'].
        (run_dir / "gdelt_fetch.json").write_text(json.dumps({
            "start": start, "end": end, "mode": mode,
            "files_done": files_done, "macro_files_done": macro_files_done,
            "absent_files": absent_files,
            "transient_files": transient_files,
            "matches": matches, "macro_matches": macro_matches,
            "status": status,
        }, indent=1))
    except OSError:
        # 959o F5: ENOSPC etc. after the intent was persisted: the report could
        # not be written, so the run is never published as progress. Return the
        # retryable no-publish outcome so dispatch records a status, releases
        # the intent and quarantines (keeps, readable) the local checkpoint.
        # 959an-6: when ONLY the report write failed and the checkpoint itself
        # is safe (the filter reported it safe or exited cleanly, and staging
        # succeeded), return a separate no-publish status: dispatch keeps the
        # local pair for the retry instead of quarantining work the filter
        # already completed and synced. An unsafe checkpoint (safe=0, an
        # unexpected exit, or a failed read or staging) keeps the quarantine.
        if staging_space and not unsafe_exit:
            return {"gdelt-fetch": "setup-io-failed"}   # 959aq aq-15
        if unsafe_exit or read_failed or status == "checkpoint-io-failed":
            return {"gdelt-fetch": "checkpoint-io-failed"}
        return {"gdelt-fetch": "report-io-failed"}

    return {"gdelt-fetch": status}


# --- Issue #283: paired A/B single-URL EGX diagnostic probe -------
# /ar/ warmup 403). The two tools launch Chromium differently and
# time and configuration are confounded across all runs so far, so
# this probe runs BOTH launch configs against ONE fixed URL
# (scripts/diag_egx_ab.py, legs A-B-A, clean context close between
# legs). The URL is fixed in the script: the job takes no arguments.
# A probe that records both legs resetting is an honest "ok" with
# verdict shared-access-problem, not a job failure — the record,
# not the EGX response, is the deliverable (same honest-failure
# rule as run_top30_enumerate). Dispatches in _execute_body before
# parse_job, like harvest-egx / top30-enumerate: the registry has
# no diag tool. Runs on the worker only, after verify -> merge ->
# promote -> adopt.
DIAG_EGX_AB_TIMEOUT = 1800  # 3 legs x 90 s nav + settle + launch


def parse_diag_egx_ab_job(job):
    """Parse a `diag-egx-ab` job string into a plan dict, or None
    when the string is not exactly that job. Grammar: `diag-egx-ab`
    and nothing else — the URL is fixed in scripts/diag_egx_ab.py,
    so any argument fails closed (None). NOTE: parse_job (the
    registry grammar) still returns [] for this string — the
    registry has no diag tool. Dispatch happens in _execute_body
    before parse_job, like harvest-egx."""
    # Issue #381: isinstance, not `or ""` — see parse_top30_job.
    parts = (job if isinstance(job, str) else "").split()
    if parts != ["diag-egx-ab"]:
        return None
    return {"kind": "diag-egx-ab"}


def run_diag_egx_ab(job, workdir):
    """Issue #283: run scripts/diag_egx_ab.py for one `diag-egx-ab`
    job, in the egx-harvest playwright venv, under xvfb-run (leg A
    is headful iff DISPLAY is set, exactly like run_harvest, so the
    harvester launch is reproduced faithfully). The record +
    human log land under workdir/diag-egx-ab/ and ride the archive
    publish. Returns {"diag-egx-ab": status}:
      ok — the probe ran and the record is well-formed. Any
        verdict (config-dependent / shared-access-problem /
        not-reproduced / inconclusive) is an "ok": the record is
        the deliverable.
      bad-job — the job string is not a diag-egx-ab job.
      profile-missing / venv-failed / exit-N / record-missing /
      record-unparseable / record-invalid — named failures; the
        evidence written so far still archives, so the failure is
        inspectable.
    Live mode requires the persistent Chromium profile: the probe's
    premise is the SAME profile both tools use, and without it the
    legs would not reproduce either launch."""
    # Issue #381: job_text() — see run_top30_enumerate.
    plan = parse_diag_egx_ab_job(job_text(job))
    run_dir = Path(workdir) / "diag-egx-ab"
    run_dir.mkdir(parents=True, exist_ok=True)
    if plan is None:
        (run_dir / "diag-egx-ab-worker.log").write_text(
            "bad job: %r\n" % job["job"])
        return {"diag-egx-ab": "bad-job"}
    if not _egx_profile_dir().is_dir():
        (run_dir / "diag-egx-ab-worker.log").write_text(
            "diag needs the persistent Chromium profile at %s "
            "(created by a harvest run); refusing to probe without "
            "it\n" % _egx_profile_dir())
        return {"diag-egx-ab": "profile-missing"}
    py, venv_ready = _ensure_egx_playwright_venv()
    if not venv_ready:
        (run_dir / "diag-egx-ab-worker.log").write_text(
            "playwright venv not ready: no interpreter at %s\n" % py)
        return {"diag-egx-ab": "venv-failed"}
    script = CODE / "scripts" / "diag_egx_ab.py"
    cmd = [str(py), str(script),
           "--profile", str(_egx_profile_dir()),
           "--out-dir", str(run_dir)]
    if Path("/usr/bin/xvfb-run").exists():
        # run_harvest's wrapper, verbatim: leg A needs DISPLAY.
        cmd = ["xvfb-run", "-a", "-s", "-screen 0 1366x768x24"] + cmd
    env = {k: v for k, v in os.environ.items()
           if k not in ENV_DENY_FOR_TOOLS}
    # shlex.quote each part: the profile/out paths come from the
    # worker root, but the quoting rule is the same as
    # run_top30_enumerate (INS-R3-01).
    r = sh(" ".join(shlex.quote(c) for c in cmd), cwd=run_dir,
           env=env, timeout=DIAG_EGX_AB_TIMEOUT)
    (run_dir / "diag-egx-ab-worker.log").write_text(
        (r.stdout + r.stderr)[-4000:])
    if r.returncode != 0:
        return {"diag-egx-ab": "exit-%d" % r.returncode}
    record_path = run_dir / "diag-egx-ab.json"
    if not record_path.exists():
        return {"diag-egx-ab": "record-missing"}
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — named failure, not a crash
        (run_dir / "diag-egx-ab-worker.log").write_text(
            "record unparseable: %s: %s\n" % (type(e).__name__, e))
        return {"diag-egx-ab": "record-unparseable"}
    legs = record.get("legs_records") \
        if isinstance(record, dict) else None
    if not isinstance(legs, list) or not legs or not all(
            isinstance(leg, dict) and leg.get("classification")
            for leg in legs):
        return {"diag-egx-ab": "record-invalid"}
    return {"diag-egx-ab": "ok"}


# --- Issue #446: walk-forward backtest cells (design #436 §6.4) --
# PR #441 shipped the harness (scripts/backtest.py) but no worker
# dispatch: parse_job's grammar has no backtest tool, so the
# design's job string `run backtest <cutoff> <ticker>` produced an
# empty plan and failed closed as unknown-job (#371) without any
# cell ever executing. The entry point below dispatches in
# _execute_body before parse_job, like top30-enumerate /
# diag-egx-ab, and runs the harness from the release checkout with
# its only output root pointed at the run dir, so the cell's
# captures + scores ride the archive publish and the forward
# ledger is never touched.
BACKTEST_TIMEOUT = 7200  # capture + 3 runners (Kronos x2) + scoring


def parse_backtest_job(job):
    """Parse a `run backtest` job string into a plan dict, or None
    when the string is not exactly that job. Grammar:
    `run backtest <cutoff> <ticker>` — the cutoff a canonical
    YYYY-MM-DD date, the ticker one token (uppercased here).
    Unknown or extra tokens fail closed (None): a job the worker
    does not understand must never run. NOTE: parse_job (the
    registry grammar) still returns [] for this string — the
    registry has no backtest tool. Dispatch happens in
    _execute_body before parse_job, like top30-enumerate."""
    # Issue #381: isinstance, not `or ""` — see parse_top30_job.
    parts = (job if isinstance(job, str) else "").split()
    if len(parts) != 4 or parts[:2] != ["run", "backtest"]:
        return None
    cutoff = parts[2]
    try:
        parsed = datetime.strptime(cutoff, "%Y-%m-%d")
    except ValueError:
        return None
    if parsed.strftime("%Y-%m-%d") != cutoff:
        return None  # canonical form only (2023-2-9 is not a cutoff)
    ticker = parts[3].upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]*", ticker):
        return None
    return {"kind": "backtest", "cutoff": cutoff, "ticker": ticker}


def run_backtest(job, workdir):
    """Issue #446: run one walk-forward backtest cell (design #436
    §6.4) via scripts/backtest.py from the release checkout.

    Pins first (the D2/#65 discipline run_tool enforces): every
    runner checkout is prepared and verified against the release
    registry pin — clone if missing, fetch + checkout on a
    mismatch, HEAD re-verified — because a release can promote a
    pin before the next live tool run, and the harness must never
    execute a checkout the current registry has not pinned. Each
    runner then runs under its own venv interpreter
    (VENVS/<id>/bin/python), whose requirements marker
    (.gator-requirements-sha, maintained by run_tool) must match
    the prepared checkout's requirements.txt. The harness itself
    is stdlib + repo scripts and runs under the worker's own
    interpreter, launched via sh_group so a timeout kills the
    whole process tree before the result archives.

    Returns {"backtest": status}:
      ok — the cell ran and its manifest is in the run dir.
      skipped — the harness completed with a skipped cell (a gate
        or data refusal); it writes no manifest, and the reason is
        the result JSON at the tail of the log.
      bad-job — the job string is not a `run backtest` job.
      ref-unpinned / ref-unavailable / ref-mismatch — a runner
        checkout could not be confirmed at its registry pin
        (ref-mismatch includes a tracked working-tree change at
        the pin: HEAD equality proves the commit, not the tree).
      setup-timeout / setup-failed — the preparation phase timed
        out or errored; the log names the runner + operation.
      venv-missing — a runner venv interpreter is absent (the
        tool has not run on this box yet).
      venv-stale — a venv's requirements marker does not match
        its checkout's requirements.txt (a sweep rebuilds it).
      timeout — the harness exceeded BACKTEST_TIMEOUT; the
        failure archives like every other named failure instead
        of escaping _execute_body unpublished.
      exit-N / manifest-unparseable / manifest-invalid — named
        failures; the evidence written so far still archives, so
        the failure is inspectable."""
    # Issue #381: job_text() — see run_top30_enumerate.
    plan = parse_backtest_job(job_text(job))
    run_dir = Path(workdir) / "backtest"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "backtest-worker.log"
    if plan is None:
        log_path.write_text("bad job: %r\n" % job["job"])
        return {"backtest": "bad-job"}
    runners = ("kronos", "pandas-ta", "talib")
    # The whole preparation phase converts timeouts and execution
    # errors into named setup failures (round-4 review): an
    # uncaught TimeoutExpired from a prep fetch would escape
    # _execute_body unpublished, exactly like the harness timeout
    # did before round 2. prep_step names the runner + operation
    # in the log.
    prep_step = "registry"
    try:
        reg = {t["id"]: t for t in registry()["tools"]}
        for tool in runners:
            prep_step = "%s checkout" % tool
            entry = reg.get(tool) or {}
            pin = entry.get("ref")
            if not pin or not re.fullmatch(r"[0-9a-f]{40}", pin):
                log_path.write_text(
                    "runner %s: registry ref unpinned (%r)\n"
                    % (tool, pin))
                return {"backtest": "ref-unpinned"}
            repo = RUNNERS / tool
            if not repo.exists():
                url = "https://github.com/%s/%s" % (
                    ORG, entry.get("repo") or tool + "-runner")
                if sh(f"git clone --depth 1 {url} {repo}",
                      timeout=600).returncode != 0:
                    log_path.write_text(
                        "runner %s: clone failed\n" % tool)
                    return {"backtest": "ref-unavailable"}
            head = sh(f"git -C {repo} rev-parse HEAD", timeout=60)
            head_sha = head.stdout.strip() \
                if head.returncode == 0 else ""
            if head_sha != pin:
                # run_tool's fetch discipline: shallow first, full
                # fetch as fallback, then checkout the pin.
                if sh(f"git -C {repo} fetch --depth 1 origin {pin}",
                      timeout=180).returncode != 0:
                    if sh(f"git -C {repo} fetch origin {pin}",
                          timeout=180).returncode != 0:
                        log_path.write_text(
                            "runner %s: pin %s unreachable "
                            "(checkout at %s)\n"
                            % (tool, pin, head_sha or "?"))
                        return {"backtest": "ref-unavailable"}
                if sh(f"git -C {repo} checkout {pin}",
                      timeout=120).returncode != 0:
                    log_path.write_text(
                        "runner %s: checkout of pin %s failed\n"
                        % (tool, pin))
                    return {"backtest": "ref-unavailable"}
                head = sh(f"git -C {repo} rev-parse HEAD",
                          timeout=60)
                head_sha = head.stdout.strip() \
                    if head.returncode == 0 else ""
                if head_sha != pin:
                    log_path.write_text(
                        "runner %s: checkout at %s after "
                        "preparation, pin is %s\n"
                        % (tool, head_sha or "?", pin))
                    return {"backtest": "ref-mismatch"}
            # HEAD == pin proves the commit, not the working tree:
            # a tracked local modification would execute modified
            # code while the manifest records the pinned HEAD.
            status = sh(f"git -C {repo} status --porcelain "
                        f"--untracked-files=no", timeout=60)
            if status.returncode != 0 or status.stdout.strip():
                log_path.write_text(
                    "runner %s: tracked working-tree changes at "
                    "pin %s (or status failed): %s\n"
                    % (tool, pin,
                       (status.stdout.strip().splitlines()
                        or ["(status command failed)"])[0]))
                return {"backtest": "ref-mismatch"}
        venv_pythons = {t: VENVS / t / "bin" / "python"
                        for t in runners}
        missing = [t for t in runners
                   if not venv_pythons[t].exists()]
        if missing:
            log_path.write_text(
                "runner venv interpreter(s) missing: %s \u2014 the "
                "tool has not run on this box yet, so its venv "
                "(built by run_tool from the pinned ref's "
                "requirements) does not exist\n" % ", ".join(
                    "%s (%s)" % (t, venv_pythons[t])
                    for t in missing))
            return {"backtest": "venv-missing"}
        for tool in runners:
            prep_step = "%s venv" % tool
            req = RUNNERS / tool / "requirements.txt"
            req_sha = _sha256_file(req) if req.exists() else ""
            marker = VENVS / tool / ".gator-requirements-sha"
            installed = marker.read_text().strip() \
                if marker.is_file() else ""
            if installed != req_sha:
                log_path.write_text(
                    "runner %s: venv requirements marker %s does "
                    "not match the prepared checkout's "
                    "requirements %s \u2014 a sweep run rebuilds "
                    "the venv\n"
                    % (tool, installed or "(none)",
                       req_sha or "(none)"))
                return {"backtest": "venv-stale"}
    except subprocess.TimeoutExpired:
        log_path.write_text(
            "setup timed out during %s\n" % prep_step)
        return {"backtest": "setup-timeout"}
    except OSError as exc:
        log_path.write_text(
            "setup failed during %s: %s\n" % (prep_step, exc))
        return {"backtest": "setup-failed"}
    script = CODE / "scripts" / "backtest.py"
    cmd = [sys.executable, str(script),
           "--cutoff", plan["cutoff"],
           "--ticker", plan["ticker"],
           "--out-root", str(run_dir),
           "--kronos-runner", str(RUNNERS / "kronos"),
           "--pandas-ta-runner", str(RUNNERS / "pandas-ta"),
           "--talib-runner", str(RUNNERS / "talib"),
           "--kronos-python", str(venv_pythons["kronos"]),
           "--pandas-ta-python", str(venv_pythons["pandas-ta"]),
           "--talib-python", str(venv_pythons["talib"]),
           "--borsagator-root", str(CODE),
           "--repeat-kronos"]
    env = {k: v for k, v in os.environ.items()
           if k not in ENV_DENY_FOR_TOOLS}
    # shlex.quote each part: the run-dir path comes from the worker
    # root, but the quoting rule is the same as run_diag_egx_ab.
    try:
        r = sh_group(" ".join(shlex.quote(c) for c in cmd),
                     cwd=CODE, env=env, timeout=BACKTEST_TIMEOUT)
    except subprocess.TimeoutExpired:
        log_path.write_text(
            "harness timed out after %ds; process group "
            "terminated\n" % BACKTEST_TIMEOUT)
        return {"backtest": "timeout"}
    log_path.write_text((r.stdout + r.stderr)[-4000:])
    if r.returncode != 0:
        return {"backtest": "exit-%d" % r.returncode}
    manifest_path = run_dir / plan["cutoff"] / plan["ticker"] \
        / "manifest.json"
    if not manifest_path.exists():
        # A skipped cell writes no manifest; its reason is the
        # result JSON at the tail of the log above.
        return {"backtest": "skipped"}
    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — named failure, not a crash
        (run_dir / "backtest-worker.log").write_text(
            "manifest unparseable: %s: %s\n" % (type(e).__name__, e))
        return {"backtest": "manifest-unparseable"}
    if not isinstance(manifest, dict) \
            or manifest.get("status") != "ok":
        return {"backtest": "manifest-invalid"}
    return {"backtest": "ok"}


HARVEST_TTL_HOURS = 12


def ensure_harvest(code):
    """Issue #53: keep a fresh EGX harvest on the box and return its
    disclosures.json path (or None). A harvest failure never blocks
    the news run — the feed just stays title-only, as before."""
    cache_dir = ROOT / "harvest"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / f"{code}.json"
    if cache.exists():
        age = time.time() - cache.stat().st_mtime
        if age < HARVEST_TTL_HOURS * 3600:
            return cache
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    fake_job = {"id": f"auto-harvest-{code}-{stamp}",
                "job": f"harvest-egx {code}", "added": now()}
    wd = OUT / fake_job["id"]
    wd.mkdir(parents=True, exist_ok=True)
    try:
        res = run_harvest(fake_job, wd)
        src = wd / "egx-harvest" / "results" / "disclosures.json"
        if res.get("egx-harvest") == "ok" and src.exists():
            cache.write_bytes(src.read_bytes())
            return cache
    except Exception:
        pass
    # INS-R3-07 (partial): a stale cache may still serve after a
    # failed refresh — matching is content-based, so old disclosures
    # mostly match old items — but never past 72 h, and never
    # silently.
    if cache.exists():
        age_h = (time.time() - cache.stat().st_mtime) / 3600
        if age_h < 72:
            print(f"ensure_harvest: refresh failed; serving stale "
                  f"cache for {code} ({age_h:.1f} h old)", flush=True)
            return cache
        print(f"ensure_harvest: cache for {code} is {age_h:.1f} h "
              f"old — refusing to serve it", flush=True)
    return None


# --- Issue #278: live disclosure-events feed (option A, sweep-live) ---
# The #109 pilot proved extraction on archived harvests; this wires
# the feed live, worker-side, in two phases around the sweep's tool
# loop in _execute_body:
#   phase 1 (pre-sweep refresh): force a fresh official EGX harvest
#     for every in-scope ticker in the plan (POUL/COMI, v1) BEFORE
#     any tool runs, so the news-disclosure tool's ensure_harvest
#     serves the just-refreshed cache;
#   phase 2 (extraction): after the tool loop, BEFORE maybe_merge
#     (extraction-before-ensemble), run scripts/disclosure_events.py
#     over each refreshed harvest and write per-ticker events files
#     into the run dir, all under this sweep's job id.
#   phase 3 (#308, inside phase 2 per ticker): run
#     scripts/pdf_verify.py over the just-extracted events against
#     the PDFs phase 1 captured (archive-root + hash-checked reads,
#     per captured-attachment pointers). Recorded only, in
#     extraction[code]["pdf_verification"] and
#     disclosure-events/<CODE>-verification.json: it never changes
#     an event or its verification_status, never changes the
#     extraction outcome, and never fails a sweep — a ticker with
#     no captured attachments verifies as no-coverage, a cached
#     refresh (no PDFs on disk this sweep) as
#     skipped-no-attachments, and a verifier failure as
#     verification-failed. Verifier output must not feed #283
#     acceptance until the #308 live run is checked.
# "Live" means sweep-live only: a disclosure published after market
# close is picked up by the NEXT sweep's refresh — no intraday
# alerting is promised or built in v1.
# Freshness / failure policy (defined here, enforced by the code):
#   refreshed — the refresh ran inside this sweep (harvested_at >=
#     sweep start); extraction runs.
#   cached    — the refresh failed but the on-box cache is still
#     within DISCLOSURE_FRESH_HOURS; extraction runs, flagged
#     cached with its age recorded.
#   failed    — the refresh failed and there is no usable cache
#     (absent, or older than DISCLOSURE_FRESH_HOURS); extraction is
#     SKIPPED for that ticker — the sweep never extracts from stale
#     input. The failure is recorded in manifest["disclosure_feed"]
#     AND in disclosure_feed_error.txt in the run dir (both ride
#     the archive); the sweep itself still runs (fleet + ensemble
#     are unaffected in v1 — nothing consumes events yet; #280/#281
#     own consumption) so a dead feed never loses a sweep.
#   extraction-failed / stale-input — the extractor errored, its
#     output failed validation, or the harvest changed / aged past
#     the bound between the phases; no events file is kept for that
#     ticker, the failure is recorded the same way, the sweep
#     still runs.
# The extraction gate re-verifies the harvest file phase 1 recorded
# (same harvested_at, still within the freshness bound): a harvest
# that changed under us, or aged past the bound between the phases,
# is refused as stale-input rather than extracted. A later refresh
# by the news tool's own ensure_harvest does NOT rescue a failed
# phase 1 — the feed consumes only what the pre-sweep refresh
# produced or validated; the next sweep re-extracts the full
# 90-day window, so skipping loses no disclosure.
DISCLOSURE_TICKERS = ("POUL", "COMI")
DISCLOSURE_FRESH_HOURS = 12  # same bound as HARVEST_TTL_HOURS
DISCLOSURE_EXTRACT_TIMEOUT = 300
PDF_VERIFY_TIMEOUT = 300  # #308: per-ticker pdf_verify subprocess bound


def _harvest_meta(path):
    """(harvested_at, n_items, age_hours) for a disclosures.json
    file, or None when it is missing or unparseable. Age is from the
    file mtime (robust when harvested_at is absent); harvested_at is
    the provenance the refresh recorded."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    try:
        age_h = (time.time() - Path(path).stat().st_mtime) / 3600
    except OSError:
        return None
    return (data.get("harvested_at") or "", len(items), age_h)


def _egx_tickers_in_plan(plan):
    """In-scope EGX codes for the disclosure feed, in plan order:
    news-disclosure entries with a .CA ticker in DISCLOSURE_TICKERS.
    Out-of-scope .CA tickers are reported separately (skipped with
    a reason), never silently dropped."""
    in_scope, out = [], []
    for tool, ticker in plan or []:
        if tool != "news-disclosure":
            continue
        tk = (ticker or "").upper()
        if not tk.endswith(".CA"):
            continue
        code = tk.split(".")[0]
        if code in DISCLOSURE_TICKERS:
            if code not in in_scope:
                in_scope.append(code)
        elif code not in out:
            out.append(code)
    return in_scope, out


def refresh_harvest(code, workdir):
    """Force a fresh EGX harvest for `code` (#278 phase 1). Always
    runs run_harvest (no 12 h TTL shortcut — the point is a harvest
    inside this sweep's window); on success the on-box cache is
    updated and ("refreshed", cache_path, detail) is returned. On a
    failed refresh the cache still serves when it is within
    DISCLOSURE_FRESH_HOURS ("cached", ...); otherwise ("failed",
    None, detail). Never raises: a harvester crash is a failed
    refresh, not a dead sweep."""
    cache_dir = ROOT / "harvest"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / f"{code}.json"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    fake_job = {"id": f"disclosure-refresh-{code}-{stamp}",
                "job": f"harvest-egx {code}", "added": now()}
    wd = Path(workdir) / "disclosure-refresh" / code
    wd.mkdir(parents=True, exist_ok=True)
    try:
        res = run_harvest(fake_job, wd)
        src = wd / "egx-harvest" / "results" / "disclosures.json"
        if res.get("egx-harvest") == "ok" and src.exists():
            meta = _harvest_meta(src)
            if meta is not None and meta[1] > 0:
                cache.write_bytes(src.read_bytes())
                return ("refreshed", cache,
                        f"harvested_at={meta[0]} items={meta[1]}")
            return ("failed", None,
                    "harvest succeeded but produced no usable items")
        detail = f"run_harvest returned {res.get('egx-harvest')}"
    except Exception as e:  # noqa: BLE001 - failed refresh, not a crash
        detail = f"run_harvest raised {type(e).__name__}: {e}"
    meta = _harvest_meta(cache)
    if meta is not None and meta[2] <= DISCLOSURE_FRESH_HOURS:
        return ("cached", cache,
                f"{detail}; serving cache harvested_at={meta[0]} "
                f"age={meta[2]:.1f}h items={meta[1]}")
    if meta is not None:
        return ("failed", None,
                f"{detail}; cache too old ({meta[2]:.1f}h > "
                f"{DISCLOSURE_FRESH_HOURS}h)")
    return ("failed", None, f"{detail}; no cache on the box")


def _record_disclosure_feed(manifest, entry):
    """Best-effort manifest record: the feed outcome must be
    recorded whenever the manifest is the dict _execute_body built,
    and a malformed manifest must still never raise into the sweep
    path."""
    try:
        manifest["disclosure_feed"] = entry
    except Exception:  # noqa: BLE001 - recording must never raise
        print(f"disclosure feed: manifest not writable, outcome: "
              f"{entry}", flush=True)


def _write_disclosure_feed_files(workdir, record):
    """Mirror the feed record into the run dir so it rides the
    archive as its own file (disclosure_feed.json), plus a
    human-readable error file whenever the feed is not ok. Never
    raises: a failed write is recorded in the record, and the
    manifest copy (written by _write_manifest_atomic) survives."""
    try:
        tmp = Path(workdir) / ".disclosure_feed.json.tmp"
        tmp.write_text(json.dumps(record, indent=1, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, Path(workdir) / "disclosure_feed.json")
    except Exception as e:  # noqa: BLE001 - file mirror is evidence
        record["feed_file_write_failed"] = (
            f"{type(e).__name__}: {e}")[:200]
    if record.get("status") != "ok":
        try:
            lines = [f"disclosure feed: status={record.get('status')}",
                     f"sweep_id={record.get('sweep_id')} "
                     f"origin={record.get('origin')} "
                     f"mode={record.get('mode')}"]
            for code, tick in (record.get("tickers") or {}).items():
                lines.append(f"{code}: refresh={tick.get('refresh')} "
                             f"{tick.get('detail', '')}")
            for code, ext in (record.get("extraction") or {}).items():
                if ext.get("status") != "extracted":
                    lines.append(f"{code}: extraction="
                                 f"{ext.get('status')} "
                                 f"{ext.get('detail', '')}")
            (Path(workdir) / "disclosure_feed_error.txt").write_text(
                "\n".join(lines) + "\n", encoding="utf-8")
        except Exception:  # noqa: BLE001 - error file is evidence
            pass


def refresh_disclosure_feed(job, workdir, manifest, plan):
    """#278 phase 1 — pre-sweep refresh of the official EGX
    disclosure feed. Runs only for sweep / sweep-lite jobs with a
    plan, before any tool runs. Returns the feed record dict (also
    stored in manifest["disclosure_feed"]), or None for a job the
    feed does not cover. Never raises: a harvester failure is a
    recorded feed failure, not a dead sweep."""
    try:
        kind = job_text(job).split()  # Issue #381: isinstance normalization, not `or ""`
        if not kind or kind[0] not in ("sweep", "sweep-lite") or not plan:
            return None
        job_id = str(job.get("id", ""))
        record = {
            "sweep_id": job_id,
            "origin": ("scheduled"
                       if job_id.startswith(SCHEDULED_JOB_PREFIX)
                       else "on-demand"),
            "mode": "sweep-live",
            "intraday_alerting": False,
            "started": manifest.get("started") or now(),
            "tickers": {},
            "status": "skipped",
        }
        in_scope, out_of_scope = _egx_tickers_in_plan(plan)
        if out_of_scope:
            record["out_of_scope"] = out_of_scope
        if not in_scope:
            record["detail"] = (
                "no in-scope EGX tickers in plan (POUL/COMI); "
                f"out of scope: {out_of_scope}")
            _record_disclosure_feed(manifest, record)
            return record
        for code in in_scope:
            status, path, detail = refresh_harvest(code, workdir)
            meta = _harvest_meta(path) if path is not None else None
            record["tickers"][code] = {
                "refresh": status,
                "detail": detail,
                **({"harvested_at": meta[0], "items": meta[1],
                    "cache_age_hours": round(meta[2], 2)}
                   if meta is not None else {}),
            }
        usable = [c for c, t in record["tickers"].items()
                  if t["refresh"] in ("refreshed", "cached")]
        record["refresh_status"] = (
            "ok" if len(usable) == len(in_scope)
            else "partial" if usable else "failed")
        record["status"] = record["refresh_status"]
        _record_disclosure_feed(manifest, record)
        return record
    except Exception as e:  # noqa: BLE001 - feed must never kill a sweep
        print(f"refresh_disclosure_feed failed: "
              f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None


def _quarter_window(started_iso):
    """Extractor quarter window for a sweep: 90 days ending on the
    sweep's date, so a disclosure announced after the previous
    market close is inside the window (and not flagged stale)."""
    from datetime import timedelta
    try:
        day = datetime.fromisoformat(started_iso).date()
    except Exception:
        day = datetime.now(timezone.utc).date()
    return day - timedelta(days=90), day


def _refresh_results_dir(workdir, code):
    """#308 — archive root for this sweep's phase-1 refresh of `code`:
    the refresh workdir's results dir, under which the harvester's
    attachment pointers ("attachments/<NewsID>.pdf", #279) resolve.
    refresh_harvest() writes into exactly this path; a cached
    refresh has no results dir this sweep, so verification skips."""
    return Path(workdir) / "disclosure-refresh" / code \
        / "egx-harvest" / "results"


def verify_disclosure_events(code, events_path, cache, workdir):
    """#308 — run scripts/pdf_verify.py over one ticker's extracted
    events against the PDFs this sweep's phase-1 refresh captured
    (per captured-attachment pointers, archive-root + hash-checked
    reads exactly as the verifier does standalone). Returns the
    pdf_verification record for extraction[code]; the caller stores
    it and writes the verification JSON into the run dir
    (disclosure-events/<CODE>-verification.json) so it rides the
    archive. Never raises and never changes the extraction outcome:
    a verifier failure is recorded, not fatal — the sweep runs
    either way, and tickers without captured attachments verify as
    no-coverage. Statuses: verified (exit 0), with-failures
    (exit 1: partial / mismatch / missing / inconclusive recorded),
    no-coverage (exit 2: zero events checked), verification-failed
    (script missing / crash / timeout / bad output),
    skipped-no-attachments (no refresh results dir on disk — a
    cached refresh has no PDFs this sweep). Verifier output is
    NEVER used to change an event or its verification_status here
    (#283 acceptance must not consume it until the #308 live run
    is checked)."""
    base = {"status": "verification-failed", "summary": {},
            "verification_file": None, "detail": ""}
    try:
        archive_root = _refresh_results_dir(workdir, code)
        if not (archive_root / "attachments").is_dir():
            base["status"] = "skipped-no-attachments"
            base["detail"] = ("no attachments dir on disk for this "
                              "sweep (refresh was cached, or the "
                              "harvest captured none)")
            return base
        script = CODE / "scripts" / "pdf_verify.py"
        if not script.is_file():
            base["detail"] = "verifier script missing: %s" % script
            return base
        out_path = Path(workdir) / "disclosure-events" / (
            "%s-verification.json" % code)
        # The verifier writes --out itself and never creates the
        # parent: extraction normally created disclosure-events/
        # already, but guarantee it here so a missing dir can never
        # turn a verification run into a crash (a verifier traceback
        # also exits 1, which would otherwise masquerade as a
        # checked-events failure).
        out_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(
                [sys.executable, str(script), "verify", str(events_path),
                 "--disclosures", str(cache),
                 "--archive-root", str(archive_root),
                 "--out", str(out_path)],
                capture_output=True, text=True,
                timeout=PDF_VERIFY_TIMEOUT)
        except Exception as e:  # noqa: BLE001 - verifier failure
            base["detail"] = ("verifier raised %s: %s"
                              % (type(e).__name__, e))
            return base
        if proc.returncode not in (0, 1, 2):
            base["detail"] = ("verifier exited %s: %s"
                              % (proc.returncode,
                                 (proc.stdout + proc.stderr).strip()[-300:]))
            return base
        try:
            out = json.loads(out_path.read_text(encoding="utf-8"))
            summary = out.get("summary") or {}
        except Exception as e:  # noqa: BLE001 - bad verifier output
            base["detail"] = "verifier output invalid: %s" % e
            return base
        base["summary"] = summary
        base["verification_file"] = (
            "disclosure-events/%s-verification.json" % code)
        if proc.returncode == 0:
            base["status"] = "verified"
            base["detail"] = ("all checked events role-verified in "
                              "the stored PDFs")
        elif proc.returncode == 1:
            base["status"] = "with-failures"
            base["detail"] = ("checked events with failures: %s"
                              % ", ".join(
                                  "%s=%s" % (k, summary.get(k))
                                  for k in ("verified", "partial",
                                            "mismatch", "missing",
                                            "inconclusive")
                                  if summary.get(k)))
        else:
            base["status"] = "no-coverage"
            base["detail"] = ("zero events checked (no captured "
                              "attachment for any event)")
        return base
    except Exception as e:  # noqa: BLE001 - verification must not kill
        base["detail"] = ("verification failed: %s: %s"
                          % (type(e).__name__, e))
        return base


def extract_disclosure_events(job, workdir, manifest, plan):
    """#278 phase 2 — extraction before the ensemble. Runs only for
    sweep / sweep-lite jobs, after the tool loop and before
    maybe_merge. Extracts events from each harvest phase 1 produced
    or validated, writes per-ticker events files into the run dir
    (disclosure-events/<CODE>-events.json), and records the outcome
    — including ordering/provenance (sweep id, origin, harvest
    timestamp, quarter window) — in manifest["disclosure_feed"] and
    disclosure_feed.json. A failed or stale feed is recorded, never
    silent, and the sweep still runs. Never raises."""
    try:
        kind = job_text(job).split()  # Issue #381: isinstance normalization, not `or ""`
        if not kind or kind[0] not in ("sweep", "sweep-lite") or not plan:
            return None
        record = manifest.get("disclosure_feed")
        if not isinstance(record, dict):
            return None
        job_id = str(job.get("id", ""))
        if record.get("sweep_id") != job_id:
            # A feed record from another sweep must never be consumed.
            record["status"] = "failed"
            record["extraction_detail"] = (
                "sweep_id mismatch: refusing to extract")
            _record_disclosure_feed(manifest, record)
            _write_disclosure_feed_files(workdir, record)
            return record
        script = CODE / "scripts" / "disclosure_events.py"
        qs, qe = _quarter_window(record.get("started") or "")
        out_dir = Path(workdir) / "disclosure-events"
        out_dir.mkdir(parents=True, exist_ok=True)
        extraction = {}
        tickers = record.get("tickers") or {}
        for code, tick in tickers.items():
            if tick.get("refresh") not in ("refreshed", "cached"):
                extraction[code] = {
                    "status": "skipped",
                    "detail": ("no usable harvest (refresh: "
                               f"{tick.get('refresh')}); extraction "
                               "refused rather than run on stale input")}
                continue
            cache = ROOT / "harvest" / f"{code}.json"
            meta = _harvest_meta(cache)
            if meta is None:
                extraction[code] = {
                    "status": "failed",
                    "detail": ("harvest cache unreadable at "
                               "extraction time")}
                continue
            if meta[0] != tick.get("harvested_at"):
                extraction[code] = {
                    "status": "stale-input",
                    "detail": (f"harvest changed between refresh and "
                               f"extraction (refresh harvested_at="
                               f"{tick.get('harvested_at')!r}, now "
                               f"{meta[0]!r}); refusing to extract")}
                continue
            if meta[2] > DISCLOSURE_FRESH_HOURS:
                extraction[code] = {
                    "status": "stale-input",
                    "detail": (f"harvest aged past the freshness bound "
                               f"between refresh and extraction "
                               f"({meta[2]:.1f}h > "
                               f"{DISCLOSURE_FRESH_HOURS}h); refusing")}
                continue
            events_path = out_dir / f"{code}-events.json"
            if not script.is_file():
                extraction[code] = {
                    "status": "extraction-failed",
                    "detail": f"extractor script missing: {script}"}
                continue
            try:
                proc = subprocess.run(
                    [sys.executable, str(script), "extract", str(cache),
                     "--out", str(events_path),
                     "--quarter-start", qs.isoformat(),
                     "--quarter-end", qe.isoformat()],
                    capture_output=True, text=True,
                    timeout=DISCLOSURE_EXTRACT_TIMEOUT)
            except Exception as e:  # noqa: BLE001 - extraction failure
                extraction[code] = {
                    "status": "extraction-failed",
                    "detail": (f"extractor raised "
                               f"{type(e).__name__}: {e}")}
                continue
            if proc.returncode != 0:
                extraction[code] = {
                    "status": "extraction-failed",
                    "detail": ("extractor exited "
                               f"{proc.returncode}: "
                               f"{(proc.stdout + proc.stderr).strip()[-300:]}")}
                if events_path.is_file():
                    events_path.unlink(missing_ok=True)
                continue
            try:
                out = json.loads(
                    events_path.read_text(encoding="utf-8"))
                rep = out.get("report") or {}
                if out.get("schema_version") != 1 \
                        or not isinstance(out.get("events"), list) \
                        or rep.get("documents") != meta[1]:
                    raise ValueError(
                        "output failed validation (schema_version / "
                        "events / document count)")
            except Exception as e:  # noqa: BLE001 - invalid output
                extraction[code] = {
                    "status": "extraction-failed",
                    "detail": f"extractor output invalid: {e}"}
                if events_path.is_file():
                    events_path.unlink(missing_ok=True)
                continue
            evs = out["events"]
            extraction[code] = {
                "status": "extracted",
                "events_file": f"disclosure-events/{code}-events.json",
                "events": len(evs),
                "verified": sum(
                    1 for e in evs
                    if e.get("verification_status") == "verified"),
                "candidates": sum(
                    1 for e in evs
                    if e.get("extraction_status") == "candidate"),
                "by_type": rep.get("by_type") or {},
                "harvested_at": meta[0],
                "quarter": {"start": qs.isoformat(),
                            "end": qe.isoformat()},
                "sweep_id": job_id,
            }
            # #308 — verify the just-extracted events against the
            # PDFs this sweep's phase-1 refresh captured. Recorded
            # only: it never changes the extraction outcome, and a
            # verifier failure never fails the sweep.
            extraction[code]["pdf_verification"] = \
                verify_disclosure_events(code, events_path, cache,
                                         workdir)
        record["extraction"] = extraction
        done = [c for c, e in extraction.items()
                if e["status"] == "extracted"]
        if not tickers:
            record["status"] = "skipped"
        else:
            record["status"] = (
                "ok" if done and len(done) == len(tickers)
                else "partial" if done else "failed")
        _record_disclosure_feed(manifest, record)
        _write_disclosure_feed_files(workdir, record)
        return record
    except Exception as e:  # noqa: BLE001 - feed must never kill a sweep
        print(f"extract_disclosure_events failed: "
              f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None


CLAIM_REFRESH_SECONDS = 1200  # 20 min (INS-R3-03)


def _write_synced(path, text):
    """959r F10: write text to path, fsync the file, then fsync its parent
    directory, so a marker is durable before the step it guards.
    959s F7: the replacement is ATOMIC (temp file + os.replace via
    _write_receipt), so a stop mid-write leaves the previous marker intact,
    never a truncated, unparseable one."""
    _write_receipt(Path(path), text)


_INCOMPLETE_STATUS = {}


def _incomplete(job, status):
    """Record WHY an attempt ended incomplete, and return the outcome word.

    The bus claim release that follows an incomplete run used to say only
    "incomplete run", the same string for every cause, so a claim/release
    bounce on the queue said nothing about what actually refused the job.
    The status is kept per job id and consumed by that release (execute()).
    """
    try:
        jid = job.get("id") if isinstance(job, dict) else None
        if isinstance(jid, str):
            _INCOMPLETE_STATUS[jid] = status if isinstance(status, str) else None
    except Exception:
        pass
    return "incomplete"


def execute(job):
    """Run a claimed job while a background thread keeps the claim's
    timestamp fresh (INS-R3-03): reclaim_stale_claims is age-only
    (6 h), but a full sweep can legitimately run far longer — without
    refresh, a second worker could reclaim and duplicate it."""
    import threading
    stop = threading.Event()

    admitted_attempt = _local_claim_attempt(job["id"])   # 959z N8: identity of the admitted claim
    _ADMITTED_ATTEMPT[job["id"]] = admitted_attempt      # 959bc A2: binds publish/_mark_done

    def refresh():
        c = BUS / "queue" / "claims" / f"{job['id']}.json"
        while not stop.wait(CLAIM_REFRESH_SECONDS):
            try:
                try:
                    cur = json.loads(c.read_text())
                    att = cur.get("attempt")
                except (OSError, ValueError, AttributeError):
                    # 959z N8: an unreadable claim is NOT a legacy identity-less
                    # one. Never rewrite it without its attempt ID; skip this
                    # refresh (the 6 h reclaim_stale_claims fallback remains).
                    continue
                if admitted_attempt is not None and att != admitted_attempt:
                    continue   # the claim is no longer the one this run was admitted with
                rec = {"worker": os.uname().nodename, "at": now(),
                       "job": job["job"]}
                if att:
                    rec["attempt"] = att   # 959m F11: identity survives refresh
                _write_claim_atomic(c, json.dumps(rec))   # 959at at-14
                push_bus(f"claim refresh {job['id']}")
            except Exception:
                pass

    t = threading.Thread(target=refresh, daemon=True)
    t.start()
    outcome = None
    try:
        outcome = _execute(job)
    finally:
        stop.set()
        # 959ap-8: on EVERY outcome wait for the refresh thread before returning: it
        # shares the BUS checkout, and the main loop's next sync_bus() resets that
        # checkout. A thread still in its claim write or push_bus would lose the write
        # or collide on the index lock.
        t.join(timeout=300)
        if t.is_alive() and outcome != "incomplete":
            print("execute: claim refresh thread of %s still running after 300 s"
                  % job["id"], file=sys.stderr, flush=True)
        if outcome == "incomplete":
            # An incomplete (resumable) run is archived but not done.
            # Stop the refresh thread FIRST (it rewrites the claim every
            # CLAIM_REFRESH_SECONDS and shares the BUS checkout), then
            # remove the queue claim so a same-id retry is not blocked
            # for the 6 h stale-claim age. Finished runs keep the
            # existing completion path and never reach this.
            if t.is_alive():
                print("execute: claim refresh thread still running; claim "
                      "of %s NOT released; quarantine record kept" % job["id"],
                      file=sys.stderr, flush=True)
            else:
                # 959n F13: persist an attempt-bound pending release BEFORE
                # deleting the claim, so an unconfirmed push is retried by
                # _gdelt_retry_cleanup (via _done_or_pending) on the next run
                # instead of waiting out the 6 h stale reclaim.
                mp = _gdelt_cleanup_marker(job["id"])
                marked = False
                released = False
                if admitted_attempt is None:
                    # 959af-9: the admitted claim has no attributable attempt,
                    # so this run cannot tell its own claim from a replacement.
                    # Leave it to the stale-claim reclaim.
                    print("execute: admitted claim of %s has no attempt id; "
                          "claim left to stale reclaim" % job["id"],
                          file=sys.stderr, flush=True)
                else:
                    try:
                        mp.parent.mkdir(parents=True, exist_ok=True)
                        _ensure_durable_dir(mp.parent)   # 959t F6
                        _write_synced(mp, json.dumps({
                            "claim_pending": True,
                            "claim_attempt": admitted_attempt}))
                        marked = True
                    except OSError:
                        pass
                    # 959af-9: only the claim this run was admitted with is removed.
                    released = _release_claim(job["id"], only_own=True,
                                              expect_attempt=admitted_attempt,
                                              status=_INCOMPLETE_STATUS.pop(job["id"], None))
                if released and marked:
                    try:
                        mp.unlink(missing_ok=True)
                    except OSError:
                        pass
                # 959aa N9: the quarantine record goes only once the claim
                # hand-off is safe: the release is confirmed or the cleanup
                # marker is durable. Otherwise it is retained.
                if (released or marked) and job["id"] in _GDELT_DROP_AFTER_HANDOFF:
                    _gdelt_drop_quarantine_record(job["id"])
        _GDELT_DROP_AFTER_HANDOFF.discard(job["id"])


def _local_claim_attempt(job_id):
    """The attempt identity of the claim this host currently holds locally
    (959m F11), or None (legacy claim without one, or no claim file)."""
    try:
        a = json.loads((BUS / "queue" / "claims" / f"{job_id}.json").read_text()).get("attempt")
        return a if isinstance(a, str) and a else None
    except (OSError, ValueError, AttributeError):
        return None


# 959bc A2: the claim attempt admitted for each job THIS process is executing. Publication and
# the done marker are authoritative for other workers, so they must not be produced by a worker
# whose claim a peer has since reclaimed.
_ADMITTED_ATTEMPT = {}


def _claim_still_owned(job_id, want=None):
    """959bc A2: True when this worker still owns the claim it was admitted with.

    Fail-open by design: with no admitted attempt recorded (a path that never went through
    execute(), a legacy claim) or an unreadable/absent local claim, this returns True and the
    caller behaves exactly as before. Only a claim that is present and names a DIFFERENT
    attempt - a peer reclaimed the job - returns False."""
    if want is None:
        want = _ADMITTED_ATTEMPT.get(job_id)
    if not isinstance(want, str) or not want:
        return True
    have = _local_claim_attempt(job_id)
    if not isinstance(have, str) or not have:
        return True          # absent/unreadable is not proof of loss
    return have == want


def _remote_claim_attempt(job_id):
    """959cc F7/F9: (attempt, ok) for the claim of job_id on a FRESHLY fetched
    origin/queue revision. attempt is None when the fetched revision carries no claim
    for the job; ok is False when the remote could not be read (a failed fetch or an
    unreadable or malformed claim), which is never proof of ownership."""
    # 959de F-7875: a git timeout / I/O error is "unverifiable", never an exception that
    # aborts the caller's drain; a claim that is not a JSON object is unreadable too.
    try:
        if git_bus("fetch origin queue", timeout=120).returncode != 0:
            return None, False
        rel = f"queue/claims/{job_id}.json"
        lt = git_bus("ls-tree --name-only refs/remotes/origin/queue -- " + shlex.quote(rel),
                     timeout=60)
        if lt.returncode != 0:
            return None, False
        if rel not in (lt.stdout or "").split():
            return None, True    # verified absent on the fetched revision
        cs = git_bus("show " + shlex.quote(f"refs/remotes/origin/queue:{rel}"), timeout=60)
        if cs.returncode != 0:
            return None, False
    except (subprocess.SubprocessError, OSError):
        return None, False
    try:
        _doc = json.loads(cs.stdout)
    except ValueError:
        return None, False
    if not isinstance(_doc, dict):
        return None, False
    att = _doc.get("attempt")
    return (att, True) if isinstance(att, str) else (None, False)


_REMOTE_CLAIM_VERDICT = {}   # 959dd F13: job id -> "owned" | "superseded" | "absent" | "unverifiable" (last remote check)


def _claim_still_owned_remote(job_id, want=None, allow_absent=False):
    """959cc F7/F9: claim ownership validated against a FRESH fetch of origin/queue
    instead of the potentially stale local claim file (a peer reclaiming on
    origin/queue while this worker's refresh pushes fail leaves the local file naming
    this worker's attempt). Fail-open only in the legacy case, when no attempt was
    admitted on this host; a remote read failure, an absent claim, or a claim naming
    another attempt is NOT ownership."""
    if want is None:
        want = _ADMITTED_ATTEMPT.get(job_id)
    if not isinstance(want, str) or not want:
        _REMOTE_CLAIM_VERDICT[job_id] = "owned"
        return True
    have, ok = _remote_claim_attempt(job_id)
    # 959dd F13: a failed queue read is "unverifiable", distinct from a verified supersede
    # 959df R244-06: a verified-ABSENT claim (reaped/stale, nobody holds it) is its own verdict,
    # not "superseded" (another live attempt holds it): callers that drop a recovery record on
    # supersession must not drop it merely because the claim vanished.
    if not ok:
        verdict = "unverifiable"
    elif have == want or (allow_absent and have is None):
        verdict = "owned"
    elif have is None:
        verdict = "absent"
    else:
        verdict = "superseded"
    _REMOTE_CLAIM_VERDICT[job_id] = verdict
    return verdict == "owned"


def _release_claim(job_id, only_own=False, expect_attempt=False, status=None):
    """Remove queue/claims/<id>.json from the bus and CONFIRM it is gone
    from origin/queue. Returns True only on confirmation; on failure the
    claim stays (the 6 h stale reclaim is the fallback) and it says so."""
    claim = BUS / "queue" / "claims" / f"{job_id}.json"
    rel = f"queue/claims/{job_id}.json"
    try:
        # 959ae-10: build the deletion on the FETCHED origin/queue revision
        # (a stale local branch makes the push non-fast-forward). A rejected
        # push is retried after a fresh fetch and a recheck that the claim is
        # still the one this call set out to remove; a replacement claim is
        # never removed.
        snapshot = None
        pushed = False
        for _try in range(3):
            f0 = git_bus("fetch origin queue", timeout=120)
            if f0.returncode != 0:
                raise RuntimeError("fetch failed")
            # 959az2 F10: resolve the fetched queue commit to a SHA once per attempt from the FULL ref name
            # (a local tag called origin/queue cannot shadow it) and use that SHA for every read and the reset.
            rq = git_bus("rev-parse --verify -q refs/remotes/origin/queue^{commit}", timeout=60)
            qsha = (rq.stdout or "").strip() if rq.returncode == 0 else ""
            if not re.fullmatch(r"[0-9a-f]{40,64}", qsha):
                raise RuntimeError("queue ref unresolved")
            r0 = git_bus("ls-tree --name-only " + qsha + " " + shlex.quote(rel),
                         timeout=60)
            if r0.returncode != 0:
                raise RuntimeError("ls-tree failed")
            if not (r0.stdout or "").strip():
                return True                       # already gone
            r1 = git_bus("show " + qsha + ":" + shlex.quote(rel), timeout=60)
            if r1.returncode != 0:
                raise RuntimeError("show failed")
            try:
                rc1 = json.loads(r1.stdout or "{}")
            except ValueError:
                if only_own:
                    raise
                rc1 = {}
            if not isinstance(rc1, dict):
                rc1 = {}
            owner = rc1.get("worker")
            if only_own:
                # A deferred cleanup may only remove the claim THIS host placed.
                if owner != os.uname().nodename:
                    return True                   # another worker's claim: leave it
                if expect_attempt is not False and rc1.get("attempt") != expect_attempt:
                    # 959m F11: same host, but a LATER attempt's claim (or one
                    # we cannot attribute): the replayed cleanup must not remove it.
                    return True
            ident = (owner, rc1.get("attempt"))
            if snapshot is None:
                snapshot = ident
            elif ident != snapshot:
                return True                       # replaced while retrying: leave it
            rr = git_bus("reset --hard " + qsha, timeout=60)
            if rr.returncode != 0:
                raise RuntimeError("reset failed")
            claim.unlink(missing_ok=True)
            _msg = f"release claim {job_id} (incomplete run"
            if isinstance(status, str) and status:
                _msg += ": %s" % status
            _msg += ")"
            if push_bus(_msg):
                pushed = True
                break
        # A fresh remote observation is required: a failed fetch would leave
        # a stale ref (and an empty ls-tree could fake a confirmation).
        f1 = git_bus("fetch origin queue", timeout=120)
        if f1.returncode != 0:
            raise RuntimeError("fetch failed")
        rq2 = git_bus("rev-parse --verify -q refs/remotes/origin/queue^{commit}", timeout=60)
        qsha2 = (rq2.stdout or "").strip() if rq2.returncode == 0 else ""
        if not re.fullmatch(r"[0-9a-f]{40,64}", qsha2):
            raise RuntimeError("queue ref unresolved")
        r = git_bus("ls-tree --name-only " + qsha2 + " " + shlex.quote(rel),
                    timeout=60)
        gone = (r.returncode == 0 and not (r.stdout or "").strip())
    except Exception:
        gone = False
    if not gone:
        print("execute: bus claim of %s NOT confirmed removed" % job_id,
              file=sys.stderr, flush=True)
    return gone


def _write_manifest_atomic(workdir, manifest):
    """Write manifest.json into the workdir atomically (temp file in
    the same dir + os.replace) so a reader never sees a partial
    manifest. Issue #148: merge.py refuses a run dir without
    manifest.json, and publish() writes it only into the archive
    dest — so a fresh worker sweep's merge always refused."""
    tmp = Path(workdir) / ".manifest.json.tmp"
    tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    os.replace(tmp, Path(workdir) / "manifest.json")


def maybe_merge(job, workdir, manifest, plan):
    """Issue #67: post-sweep merge hook. Runs scripts/merge.py
    (shared module, stdlib-only) on the just-finished sweep's local
    OUT/<job-id> tree, before publish() archives fleet + merge in
    one commit. Fires only for sweep / sweep-lite plans — category
    and single-tool runs have no ensemble to build. A merge failure
    or refusal must NEVER lose the fleet: it writes merge_error.txt
    in the run dir, records manifest["merge"], and returns False so
    _execute still publishes the fleet. Never raises."""
    kind = job_text(job).split()  # Issue #381: isinstance normalization, not `or ""`
    if not kind or kind[0] not in ("sweep", "sweep-lite") or not plan:
        return False
    merge_script = CODE / "scripts" / "merge.py"
    err_file = Path(workdir) / "merge_error.txt"
    try:
        env = {k: v for k, v in os.environ.items()
               if k not in ENV_DENY_FOR_TOOLS}
        cmd = [sys.executable, str(merge_script),
               "--job", job["job"], "--run-dir", str(workdir),
               "--registry", str(CODE / "registry" / "tools.json"),
               "--weights", str(CODE / "ledger" / "weights.json"),
               "--ensemble", str(CODE / "scripts" / "ensemble.py"),
               "--release-sha", update_checkout_sha(),
               "--claim-id", str(job.get("id", "")),
               "--worker", os.uname().nodename,
               "--plan", ",".join(t for t, _ in plan),
               "--out", str(Path(workdir) / "_merge_out"),
               "--error-file", str(err_file)]
        # JOB_SCHEDULED (#67 §8 item 9): the cycle sets the repo
        # variable to `sweep-lite POUL.CA market=EGX` if unset. The
        # worker records what it was told via the environment, never
        # a guess — an unset value is recorded as unchecked.
        scheduled = os.environ.get("JOB_SCHEDULED")
        if scheduled:
            cmd += ["--job-scheduled", scheduled,
                    "--job-scheduled-checked"]
        # Issue #146: maybe_merge calls subprocess.run directly, not
        # sh() — apply the same final-boundary guard here.
        _assert_no_denied(env)
        proc = subprocess.run(cmd, env=env, capture_output=True,
                              text=True, timeout=3600)
        if proc.stdout.strip():
            print(proc.stdout, end="", flush=True)
        if proc.stderr.strip():
            print(proc.stderr, end="", file=sys.stderr, flush=True)
        if proc.returncode != 0:
            detail = err_file.read_text(
                encoding="utf-8", errors="replace").strip() \
                if err_file.is_file() else \
                f"merge.py exited {proc.returncode}"
            manifest["merge"] = {"status": "failed",
                                 "detail": detail[:500]}
            return False
        # The merge writes exactly one merge-manifest.json; find it
        # under any date dir.
        found = list((Path(workdir) / "_merge_out").rglob(
            "merge-manifest.json")) if \
            (Path(workdir) / "_merge_out").is_dir() else []
        if found:
            mm = json.loads(found[0].read_text())
            manifest["merge"] = {"status": mm.get("merge"),
                                 "sweep_dir": mm.get("sweep_dir")}
            return True
        manifest["merge"] = {"status": "failed",
                             "detail": "merge exited 0 but no "
                                       "merge-manifest.json found"}
        return False
    except Exception as e:  # noqa: BLE001 - the fleet must publish
        try:
            err_file.write_text(f"merge hook failed: "
                                f"{type(e).__name__}: {e}\n")
        except OSError:
            pass
        manifest["merge"] = {"status": "failed",
                             "detail": f"merge hook failed: "
                                       f"{type(e).__name__}: {e}"[:500]}
        return False


COMPILE_TIMEOUT = 1800


def _record_compile(manifest, entry):
    """Best-effort manifest record: the compile outcome must be
    recorded whenever the manifest is the dict _execute_body built,
    and a malformed manifest must still never raise into the publish
    path."""
    try:
        manifest["compile"] = entry
    except Exception:  # noqa: BLE001 - recording must never raise
        print(f"maybe_compile: manifest not writable, outcome: "
              f"{entry}", flush=True)


def maybe_compile(job, workdir, manifest, plan):
    """Issue #68: post-merge Report Model compile hook. Runs
    scripts/compile_model.py on the just-merged sweep dir
    (workdir/_merge_out/<sweep_dir>) after maybe_merge succeeds and
    before the second _write_manifest_atomic / publish, so
    report-model.json — or compile_error.txt on a fail-loudly
    refusal — rides the SAME archive commit as fleet + merge,
    atomic with its sweep (#68 D-2). Mirrors maybe_merge: fires
    only for sweep / sweep-lite plans; a compile refusal or crash
    never loses the fleet — it records manifest["compile"] and
    returns False so _execute still publishes. The whole body is
    guarded: a malformed manifest or a dead compiler ends in a
    recorded "error", never an exception into _execute_body. Every
    non-compiled outcome is fail-closed: with a writable sweep dir,
    a surviving report-model.json is moved aside (.quarantined, the
    #161 convention) and compile_error.txt names the CURRENT cause
    — the compiler handles its own expected refusals, the hook
    covers everything else (timeout, crash, missing/invalid model).
    If the model file can neither be quarantined nor removed
    (read-only tree), the hook records cleanup_failed + a
    suppress_model path and publish() excludes that exact file
    (validated pathlib removal, publish refused on failure) — an
    unvalidated model never publishes, not even renamed
    (.quarantined artifacts are excluded too, matching the Actions
    wiring's selective copy).
    Concurrency invariant: the local run dir is single-writer (this
    worker process) between compile and publish; the recorded
    sha256 covers the exact bytes validated, and the hook re-reads
    once after validation to prove the file did not change.
    Validation scope: --check-model is the compiler's own consumer
    validator (v1 schema); semantic correctness (ticker/digest
    linkage, source SHAs) is the compiler's compile-time contract
    (F-1/F-5/F-9, D-7), trusted here because the pinned compiler
    itself produced the model — the harness verifies ticker,
    archive_commit and compiler_sha behaviorally on the golden
    sweep rather than the hook re-deriving them."""
    sweep_dir = None
    sweep_rel = None
    status, detail = "error", "compile hook aborted before running"
    # Issue #406: outcome of the --archive-sha lookup, recorded in
    # the manifest compile entry so a failed lookup is distinct
    # from having no archive clone at all. None until the lookup
    # block runs (early exits record no field, not a guess).
    archive_lookup = None
    try:
        kind = job_text(job).split()  # Issue #381: isinstance normalization, not `or ""`
        if not kind or kind[0] not in ("sweep", "sweep-lite") or not plan:
            return False
        merge_info = manifest.get("merge")
        if not isinstance(merge_info, dict):
            merge_info = {}
        merge_status = merge_info.get("status")
        sweep_rel = merge_info.get("sweep_dir")
        # merge.py records merge status "complete" / "no-ensemble" on
        # success; maybe_merge records "failed" otherwise. Gate on
        # BOTH a successful status and a usable sweep_dir, so a
        # stale sweep_dir beside a failed merge can never compile.
        if (merge_status not in ("complete", "no-ensemble")
                or not isinstance(sweep_rel, str)
                or not sweep_rel.strip()):
            _record_compile(manifest, {
                "status": "skipped",
                "detail": ("no successful merged sweep (merge "
                           f"status: {merge_status})")})
            return False
        if os.path.isabs(sweep_rel):
            _record_compile(manifest, {
                "status": "error",
                "detail": (f"absolute sweep_dir from merge: "
                           f"{sweep_rel!r}")[:500]})
            return False
        # sweep_rel is the local merge's own merge-manifest value;
        # resolve containment (incl. symlinks) under _merge_out all
        # the same — the resolved dir must be STRICTLY below it:
        # ".", the base itself, absolute paths and symlink escapes
        # are errors, never followed.
        base = (Path(workdir) / "_merge_out").resolve()
        sweep_dir = (base / sweep_rel).resolve()
        if base not in sweep_dir.parents:
            _record_compile(manifest, {
                "status": "error",
                "detail": (f"sweep_dir escapes _merge_out: "
                           f"{sweep_rel!r}")[:500]})
            return False
        if not sweep_dir.is_dir():
            _record_compile(manifest, {
                "status": "error",
                "detail": (f"merged sweep dir missing on disk: "
                           f"{sweep_rel}")[:500]})
            return False
        compile_script = CODE / "scripts" / "compile_model.py"
        env = {k: v for k, v in os.environ.items()
               if k not in ENV_DENY_FOR_TOOLS}
        # Issue #146: one filtered env for every subprocess this
        # hook spawns, asserted at the boundary before the first.
        _assert_no_denied(env)
        cmd = [sys.executable, str(compile_script), str(sweep_dir),
               "--repo-root", str(CODE),
               "--compiler-sha", update_checkout_sha()]
        # Pin the archive HEAD the worker can see (the publish
        # clone's tip) at compile time: the sweep's own archive
        # commit does not exist yet — the same ambiguity the
        # Actions wiring records in archive_commit. With no local
        # clone yet, omit the flag and let the compiler record
        # archive-sha-unavailable rather than guess. Direct argv,
        # no shell interpolation of paths.
        arch = ROOT / "archive-push"
        if arch.is_dir():
            # Issue #398: the archive HEAD is diagnostics only —
            # a failed lookup must never abort the compile. The
            # rev-parse raises TimeoutExpired on a timeout and
            # OSError when git is missing; omit the flag on any
            # lookup failure and let the compiler record
            # archive-sha-unavailable rather than guess.
            # Issue #406: record the outcome distinctly — a clone
            # whose rev-parse fails (timeout / missing git /
            # non-zero exit / empty output) is "lookup-failed",
            # not the "no-clone" of a missing archive-push dir.
            # Both used to land on the same archive-sha-unavailable
            # fallback with nothing to tell them apart.
            # Issue #421: text=True decoding can also fail — a
            # UnicodeDecodeError from undecodable git output is a
            # lookup failure too, not a compile failure; catch
            # UnicodeError (its parent) so the diagnostic lands
            # as "lookup-failed" and the compile continues.
            try:
                head = subprocess.run(
                    ["git", "-C", str(arch), "rev-parse", "HEAD"],
                    env=env, capture_output=True, text=True, timeout=30)
            except (subprocess.TimeoutExpired, OSError, UnicodeError):
                head = None
            if head is not None and head.returncode == 0 \
                    and head.stdout.strip():
                cmd += ["--archive-sha", head.stdout.strip()]
                archive_lookup = "ok"
            else:
                archive_lookup = "lookup-failed"
        else:
            archive_lookup = "no-clone"
        proc = subprocess.run(cmd, env=env, capture_output=True,
                              text=True, timeout=COMPILE_TIMEOUT)
        if proc.stdout.strip():
            print(proc.stdout, end="", flush=True)
        if proc.stderr.strip():
            print(proc.stderr, end="", file=sys.stderr, flush=True)
        model_path = sweep_dir / "report-model.json"
        err_path = sweep_dir / "compile_error.txt"
        if proc.returncode == 0 and model_path.is_file():
            # One read: the same bytes feed the hash and the parse,
            # so the recorded sha256 covers exactly what was
            # validated and archived; a second read after the
            # consumer check proves the file did not change
            # underneath us (single-writer invariant).
            blob = model_path.read_bytes()
            try:
                model = json.loads(blob.decode("utf-8"))
            except Exception as e:
                detail = f"compile wrote an unreadable model: {e}"
            else:
                # D-7 / F-8: the compiler's own consumer-side schema
                # check must pass before the run manifest calls this
                # sweep compiled.
                chk = subprocess.run(
                    [sys.executable, str(compile_script),
                     "--check-model", str(model_path)],
                    env=env, capture_output=True, text=True,
                    timeout=COMPILE_TIMEOUT)
                if chk.returncode != 0:
                    detail = ("model failed consumer schema check: "
                              + (chk.stdout + chk.stderr).strip())
                elif model_path.read_bytes() != blob:
                    detail = ("report-model.json changed during "
                              "validation")
                else:
                    _record_compile(manifest, {
                        "status": "compiled",
                        "sweep_dir": sweep_rel,
                        "model": f"{sweep_rel}/report-model.json",
                        "model_sha256": hashlib.sha256(
                            blob).hexdigest(),
                        "degraded": model.get("degraded"),
                        "flags": model.get("flags") or [],
                        "tools": len(model.get("tools") or []),
                        "archive_commit": model.get("archive_commit"),
                        "archive_lookup": archive_lookup,
                    })
                    return True
        elif proc.returncode == 0:
            detail = "compile exited 0 but no report-model.json found"
        elif proc.returncode == 2:
            # Fail-loudly refusal (F-1 / F-5 / F-9 / F-6 / F-10):
            # no model; compile_error.txt is the compiler's own.
            detail = (err_path.read_text(
                encoding="utf-8", errors="replace").strip()
                if err_path.is_file() else
                "compile_model.py refused (exit 2): "
                + proc.stderr.strip())
            status = "refused"
        else:
            detail = (f"compile_model.py exited {proc.returncode}: "
                      f"{proc.stderr.strip()}")
    except subprocess.TimeoutExpired:
        status = "error"
        detail = f"compile timed out after {COMPILE_TIMEOUT}s"
    except Exception as e:  # noqa: BLE001 - the fleet must publish
        status = "error"
        detail = f"compile hook failed: {type(e).__name__}: {e}"
    # Fail-closed tail for every non-compiled outcome: never leave a
    # report-model.json in place that this run did not validate, and
    # make compile_error.txt name the CURRENT cause (a marker the
    # compiler wrote this run — the refusal case — is already
    # current and is kept; anything older is replaced).
    entry = {"status": status, "detail": detail[:500]}
    # Issue #406: carry the lookup outcome on the fail-closed
    # record too, when the lookup ran — a compile that fails
    # after a failed lookup must not lose the distinction.
    if archive_lookup is not None:
        entry["archive_lookup"] = archive_lookup
    if isinstance(sweep_rel, str) and sweep_rel:
        entry["sweep_dir"] = sweep_rel
        entry["error_file"] = f"{sweep_rel}/compile_error.txt"
    if sweep_dir is not None:
        stale = sweep_dir / "report-model.json"
        if stale.is_file():
            try:
                os.replace(stale, str(stale) + ".quarantined")
            except OSError:
                try:
                    os.remove(stale)
                except OSError as exc:
                    # Absolute removal is impossible here (read-only
                    # tree): do NOT pretend fail-closed held — record
                    # the evidence and suppress the file at publish.
                    entry["cleanup_failed"] = (
                        f"{type(exc).__name__}: {exc}")[:300]
                    entry["suppress_model"] = (
                        f"{sweep_rel}/report-model.json")
        marker = sweep_dir / "compile_error.txt"
        if status != "refused" or not marker.is_file():
            try:
                marker.write_text(f"compile {status}: {detail}\n")
            except OSError as exc:
                entry["marker_write_failed"] = (
                    f"{type(exc).__name__}: {exc}")[:300]
    _record_compile(manifest, entry)
    return False


RENDER_TIMEOUT = 600


def _record_render(manifest, entry):
    """Best-effort manifest record: the render outcome must be
    recorded whenever the manifest is the dict _execute_body built,
    and a malformed manifest must still never raise into the publish
    path."""
    try:
        manifest["render"] = entry
    except Exception:  # noqa: BLE001 - recording must never raise
        print(f"maybe_render: manifest not writable, outcome: "
              f"{entry}", flush=True)


def _append_sweep_files(sweep_dir, entries):
    """Append (path, bytes, sha256) entries to the sweep dir's
    manifest.json files[], replacing any same-path entry, so the
    listing stays truthful (same shape archive.py writes). Returns
    True on success, False otherwise; never raises. Issue #256:
    the update is a same-directory temp write + atomic os.replace
    (mirroring _write_manifest_atomic), then the file on disk is
    re-read and the appended entries re-validated (path, bytes,
    sha256) before True is returned — a failed or partial write
    leaves the previous valid index in place, never a truncated
    one; a validation failure restores the previous bytes the
    same way. The temp file is removed on every handled failure
    path so it never rides publish()'s wholesale _merge_out copy.
    The twins ride publish() through the wholesale _merge_out
    copy either way — this only keeps the manifest's index honest."""
    mpath = sweep_dir / "manifest.json"
    tmp = sweep_dir / ".manifest.json.tmp"
    try:
        original = mpath.read_bytes()
        m = json.loads(original.decode("utf-8"))
        files = m.get("files")
        if not isinstance(files, list):
            return False
        for e in entries:
            files[:] = [f for f in files
                        if not (isinstance(f, dict)
                                and f.get("path") == e["path"])]
            files.append(e)
        new_bytes = (json.dumps(m, indent=2) + "\n").encode("utf-8")
        with open(tmp, "wb") as handle:
            handle.write(new_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, mpath)
        _fsync_dir(sweep_dir)
    except Exception:  # noqa: BLE001 - index append is best-effort
        try:
            if tmp.is_file():
                os.remove(tmp)
        except OSError:
            pass
        return False
    # Validate what actually landed on disk BEFORE reporting
    # success: the index must parse and every appended entry must
    # be present with matching bytes and sha256. On failure the
    # previous valid index is restored atomically (best effort).
    try:
        landed = json.loads(mpath.read_text(encoding="utf-8"))
        landed_files = landed.get("files")
        if not isinstance(landed_files, list):
            raise ValueError("landed manifest has no files[] list")
        by_path = {f.get("path"): f for f in landed_files
                   if isinstance(f, dict)}
        for e in entries:
            got = by_path.get(e["path"])
            if not isinstance(got, dict) \
                    or got.get("bytes") != e["bytes"] \
                    or got.get("sha256") != e["sha256"]:
                raise ValueError(
                    "landed index missing/corrupt entry "
                    f"{e['path']!r}")
    except Exception:  # noqa: BLE001 - restore the valid index
        try:
            with open(tmp, "wb") as handle:
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, mpath)
            _fsync_dir(sweep_dir)
        except OSError:
            pass
        return False
    return True


def maybe_render(job, workdir, manifest, plan):
    """Issue #69: post-compile report render hook. Runs
    scripts/render.py on the just-compiled model
    (workdir/_merge_out/<sweep_dir>/report-model.json) after
    maybe_compile succeeds and before the second
    _write_manifest_atomic / publish, so report.html + report.md
    ride the SAME archive commit as fleet + merge + model, atomic
    with their sweep (#69 D-6). Mirrors maybe_compile: fires only
    for sweep / sweep-lite plans; a render refusal or crash never
    loses the fleet — it writes render_error.txt, records
    manifest["render"], and returns False so _execute still
    publishes. The whole body is guarded: a malformed manifest or
    a dead renderer ends in a recorded "error", never an exception
    into _execute_body. Every non-rendered outcome is fail-closed:
    with a writable sweep dir, surviving report.html / report.md
    are removed and render_error.txt names the CURRENT cause. If
    the twins can neither be removed (read-only tree), the hook
    records cleanup_failed + a suppress_render list and publish()
    excludes those exact files (validated pathlib removal,
    publish refused on failure) — an unvalidated report never
    publishes. I-5 fallback: the renderer gets --sweep-dir (the
    merged sweep dir itself), so it reads per-tool report.md
    contents and the price/Kronos chart CSVs from the sweep dir —
    the live model carries no IR-1/IR-3 chart fields, so without
    the fallback the chart degrades to a table and the per-tool
    sections lose their reports. The fallback never fakes a chart:
    with no chart CSVs the renderer renders the price-series
    table instead. When reaction_profile.present is true the
    profile file CODE/profiles/<TICKER>.json is passed --profile
    (the renderer asserts built_at matches the model); a missing
    or mismatched profile fails the render, never a silent skip.
    Validation scope: exit 0 plus both twins present, non-empty,
    the HTML carrying the model data island, and byte equality
    against the first read (single-writer invariant). Semantic
    correctness is the renderer's own contract (prose-audit,
    schema refusal, i18n parity), trusted here because the pinned
    renderer itself produced the twins — the harness verifies
    bands, chart mode and twin SHAs behaviorally on the golden
    sweep rather than the hook re-deriving them. Issue #256: the
    sweep-index append is atomic + re-validated, and an append
    failure is an "error" (twins removed, marker written) — never
    a "rendered" beside an index that does not list the twins."""
    sweep_dir = None
    sweep_rel = None
    status, detail = "error", "render hook aborted before running"
    try:
        kind = job_text(job).split()  # Issue #381: isinstance normalization, not `or ""`
        if not kind or kind[0] not in ("sweep", "sweep-lite") or not plan:
            return False
        compile_info = manifest.get("compile")
        if not isinstance(compile_info, dict):
            compile_info = {}
        compile_status = compile_info.get("status")
        sweep_rel = compile_info.get("sweep_dir")
        # Gate on a COMPILED model: the renderer consumes the model
        # and nothing else for numbers, so without one there is
        # nothing to render. A refused/error compile records a
        # skipped render (with the sweep_dir, so publish() can still
        # drop stale twins at that path) — never a crash, never a
        # render from raw sweep files.
        if compile_status != "compiled":
            _record_render(manifest, {
                "status": "skipped",
                "detail": ("no compiled model to render (compile "
                           f"status: {compile_status})"),
                **({"sweep_dir": sweep_rel}
                   if isinstance(sweep_rel, str) and sweep_rel else {}),
            })
            return False
        if not isinstance(sweep_rel, str) or not sweep_rel.strip():
            _record_render(manifest, {
                "status": "error",
                "detail": "compiled model without a sweep_dir"})
            return False
        if os.path.isabs(sweep_rel):
            _record_render(manifest, {
                "status": "error",
                "detail": (f"absolute sweep_dir from compile: "
                           f"{sweep_rel!r}")[:500]})
            return False
        base = (Path(workdir) / "_merge_out").resolve()
        sweep_dir = (base / sweep_rel).resolve()
        if base not in sweep_dir.parents:
            _record_render(manifest, {
                "status": "error",
                "detail": (f"sweep_dir escapes _merge_out: "
                           f"{sweep_rel!r}")[:500]})
            return False
        if not sweep_dir.is_dir():
            _record_render(manifest, {
                "status": "error",
                "detail": (f"merged sweep dir missing on disk: "
                           f"{sweep_rel}")[:500]})
            return False
        model_path = sweep_dir / "report-model.json"
        if not model_path.is_file():
            detail = ("compiled model missing on disk: "
                      f"{sweep_rel}/report-model.json")
            status = "error"
        else:
            blob = model_path.read_bytes()
            try:
                model = json.loads(blob.decode("utf-8"))
            except Exception as e:
                model = None
                detail = f"compiled model unreadable: {e}"
                status = "error"
            if model is not None:
                ticker = model.get("ticker") or ""
                if not re.fullmatch(r"[A-Za-z0-9.\-]{1,32}", ticker or ""):
                    detail = f"model ticker not a safe profile name: {ticker!r}"
                    status = "error"
                else:
                    render_script = CODE / "scripts" / "render.py"
                    env = {k: v for k, v in os.environ.items()
                           if k not in ENV_DENY_FOR_TOOLS}
                    _assert_no_denied(env)
                    cmd = [sys.executable, str(render_script),
                           str(model_path),
                           "--sweep-dir", str(sweep_dir),
                           "--out-dir", str(sweep_dir)]
                    rp = model.get("reaction_profile") or {}
                    if rp.get("present"):
                        cmd += ["--profile", str(
                            CODE / "profiles" / f"{ticker}.json")]
                    proc = subprocess.run(
                        cmd, env=env, capture_output=True, text=True,
                        timeout=RENDER_TIMEOUT)
                    if proc.stdout.strip():
                        print(proc.stdout, end="", flush=True)
                    if proc.stderr.strip():
                        print(proc.stderr, end="", file=sys.stderr,
                              flush=True)
                    html_path = sweep_dir / "report.html"
                    md_path = sweep_dir / "report.md"
                    if proc.returncode == 0 and html_path.is_file() \
                            and md_path.is_file():
                        html_blob = html_path.read_bytes()
                        md_blob = md_path.read_bytes()
                        if not html_blob or not md_blob:
                            detail = ("render wrote an empty twin: "
                                      f"html {len(html_blob)} bytes, "
                                      f"md {len(md_blob)} bytes")
                        elif b'id="report-model"' not in html_blob:
                            detail = ("report.html carries no model "
                                      "data island")
                        elif (html_path.read_bytes() != html_blob
                              or md_path.read_bytes() != md_blob):
                            detail = ("report twins changed during "
                                      "validation")
                        else:
                            # Issue #258: the chart flag separates
                            # history from forecast — a forecast-only
                            # SVG records "svg-forecast-only", never
                            # "svg", so a monitoring check on
                            # chart=svg cannot mistake it for a real
                            # price chart.
                            chart = ("svg-forecast-only"
                                     if b'aria-label="Price chart '
                                        b'(forecast only)"' in html_blob
                                     else "svg"
                                     if b'aria-label="Price chart"'
                                     in html_blob else "table")
                            files = [
                                {"path": "report.html",
                                 "bytes": len(html_blob),
                                 "sha256": hashlib.sha256(
                                     html_blob).hexdigest()},
                                {"path": "report.md",
                                 "bytes": len(md_blob),
                                 "sha256": hashlib.sha256(
                                     md_blob).hexdigest()},
                            ]
                            appended = _append_sweep_files(
                                sweep_dir, files)
                            if not appended:
                                # Issue #256: the sweep index could
                                # not be updated and validated — never
                                # record "rendered" with an index that
                                # does not list the twins. Fall through
                                # to the fail-closed tail: twins
                                # removed, marker written, status
                                # "error" recorded.
                                detail = ("sweep index append failed "
                                          "(manifest.json not updated "
                                          "or not validated)")
                                status = "error"
                            else:
                                _record_render(manifest, {
                                    "status": "rendered",
                                    "sweep_dir": sweep_rel,
                                    "files": files,
                                    "files_appended": appended,
                                    "chart": chart,
                                    "sweep_dir_fallback": True,
                                    "ticker": ticker,
                                })
                                return True
                    elif proc.returncode == 0:
                        detail = ("render exited 0 but report.html / "
                                  "report.md missing")
                    elif proc.returncode == 2:
                        status = "refused"
                        detail = ("render.py refused (exit 2): "
                                  + (proc.stderr.strip()
                                     or proc.stdout.strip()))
                    else:
                        detail = (f"render.py exited {proc.returncode}: "
                                  f"{proc.stderr.strip()}")
    except subprocess.TimeoutExpired:
        status = "error"
        detail = f"render timed out after {RENDER_TIMEOUT}s"
    except Exception as e:  # noqa: BLE001 - the fleet must publish
        status = "error"
        detail = f"render hook failed: {type(e).__name__}: {e}"
    # Fail-closed tail for every non-rendered outcome: never leave
    # report twins in place that this run did not validate, and
    # make render_error.txt name the CURRENT cause.
    entry = {"status": status, "detail": detail[:500]}
    if isinstance(sweep_rel, str) and sweep_rel:
        entry["sweep_dir"] = sweep_rel
        entry["error_file"] = f"{sweep_rel}/render_error.txt"
    if sweep_dir is not None:
        stale = []
        for twin in ("report.html", "report.md"):
            p = sweep_dir / twin
            if p.is_file():
                try:
                    os.remove(p)
                except OSError as exc:
                    stale.append(twin)
                    entry["cleanup_failed"] = (
                        f"{type(exc).__name__}: {exc}")[:300]
        if stale:
            entry["suppress_render"] = [
                f"{sweep_rel}/{t}" for t in ("report.html", "report.md")]
        marker = sweep_dir / "render_error.txt"
        try:
            # Issue #258: explicit UTF-8 — the old locale-default
            # write raised UnicodeEncodeError on a non-UTF-8 host
            # locale + non-ASCII detail, and that exception escaped
            # maybe_render (the tail sits outside the generic
            # except above) so publish() never ran. Any marker-write
            # failure is recorded as evidence and the fleet still
            # publishes; it can never skip publish().
            marker.write_text(f"render {status}: {detail}\n",
                              encoding="utf-8")
        except Exception as exc:  # noqa: BLE001 - marker is evidence
            entry["marker_write_failed"] = (
                f"{type(exc).__name__}: {exc}")[:300]
    _record_render(manifest, entry)
    return False


def _execute(job):
    # #231: an intent precedes ALL effects, including ledger publish.
    # Never clear it just because the body returned/raised: failures
    # can follow partial effects. Only verified completion clears it.
    if _begin_execution(job):
        _GDELT_INFLIGHT.add(job.get("id") if isinstance(job, dict) else None)   # 959ag-8
        try:
            return _execute_body(job)
        finally:
            _GDELT_INFLIGHT.discard(job.get("id") if isinstance(job, dict) else None)


def _record_publish_failure(job):
    """Publish failures must be observable on the bus, not just
    local (shared by the harvest and top30 branches)."""
    try:
        err = BUS / "queue" / "claims" / f"{job['id']}.error.json"
        err.write_text(json.dumps(
            {"worker": os.uname().nodename, "at": now(),
             "error": "publish failed"}))
        push_bus(f"publish failed {job['id']}")
    except Exception:
        pass


# --- incomplete gdelt-fetch jobs: yield the lane when stuck -----------
# An incomplete job keeps its queue position, so main() would re-select
# it first every cycle and break after one job. Mechanism: DEFERRAL keyed
# on PROGRESS. After each incomplete run the worker records the cumulative
# done-file count (files_done + macro_files_done from the run's sidecar). A
# run whose count did not exceed the previous recorded count is a stall;
# GDELT_STALL_LIMIT consecutive stalls defer the job for GDELT_DEFER_SECONDS,
# during which main() skips it (no claim) so later jobs run. A run that
# advances the count resets the stalls, so a budget-limited chunk that
# keeps processing files is never demoted. After the deferral expires the
# job gets one retry; a further stall defers it again. Local state (per
# worker host), under JOB_STATE/gdelt-progress; failures to read or write
# it fail OPEN (no deferral).
GDELT_STALL_LIMIT = 3
GDELT_DEFER_SECONDS = 6 * 3600


def _gdelt_progress_path(job_id):
    return JOB_STATE / "gdelt-progress" / f"{job_id}.json"


def _gdelt_progress_read(job_id):
    try:
        d = json.loads(_gdelt_progress_path(job_id).read_text())
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _gdelt_note_incomplete(job_id, total, now_ts=None, pub_id=None, landed_out=None):
    """Record one incomplete run; returns the stored record or None.
    959am-10: with pub_id (the landed publication's archive tip) the update is
    idempotent: replaying the SAME publication (cleanup replay after the intent
    could not be unlinked) returns the stored record and counts no second
    stall. A distinct later publication with no progress still counts.
    959di F12: landed_out (a list) receives the stall-limit probe's landed verdict, so a caller
    that is about to clean up can take its landed branch instead of discarding the landing."""
    now_ts = time.time() if now_ts is None else now_ts
    try:
        prev = _gdelt_progress_read(job_id) or {}
        # 959az F12: an invalid saved record (nonnumeric total/stalls, negative, bool) is
        # treated as missing (fail open), never compared or converted.
        _pt, _ps = prev.get("total"), prev.get("stalls", 0)
        if not ((_pt is None or (isinstance(_pt, int) and not isinstance(_pt, bool) and _pt >= 0))
                and isinstance(_ps, int) and not isinstance(_ps, bool) and _ps >= 0):
            prev = {}
        if pub_id and prev.get("last_pub") == pub_id:
            # 959ax ax-10: an earlier call may have replaced the progress file and failed its directory
            # sync; the replay must make that rename durable before it reports success (a failure
            # raises into the except below and returns None, so the callers keep the intent)
            _fsync_dir(_gdelt_progress_path(job_id).parent)
            return prev
        prev_total = prev.get("total")
        progressed = (total > 0) if prev_total is None else (total > prev_total)
        stalls = 0 if progressed else int(prev.get("stalls", 0)) + 1
        # The stored total never goes DOWN: a run that reports fewer
        # files (for example a failure path) must not lower the bar and
        # make the next unchanged run look like progress.
        # 1126: written_at and sha stamp the admission base and the checkout
        # that earned this record, so _gdelt_reset_stale_progress can reset
        # stall state a re-queue or a promotion has superseded.
        rec = {"total": max(int(prev_total or 0), int(total)),
               "stalls": stalls, "deferred_until": 0,
               "written_at": now_ts, "sha": update_checkout_sha()}
        _lp = pub_id or prev.get("last_pub")
        if _lp:
            rec["last_pub"] = _lp
        if stalls >= GDELT_STALL_LIMIT:
            # 959bb F-959-10: a deferral must not hide a publication that DID land. A
            # no-publish outcome (an unconfirmed push) keeps its candidate, so probe it
            # before the deferral is written: when the candidate's own publication is on
            # the remote, record its progress without deferring, and let the next poll
            # reconcile the completion instead of holding the job for GDELT_DEFER_SECONDS.
            _landed = False
            _probe_progress = False
            if _gdelt_candidate_path(job_id).exists():
                try:
                    _pr = _gdelt_candidate_probe(job_id)
                except Exception:   # noqa: BLE001 - a probe failure is not proof either way
                    _pr = ("unknown",)
                if _pr[0] == "landed":
                    if landed_out is not None:
                        landed_out.append(_pr)
                    try:
                        _lt = int(_pr[3])
                    except (IndexError, TypeError, ValueError):
                        _lt = 0
                    if _lt > 0:
                        # 959dd F16: the verified total decides whether progress occurred BEFORE the
                        # saved high-water mark is raised. A verified total above the prior saved one
                        # is progress: the stall count resets and no deferral is written. At or below
                        # it the stall count and the deferral stay unchanged.
                        if _lt > int(prev_total or 0):
                            rec["stalls"] = 0
                            _probe_progress = True
                        rec["total"] = max(rec["total"], _lt)
                    # 959cc F10: only a FINAL landed publication is exempt from the
                    # deferral (it needs completion reconciliation, not a 6 h hold).
                    # A landed INCOMPLETE publication with no progress still receives
                    # deferred_until: without it the fail/publish/note loop repeats
                    # every poll and blocks the lane.
                    _landed = gdelt_is_finished_status(_pr[1])
            if not _landed and not _probe_progress:
                rec["deferred_until"] = now_ts + GDELT_DEFER_SECONDS
        path = _gdelt_progress_path(job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        # 959aw aw-9: durable before any caller releases the intent or clears the candidate:
        # temp file + fsync + replace + parent-directory fsync (_write_receipt). A failure
        # returns None and the callers neither release nor clear.
        _write_receipt(path, json.dumps(rec))
        return rec
    except Exception:
        return None


def _gdelt_deferred(job_id, now_ts=None):
    now_ts = time.time() if now_ts is None else now_ts
    rec = _gdelt_progress_read(job_id)
    if not rec:
        return False
    try:
        until = float(rec.get("deferred_until", 0) or 0)
    except (TypeError, ValueError, OverflowError):
        return False  # unreadable deadline: fail open, like missing or invalid JSON
    if not math.isfinite(until):
        return False  # an infinite deadline would defer the job forever
    return until > now_ts


def _gdelt_entry_added_ts(job):
    """1126: the queue entry's admission instant as epoch seconds, or None
    when the entry carries no parseable `added`. A naive stamp has no defined
    comparison base, so it is no re-admission evidence either."""
    a = job.get("added") if isinstance(job, dict) else None
    if not isinstance(a, str) or not a.strip():
        return None
    try:
        dt = datetime.fromisoformat(a.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    try:
        return dt.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


def _gdelt_reset_stale_progress(job, now_ts=None):
    """1126: reset stall state earned under a superseded admission or checkout.

    A deferral binds the queue admission and the code that earned it: the
    2020-06-15 probe earned a 6 h deferral under pre-#1124 code, and neither
    the pull-and-re-queue nor the promotion cleared it, so the fixed worker
    never claimed the job. Reset `stalls` and `deferred_until` when either
    holds:

    - re-admission: the entry's `added` is strictly newer than the last
      progress write (a pull + re-queue replaced the entry), or
    - promotion: update_checkout_sha() differs from the sha that wrote the
      record.

    `total` and `last_pub` are kept: the done high-water and the idempotency
    key are facts about published work, not about staleness. A pre-1126 record
    (no written_at/sha) with stall state gets one migration reset. A record
    with nothing stale is left untouched. A missing or unparseable `added` and
    an empty update_checkout_sha() never trigger a reset. The comparison is
    strict: added == written_at does not reset."""
    now_ts = time.time() if now_ts is None else now_ts
    job_id = job.get("id") if isinstance(job, dict) else None
    if not isinstance(job_id, str):
        return False
    rec = _gdelt_progress_read(job_id)
    if not rec:
        return False
    try:
        _st = float(rec.get("stalls", 0) or 0)
        _du = float(rec.get("deferred_until", 0) or 0)
    except (TypeError, ValueError, OverflowError):
        return False
    if not math.isfinite(_st) or not math.isfinite(_du):
        return False
    if _st <= 0 and _du <= 0:
        return False  # nothing stale; a legacy clean record stays untouched
    try:
        _wa = float(rec.get("written_at"))
        if not math.isfinite(_wa) or _wa < 0:
            _wa = 0.0
    except (TypeError, ValueError, OverflowError):
        _wa = 0.0  # a pre-1126 record has no write stamp
    _added = _gdelt_entry_added_ts(job)
    _cur = update_checkout_sha()
    if not ((_added is not None and _added > _wa) or (_cur and rec.get("sha") != _cur)):
        return False
    new = dict(rec)
    new["stalls"] = 0
    new["deferred_until"] = 0
    new["written_at"] = now_ts
    new["sha"] = _cur
    _write_receipt(_gdelt_progress_path(job_id), json.dumps(new))
    return True


def _gdelt_move_dir(src, dst):
    """959aq aq-16: move a directory into the quarantine destination. A rename when the
    two sit on one filesystem. Across devices (EXDEV) the pair is copied to a scratch name
    inside the destination parent, renamed to its final name (so a complete destination is
    never partial), and only then is the source removed. A replay after an interruption
    finds one of three states and finishes it: destination complete (remove the leftover
    source, never copy it over the destination), destination absent (remove any scratch,
    copy again from the intact source), or the source already gone."""
    import errno as _errno
    src, dst = Path(src), Path(dst)
    if dst.exists():
        # a complete destination from an earlier interrupted move: the source is a leftover
        if src.exists():
            # 959at at-15: the rename that created dst may have been interrupted before its
            # directory sync. Make the destination entry durable (its parent, and the
            # directory itself) BEFORE the only other copy is removed.
            _fsync_dir(dst)
            _fsync_dir(dst.parent)
            shutil.rmtree(src)
        return
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != _errno.EXDEV:
            raise
    tmp = dst.parent / (dst.name + ".copying")
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(src, tmp, symlinks=True)
    # 959at at-16: sync every copied file, then every copied DIRECTORY bottom-up (a file's
    # fsync does not persist its directory entry), the scratch root last, before the rename.
    for _dp, _dn, _fn in os.walk(tmp, topdown=False):
        for _f in _fn:
            _p = os.path.join(_dp, _f)
            if os.path.islink(_p):
                continue
            _fd = os.open(_p, os.O_RDONLY)
            try:
                os.fsync(_fd)
            finally:
                os.close(_fd)
        _fsync_dir(_dp)
    os.rename(tmp, dst)
    _fsync_dir(dst.parent)
    shutil.rmtree(src)


def _gdelt_new_qdir(root, job_id):
    """959at at-17: a quarantine destination for a NEW record is always a fresh, empty
    directory. The old name (job id + wall-clock milliseconds) could repeat after a clock
    step, and an existing directory was accepted, so _gdelt_move_dir took an earlier
    quarantine's contents as proof that the new source had already been copied and
    deleted the new source. A name that exists is skipped (a numeric suffix); an existing
    directory is reused only when a replay reads it back from its own record."""
    ms = int(time.time() * 1000)
    for n in range(10000):
        d = root / (("%s-%d" % (job_id, ms)) if n == 0 else ("%s-%d-%d" % (job_id, ms, n)))
        try:
            d.mkdir(parents=True)
            return d
        except FileExistsError:
            continue
    raise OSError("no free quarantine directory for %s" % job_id)


_CLAIM_NOW = object()   # 959aw aw-3: "the claim this host holds now" (the admission-time default)


def _gdelt_quarantine_checkpoint(job_id, workdir, intent_ident=None, claim_attempt=_CLAIM_NOW):
    """After checkpoint-io-failed the local state/out pair is NOT safe to
    reuse (complete match rows can sit beside a done.txt that lacks their
    file, so a retry would archive duplicates). Move the pair aside, outside
    workdir (publish() never carries it), and CONFIRM both fixed directories
    are gone: the next admitted attempt then restores the newest PUBLISHED
    snapshot from the archive, or starts from a clean empty pair when none is
    published. Returns True only when the confirmation holds.
    959aw aw-3: `claim_attempt` is the claim of the PRODUCING attempt. A recovery that runs
    after that claim was replaced passes the pre-publication record's claim (None when it is
    unknown: the checkpoint is then recovered without releasing any unidentified claim);
    only the admission-time default binds the claim held now."""
    wd = Path(workdir)
    _claim = _local_claim_attempt(job_id) if claim_attempt is _CLAIM_NOW else (
        claim_attempt if isinstance(claim_attempt, str) and claim_attempt else None)
    try:
        # 959r F7: the destination is persisted BEFORE either directory
        # moves. A later attempt finds the record and replays the unfinished
        # move into the SAME destination, so a half-moved pair is never
        # split across two quarantine dirs or forgotten. Publication stays
        # blocked (False) until both original paths are confirmed gone.
        root = JOB_STATE / "gdelt-quarantine"
        # 959u F7: durable parents before the record is written or either
        # source directory moves (same pattern as the cleanup marker).
        # 959v F5: the identity bound to the record is the intent of THIS
        # admission. No intent means there is nothing to bind: hold (False)
        # instead of writing an identity-less record.
        # 959aj-8: the identity captured when admission wrote the intent
        # durably is carried in, so a later intent READ failure cannot make the
        # unsafe checkpoint unrecoverable. A readable intent that differs from
        # the captured identity is a different attempt: nothing is moved.
        _now_ident = _gdelt_intent_identity(job_id)
        if intent_ident is not None:
            if _now_ident is not None and _now_ident != intent_ident:
                return False
            ident = intent_ident
        else:
            ident = _now_ident
        if ident is None:
            return False
        try:
            _ensure_durable_dir(root)
        except OSError:
            # 959y F9: no durable quarantine root, so no record can exist.
            # Park the unsafe pair in place (the 959w F7 pattern, a rename
            # that needs no new space) so the held intent never ends with
            # the pair still under the live gdelt-state/gdelt-out names.
            _gdelt_park_unsafe_pair(wd, ident, _claim)
            return False
        rec = root / ("%s.pending.json" % job_id)
        qdir = None
        if rec.exists():
            try:
                data = json.loads(rec.read_text())
                qdir = Path(data["qdir"])
                rec_ident = data.get("intent")
            except (ValueError, KeyError, TypeError, OSError):
                # 959v F5: an unreadable record is replay evidence: never
                # overwrite it with a fresh identity. Hold until resolved.
                return False
            if rec_ident != ident:
                # 959v F8: the record belongs to an EARLIER attempt (its
                # intent is gone, ours is different). Never move this
                # attempt's workdir for it: retire it (its claim is handed
                # off by its own recorded attempt) and admit afresh.
                if not _gdelt_retire_stale_record(job_id, data):
                    return False
                qdir = None
        if qdir is None:
            try:
                qdir = _gdelt_new_qdir(root, job_id)   # 959at at-17: always a fresh empty dir
                # 959t F7: the record also binds the workdir and the intent
                # identity, so admission can replay the move on its own.
                # 959v F4: and the claim attempt held NOW, so a later
                # attempt's replacement claim is never released for this
                # record.
                _write_synced(rec, json.dumps({
                    "qdir": str(qdir), "workdir": str(wd),
                    "intent": ident,
                    "claim_attempt": _claim}))
            except OSError:
                # 959w F7: no record could be persisted (e.g. ENOSPC). The
                # unsafe pair is parked IN PLACE by rename (needs no new
                # space), under a name bound to this attempt's intent, so it
                # cannot be reused; admission recovers it later. The intent
                # is kept and the caller holds the job.
                _gdelt_park_unsafe_pair(wd, ident, _claim)
                return False
        qdir.mkdir(parents=True, exist_ok=True)
        for name in ("gdelt-state", "gdelt-out"):
            if (wd / name).exists():
                _gdelt_move_dir(wd / name, qdir / name)   # 959aq aq-16: works across devices
        _fsync_dir(wd)
        _fsync_dir(qdir)
        if (wd / "gdelt-state").exists() or (wd / "gdelt-out").exists():
            return False
        # 959u F4: the record is NOT dropped here. It stays until the caller
        # has released the intent (_gdelt_drop_quarantine_record), so a
        # failed sync after an unlink can never leave the intent held with
        # no record to replay.
        return True
    except OSError:
        return False


_GDELT_PARK_PREFIX = ".gdelt-restore-unsafe-"   # stripped from a published run by _strip_restore_stages


def _gdelt_park_unsafe_pair(wd, ident, claim_attempt=None):
    """959w F7: rename the unsafe state/out pair aside inside workdir. Best
    effort: a rename that fails leaves that directory where it is.
    959at at-18: the claim attempt held when the pair is parked is recorded in the parked
    name ("...-<name>@<attempt>"; a rename needs no new space), because recovery may run
    after that claim expired and a LATER attempt holds the job: the recovery record must
    name the claim of the attempt that parked the pair, never whatever claim exists then."""
    suffix = "@" + claim_attempt if isinstance(claim_attempt, str) and claim_attempt else ""
    for name in ("gdelt-state", "gdelt-out"):
        try:
            if (Path(wd) / name).exists():
                os.rename(Path(wd) / name,
                          Path(wd) / ("%s%s-%s%s" % (_GDELT_PARK_PREFIX, ident[:12], name, suffix)))
        except OSError:
            pass


def _gdelt_parked_halves(wd, ident):
    """959at at-18: [(src, dst, claim_attempt_or_None)] for the halves parked under this
    intent identity, in either name form (the legacy unsuffixed name has no attempt)."""
    wd = Path(wd)
    out = []
    for n in ("gdelt-state", "gdelt-out"):
        base = "%s%s-%s" % (_GDELT_PARK_PREFIX, ident[:12], n)
        if (wd / base).exists():
            out.append((wd / base, wd / n, None))
        try:
            _names = sorted(x.name for x in wd.iterdir() if x.name.startswith(base + "@"))
        except FileNotFoundError:
            _names = []
        for _nm in _names:
            out.append((wd / _nm, wd / n, _nm[len(base) + 1:] or None))
    return out


def _gdelt_recover_parked(job_id):
    """959w F7: admission-side recovery when no pending record exists. If the
    retained intent has a pair parked for ITS identity, write the record now
    (space may be back), put the pair back under its names and let the normal
    replay move it into the quarantine destination and release the intent.
    Returns True when nothing is parked or the replay completed."""
    ident = _gdelt_intent_identity(job_id)
    if ident is None:
        return True
    wd = OUT / job_id
    names = ("gdelt-state", "gdelt-out")
    halves = _gdelt_parked_halves(wd, ident)
    parked = [(src, dst) for src, dst, _a in halves]
    if not any(src.exists() for src, _ in parked):
        return True
    # 959at at-18: the record binds the claim attempt RECORDED when the pair was parked,
    # never the claim held now (a later attempt on a same-hostname worker could hold it and
    # the replay would remove that live claim). Halves that disagree, or a legacy name with
    # no attempt, leave it None: the files and the intent are recovered and no
    # unidentified claim is released.
    _attempts = {a for _s, _d, a in halves}
    rec_attempt = next(iter(_attempts)) if len(_attempts) == 1 else None
    root = JOB_STATE / "gdelt-quarantine"
    rec = root / ("%s.pending.json" % job_id)
    try:
        _ensure_durable_dir(root)
        qdir = _gdelt_new_qdir(root, job_id)
        _write_synced(rec, json.dumps({
            "qdir": str(qdir), "workdir": str(wd), "intent": ident,
            "claim_attempt": rec_attempt}))
        for src, dst in parked:
            if src.exists():
                if dst.exists():
                    raise OSError("%s already exists" % dst)
                os.rename(src, dst)
    except OSError:
        try:
            rec.unlink(missing_ok=True)   # retry the whole recovery next time
        except OSError:
            pass
        return False
    return _gdelt_replay_quarantine(job_id)


_GDELT_DROP_AFTER_HANDOFF = set()   # 959aa N9: job ids whose pending record execute() drops after the claim hand-off


def _gdelt_drop_quarantine_record(job_id):
    """959u F4: remove the pending record once the intent is released.
    Best effort: a record left behind is replayed harmlessly (both source
    paths are gone and the intent release is idempotent)."""
    root = JOB_STATE / "gdelt-quarantine"
    try:
        (root / ("%s.pending.json" % job_id)).unlink(missing_ok=True)
        _fsync_dir(root)
    except OSError:
        pass


def _gdelt_hand_off_claim(job_id, claim_attempt):
    """959v F4: release only the claim of the RECORDED attempt, or hand the
    release to the claim cleanup marker. A replacement claim (another
    attempt id) is never touched. Returns True when nothing is left to do
    or the hand-off is durable."""
    if not isinstance(claim_attempt, str) or not claim_attempt:
        return True       # no identity: it cannot be bound to a claim
    if _release_claim(job_id, only_own=True, expect_attempt=claim_attempt):
        return True
    try:
        mp = _gdelt_cleanup_marker(job_id)
        _ensure_durable_dir(mp.parent)
        _write_synced(mp, json.dumps({"claim_pending": True,
                                      "claim_attempt": claim_attempt}))
        return True
    except OSError:
        return False


def _gdelt_retire_stale_record(job_id, data):
    """959v F8: drop a pending record that belongs to an earlier attempt,
    after handing its claim off. Nothing is moved."""
    root = JOB_STATE / "gdelt-quarantine"
    try:
        if not _gdelt_hand_off_claim(job_id, data.get("claim_attempt")):
            return False
        (root / ("%s.pending.json" % job_id)).unlink(missing_ok=True)
        _fsync_dir(root)
        return True
    except (OSError, AttributeError):
        return False


def _gdelt_replay_quarantine(job_id):
    """959t F7: admission-side replay of an unfinished quarantine move. Moves
    whatever is left of the recorded workdir pair into the RECORDED
    destination, confirms both original paths are gone, drops the record and
    only then releases the retained intent (bound to the recorded intent
    identity, so a later attempt's intent is never removed). Returns True
    when nothing is pending or the replay completed."""
    root = JOB_STATE / "gdelt-quarantine"
    rec = root / ("%s.pending.json" % job_id)
    try:
        if not rec.exists():
            return _gdelt_recover_parked(job_id)    # 959w F7
        data = json.loads(rec.read_text())
        qdir, wd = Path(data["qdir"]), Path(data["workdir"])
        expect = data.get("intent")
        if not isinstance(expect, str):
            # 959v F5: a record with no intent identity cannot proceed;
            # keep it as evidence and hold.
            return False
        if _intent_path(job_id).exists():
            cur = _gdelt_intent_identity(job_id)
            if cur is None:
                # 959w F8: the intent exists but its digest is unreadable.
                # Same rule as _gdelt_release_intent: retain BOTH records.
                return False
            if cur != expect:
                # 959v F8: a different attempt's intent is live. The shared
                # workdir belongs to it: move nothing, retire the stale
                # record.
                return _gdelt_retire_stale_record(job_id, data)
        qdir.mkdir(parents=True, exist_ok=True)
        # 959x F9: a crash between the record write and the rename-back in
        # _gdelt_recover_parked leaves halves parked under the recorded
        # intent identity. Put them back under their canonical names first
        # (a half whose canonical name is taken is a conflict: hold), so the
        # move below quarantines them and the check below sees them.
        parked = [(src, dst) for src, dst, _a in _gdelt_parked_halves(wd, expect)]   # 959at at-18
        for src, dst in parked:
            if src.exists():
                if dst.exists():
                    return False
                os.rename(src, dst)
        for name in ("gdelt-state", "gdelt-out"):
            if (wd / name).exists():
                _gdelt_move_dir(wd / name, qdir / name)   # 959aq aq-16
        # 959u F6: a source workdir that is already gone (retention, or an
        # earlier replay) is synced through the directory that contained it;
        # any other sync error stays retryable.
        _fsync_dir(wd if wd.exists() else wd.parent)
        _fsync_dir(qdir)
        if (wd / "gdelt-state").exists() or (wd / "gdelt-out").exists() \
                or any(src.exists() for src, _ in parked):
            return False
        # 959u F4: both source paths are confirmed absent. Release the
        # intent FIRST and drop the record only after the release is
        # confirmed, so a failure leaves the record for the next replay.
        if not _gdelt_release_intent(
                job_id, expect=expect,
                claim_attempt=data.get("claim_attempt")):
            return False
        # 959v F4: only the claim of the recorded attempt is released (or
        # handed to claim cleanup) before the record is removed.
        if not _gdelt_hand_off_claim(job_id, data.get("claim_attempt")):
            return False
        rec.unlink(missing_ok=True)
        _fsync_dir(root)
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def plan_mode_of(job):
    plan = parse_gdelt_fetch_job(job_text(job))
    return plan["mode"] if plan else None


def _gdelt_candidate_path(job_id):
    return JOB_STATE / "gdelt-candidate" / f"{job_id}.json"


def _gdelt_done_digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _gdelt_candidate_retain(job_id, workdir, status, mode, publication_id=None):
    """959ac-13: an UNCONFIRMED publication (the push response is not proof
    the remote update failed) retains the identity of the candidate that was
    pushed: the sha256 of its done.txt (the append-only completed-file set)
    plus its outcome status and mode.
    959ai-13: the write is durable (durable directory, fsync, atomic replace,
    directory fsync, the _write_receipt shape) and the result is returned:
    True when the record is on disk, False when it could not be written. Since
    959ag-8 the pre-push retain is load-bearing, so the caller must not push
    when it returns False.
    959ai-15/17: the record is bound to the producing attempt: the identity of
    the write-ahead intent on disk and the attempt of the claim this host
    holds, so admission reconciles only against that exact intent and hands
    off only that exact claim."""
    try:
        try:
            raw = (Path(workdir) / "gdelt-state" / "done.txt").read_bytes()
        except FileNotFoundError:
            raw = b""
        # 959al-9: a candidate with no readable intent identity can never
        # reconcile, so it is not recorded and the caller does not push.
        _ident = _gdelt_intent_identity(job_id)
        if _ident is None:
            return False
        # 959dh F11: the attempt is the one ADMITTED for this job in this process, never a fresh
        # read of the claim file. _local_claim_attempt() returns None when the file is unreadable
        # and this function still returned True, so the caller pushed a candidate whose
        # claim_attempt was null and the reconcile path after a restart could not bind it.
        if job_id in _ADMITTED_ATTEMPT:
            _att = _ADMITTED_ATTEMPT.get(job_id)
            if not (isinstance(_att, str) and _att):
                # admitted with a claim but no UUID captured: the record could never be bound to a
                # claim, so it is not written and the caller does not push.
                return False
        else:
            # legacy: this process never admitted the job, so there is no captured UUID and the
            # claim file is the only identity available (unchanged behaviour).
            _att = _local_claim_attempt(job_id)
        d = _gdelt_candidate_path(job_id)
        _ensure_durable_dir(d.parent)
        _write_receipt(d, json.dumps({
            "done_sha256": _gdelt_done_digest(raw),
            "status": str(status), "mode": mode,
            # 959ad-9: the unique id of THIS attempt's publication
            "publication_id": publication_id,
            "intent": _ident,
            "claim_attempt": _att}))
        _gdelt_prepub_clear(job_id)   # 959ap-10: the candidate now carries recovery
        return True
    except (OSError, TypeError, ValueError):
        return False


def _gdelt_candidate_clear(job_id):
    try:
        _gdelt_candidate_path(job_id).unlink(missing_ok=True)
    except OSError:
        pass


_GDELT_PROBE_JOB = {}   # 959dd F17: job id -> the manifest's job record of the last probed publication


def _gdelt_candidate_probe(job_id):
    """959ag-8: reconcile a recorded candidate against the REMOTE archive.
    Returns one of
      ("none",)                          no usable candidate record,
      ("landed", status, tip, total, publication_id, claim_attempt)
                                         the candidate's OWN publication is on
                                         the remote (matched by its publication
                                         id, done.txt digest and status),
      ("absent",)                        the lookup succeeded and the
                                         candidate's publication is not there,
      ("unknown",)                       the remote could not be read.
    The record itself is never changed here."""
    try:
        rec = json.loads(_gdelt_candidate_path(job_id).read_text())
        want = rec["done_sha256"]
        if not isinstance(want, str) or not re.fullmatch(r"[0-9a-f]{64}", want):
            # 959ax ax-11: a missing, null or malformed digest can never match, so "absent" would
            # discard evidence of a publication that may have landed: kept on the unknown path
            return ("unknown",)
        want_pub = rec["publication_id"]
        if not isinstance(want_pub, str) or not want_pub:
            return ("unknown",)   # 959as-12: kept as evidence of a push that may have landed
    except FileNotFoundError:
        return ("none",)          # 959as-12: ONLY an absent record means "no candidate"
    except (OSError, ValueError, KeyError, TypeError):
        # 959as-12: an unreadable or invalid record is not absent: it may be the only evidence
        # of a publication that landed, so it stays on the unknown (retained) path.
        return ("unknown",)
    arch = ROOT / "archive-push"
    try:
        # 959ao-11: a missing checkout is created from the archive origin here too
        # (a stop between retention and the push leaves none); only a failed clone
        # or a missing origin leaves the candidate "unknown" and retained.
        if not _gdelt_ensure_archive_checkout():
            return ("unknown",)
        if not _archive_is_own_worktree(arch):
            return ("unknown",)   # 959at at-11: never fetch through a parent repository
        fr = sh(f"git -C {shlex.quote(str(arch))} fetch origin "
                "+refs/heads/archive:refs/remotes/origin/archive", timeout=180)
        if fr.returncode != 0:
            return ("unknown",)
        # 959ag-8: the candidate's own run is found by its publication id among
        # the job's runs (not as "the latest run", which a later or stale
        # publication for the same job could be).
        mine = None
        unreadable = False
        for run_path in reversed(_gdelt_job_runs(arch, job_id)):
            try:
                pm = json.loads(_git_out(arch, "show", "%s:%s/manifest.json"
                                         % (GDELT_RESTORE_REF, run_path)).decode("utf-8"))
            except (RuntimeError, ValueError):
                # 959ai-14: a listed run whose manifest cannot be read or parsed
                # is NOT "not mine": it may be the publication that landed.
                unreadable = True
                continue
            if isinstance(pm, dict) and pm.get("publication_id") == want_pub:
                mine = (run_path, pm)
                break
        if mine is None:
            # Verified missing only when every listed manifest was readable.
            return ("unknown",) if unreadable else ("absent",)
        run_path, pm = mine
        _GDELT_PROBE_JOB[job_id] = pm.get("job") if isinstance(pm, dict) else None   # 959dd F17
        try:
            raw = _git_out(arch, "show",
                           "%s:%s/gdelt-state/done.txt" % (GDELT_RESTORE_REF, run_path))
        except RuntimeError:
            # 959ai-14: distinguish a verified-missing done.txt (the run's state
            # directory lists without it: the empty ledger) from an unreadable one.
            try:
                names = _git_out(arch, "ls-tree", "--name-only", GDELT_RESTORE_REF,
                                 "%s/gdelt-state/" % run_path).decode("utf-8", "replace").split("\n")
            except RuntimeError:
                return ("unknown",)
            if "%s/gdelt-state/done.txt" % run_path in names:
                return ("unknown",)
            raw = b""
        if _gdelt_done_digest(raw) != want:
            return ("absent",)
        ptools = pm.get("tools")
        pstatus = ptools.get("gdelt-fetch") if isinstance(ptools, dict) else None
        if not isinstance(pstatus, str) or pstatus != str(rec.get("status")):
            return ("absent",)
        tip = _git_out(arch, "rev-parse", GDELT_RESTORE_REF).decode().strip()
        # 959ae-11: also return the verified manifest's gdelt_fetch total, so the
        # caller records real progress and not a stall with total 0.
        # 959ap-4: the manifest's publication_id (not the moving archive tip) is the
        # progress key, so an unrelated publication between two replays of the same
        # run cannot count a second stall.
        # 959df R244-10: also return the PRODUCING claim attempt from the record this probe already
        # read, so no caller needs a second (failable) re-read to bind the completion; a failed
        # re-read used to fall to attempt=None, which fail-opens against a replacement claim.
        return ("landed", pstatus, tip, _gdelt_total_done(pm.get("gdelt_fetch")), want_pub,
                rec.get("claim_attempt"))
    except Exception:
        return ("unknown",)


def _gdelt_candidate_landed(job_id):
    """959ac-13: (status, tip_sha, verified gdelt_fetch total) when the job's
    retained candidate publication already landed on the remote, else None (no
    record, not landed, or the lookup failed: the normal path)."""
    r = _gdelt_candidate_probe(job_id)
    return r[1:4] if r[0] == "landed" else None


# 959ag-8: jobs whose gdelt-fetch body is running in THIS process; admission
# must not reconcile their pre-push candidate while the attempt is live.
_GDELT_INFLIGHT = set()


def _gdelt_persist_claim_obligation(job_id, claim_attempt):
    """959al-11: record, durably and BEFORE the intent is removed, that the
    producing attempt's claim still has to be released (the claim_pending
    cleanup marker _gdelt_retry_cleanup consumes). A crash between the intent
    removal and the claim release then leaves the obligation on disk. Returns
    False when it could not be persisted (the caller keeps the intent)."""
    if not isinstance(claim_attempt, str) or not claim_attempt:
        return True       # no identity: it cannot be bound to a claim
    try:
        mp = _gdelt_cleanup_marker(job_id)
        _ensure_durable_dir(mp.parent)
        _write_synced(mp, json.dumps({"claim_pending": True,
                                      "claim_attempt": claim_attempt}))
        return True
    except OSError:
        return False


GDELT_PREPUB_QUIET_SECONDS = 300


def _gdelt_release_intent_with_obligation(job_id, archive_sha=None):
    """959aq aq-17: release the intent of an incomplete attempt AFTER the claim obligation
    of the producing attempt is durable (the claim_pending cleanup marker, bound to the
    claim attempt this host holds now). A stop after the intent and candidate are gone but
    before execute() writes its own marker then leaves the obligation on disk, and
    _gdelt_retry_cleanup releases that claim (and only that attempt's, never a replacement)
    once the intent is gone and completion is not pending. Returns True when the intent
    is released; False when the obligation could not be persisted (the intent is kept)
    or the release failed (its own cleanup marker stands). The marker is kept on success:
    execute() rewrites it and removes it after its confirmed claim release."""
    if not _gdelt_persist_claim_obligation(job_id, _local_claim_attempt(job_id)):
        return False
    return _gdelt_release_intent(job_id, archive_sha, drop_marker=False)


def _gdelt_prepub_path(job_id):
    return JOB_STATE / "gdelt-prepub" / f"{job_id}.json"


def _gdelt_writer_path(job_id):
    return JOB_STATE / "gdelt-prepub" / f"{job_id}.writer.json"


def _gdelt_unknown_pgid_alive(rec):
    """959av av-13: a record with no usable pgid (the post-spawn write failed, or the worker stopped
    between the two writes). Held (True) while a filter of that spawn can still exist or the spawning
    worker can still write; False once none can. Records without the identity fields (older, or damaged)
    stay unknown (True), as before."""
    if not (isinstance(rec, dict) and rec.get("spawning") is True and isinstance(rec.get("token"), str)):
        return True
    tok = rec["token"]
    if tok in _SPAWN_REAPED:
        return False                      # this process reaped it and the group tested empty
    boot, cur = rec.get("boot"), _boot_id()
    if isinstance(boot, str) and cur and boot != cur:
        return False                      # rebooted: no process of that boot survives
    sp, sst = rec.get("spawner"), rec.get("spawner_start")
    if isinstance(sp, int) and not isinstance(sp, bool) and sp > 1:
        try:
            os.kill(sp, 0)
            now_st = _proc_starttime(sp)
            if not (sst is not None and now_st is not None and now_st != sst):
                return True               # the spawning worker is alive: it may still spawn or write
        except ProcessLookupError:
            pass
        except OSError:
            return True
    found = _proc_has_spawn_token(tok)
    return True if found is None else found


def _gdelt_filter_alive(job_id):
    """959as-13: True when the filter process group recorded for this job may still be running.
    True is also returned when that cannot be ruled out (unreadable record, a live group whose
    leader start time cannot be compared, a record written before the spawn that never got its
    pgid: 959au au-4). False only when NO record exists (sh_group writes it before the spawn, so
    nothing was launched) or the recorded group is verified gone (no such group, or its pid now
    belongs to a process with another start time)."""
    p = _gdelt_writer_path(job_id)
    try:
        rec = json.loads(p.read_text())
        pgid, st = rec["pgid"], rec.get("starttime")
        if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 1:
            return _gdelt_unknown_pgid_alive(rec)
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return True
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True      # PermissionError etc.: a group exists that we cannot signal
    now_st = _proc_starttime(pgid)
    if st is not None and now_st is not None and now_st != st:
        return False     # the pid was reused by an unrelated process
    return True


def _gdelt_prepub_mark(job_id, landed_pub=None, landed_total=None):
    """959ap-10: durably record, BEFORE the filter starts, that attempt `intent` is in
    its pre-publication phase. No push can have started while this record exists and
    no candidate does (the candidate is retained before every push), so admission can
    recover a stop in that window without the six-hour claim reaper. Best effort: a
    failed write leaves today's behaviour (the intent holds the job)."""
    try:
        ident = _gdelt_intent_identity(job_id)
        if ident is None:
            return False
        d = _gdelt_prepub_path(job_id)
        _ensure_durable_dir(d.parent)
        _rec = {"intent": ident, "claim_attempt": _local_claim_attempt(job_id)}
        if isinstance(landed_pub, str) and landed_pub:
            # 959au au-6: the landed publication whose progress this recovery record already
            # counted, so a recovery of it counts no second stall
            _rec["landed_pub"] = landed_pub
            # 959aw aw-8: and the verified progress total of that publication, so a recovery
            # updates progress with the real total (not 0) and a later replay stays a no-op
            if isinstance(landed_total, int) and not isinstance(landed_total, bool) and landed_total >= 0:
                _rec["landed_total"] = landed_total
        _write_receipt(d, json.dumps(_rec))
        return True
    except (OSError, TypeError, ValueError):
        return False


def _gdelt_quarantine_checkpoint_marked(job_id, workdir, intent_ident=None):
    """959as-15: record the unsafe outcome (best effort, BEFORE any move), then quarantine.
    The quarantine runs whether or not the record could be written (as before)."""
    _gdelt_prepub_mark_unsafe(job_id)
    return _gdelt_quarantine_checkpoint(job_id, workdir, intent_ident)


def _gdelt_prepub_mark_unsafe(job_id):
    """959as-15: record on the pre-publication record that this attempt's checkpoint was
    reported UNSAFE, before quarantine is attempted. A later recovery then finishes the
    quarantine before it reopens the attempt. Returns False when it could not be recorded
    (the record stays as it was and the intent holds the job)."""
    try:
        p = _gdelt_prepub_path(job_id)
        rec = json.loads(p.read_text())
        if not isinstance(rec, dict):
            return False
        rec["unsafe"] = True
        _write_receipt(p, json.dumps(rec))
        return True
    except (OSError, ValueError, TypeError):
        return False


def _gdelt_prepub_clear(job_id):
    try:
        _gdelt_prepub_path(job_id).unlink(missing_ok=True)
    except OSError:
        pass


def _gdelt_prepub_quiet(job_id, now_ts=None):
    """True when nothing under the job's checkpoint directories changed in the last
    GDELT_PREPUB_QUIET_SECONDS (the filter fsyncs every record, so a live writer moves
    these mtimes). A listing error is not quiet."""
    now_ts = time.time() if now_ts is None else now_ts
    try:
        for sub in ("gdelt-state", "gdelt-out"):
            d = OUT / job_id / sub
            if not d.exists():
                continue
            paths = [d] + list(d.iterdir())
            if any(now_ts - p.stat().st_mtime < GDELT_PREPUB_QUIET_SECONDS for p in paths):
                return False
        return True
    except OSError:
        return False


def _gdelt_recover_prepub(job_id):
    """959ap-10: an intent with NO candidate and a pre-publication record bound to this
    intent: the worker stopped after the filter began (its checkpoint may have synced)
    but before the candidate was retained. Nothing was pushed. Once the checkpoint
    directory is quiet, release the intent and hand off the producing claim so the job
    retries; the retry's own checks validate the local pair before reuse. Returns
    ("recovered",), ("unknown",) (retained, retried at the next admission) or None."""
    try:
        rec = json.loads(_gdelt_prepub_path(job_id).read_text())
        rec_intent, rec_claim = rec.get("intent"), rec.get("claim_attempt")
    except (OSError, ValueError, AttributeError):
        return None
    ident = _gdelt_intent_identity(job_id)
    if ident is None or rec_intent != ident:
        return None      # a record of an earlier attempt: never releases this intent
    if not _gdelt_prepub_quiet(job_id):
        return ("unknown",)
    # 959as-13: quiet mtimes do not prove the filter exited (it can wait up to 600 s on one
    # download before its next record, and it is not signalled when only the worker dies).
    if _gdelt_filter_alive(job_id):
        return ("unknown",)
    # 959as-15: an unsafe outcome recorded for this attempt must finish quarantine before the
    # attempt is reopened.
    if rec.get("unsafe") and not _gdelt_quarantine_checkpoint(job_id, OUT / job_id, ident, claim_attempt=rec_claim):
        return ("unknown",)
    _lp = rec.get("landed_pub")
    _lt = rec.get("landed_total")
    if isinstance(_lp, str) and _lp:
        if isinstance(_lt, int) and not isinstance(_lt, bool) and _lt >= 0:
            # 959aw aw-8: the verified total with its publication id (959au au-6 keying kept)
            if _gdelt_note_incomplete(job_id, _lt, pub_id=_lp) is None:
                return ("unknown",)
        # total not recorded: progress is NOT written here (a 0 keyed by the publication id
        # would make the later candidate replay a no-op and lose the real total); the retained
        # candidate is rechecked by the admission replay, which updates progress with the
        # verified total and the same id
    else:
        # 959az F13: keyed by this attempt's intent identity, so a recovery poll that repeats
        # after a failed obligation write is deduplicated: one stall per interrupted attempt.
        _gdelt_note_incomplete(job_id, 0, pub_id="prepub:%s" % ident)
    if not _gdelt_persist_claim_obligation(job_id, rec_claim):
        return ("unknown",)
    if not _gdelt_release_intent(job_id, claim_attempt=rec_claim, drop_marker=False):
        return ("unknown",)
    if not _gdelt_hand_off_claim(job_id, rec_claim):
        return ("unknown",)
    _gdelt_prepub_clear(job_id)
    try:
        _gdelt_writer_path(job_id).unlink(missing_ok=True)
    except OSError:
        pass
    return ("recovered",)


def _gdelt_candidate_is_earlier_attempt(job_id):
    """959as-14: True only when the retained candidate is READABLE, names an intent identity,
    and that identity differs from the CURRENT intent's: it belongs to an earlier attempt
    (for example A, whose push was confirmed absent, before attempt B started). It then never
    blocks pre-publication recovery of B. An unreadable or invalid candidate, a candidate with
    no recorded identity, or no current identity is NOT such a case (it stays on the existing
    path and keeps the intent), so unknown evidence never permits a retry."""
    try:
        rec = json.loads(_gdelt_candidate_path(job_id).read_text())
        cand = rec.get("intent")
    except (OSError, ValueError, AttributeError):
        return False
    ident = _gdelt_intent_identity(job_id)
    return isinstance(cand, str) and bool(cand) and ident is not None and cand != ident


def _gdelt_reconcile_landed(job_id, jobtext, rec_claim, r):
    """959ag-8 (+959dh F12): reconcile a LANDED candidate (r from _gdelt_candidate_probe): a final
    status completes the job, an incomplete one records progress, and the candidate is cleared only
    after durable evidence exists. Shared by the admission path's first probe and its pre-cleanup
    re-probe."""
    _st, tip, total = r[1], r[2], r[3]
    if not gdelt_is_finished_status(_st):
        if _gdelt_note_incomplete(job_id, total, pub_id=r[4]) is None:
            return ("unknown",)   # 959ax ax-12: the progress is not durable: keep intent and candidate
        if not _gdelt_persist_claim_obligation(job_id, rec_claim):
            return ("unknown",)
        if not _gdelt_release_intent(job_id, tip, claim_attempt=rec_claim, drop_marker=False):
            return ("unknown",)
        # 959ai-17: hand off the PRODUCING attempt's claim (a replacement
        # claim is never touched), then drop the candidate.
        if not _gdelt_hand_off_claim(job_id, rec_claim):
            return ("unknown",)
        _gdelt_candidate_clear(job_id)
    else:
        # 959ai-16: the candidate is the only reconcile record until a
        # durable completion receipt exists: clear it only after that.
        if not _gdelt_persist_claim_obligation(job_id, rec_claim):
            return ("unknown",)
        # 959df R244-11: the same command check as the deferred path (the intent-identity gate
        # above only partially guards a replaced entry): never complete this entry with a
        # publication whose manifest names another command.
        if _gdelt_probe_job_mismatch(job_id, jobtext):
            print(f"_gdelt_reconcile {job_id}: archived publication is for a different job "
                  "command; not marked done", file=sys.stderr, flush=True)
            # the stale candidate and its intent are dropped so the entry runs as itself
            # (the claim is the replacement's: no obligation, nothing handed off)
            if not _gdelt_release_intent(job_id):
                return ("unknown",)
            _gdelt_candidate_clear(job_id)
            _gdelt_progress_clear(job_id)
            return ("mismatch",)
        # 959dd F19: bind the completion to the PRODUCING claim read from the retained candidate
        _ok = _mark_done({"id": job_id, "job": jobtext}, tip,
                         attempt=rec_claim if isinstance(rec_claim, str) and rec_claim else None,
                         recover=True)
        # 959bb F-959-3: a visible receipt is not durable evidence; see
        # _gdelt_durable_completion. Without durable evidence the candidate stays.
        if not (_ok or _gdelt_durable_completion(job_id)):
            return ("unknown",)
        _gdelt_candidate_clear(job_id)
        _gdelt_progress_clear(job_id)
    return r


def _gdelt_reconcile_at_admission(job_id):
    """959ag-8: a candidate recorded before the push and an intent still on
    disk mean the worker stopped somewhere between the push and the intent
    release. Reconcile that exact candidate against the remote instead of
    leaving the job blocked on this host:
      landed + final status   -> done (no re-download), intent released by the
                                 done marker, candidate cleared;
      landed + incomplete     -> intent released, progress noted, candidate
                                 cleared; the job resumes from that run;
      absent (remote read, nothing landed) -> candidate cleared, intent
                                 released; the local state republishes on retry;
      unknown (remote unreadable) -> everything retained, retried at the next
                                 admission, the job is NOT treated as done.
    Returns None when there was nothing to reconcile."""
    if job_id in _GDELT_INFLIGHT:
        return None
    if (_intent_path(job_id).exists() and _gdelt_prepub_path(job_id).exists()
            and (not _gdelt_candidate_path(job_id).exists()
                 or _gdelt_candidate_is_earlier_attempt(job_id))):
        return _gdelt_recover_prepub(job_id)   # 959ap-10; 959as-14 (earlier attempt's candidate)
    if not _gdelt_candidate_path(job_id).exists() or not _intent_path(job_id).exists():
        return None
    try:
        intent = json.loads(_intent_path(job_id).read_text())
        jobtext = intent.get("job") if isinstance(intent, dict) else None
    except (OSError, ValueError):
        return ("unknown",)
    # 959al-10: a gdelt-fetch command that no longer parses (for example a missing
    # --end) can have published a terminal bad-job report; its intent must still
    # reconcile like any other published run, or it blocks the job after a restart.
    _is_gdelt_text = isinstance(jobtext, str) and jobtext.split()[:1] == ["gdelt-fetch"]
    if not isinstance(jobtext, str) or (not _is_gdelt_text
            and plan_mode_of({"id": job_id, "job": jobtext}) is None
            and parse_gdelt_fetch_job(jobtext) is None):
        return None   # not a gdelt-fetch intent
    # 959ai-15: the candidate is bound to the intent of the attempt that
    # produced it. A leftover candidate of an earlier attempt (or a record with
    # no recorded identity) must never release a LATER attempt's intent.
    try:
        rec = json.loads(_gdelt_candidate_path(job_id).read_text())
        rec_intent, rec_claim = rec.get("intent"), rec.get("claim_attempt")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(rec_intent, str) or rec_intent != _gdelt_intent_identity(job_id):
        return None
    _GDELT_PROBE_JOB.pop(job_id, None)   # 959df R244-11: only THIS probe's record is judged
    r = _gdelt_candidate_probe(job_id)
    if r[0] == "landed":
        return _gdelt_reconcile_landed(job_id, jobtext, rec_claim, r)
    if r[0] == "absent":
        # 959dh F12: "absent" is ONE read of the remote, and the push that produced this candidate
        # may still land after it. _gdelt_note_incomplete() probes again at the stall limit and
        # throws the verdict away, so this cleanup could clear the candidate of a publication that
        # HAD landed, and the job would then re-run and republish. Re-probe before any cleanup: an
        # observed landing takes the landed branch, and an unverifiable read retains the candidate
        # and the intent (the documented "unknown" outcome) rather than clearing them.
        try:
            _re = _gdelt_candidate_probe(job_id)
        except Exception:   # noqa: BLE001 - a probe failure is not proof of absence
            _re = ("unknown",)
        if _re[0] == "landed":
            return _gdelt_reconcile_landed(job_id, jobtext, rec_claim, _re)
        if _re[0] == "unknown":
            return ("unknown",)
        # 959ap-5: key the stall by the retained attempt's publication id, so a retry
        # of THIS cleanup (marker write failed, intent and candidate kept) counts the
        # same failed attempt once; a distinct failed attempt has its own id and counts.
        try:
            _apid = json.loads(_gdelt_candidate_path(job_id).read_text()).get("publication_id")
        except (OSError, ValueError, AttributeError):
            _apid = None
        _seen = []   # 959di F12: a landing the stall-limit probe observes is not discarded
        if _gdelt_note_incomplete(job_id, 0, pub_id=_apid if isinstance(_apid, str) and _apid else None,
                                  landed_out=_seen) is None:
            return ("unknown",)   # 959ax ax-12: the stall is not recorded: keep intent and candidate
        if _seen:
            return _gdelt_reconcile_landed(job_id, jobtext, rec_claim, _seen[0])
        if not _gdelt_persist_claim_obligation(job_id, rec_claim):
            return ("unknown",)
        if not _gdelt_release_intent(job_id, claim_attempt=rec_claim, drop_marker=False):
            return ("unknown",)
        if not _gdelt_hand_off_claim(job_id, rec_claim):
            return ("unknown",)
        _gdelt_candidate_clear(job_id)
        return r
    return r


def _gdelt_reconcile_deferred(job):
    """959cc F16: reconcile a DEFERRED job's retained candidate against the remote,
    without claiming the job or starting acquisition.

    _gdelt_reconcile_at_admission returns None when no intent file exists, so a job
    whose final push landed but whose confirmation and immediate probe failed
    (candidate kept, intent released, deferred 6 h) used to stay unreconciled until
    the deferral expired. A fresh probe decides here: landed with a final status
    marks the job done and clears the candidate; landed with an incomplete status
    refreshes the progress record; absent (verified) or unknown leaves the fetch
    deferral untouched. Returns the probe result, or None when there was nothing to
    reconcile."""
    job_id = job.get("id") if isinstance(job, dict) else None
    if not isinstance(job_id, str):
        return None
    if job_id in _GDELT_INFLIGHT:
        return None
    if _intent_path(job_id).exists():
        return None   # an intent on disk is the admission path's reconciliation
    if not _gdelt_candidate_path(job_id).exists():
        return None
    _GDELT_PROBE_JOB.pop(job_id, None)
    r = _gdelt_candidate_probe(job_id)
    if r[0] != "landed":
        return r   # absent (verified) or unknown: the fetch deferral stands
    _st, tip, total = r[1], r[2], r[3]
    if not gdelt_is_finished_status(_st):
        _gdelt_note_incomplete(job_id, total, pub_id=r[4])
        return r
    # 959dd F17: the archived publication must be for THIS queue entry. Its manifest records the job
    # (id and command); a changed command (the entry was replaced) must not be marked done with the
    # old publication's archive, which would skip the live job. A changed entry is left eligible to
    # run: the stale candidate and its deferral are dropped. A matching publication reconciles
    # claimless, as before. A probe without a recorded job (a stub) keeps the legacy behaviour.
    _pj = _GDELT_PROBE_JOB.pop(job_id, _UNSET)
    if _pj is not _UNSET and not (isinstance(_pj, dict) and _pj.get("id") == job_id
                                  and _pj.get("job") == job.get("job")):
        print(f"_gdelt_reconcile_deferred {job_id}: archived publication is for a different job "
              "command; not marked done, the entry stays eligible to run",
              file=sys.stderr, flush=True)
        _gdelt_candidate_clear(job_id)
        _gdelt_progress_clear(job_id)
        return ("mismatch",)
    # 959de ARCH-1/F-9736: bind the completion to the PRODUCING attempt retained in the candidate
    # (a restart leaves _ADMITTED_ATTEMPT empty); complete only if the fresh queue revision holds
    # that attempt or no claim at all, never a replacement attempt's claim.
    # 959df R244-10: the attempt comes from the probe's own (successful) read of the candidate. A
    # probe result without it (an older stub) is re-read, and a failed re-read FAILS CLOSED: no
    # completion is written with attempt=None (that fail-opens against a replacement claim B).
    if len(r) > 5:
        _rc = r[5]
    else:
        try:
            _rc = json.loads(_gdelt_candidate_path(job_id).read_text()).get("claim_attempt")
        except (OSError, ValueError, AttributeError):
            print(f"_gdelt_reconcile_deferred {job_id}: producing claim attempt unreadable; "
                  "not marked done, retried next time", file=sys.stderr, flush=True)
            return ("unknown",)
    if (_mark_done({"id": job_id, "job": job.get("job")}, tip,
                   attempt=_rc if isinstance(_rc, str) and _rc else None, recover=True)
            or _gdelt_durable_completion(job_id)):
        _gdelt_candidate_clear(job_id)
        _gdelt_progress_clear(job_id)
    return r


def _gdelt_cleanup_marker(job_id):
    return JOB_STATE / "gdelt-intent-cleanup" / f"{job_id}.json"


def _gdelt_intent_identity(job_id):
    """Identity of the write-ahead intent currently on disk (sha256 of its
    bytes: it carries the job text and the attempt's start time), or None
    when there is no intent."""
    try:
        return hashlib.sha256(_intent_path(job_id).read_bytes()).hexdigest()
    except OSError:
        return None


_UNSET = object()


def _gdelt_probe_job_mismatch(job_id, job_text):
    """959df R244-11: True when the last probe found the candidate's publication and its manifest
    records a DIFFERENT job (id or command) than the queue entry now being worked (the entry was
    replaced after the candidate was retained). The deferred path has had this check since
    959dd F17; the run and admission paths now share it. Consumes the probe's record; a probe
    that recorded no job (a stub, or a legacy manifest with no `job` object) keeps the legacy
    behaviour (False): only a RECORDED job that differs is a mismatch."""
    _pj = _GDELT_PROBE_JOB.pop(job_id, _UNSET)
    return isinstance(_pj, dict) and not (_pj.get("id") == job_id and _pj.get("job") == job_text)


def _gdelt_release_intent(job_id, archive_sha=None, expect=None,
                          drop_marker=True, claim_attempt=_UNSET):
    """Remove the write-ahead intent of an incomplete (already published)
    gdelt-fetch run and CONFIRM it is gone. On failure after retries a
    cleanup marker records the verified publication so the cleanup can be
    retried without rerunning the fetch; returns False then."""
    ident = _gdelt_intent_identity(job_id)
    if expect is not None and ident != expect and (
            ident is not None or _intent_path(job_id).exists()):
        # ident None while the intent file still exists means it is
        # unreadable: treat it like a mismatch, never unlink it.
        # A later attempt's intent: the marker is stale. Leave the intent
        # alone and drop only the marker.
        if ident is None:
            # 959q F4: unreadable intent: the cleanup marker is the retry
            # evidence, keep it and report the cleanup as not done.
            return False
        try:
            _gdelt_cleanup_marker(job_id).unlink(missing_ok=True)
        except OSError:
            pass
        return True
    for attempt in range(3):
        try:
            _intent_path(job_id).unlink(missing_ok=True)
            if JOB_STATE.exists():
                _fsync_dir(JOB_STATE)
        except OSError:
            time.sleep(0.05)
            continue
        if not _intent_path(job_id).exists():
            _gdelt_prepub_clear(job_id)   # 959ap-10: no intent, no pre-publication phase
            if drop_marker:
                # 959r F10: _gdelt_retry_cleanup passes drop_marker=False and
                # removes its marker only after _release_claim confirms.
                try:
                    _gdelt_cleanup_marker(job_id).unlink(missing_ok=True)
                except OSError:
                    pass
            return True
    try:
        mp = _gdelt_cleanup_marker(job_id)
        # 959s F6: durable parent directory + crash-durable atomic write.
        _ensure_durable_dir(mp.parent)
        _write_receipt(mp, json.dumps({"archive_sha": archive_sha,
                                       "intent": (ident if ident is not None
                                                  else _ADMITTED_INTENT.get(job_id)),
                                       "claim_attempt": (
                                           _local_claim_attempt(job_id)
                                           if claim_attempt is _UNSET
                                           else claim_attempt)}))
    except OSError:
        pass
    return False


def _strip_restore_stages(dest):
    """959n F6: remove abandoned .gdelt-restore-* stages under dest. The one
    exclusion publish() uses (the test drives this same helper). Returns the
    shell return code."""
    return sh(f"find {dest} -name '.gdelt-restore-*' -prune -exec rm -rf {{}} +",
              timeout=60).returncode


def _gdelt_absent_count(state_dir):
    """959z N9: progress count of absent files. Distinct (basename, effective
    URL) bindings from absent_urls.txt, plus basenames in absent.txt that have
    no binding (legacy). A re-404 at a NEW URL is a new binding and so counts
    as progress; an identical pair repeated does not."""
    state_dir = Path(state_dir)
    def _lines(n):
        # 959ak-b ak-5: LF-TERMINATED lines only, for both files (an
        # unterminated tail is a stop mid-append, not a recorded absence).
        try:
            return _gdelt_terminated_markers((state_dir / n).read_bytes())
        except FileNotFoundError:
            return []   # other read errors propagate, as the old absent.txt read did
    names = {l.strip() for l in _lines("absent.txt")}
    pairs, bound = set(), set()
    for l in _lines("absent_urls.txt"):
        parts = l.split()
        # 959ad-10: a binding counts only when its basename is a recorded
        # absent name; a binding for a name absent.txt does not list is not
        # an absent file.
        # 959ar ar-8: exactly two fields, as the filter's own reader requires (a record with
        # more fields is ignored by the filter and its URL is retried, so it is not a binding).
        if len(parts) == 2 and parts[0] in names:
            pairs.add((parts[0], parts[1]))
            bound.add(parts[0])
    return len(pairs) + len(names - bound)


def _gdelt_total_done(gf):
    """files_done + macro + absent + transient from a gdelt_fetch summary
    (0 when missing or malformed)."""
    gf = gf or {}
    try:
        return (int(gf.get("files_done", 0))
                + int(gf.get("macro_files_done", 0))
                + int(gf.get("absent_files", 0))
                + int(gf.get("transient_files", 0)))
    except (TypeError, ValueError, AttributeError):
        return 0


def _gdelt_completion_durable(job_id):
    """959ao-12: completion evidence other workers can rely on: a bus done record or a
    verified-done mark. 959ar-10: a local completion receipt alone is NOT enough, since
    peers cannot read this host's receipt store."""
    try:
        return bool(done(job_id) or job_id in _VERIFIED_DONE)
    except OSError:
        return False


def _gdelt_retry_cleanup(job_id):
    """Retry a recorded intent cleanup (see _gdelt_release_intent). Once the
    replayed intent is gone, release the bus claim THIS host placed; the
    marker stays (as claim_pending) until that release is confirmed."""
    _gdelt_replay_quarantine(job_id)   # 959t F7
    try:
        mp = _gdelt_cleanup_marker(job_id)
        if mp.exists():
            try:
                data = json.loads(mp.read_text())
                expect = data.get("intent")
            except (ValueError, AttributeError):
                data, expect = {}, None
            if data.get("claim_pending") is True:
                if not isinstance(data.get("claim_attempt"), str) \
                        or not data.get("claim_attempt"):
                    # 959n F14: missing/null/non-string/empty attempt = no
                    # identity: it cannot be bound to a claim, so never
                    # release one. Drop the marker.
                    mp.unlink(missing_ok=True)
                    return
                # 959ao-12: the replay must not release the producing claim while the
                # attempt's intent still stands and completion is not durable (no done
                # record, no completion receipt): that would let a peer claim and re-run
                # a job whose completion step never ran. Keep the claim and the marker;
                # the next admission re-checks.
                if _intent_path(job_id).exists() and not _gdelt_completion_durable(job_id):
                    return
                if _release_claim(job_id, only_own=True,
                                  expect_attempt=data.get("claim_attempt")):
                    mp.unlink(missing_ok=True)
                return
            if not isinstance(expect, str):
                # No recorded identity: it cannot be bound to an intent, so
                # never unlink one. Drop the unusable marker.
                mp.unlink(missing_ok=True)
                return
            # 959dh F4: the marker's RECORDED attempt is carried through the retry. Without it the
            # failure path of _gdelt_release_intent rewrote the marker with _local_claim_attempt(),
            # which after a reclaim names whatever attempt this host holds NOW: the cleanup then
            # kept or released a claim on an identity that never produced the publication.
            _rec_att = data.get("claim_attempt")
            if not isinstance(_rec_att, str) or not _rec_att:
                _rec_att = _UNSET   # legacy marker without an attempt: unchanged behaviour
            if _gdelt_release_intent(job_id, expect=expect,
                                     drop_marker=False,
                                     claim_attempt=_rec_att) \
                    and not _intent_path(job_id).exists():
                # Our intent is gone (not a mismatch that left a later
                # attempt's intent in place): release the claim.
                att = data.get("claim_attempt")
                if not isinstance(att, str) or not att:
                    # 959o F6: same identity guard as the claim_pending
                    # branch: no attempt id means a same-host legacy claim
                    # (which also lacks one) cannot be told from ours, so
                    # never release a claim. Drop the marker.
                    mp.unlink(missing_ok=True)
                    return
                if not _gdelt_completion_durable(job_id) and _intent_path(job_id).exists():
                    return   # 959ao-12: same guard as the claim_pending branch
                if _release_claim(job_id, only_own=True, expect_attempt=att):
                    mp.unlink(missing_ok=True)   # 959r F10: confirmed release
                else:
                    mp.parent.mkdir(parents=True, exist_ok=True)
                    _write_synced(mp, json.dumps({"claim_pending": True,
                                                  "claim_attempt": att}))
    except OSError:
        pass


def _gdelt_progress_clear(job_id):
    try:
        _gdelt_progress_path(job_id).unlink(missing_ok=True)
    except OSError:
        pass


def _execute_body(job):
    # Issue #381: normalize the untrusted `job` field ONCE, here,
    # before any dispatch, parse, or publish call below. `text` is
    # the string every .split()/== below uses; the raw queued value
    # stays in manifest["job"] as evidence. None becomes "" (an
    # empty job string, failed closed by the #371 branch below);
    # any other non-string type is rejected explicitly with its own
    # named failure — never an exception after intent persistence.
    raw_job = job.get("job") if isinstance(job, dict) else None
    text = raw_job if isinstance(raw_job, str) else ""
    invalid_job_type = raw_job is not None \
        and not isinstance(raw_job, str)
    # Issue #66 extension: first-party schedule jobs — no tools, no
    # archive publish; their outputs are ledger commits on main and
    # bus markers. Done is marked only when the effect is confirmed
    # (issue #434): run_ledger_guard returns True only when its
    # heartbeat commit is verified on main, run_ledger_watchdog
    # only when its signal decision reached the bus — a failed
    # delivery leaves the slot un-done instead of silently done.
    if text == "ledger-guard":
        if run_ledger_guard(job):
            # Issue #216: failure handling is centralized in
            # _mark_done (outbox retention, per-cycle drain,
            # heartbeat surfacing, local re-execution gate); callers
            # deliberately do not branch on its return.
            _mark_done(job, "ledger-guard")
        return
    if text == "ledger-watchdog":
        if run_ledger_watchdog(job):
            _mark_done(job, "ledger-watchdog")  # centralized #216 handling
        return
    workdir = OUT / job["id"]
    try:
        workdir.mkdir(parents=True, exist_ok=True)
    except OSError:
        # 959r F1: nothing has been touched yet, but _begin_execution has
        # already written the intent, which refuses re-entry until the claim
        # expires. A pre-effect setup failure takes the same retryable
        # recovery as setup-io-failed: release the intent and let execute()
        # release the claim. Failures AFTER an unconfirmed effect keep the
        # intent gate.
        if text.split()[:1] == ["gdelt-fetch"]:
            _gdelt_note_incomplete(job["id"], 0)
            if _gdelt_release_intent(job["id"]):
                return _incomplete(job, "setup-io-failed")
            return None
        # 959af-10: a non-GDELT job has no retryable recovery here. The intent
        # is already written, so re-raise and let the cycle logger report it.
        raise
    manifest = {"job": job, "worker": os.uname().nodename,
                "started": now(), "tools": {},
                # Issue #371: pin the running code SHA on EVERY run
                # manifest (same name/kind as the heartbeat) so the
                # exact code behind a run — including a no-op — is
                # proven from the archive alone.
                "code_sha": running_code_sha(),
                "code_sha_kind": "sha256-running-bytes",
                # Issue #382 (INS-373-374 F4): record the checkout
                # HEAD + update branch alongside the running-code
                # pin, mirroring the heartbeat fields. These are
                # DIAGNOSTICS only — checkout_sha is the release
                # checkout's HEAD, not proof of the running code
                # (it lies after a failed adopt, issue #160);
                # code_sha remains the running-code pin.
                "checkout_sha": update_checkout_sha(),
                "update_branch": UPDATE_BRANCH}
    if invalid_job_type:
        # Issue #381: a non-string `job` field (int, list, dict,
        # bool — anything but a string or None) is rejected
        # explicitly with its own named failure. None normalizes
        # to "" above and lands in the #371 unknown-job branch;
        # other types never reach a parser: the raw value stays
        # recorded in manifest["job"] as evidence, the run is
        # published + marked done-with-failure (same "done means
        # executed + archived" precedent as the unknown-job
        # branch), and no AttributeError escapes after intent
        # persistence. Only a failed publish leaves the job
        # unmarked.
        manifest["tools"] = {"invalid-job-type": "invalid-job-type"}
        manifest["finished"] = now()
        archive_sha = publish(job, workdir, manifest)
        if not archive_sha:
            _record_publish_failure(job)
        else:
            # Issue #149: only a successful publish marks the job
            # done. Issue #216: failure handling is centralized in
            # _mark_done.
            _mark_done(job, archive_sha)
        return
    # Issue #348: tokenize on whitespace exactly like the #346 F9
    # fix did for top30-enumerate (and like run_harvest's own
    # .split()), so a leading-space harvest job dispatches here
    # instead of falling through to parse_job (which returns []
    # and — since #371 — fails closed with a named unknown-job
    # failure instead of publishing an empty run as done).
    if text.split()[:1] == ["harvest-egx"]:
        manifest["tools"] = run_harvest(job, workdir)
        manifest["finished"] = now()
        archive_sha = publish(job, workdir, manifest)
        if not archive_sha:
            try:
                err = BUS / "queue" / "claims" / f"{job['id']}.error.json"
                err.write_text(json.dumps(
                    {"worker": os.uname().nodename, "at": now(),
                     "error": "publish failed"}))
                push_bus(f"publish failed {job['id']}")
            except Exception:
                pass
        else:
            # Issue #149: only a successful publish marks the job done.
            # Issue #216: failure handling is centralized in _mark_done.
            _mark_done(job, archive_sha)
        return
    # Issue #346 F9: tokenize on whitespace exactly like
    # parse_top30_job does (.split()), so a leading-space job
    # dispatches here instead of falling through to parse_job
    # (which returns [] and — since #371 — fails closed with a
    # named unknown-job failure instead of publishing an empty
    # run as done).
    if text.split()[:1] == ["top30-enumerate"]:
        # Issue #328: the registry grammar has no enumeration tool
        # (parse_job returns []), so this kind dispatches here like
        # harvest-egx — never through the tool loop. A bad job
        # string still publishes its named failure and marks done
        # (done means executed + archived, as for harvest-egx);
        # only a failed publish leaves the job unmarked.
        manifest["tools"] = run_top30_enumerate(job, workdir)
        manifest["finished"] = now()
        archive_sha = publish(job, workdir, manifest)
        if not archive_sha:
            _record_publish_failure(job)
        else:
            # Issue #149: only a successful publish marks the job done.
            _mark_done(job, archive_sha)
        return
    # Issue #446: walk-forward backtest cells (design #436 §6.4) —
    # same dispatch shape as diag-egx-ab above (before parse_job;
    # the registry has no backtest tool). The two-token prefix
    # keeps the registry grammar's `run <tool> <ticker>` jobs
    # untouched. A bad job string still publishes its named failure
    # and marks done (done means executed + archived, as for
    # diag-egx-ab); only a failed publish leaves the job unmarked.
    if text.split()[:2] == ["run", "backtest"]:
        manifest["tools"] = run_backtest(job, workdir)
        manifest["finished"] = now()
        archive_sha = publish(job, workdir, manifest)
        if not archive_sha:
            _record_publish_failure(job)
        else:
            # Issue #149: only a successful publish marks the job done.
            _mark_done(job, archive_sha)
        return
    # gdelt-fetch: GDELT GKG master download + filter
    if text.split()[:1] == ["gdelt-fetch"]:
        # 959ap-9: keep the probe's THREE outcomes. "unknown" (the remote could not be
        # read) must not fall through to acquisition: the candidate's publication may
        # have landed, and a fresh start would download both masters and publish a
        # second result for the same job. Retain the candidate, release this attempt's
        # intent and retry (reconciliation runs again at the next dispatch); only a
        # verified "absent" (or no record) goes on to acquisition.
        _GDELT_PROBE_JOB.pop(job["id"], None)
        _probe = _gdelt_candidate_probe(job["id"])
        if _probe[0] == "unknown":
            _gdelt_note_incomplete(job["id"], 0)
            if _gdelt_release_intent(job["id"]):
                return _incomplete(job, "probe-unknown")
            return None
        if _probe[0] == "landed" and _gdelt_probe_job_mismatch(job["id"], job.get("job")):
            # 959df R244-11: the retained publication was produced for a DIFFERENT command (the
            # queue entry was replaced). Marking this job done with its archive tip would skip
            # the live command. Drop the stale candidate and run the current command normally.
            print(f"gdelt-fetch {job['id']}: retained publication is for a different job command; "
                  "not marked done, running the current command", file=sys.stderr, flush=True)
            _gdelt_candidate_clear(job["id"])
            _gdelt_progress_clear(job["id"])
            _probe = ("absent",)
        _landed = _probe[1:4] if _probe[0] == "landed" else None
        if _landed is not None:
            # 959ac-13: the earlier "unconfirmed" publication DID land. Do not
            # re-download the masters (a failure there would publish
            # master-download-failed over the completed run): finish it.
            _lstatus, _ltip, _ltotal = _landed
            if not gdelt_is_finished_status(_lstatus):
                # 959au au-6: the candidate is cleared only AFTER the intent is released with
                # its claim obligation. Until then (a failed obligation write leaves this
                # attempt's intent on disk) a recovery record bound to the CURRENT intent (the
                # pre-publication record; no filter was launched, so admission can reconcile
                # it) and the landed candidate both stay, so a retry replays this cleanup.
                # The progress update is keyed by the landed publication id and runs first, so
                # a replay counts no second stall (idempotent on last_pub).
                _gdelt_prepub_mark(job["id"], landed_pub=_probe[4], landed_total=_ltotal)
                if _gdelt_note_incomplete(job["id"], _ltotal, pub_id=_probe[4]) is None:   # 959ae-11, 959ap-4
                    return None   # 959aw aw-9: progress not durable: intent and candidate stay, retried
                released = _gdelt_release_intent_with_obligation(job["id"], _ltip)   # 959aq aq-17
                if not released:
                    return None
                _gdelt_candidate_clear(job["id"])
                _gdelt_prepub_clear(job["id"])
                return _incomplete(job, "landed-" + str(_lstatus))
            # 959ai-16: clear the candidate only after a durable completion receipt.
            _ok = _mark_done(job, _ltip)
            # 959bc F-959-3: durable evidence only (the same bar as admission reconcile): a
            # visible receipt that never fsynced is not proof the completion survived a crash.
            if _ok or _gdelt_durable_completion(job["id"]):
                _gdelt_candidate_clear(job["id"])
                _gdelt_progress_clear(job["id"])
            return
        # 959ad-9: one unique publication id per attempt, generated at attempt
        # start; it goes into the published manifest and the retained candidate.
        manifest["publication_id"] = uuid.uuid4().hex
        manifest["claim_attempt"] = _ADMITTED_ATTEMPT.get(job["id"])   # 959di A1: the producing attempt
        _attempt_intent_ident = _gdelt_intent_identity(job["id"])   # 959aj-8
        _gdelt_prepub_mark(job["id"])   # 959ap-10: durable pre-publication phase
        manifest["tools"] = run_gdelt_fetch(job, workdir)
        # 959ad-11: a run that would be published must carry a readable summary
        # (gdelt_fetch.json). An empty stand-in would publish a run whose
        # progress record reads zero; keep the checkpoint eligible for retry.
        _gf_summary = None
        if not _gdelt_no_publish(manifest["tools"].get("gdelt-fetch")):
            _gf_file = Path(workdir) / "gdelt" / "gdelt_fetch.json"
            if _gf_file.exists():   # a missing file keeps the old "no summary" shape
                try:
                    _gf_summary = json.loads(_gf_file.read_text())
                    if not isinstance(_gf_summary, dict):
                        raise ValueError("summary is not an object")
                except (OSError, ValueError):
                    manifest["tools"]["gdelt-fetch"] = "summary-unreadable"
        if _gdelt_no_publish(manifest["tools"].get("gdelt-fetch")):
            # Unknown resume state (archive lookup failed, or a restore
            # could not be rolled back): publish NOTHING (a stale or
            # inconsistent checkpoint must not become the newest run),
            # release the intent, and let execute() release the claim.
            # Record a stall (total 0: the stored progress never goes down,
            # the first retry stays eligible) so a PERSISTENT failure is
            # deferred instead of re-selected at the head of the bulk lane.
            if manifest["tools"].get("gdelt-fetch") == "group-unreaped":
                # 959dd F18: the filter's process group may still be alive and writing into
                # gdelt-state / gdelt-out. Retain the intent and the pre-publication writer record
                # and let execute() KEEP the claim (no "incomplete" outcome): admission's
                # pre-publication recovery (_gdelt_recover_prepub) hands the claim off only after
                # it confirms the filter is gone (_gdelt_filter_alive) and the directory is quiet.
                print(f"gdelt-fetch {job['id']}: filter group not reaped; intent, writer record "
                      "and claim retained for pre-publication recovery",
                      file=sys.stderr, flush=True)
                return None
            _gdelt_note_incomplete(job["id"], 0)
            # 959ap-11: a CONFIRMED missing match file (local-pair-incomplete) with no
            # published snapshot to restore would reject every retry the same way, so
            # the pair is quarantined too and the next attempt reacquires the data.
            if (manifest["tools"].get("gdelt-fetch") in ("checkpoint-io-failed", "local-pair-incomplete")
                    or str(manifest["tools"].get("gdelt-fetch")).startswith(
                        GDELT_UNEXPECTED_PREFIX)) \
                    and not _gdelt_quarantine_checkpoint_marked(job["id"], workdir, _attempt_intent_ident):
                # The unsafe local pair could not be set aside and confirmed
                # gone: do NOT admit a retry that would reuse it. The intent
                # stays, so the job is held on this host for resolution.
                return None
            if _gdelt_release_intent_with_obligation(job["id"]):   # 959az2 F11: obligation durable BEFORE the intent goes
                # 959aa N9: the pending record is NOT dropped here. The intent
                # is released but the claim is not yet: execute() drops the
                # record only after its refresh thread has stopped and the
                # claim release is confirmed or a cleanup marker is durable
                # (_gdelt_drop_after_handoff). A crash before that keeps the
                # record, which replays harmlessly (959u F4).
                _GDELT_DROP_AFTER_HANDOFF.add(job["id"])
                return _incomplete(job, manifest["tools"].get("gdelt-fetch"))
            return None
        # Load gdelt_fetch summary from sidecar written by runner
        if _gf_summary is not None:
            manifest["gdelt_fetch"] = _gf_summary
        manifest["finished"] = now()
        try:
            if not (ROOT / "archive-push").exists() and not _archive_url():
                # 959y F11: neither an archive checkout nor a URL to clone it
                # from. A NAMED retryable outcome (recorded in the manifest
                # tools and the log), never a KeyError escaping the handler:
                # nothing is published, the unconfirmed-publication recovery
                # below keeps the intent available for a retry.
                manifest["tools"]["gdelt-publish"] = "archive-url-unavailable"
                print("publish: archive-url-unavailable (no archive-push "
                      "checkout, GATOR_BUS_URL unset, BUS has no origin "
                      "remote); nothing published", flush=True)
                archive_sha = None
            else:
                # 959ag-8: the publication identity is recorded durably BEFORE
                # the push, so a stop after the archive accepted it (before
                # publish() returned, or before the intent release) leaves a
                # candidate that admission reconciles against the remote.
                # 959ao-11: the archive checkout must exist BEFORE a candidate is
                # retained: reconciliation probes the remote through it and reports
                # "unknown" (retained forever) when it is missing, never cloning. A
                # failed clone keeps the intent and retains no candidate for a push
                # that never ran; the unconfirmed-publication recovery below handles it.
                if not _gdelt_ensure_archive_checkout():
                    manifest["tools"]["gdelt-publish"] = "archive-clone-failed"
                    print("publish: archive clone failed before candidate retention; "
                          "nothing pushed", flush=True)
                    archive_sha = None
                elif not _gdelt_candidate_retain(
                        job["id"], workdir, manifest["tools"].get("gdelt-fetch"),
                        plan_mode_of(job), manifest.get("publication_id")):
                    # 959ai-13: without the recovery record a push that lands
                    # could not be reconciled: DO NOT push. The archive is
                    # untouched, so route it through the retry cleanup (the
                    # no-publish path: stall noted, intent released, claim let go).
                    manifest["tools"]["gdelt-publish"] = "candidate-retain-failed"
                    print("publish: candidate-retain-failed; nothing pushed",
                          flush=True)
                    _gdelt_note_incomplete(job["id"], 0)
                    if _gdelt_release_intent_with_obligation(job["id"]):   # 959az2 F11 sibling: obligation first
                        _GDELT_DROP_AFTER_HANDOFF.add(job["id"])
                        return _incomplete(job, "candidate-retain-failed")
                    return None
                else:
                    # 959df R244-A1 (ACCEPTED TRADE-OFF, advisory): archive publication is not atomic with queue
                    # ownership. publish() pushes the run to the archive branch, and _mark_done/_publish_done check
                    # the claim afterwards on a separately fetched queue revision. A peer can reclaim in that window.
                    # The exposure is bounded and recoverable: the done marker is bound to the PRODUCING claim attempt
                    # (959dd F19, 959de F-671/F-9736), so a replacement claim blocks A's completion; the published run
                    # is retained as a candidate, found again by its publication id, and its command is checked before
                    # it can complete any entry (959dd F17, 959df R244-11). Two archive runs for one job can therefore
                    # exist, but never a done marker for the wrong attempt or command. Binding the push itself to the
                    # claim revision would need a cross-branch atomic update and is not attempted here.
                    # Issue #1158 F9-C part 2: the checkpoint publisher drives the
                    # same archive-push checkout, so the final publication waits
                    # for it rather than interleaving with it.
                    with _GDELT_PUBLISH_LOCK:
                        archive_sha = publish(job, workdir, manifest)
                    if archive_sha and not _claim_still_owned_remote(job["id"]) \
                            and _REMOTE_CLAIM_VERDICT.get(job["id"]) == "superseded":
                        # 959di A1: superseded after the push landed: demote the run as a restore point
                        _gdelt_mark_superseded(job, manifest.get("publication_id"))
        except (subprocess.TimeoutExpired, OSError):
            # 959q F3: an OSError is NOT proof the push did not land; same
            # unconfirmed-publication recovery as a timeout.
            # 959o F8: a publication git/sh timeout is an UNCONFIRMED
            # publication, same as an empty result: route it through the
            # recovery path below instead of escaping with the intent held.
            archive_sha = None
        if not archive_sha:
            _record_publish_failure(job)
            _gdelt_candidate_retain(job["id"], workdir,
                                    manifest["tools"].get("gdelt-fetch"),
                                    plan_mode_of(job),
                                    manifest.get("publication_id"))
            # 959q F5: EVERY failed publication (not only GDELT_INCOMPLETE
            # tools) takes the recovery path: the local manifest and
            # gdelt-state stay in the workdir, the intent is released and the
            # claim is let go, so a same-id retry reuses the local state
            # (nothing left to fetch) and republishes. No done receipt here.
            if True:
                # 959n F15: record the stall here too (like the no-publish
                # and published-incomplete paths) so GDELT_STALL_LIMIT
                # deferral can engage.
                # 959p F1: local progress is UNVERIFIED (nothing was
                # published), so pass the last stored (published) total: the
                # stall counter advances and the high-water mark stays put.
                # 959q F8: pass 0 (as the no-publish path): the callee keeps
                # the prior stored total, and no int() runs in the caller.
                # 959au au-7: the stall is counted ONCE. When the intent is released here, no
                # admission reconciliation will see this attempt, so it is counted here (total 0,
                # unkeyed: if the push in fact landed, the next dispatch's verified progress for
                # its publication id still counts, which a keyed stall would suppress). When the
                # intent is KEPT (return None), admission verifies absence later and counts the
                # stall keyed by the publication id, or uses the landed progress; counting here as
                # well made one failed publication two stalls.
                # 959m F12: an incomplete gdelt-fetch chunk is resumable by
                # design. An unconfirmed push is not proof nothing landed, so
                # make the chunk resumable instead of leaving the job gated:
                # release the intent (and, via "incomplete", the claim) so a
                # same-id retry restores from the last VERIFIED published
                # checkpoint (or finds the snapshot if it did land).
                if _gdelt_release_intent_with_obligation(job["id"]):   # 959aq aq-17
                    _gdelt_note_incomplete(job["id"], 0)
                    return _incomplete(job, "push-unconfirmed")
                return None
        elif not gdelt_is_finished_status(manifest["tools"].get("gdelt-fetch")):
            # Fetch progress is not queue completion: a budget-limited
            # or timed-out run is archived (its gdelt-state is the
            # resume point) but is NOT marked done, and its write-ahead
            # intent is released so a same-id re-queue is admitted and
            # resumes from this published run.
            # 959av av-12: progress is recorded FIRST, durably and idempotently (pub_id is the same
            # publication key admission reconciliation uses; a replay returns early), so a stop after
            # the intent is released and the candidate cleared can no longer lose the stored total.
            total = _gdelt_total_done(manifest.get("gdelt_fetch"))
            if _gdelt_note_incomplete(job["id"], total, pub_id=manifest.get("publication_id") or archive_sha) is None:
                return None   # 959aw aw-9: progress not durable: no release, no candidate clear (retry path below)
            released = _gdelt_release_intent_with_obligation(job["id"], archive_sha)   # 959aq aq-17
            if released:
                _gdelt_candidate_clear(job["id"])   # 959ai-16: after the release
            if not released:
                # The intent could not be removed: the claim is NOT released
                # (the job would stay blocked on this host). A cleanup marker
                # is retried by _done_or_pending without rerunning the fetch.
                return None
            # Tell execute() to release the bus claim once its refresh
            # thread is stopped (see execute()).
            return _incomplete(job, manifest["tools"].get("gdelt-fetch"))
        else:
            # Issue #149: only a successful publish marks the job done.
            # 959ai-16: the candidate (the only reconcile record) is cleared
            # only after a durable completion receipt exists.
            _ok = _mark_done(job, archive_sha)
            # 959bc F-959-3: durable evidence only (the same bar as admission reconcile): a
            # visible receipt that never fsynced is not proof the completion survived a crash.
            if _ok or _gdelt_durable_completion(job["id"]):
                _gdelt_candidate_clear(job["id"])
            _gdelt_progress_clear(job["id"])
        return
    # Issue #283: paired A/B EGX probe — same dispatch shape as
    # top30-enumerate above (before parse_job; the registry has no
    # diag tool). A bad job string still publishes its named failure
    # and marks done (done means executed + archived, as for
    # harvest-egx); only a failed publish leaves the job unmarked.
    if text.split()[:1] == ["diag-egx-ab"]:
        manifest["tools"] = run_diag_egx_ab(job, workdir)
        manifest["finished"] = now()
        archive_sha = publish(job, workdir, manifest)
        if not archive_sha:
            _record_publish_failure(job)
        else:
            # Issue #149: only a successful publish marks the job done.
            _mark_done(job, archive_sha)
        return
    # 959u F5: tools.json is read only for jobs that use the registry; a
    # transient read error before the gdelt-fetch dispatch used to leave the
    # intent held and refuse re-entry.
    reg = registry()
    plan = parse_job(text, reg)
    if not plan:
        # Issue #371 (INS-HARV-003 finding 3): an empty plan fails
        # closed — never an empty run published as done. A job
        # string parse_job cannot place (e.g. `harvest-egx-poul`,
        # a typo'd `top30-enumerate-typo`, an unknown sweep filter,
        # an empty string) used to fall through the tool loop with
        # no tools and publish `tools: {}` as a success. Record a
        # named `unknown-job` failure instead: the bad job string
        # stays recorded in manifest["job"], and the run is
        # published + marked done-with-failure — "done means
        # executed + archived", the exact precedent of the
        # harvest-egx bad-code, top30-enumerate bad-job and
        # diag-egx-ab bad-job branches (issue #216 central handling
        # in _mark_done; no new marking channel, no error file —
        # the failure lives in the published manifest, as for those
        # siblings). Only a failed publish leaves the job unmarked.
        # Issue #381: `unknown-job` is ONE umbrella status over
        # distinct causes — unknown syntax (a string parse_job
        # cannot place, e.g. `harvest-egx-poul`) and invalid/empty
        # selection (a well-formed `sweep-lite POUL.CA market=XX`
        # whose filters deliberately reject it). The manifest keeps
        # the single status (test_worker_371 pins it) and records
        # the cause beside it, so the two are distinguished in the
        # record instead of conflated: see classify_empty_plan.
        if text.split()[:1] == ["gdelt-fetch"]:
            # 959bb A1: a worker that cannot place a gdelt-fetch string is too old for the route
            # (the grammar lives in this file), not the job. Publishing unknown-job here marks the
            # job done-with-failure for that job ID and the fetch never happens on any worker, so
            # the failure is terminal for the ID. Leave the job open instead: release the
            # write-ahead intent (with its claim-cleanup obligation) and hand the claim back so a
            # worker that can run the route takes it. An older worker's own code cannot be changed
            # from this head; this guard keeps any current path that reaches unknown-job with a
            # gdelt-fetch string from reproducing that terminal outcome.
            print(f"unknown-job: {job['id']} is a gdelt-fetch job this worker cannot place; "
                  "leaving it for a worker that can run the route", flush=True)
            if not _gdelt_release_intent_with_obligation(job["id"]):
                return None
            return _incomplete(job, "unknown-job")
        manifest["tools"] = {"unknown-job": "unknown-job"}
        manifest["unknown_job_cause"] = classify_empty_plan(text)
        manifest["finished"] = now()
        archive_sha = publish(job, workdir, manifest)
        if not archive_sha:
            _record_publish_failure(job)
        else:
            # Issue #149: only a successful publish marks the job
            # done. Issue #216: failure handling is centralized in
            # _mark_done.
            _mark_done(job, archive_sha)
        return
    templates = {t["id"]: t["command"] for t in reg["tools"]}
    # D2: each tool runs only at its registry-pinned SHA.
    refs = {t["id"]: t.get("ref") for t in reg["tools"]}
    repos = {t["id"]: t.get("repo", f"{t['id']}-runner")
             for t in reg["tools"]}
    # Issue #278 phase 1: pre-sweep refresh of the official EGX
    # disclosure feed (POUL/COMI) — before any tool runs, so the
    # news-disclosure tool serves the just-refreshed harvest.
    refresh_disclosure_feed(job, workdir, manifest, plan)
    for tool, ticker in plan:
        status, log = run_tool(tool, ticker, templates.get(tool, ""),
                               refs.get(tool), repos.get(tool))
        dest = workdir / tool
        src = RUNNERS / tool / "results"
        if status == "ok":
            if src.exists():
                sh(f"mkdir -p {dest} && cp -r {src}/. {dest}/",
                   timeout=120)
        else:
            # Issue #147: a failed tool archives an EMPTY results
            # dir — never another run's outputs as this run's.
            # run_tool already cleared results/ before the run, so
            # anything left in src is at most this run's partial
            # output; it stays on the worker (the next run clears
            # it) and is never copied into the run dir, where the
            # merge would scan it into digest metrics and the
            # ensemble would read it as data. The failure itself is
            # recorded in the manifest and in <tool>.log.
            dest.mkdir(parents=True, exist_ok=True)
        (workdir / f"{tool}.log").write_text(log)
        manifest["tools"][tool] = status
        if tool == "news-disclosure" and ticker.upper().endswith(".CA"):
            # Issue #91: stash the harvest this run used (run_tool
            # may have refreshed it via ensure_harvest) so publish()
            # can refresh the archive-branch pointer for Actions.
            code = ticker.upper().split(".")[0]
            cache = ROOT / "harvest" / f"{code}.json"
            if cache.exists():
                stash = workdir / "harvest-pointer"
                stash.mkdir(parents=True, exist_ok=True)
                (stash / f"{code}.json").write_bytes(cache.read_bytes())
    manifest["finished"] = now()
    # Issue #278 phase 2: extraction BEFORE the ensemble
    # (maybe_merge) — events from this sweep's refresh, under this
    # sweep's id; a failed/stale feed is recorded, never silent.
    extract_disclosure_events(job, workdir, manifest, plan)
    # Issue #148: merge.py requires manifest.json in the run dir,
    # and publish() writes it only into the archive dest — so a
    # fresh worker sweep's merge always refused ("no manifest.json
    # in run dir"). Write the current run manifest into the workdir
    # before the merge hook reads it.
    _write_manifest_atomic(workdir, manifest)
    # Issue #67: post-sweep merge hook — fleet + merge publish in
    # one commit. A merge failure never loses the fleet (see
    # maybe_merge): publish() below still runs.
    maybe_merge(job, workdir, manifest, plan)
    # Issue #68: post-merge Report Model compile hook — the compiled
    # model (or its fail-loudly refusal marker) rides the SAME
    # archive commit as fleet + merge. A compile refusal or crash
    # never loses the fleet (see maybe_compile): publish() below
    # still runs.
    maybe_compile(job, workdir, manifest, plan)
    # Issue #69: post-compile report render hook — the rendered
    # report.html + report.md (or the render refusal marker) ride
    # the SAME archive commit as fleet + merge + model. A render
    # refusal or crash never loses the fleet (see maybe_render):
    # publish() below still runs.
    maybe_render(job, workdir, manifest, plan)
    # The merge and compile hooks record their outcomes in the
    # in-memory manifest; refresh the workdir copy so it stays
    # truthful (publish() writes the same final manifest into the
    # archive dest).
    _write_manifest_atomic(workdir, manifest)
    archive_sha = publish(job, workdir, manifest)
    if not archive_sha:
        # Failures must be observable on the bus, not just local.
        try:
            err = BUS / "queue" / "claims" / f"{job['id']}.error.json"
            err.write_text(json.dumps(
                {"worker": os.uname().nodename, "at": now(),
                 "error": "publish failed"}))
            push_bus(f"publish failed {job['id']}")
        except Exception:
            pass
    else:
        # Issue #149: only a successful publish marks the job done.
        # Issue #216: failure handling is centralized in _mark_done.
        _mark_done(job, archive_sha)


GDELT_QUARANTINE_KEEP_DAYS = 7     # retention: age limit ...
GDELT_QUARANTINE_KEEP_MAX = 10     # ... and count limit (newest kept)


def prune_gdelt_quarantine():
    """Bound JOB_STATE/gdelt-quarantine: drop entries older than the age
    limit, then everything beyond the newest KEEP_MAX."""
    qroot = JOB_STATE / "gdelt-quarantine"
    # 959an-7: ONE checked iterdir() listing feeds both the destinations and the
    # pending records. A second glob() scan could swallow a scandir error (CPython
    # 3.12) and show a destination as unprotected while its pending record still
    # exists, so pruning would delete the half the replay waits for. A failed
    # listing or a failed stat or record read skips pruning for this pass.
    try:
        entries = list(qroot.iterdir())
        items = sorted((d for d in entries if d.is_dir()),
                       key=lambda d: d.stat().st_mtime, reverse=True)
    except OSError:
        return
    cutoff = time.time() - GDELT_QUARANTINE_KEEP_DAYS * 86400
    # 959t F7: a destination named by an unfinished (pending) move is kept
    # until the move completes.
    pending = set()
    # 959y F7: a pending record that cannot be read or parsed may name a
    # destination we cannot see, so pruning is skipped for this pass.
    unreadable = False
    for r in entries:
        if not r.name.endswith(".pending.json"):
            continue
        try:
            pending.add(str(Path(json.loads(r.read_text())["qdir"])))
        except (OSError, ValueError, KeyError, TypeError):
            unreadable = True
    if unreadable:
        return
    items = [d for d in items if str(d) not in pending]
    for k, d in enumerate(items):
        try:
            if k >= GDELT_QUARANTINE_KEEP_MAX or d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _gdelt_pending_source_workdirs():
    """959u F6: workdirs named by an unfinished quarantine record. Their
    replay still has to sync them, so retention must not delete them.
    959z N10: returns None ("protection unknown") when a pending record is
    unreadable or malformed, or the record directory cannot be listed; the
    caller then defers workdir pruning for that pass (fail closed)."""
    out = set()
    try:
        root = JOB_STATE / "gdelt-quarantine"
        # 959aa N10: list with iterdir() and an explicit name filter. glob()
        # swallows a scandir error (CPython 3.12 _WildcardSelector), so an
        # unreadable directory looked like "no pending records" (an empty
        # set) and prune_out() could delete a protected workdir. An absent
        # root is empty; any other listing error is "protection unknown".
        try:
            entries = [r for r in root.iterdir() if r.name.endswith(".pending.json")]
        except FileNotFoundError:
            return out
        for r in entries:
            try:
                out.add(str(Path(json.loads(r.read_text())["workdir"])))
            except FileNotFoundError:
                continue   # finished and removed between listing and read
            except (OSError, ValueError, KeyError, TypeError):
                return None
    except OSError:
        return None
    return out


def _gdelt_has_bound_parked(d):
    """959x F5: True when workdir d holds a parked unsafe checkpoint half
    bound to the job's RETAINED intent identity. Such a pair has no pending
    record when the record write failed (ENOSPC), but admission recovery
    still needs it, so retention must not delete it. An unreadable intent
    keeps any parked half (fail closed)."""
    d = Path(d)
    try:
        halves = list(d.glob(_GDELT_PARK_PREFIX + "*"))
    except OSError:
        return True
    if not halves:
        return False
    if _intent_path(d.name).exists():
        ident = _gdelt_intent_identity(d.name)
        if ident is None:
            return True
        return any(h.name.startswith(_GDELT_PARK_PREFIX + ident[:12] + "-")
                   for h in halves)
    return False


def prune_out():
    prune_gdelt_quarantine()
    cutoff = time.time() - OUT_RETENTION_DAYS * 86400
    pending_wd = _gdelt_pending_source_workdirs()
    if pending_wd is None:
        # 959z N10: an unreadable pending record may protect any workdir;
        # defer workdir pruning this pass, retention resumes once readable.
        print("prune_out: unreadable pending quarantine record; workdir pruning deferred", flush=True)
        return
    for d in OUT.iterdir() if OUT.exists() else []:
        if str(d) in pending_wd:
            continue
        if d.is_dir() and _gdelt_has_bound_parked(d):
            continue   # 959x F5
        # 959dg: no shell (an unquoted `rm -rf {d}` split a name holding a space or metacharacter
        # and could delete OTHER paths under OUT), and a directory that vanishes between listing
        # and stat, or a failed removal, is logged and skipped, never aborting the pass.
        try:
            if d.is_symlink() or not d.is_dir() or d.stat().st_mtime >= cutoff:
                continue
            shutil.rmtree(d)
        except FileNotFoundError:
            continue
        except OSError as e:
            print(f"prune_out: could not remove {d.name}: {e}", file=sys.stderr, flush=True)


def reclaim_stale_claims():
    """A claim whose push succeeded but whose result never published
    (worker died mid-job) must not block the job forever.
    Issue #149: only UNFINISHED attempts are reclaimed for re-run.
    A stale claim on a job with a done record is just a redundant
    file — it is removed, but the job stays done (the main loop and
    claim() both skip done jobs), so it can never execute again."""
    claims = BUS / "queue" / "claims"
    if not claims.exists():
        return
    cutoff = datetime.now(timezone.utc).timestamp() - STALE_CLAIM_HOURS * 3600
    changed = False
    for f in claims.glob("*.json"):
        try:
            at = json.loads(f.read_text()).get("at", "")
            claimed_ts = datetime.fromisoformat(at).timestamp()
        except Exception:
            continue  # unparseable claim: leave it, a human looks
        if claimed_ts < cutoff:
            # A done job's claim is redundant once stale; an
            # unfinished attempt is reclaimed for re-run. Either way
            # the file goes — done() is what keeps a completed job
            # from executing again, not the claim.
            f.unlink()
            changed = True
    if changed:
        push_bus("reclaim stale claims")


def self_update():
    """Adopt the release branch, never main tip (D2, issue #65).

    Promotion is a deliberate act: a reviewed main commit is
    fast-forwarded onto `worker-release`, and the worker only ever
    adopts a tip that is a fast-forward descendant of the checkout
    it already runs (or exactly GATOR_PIN_SHA when set). A
    force-pushed / rewritten tip is refused and reported — the
    worker keeps running the old, reviewed code. Fixes still reach
    the worker over the bus with no relaunch; what changes is that
    only reviewed, promoted code can arrive.
    (Replaces the old pull-from-main-tip hook.)
    Promotion PRs must come from a frozen `promote/<sha>` branch
    pinned to the exact reviewed SHA — never from live `main` —
    and are gated by scripts/promote.py + docs/promotion.md
    (issue #145). This guard alone cannot tell a reviewed
    descendant from an unreviewed one; the frozen candidate is
    what makes the descendant reviewed."""
    global UPDATE_ERROR
    _ensure_update_checkout()
    if not CODE.exists():
        UPDATE_ERROR = "update checkout missing after clone"
        return
    if sh(f"git -C {CODE} fetch origin {UPDATE_BRANCH}",
          timeout=120).returncode != 0:
        UPDATE_ERROR = "fetch of release branch failed; keeping running code"
        return
    tip = sh(f"git -C {CODE} rev-parse FETCH_HEAD",
             timeout=30).stdout.strip()
    if not tip:
        UPDATE_ERROR = "release branch tip unreadable; keeping running code"
        return
    if UPDATE_PIN and tip != UPDATE_PIN:
        UPDATE_ERROR = (f"release tip {tip[:12]} != pinned "
                        f"{UPDATE_PIN[:12]}; keeping running code")
        return
    cur = update_checkout_sha()
    if not cur and not UPDATE_PIN:
        # CodeRabbit Major on PR #396 (issue #390 follow-up): the
        # #390 guard makes update_checkout_sha() return "" on a
        # failed lookup, so an empty cur must NOT silently skip the
        # ancestry check below — with no known running revision
        # there is nothing to prove the tip descends from, so
        # refuse adoption (fail closed) and keep running code.
        # Diagnostic call sites still degrade to "" (see
        # test_worker_390); only adoption refuses.
        # Issue #404: this refusal is gated on the UNPINNED path
        # only. A pinned adoption is trusted by configuration, not
        # by ancestry (docstring: the worker adopts a tip that is
        # a fast-forward descendant of the running checkout OR
        # exactly GATOR_PIN_SHA when set) — the pin check already
        # ran before cur was read, so a matching pin adopts even
        # when the checkout lookup fails.
        UPDATE_ERROR = ("current checkout revision unreadable; "
                        "keeping running code")
        return
    if not UPDATE_PIN and tip != cur:
        # Fast-forward only: a rewritten history is refused even if
        # the branch moved. (Needs the full clone from
        # _ensure_update_checkout — shallow history has no ancestry.)
        # Skipped on the pinned path (CodeRabbit Minor on PR #409):
        # a matching pin is trusted by configuration, not by
        # ancestry — with cur unreadable, tip != cur is still true
        # and the ancestry check would refuse the pinned update.
        if sh(f"git -C {CODE} merge-base --is-ancestor HEAD {tip}",
              timeout=60).returncode != 0:
            UPDATE_ERROR = (f"release tip {tip[:12]} is not a "
                            f"descendant of running {cur[:12]}; refusing")
            return
    if sh(f"git -C {CODE} checkout {tip}", timeout=60).returncode != 0:
        UPDATE_ERROR = f"checkout of release tip {tip[:12]} failed"
        return
    UPDATE_ERROR = None
    src = CODE / "worker" / "worker.py"
    me = Path(__file__).resolve()
    try:
        if src.exists() and src.read_bytes() != me.read_bytes():
            me.write_bytes(src.read_bytes())
            os.execv(sys.executable, [sys.executable, str(me)])
    except Exception as e:
        # Issue #160: a failed write/execv must NOT be silent. The old
        # `except Exception: pass` left UPDATE_ERROR None, so the next
        # heartbeat claimed the new SHA while this (old) process kept
        # running. Record the failure; the heartbeat carries it.
        # (os.execv never returns on success, so reaching here after a
        # successful write means the exec failed and old code runs
        # under new bytes on disk — the import-time RUNNING_CODE_SHA
        # still reports the old code, correctly.)
        UPDATE_ERROR = (f"self-update failed to adopt {tip[:12]}: "
                        f"{type(e).__name__}: {e}; running old code")


# Issue #610 item 4c: slot-bound guard/watch ids carry their slot
# time (guard-YYYY-MM-DDTHHMMZ / watch-YYYY-MM-DDTHHMMZ). A slot
# is superseded when a NEWER slot of the same kind is already
# queued or has already landed (done) — the older slot's verdict
# is stale, so executing it (~10.5 min) only delays the lane-1
# work behind it. Slot times are compared as parsed datetimes,
# never as strings alone.
_SLOT_RE = re.compile(
    r"^(guard|watch)-(\d{4})-(\d{2})-(\d{2})T(\d{2})(\d{2})Z$")
_SLOT_KIND = {"ledger-guard": "guard", "ledger-watchdog": "watch"}


def _slot_time(job_id):
    """Parse a guard-/watch- slot id to an aware UTC datetime, or
    None when the id is not a slot id or does not parse. Fail
    closed: an unparseable id is never treated as a slot."""
    m = _SLOT_RE.match(job_id) if isinstance(job_id, str) else None
    if not m:
        return None
    try:
        return datetime(int(m.group(2)), int(m.group(3)),
                        int(m.group(4)), int(m.group(5)),
                        int(m.group(6)), tzinfo=timezone.utc)
    except ValueError:
        return None


def _superseded_slot(job_id, job_text, queue_jobs, done_ids):
    """Issue #610 item 4c (T4 spec): True only for a `ledger-guard`
    job with id `guard-<slot>` or a `ledger-watchdog` job with id
    `watch-<slot>` when EITHER (a) another job of the same kind
    with a strictly LATER slot time exists in the queue list and
    is not done, OR (b) a done record exists for the same kind
    with a strictly later slot time. Returns
    (superseded, superseded_by, reason); superseded_by is the
    NEWEST later slot id found (queued or done), or None.

    NEVER superseded: the newest slot of its kind, any
    `manual-guard-*` job, any `sched-*` job, any non-slot job, or
    a job whose id does not parse as a slot time (fail closed).
    Cross-kind never supersedes: a newer guard does not supersede
    a watch, and vice versa. Pure: no I/O, no globals."""
    kind = _SLOT_KIND.get(job_text) if isinstance(job_text, str) \
        else None
    if kind is None:
        return (False, None, "")
    slot = _slot_time(job_id)
    if slot is None:
        return (False, None, "")
    done_set = set(done_ids) if done_ids else set()
    best_id = None
    best_slot = None
    for other in queue_jobs or []:
        if not isinstance(other, dict):
            continue
        other_id = other.get("id")
        if not isinstance(other_id, str) or other_id == job_id:
            continue
        if other.get("job") != job_text:
            continue  # same kind only
        if other_id in done_set:
            continue  # covered by the done-record branch below
        other_slot = _slot_time(other_id)
        if other_slot is not None and other_slot > slot and \
                (best_slot is None or other_slot > best_slot):
            best_slot, best_id = other_slot, other_id
    for done_id in done_set:
        if done_id == job_id:
            continue
        m = _SLOT_RE.match(done_id) if isinstance(done_id, str) \
            else None
        if not m or m.group(1) != kind:
            continue  # same kind only (done ids carry no job text)
        done_slot = _slot_time(done_id)
        if done_slot is not None and done_slot > slot and \
                (best_slot is None or done_slot > best_slot):
            best_slot, best_id = done_slot, done_id
    if best_id is None:
        return (False, None, "")
    return (True, best_id, f"superseded by {best_id}")


def _lane_sorted(jobs):
    """Issue #610: priority lane — slot-bound ledger guard and
    watchdog jobs claim before bulk FIFO work (sweeps, backtests),
    which otherwise delays a :47 guard slot behind hours of queue.
    Stable sort: FIFO order is preserved inside each lane.

    Issue #1139: an entry carrying ``"priority": true`` sorts into a
    lane AHEAD of lane 0, so a bulk job (e.g. the gdelt year seed)
    can jump a saturated guard/watch lane without cancelling a
    single guard. The check is strict ``is True``: a pre-promotion
    worker ignores the unknown field entirely and fails safe to the
    #610 behavior, and a non-``true`` value never boosts."""
    def lane(job):
        if isinstance(job, dict):
            if job.get("priority") is True:
                return -1
            cmd = str(job.get("job") or "").split()
            if cmd and cmd[0] in ("ledger-guard", "ledger-watchdog"):
                return 0
        return 1
    return sorted(jobs, key=lane)


def main():
    RUNNERS.mkdir(parents=True, exist_ok=True)
    VENVS.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    while True:
        worked = False
        try:
            self_update()
            sync_bus()
            # Issue #216: re-publish any done receipts that a push
            # race, crash or restart left pending, before new work.
            flush_pending_done()
            # Issue #66: the worker owns the clock — check the
            # schedule every cycle, before claiming, so a due
            # firing is enqueued even on a cycle that then claims
            # an older job first.
            run_schedule_check()
            reclaim_stale_claims()
            prune_out()
            heartbeat()
            # Issue #420: validate the top-level queue before
            # iterating — a queue.json holding a scalar (42, null)
            # raised TypeError at iteration, and a string/object
            # iterated as chars/keys, quarantining one record per
            # char/key. With no schedule.json, run_schedule_check
            # returns before quarantine, so no diagnostic was
            # recorded at all. The #402 helper quarantines a
            # non-list payload as one "queue-not-a-list" record
            # and filters non-dict entries as "not-an-object" —
            # that replaces the loop's old "missing-or-invalid-id"
            # reason for non-dict entries; the #391 dict-entry
            # reasons (missing-or-invalid-id / missing-job) are
            # unchanged.
            # Issue #610 item 4c: done ids for the superseded-slot
            # check — filenames under queue/done/ after this cycle's
            # sync_bus, plus ids verified done by this process.
            # Read once per cycle; the queue list below is the same
            # snapshot the loop iterates.
            _done_dir = BUS / "queue" / "done"
            done_ids = {f.stem for f in _done_dir.glob("*.json")} \
                if _done_dir.exists() else set()
            done_ids |= _VERIFIED_DONE
            queue_jobs = _lane_sorted(
                _quarantine_non_object_entries(read_queue()))
            for job in queue_jobs:
                job_id = job.get("id") if isinstance(job, dict) else None
                if not isinstance(job_id, str) or not JOB_ID_RE.match(job_id):
                    # Issue #391: quarantine with evidence instead
                    # of the old silent skip — and a non-dict entry
                    # no longer raises AttributeError on job.get
                    # here, which aborted the whole queue loop.
                    _quarantine_malformed_job(job, "missing-or-invalid-id")
                    continue  # panel round 2: ids reach file paths
                if _done_or_pending(job_id):
                    # Issue #149: a completed job never runs again,
                    # even after its claim was reclaimed. Issue #216:
                    # any local completion evidence (valid or
                    # quarantined-corrupt receipt) also blocks
                    # re-execution on this host.
                    continue
                # Issue #610 item 4c: skip a late slot when a newer
                # slot of the same kind is queued or has landed —
                # write the done record WITHOUT claiming or
                # executing, and continue WITHOUT break, so one
                # cycle can skip many stale slots. The done record
                # makes _done_or_pending true afterwards, so the
                # skipped job is never re-executed. worked=True
                # keeps the cycle looping at once (1s sleep) so
                # the stale backlog drains fast.
                superseded, superseded_by, reason = _superseded_slot(
                    job_id, job.get("job"), queue_jobs, done_ids)
                if superseded:
                    _mark_superseded(
                        job,
                        "ledger-guard"
                        if job.get("job") == "ledger-guard"
                        else "ledger-watchdog",
                        superseded_by, reason)
                    worked = True
                    continue
                # A stuck incomplete gdelt-fetch job is deferred (see
                # _gdelt_deferred) so it cannot block later jobs. This
                # sits AFTER the supersede handling above, which is
                # unchanged, and before claiming.
                # 1126: stall state binds the admission and the checkout that
                # earned it; a re-queued entry or a promoted worker starts clean.
                _gdelt_reset_stale_progress(job)
                if _gdelt_deferred(job_id):
                    # 959cc F16: a deferred job with a RETAINED candidate still
                    # reconciles it here, without claiming or starting acquisition:
                    # a landed final publication completes the job now rather than
                    # after the deferral expires; a fresh probe confirming the
                    # candidate absent (or an unreadable remote) leaves the fetch
                    # deferral in force.
                    _gdelt_reconcile_deferred(job)
                    continue
                if not claimed(job_id):
                    if claim(job):
                        worked = True
                        execute(job)
                        break  # one job per cycle, then re-sync
        except Exception as e:  # the loop must survive anything
            print(f"worker cycle error: {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)
        # Issue #610: the poll sleep is for idle cycles only — after
        # a job, loop at once (re-sync, then claim the next job);
        # sleeping 300s after every job starved slot-bound work.
        time.sleep(POLL_SECONDS if not worked else 1)


if __name__ == "__main__":
    sys.exit(main())
