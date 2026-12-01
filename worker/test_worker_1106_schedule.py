#!/usr/bin/env python3
"""Regression tests for issue #1106 (worker schedule): (1) missed markers carry the whole job id, so entries
that share a slot keep separate markers and one entry's marker does not hide another's slot; (2) queue.json is
replaced atomically, so a failed write leaves the previous queue whole.

Run: python3 worker/test_worker_1106_schedule.py (exit 0 = all pass)."""
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

_TMP = Path(tempfile.mkdtemp(prefix="gator1106-test-"))
os.environ["GATOR_ROOT"] = str(_TMP)
sys.path.insert(0, str(Path(os.path.abspath(__file__)).parent))

import worker  # noqa: E402

PASSED = 0
PUSHED = []


def check(name, cond):
    global PASSED
    assert cond, name
    PASSED += 1
    print(f"pass: {name}")


def qdir():
    d = worker.BUS / "queue"
    d.mkdir(parents=True, exist_ok=True)
    return d


def reset():
    d = worker.BUS / "queue"
    if d.exists():
        shutil.rmtree(d)
    PUSHED.clear()


def entry(prefix, job):
    return {"id": prefix.strip("-"), "prefix": prefix, "job": job, "cadence": "interval",
            "every_minutes": 60, "minute": 20, "tz": "Africa/Cairo"}


A, B = entry("b1-AAA-", "sweep-lite AAA"), entry("b1-BBB-", "sweep-lite BBB")
# 08:50 Cairo: the 08:20 slot is 30 min old (past the 10 min grace, inside the 120 min catch-up window).
NOW = datetime(2026, 11, 22, 6, 50, tzinfo=timezone.utc)


def setup(entries, queue=None):
    reset()
    (qdir() / "schedule.json").write_text(json.dumps(entries))
    if queue is not None:
        (qdir() / "queue.json").write_text(json.dumps(queue, indent=1))


def markers():
    return sorted(f.name for f in qdir().glob("missed-*.json"))


def queued():
    return [e["id"] for e in json.loads((qdir() / "queue.json").read_text())]


def latest_id(e):
    return worker.slot_job_id(e, worker.slot_start_for(e, NOW.astimezone(worker.ZoneInfo("Africa/Cairo"))))


def test_same_slot_entries_keep_separate_markers():
    setup([A, B], [])
    worker.run_schedule_check(now_override=NOW)
    names = markers()
    ida, idb = latest_id(A), latest_id(B)
    check("two entries on one slot get two distinct marker files, named by full job id",
          f"missed-{ida}.json" in names and f"missed-{idb}.json" in names and ida != idb)
    check("marker count is entries x marked slots (2 x 4), none overwritten", len(names) == 8)
    for e in (A, B):
        doc = json.loads((qdir() / f"missed-{latest_id(e)}.json").read_text())
        check(f"each marker records its own entry's job ({e['prefix']})",
              doc["job_id"] == latest_id(e) and doc["job"] == e["job"])
    check("both entries' catch-up jobs were enqueued", sorted(queued()) == sorted([ida, idb]))
    before = markers()
    PUSHED.clear()
    worker.run_schedule_check(now_override=NOW)
    check("a rerun enqueues nothing twice and writes no new markers",
          sorted(queued()) == sorted([ida, idb]) and markers() == before)


def test_one_entrys_marker_does_not_hide_the_other():
    setup([A, B], [])
    (qdir() / f"missed-{latest_id(A)}.json").write_text("{}")
    worker.run_schedule_check(now_override=NOW)
    check("B still catches up its slot although A's slot already has a marker",
          latest_id(B) in queued() and latest_id(A) not in queued())


def test_pre_1106_marker_still_honoured():
    setup([A], [])
    suffix = latest_id(A)[len(A["prefix"]):]
    (qdir() / f"missed-{suffix}.json").write_text("{}")
    worker.run_schedule_check(now_override=NOW)
    check("a legacy missed-<suffix>.json marker still suppresses that slot", latest_id(A) not in queued())


def test_queue_write_is_atomic():
    old = [{"id": "keep-1", "job": "x", "added": "t"}, {"id": "keep-2", "job": "y", "added": "t"}]
    setup([A, B], old)
    qp = qdir() / "queue.json"
    before = qp.read_bytes()
    real = os.replace

    def boom(src, dst):
        if str(dst).endswith("queue.json"):
            raise OSError("disk full (test)")
        return real(src, dst)

    with mock.patch.object(worker.os, "replace", boom):
        try:
            worker.run_schedule_check(now_override=NOW)
            err = None
        except OSError as e:
            err = e
    check("a failed queue write surfaces the error", err is not None)
    check("the old queue.json is byte-identical after the failed write", qp.read_bytes() == before)
    check("no temp file is left behind for push_bus to commit",
          [f.name for f in qdir().iterdir() if "tmp" in f.name] == [])


def test_queue_byte_style():
    setup([A], [])
    worker.run_schedule_check(now_override=NOW)
    raw = (qdir() / "queue.json").read_text()
    check("queue.json keeps the indent=1, no-trailing-newline style",
          raw == json.dumps(json.loads(raw), indent=1) and not raw.endswith("\n"))


def test_full_ids_are_not_expanded():
    d = qdir()
    for n in ("missed-b1-AAA-2026-11-22T0620Z.json", "missed-2026-11-22T0620Z.json", "missed-sched-2026-11-22.json"):
        (d / n).write_text("{}")
    prefixes = {"b1-AAA-", "b1-BBB-", "sched-"}
    got = worker._missed_job_ids(d, prefixes)
    check("a stem that starts with a known prefix is added as the full id, never expanded",
          "b1-AAA-2026-11-22T0620Z" in got and "b1-BBB-b1-AAA-2026-11-22T0620Z" not in got
          and "sched-b1-AAA-2026-11-22T0620Z" not in got and "sched-sched-2026-11-22" not in got)
    check("a legacy suffix-only stem is still expanded over every prefix",
          {"b1-AAA-2026-11-22T0620Z", "b1-BBB-2026-11-22T0620Z", "sched-2026-11-22T0620Z"} <= got)


def test_prefix_with_slash_stays_in_queue_dir():
    slash = entry("a/b-", "sweep-lite AAA")
    dotdot = entry("../x-", "sweep-lite BBB")
    setup([slash, dotdot], [])
    outside = qdir().parent / "x-2026-11-22T0620Z"
    worker.run_schedule_check(now_override=NOW)
    names = markers()
    check("a prefix holding a path separator no longer aborts the cycle: both entries enqueue",
          sorted(queued()) == sorted([latest_id(slash), latest_id(dotdot)]))
    check("every marker is a plain file directly in the queue dir (nothing escaped, no subdirectory made)",
          len(names) == 8 and not (qdir() / "a").exists() and not outside.exists()
          and not any(p.is_dir() for p in qdir().iterdir()))
    doc = json.loads((qdir() / worker._marker_name(latest_id(slash))).read_text())
    check("the marker records the real (unencoded) job id", doc["job_id"] == latest_id(slash))
    PUSHED.clear()
    worker.run_schedule_check(now_override=NOW)
    check("the markers read back consistently: a rerun marks and enqueues nothing new",
          markers() == names and len(queued()) == 2 and not any("missed scheduled job" in m for m in PUSHED))


def test_fsync_failure_after_replace_still_pushes():
    setup([A], [])
    def bad_fsync(path):
        raise OSError("fsync failed (test)")
    with mock.patch.object(worker, "_fsync_dir", bad_fsync):
        try:
            worker.run_schedule_check(now_override=NOW)
            err = None
        except OSError as e:
            err = e
    check("a directory-fsync failure after the replace does not abort the check", err is None)
    check("the new queue.json is in place", latest_id(A) in queued())
    check("the enqueue was still pushed to the bus", any(f"schedule {latest_id(A)}" in m for m in PUSHED))


def test_stale_tmp_removed():
    setup([A], [])
    d = qdir()
    (d / "queue.json.tmp").write_text("stale")
    (d / "queue.json.abc123.tmp").write_text("stale")
    worker._remove_stale_queue_tmp()
    check("the startup/sync cleanup removes stale temp files", not list(d.glob("queue.json.*tmp")) and not (d / "queue.json.tmp").exists())
    (d / "queue.json.tmp").write_text("stale")
    (d / "queue.json.zzz.tmp").write_text("stale")
    worker.run_schedule_check(now_override=NOW)
    check("a stale temp from a killed run is removed before the next write; the queue is written",
          [f.name for f in d.iterdir() if f.name.endswith(".tmp")] == [] and latest_id(A) in queued())
    (d / "queue.json.tmp").write_text("stale")
    calls = []
    with mock.patch.object(worker, "git_bus", lambda *a, **k: (calls.append(a), mock.Mock(returncode=0))[1]):
        worker.sync_bus()
    check("sync_bus clears stale temps after its reset --hard", not (d / "queue.json.tmp").exists())


def test_tmp_symlink_not_followed():
    setup([A], [])
    victim = _TMP / "victim.txt"
    victim.write_text("precious")
    os.symlink(victim, qdir() / "queue.json.tmp")
    worker.run_schedule_check(now_override=NOW)
    qp = qdir() / "queue.json"
    check("a pre-existing temp symlink is not followed: its target is untouched", victim.read_text() == "precious")
    check("queue.json is a regular file with the new queue, and the symlink is gone",
          qp.is_file() and not qp.is_symlink() and latest_id(A) in queued() and not (qdir() / "queue.json.tmp").exists())
    # the temp is created exclusively with a random name and the written bytes are unchanged
    raw = qp.read_text()
    check("same bytes style after the mkstemp change", raw == json.dumps(json.loads(raw), indent=1) and not raw.endswith("\n"))


def main():
    worker.push_bus = lambda m: PUSHED.append(m) or True
    test_same_slot_entries_keep_separate_markers()
    test_one_entrys_marker_does_not_hide_the_other()
    test_pre_1106_marker_still_honoured()
    test_queue_write_is_atomic()
    test_queue_byte_style()
    test_full_ids_are_not_expanded()
    test_prefix_with_slash_stays_in_queue_dir()
    test_fsync_failure_after_replace_still_pushes()
    test_stale_tmp_removed()
    test_tmp_symlink_not_followed()
    print(f"\n{PASSED} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
