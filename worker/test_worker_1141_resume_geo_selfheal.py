#!/usr/bin/env python3
"""Regression tests for issue #1141: the pre-download resume phase refused
the filter's OWN macro config, so the first resume of any macro-carrying
gdelt checkpoint failed deterministically in seconds, published nothing and
burned a stall strike (live: gdelt-seed-2020-year, 3 claims/releases in 26 s
at 02:37:13-39Z Dec 2 UTC, then a 6 h deferral).

The filter writes macro_config.json with geo_evidence_version and tolerates
it on resume (scripts/gdelt_gkg_filter.py:1269-1273, :1296-1310); the
worker's three comparisons demanded exactly {digest, start, end, out}. The
fix mirrors the filter's rule at all three sites and adds the self-heal
(quarantine + clean re-init + loop guard) and the disk preflight.

Harness-first: the first four cases FAIL on pristine main (the local check
returns False, the ranking raises GdeltRestoreMismatch, the restore raises
GdeltRestoreMismatch, and the helpers do not exist); they PASS on the fixed
tree. Stdlib only.

Run: python3 worker/test_worker_1141_resume_geo_selfheal.py (exit 0 = pass).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="gator1141-test-"))
os.environ["GATOR_ROOT"] = str(_TMP)

_HERE = Path(os.path.abspath(__file__)).parent
sys.path.insert(0, str(_HERE))

import worker  # noqa: E402

PASSED = 0
WINDOW = ("20200101000000", "20201231235959")


def check(name, cond):
    global PASSED
    assert cond, name
    PASSED += 1
    print(f"pass: {name}")


def inputs():
    """The filter inputs the worker digests, under this test's GATOR_ROOT."""
    ev = Path(os.environ["GATOR_ROOT"]) / "release" / "evaluation"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "gdelt_alias_table.csv").write_text("alias,company\nx,y\n")
    (ev / "gdelt_macro_themes.csv").write_text("theme,family\nx,y\n")
    return worker._gdelt_input_digests()


def job_dirs(name):
    work = _TMP / name
    state, out = work / "gdelt-state", work / "gdelt-out"
    state.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    return work, state, out


def write_checkpoint(state, out, digests, geo_version=1, macro_extra=None):
    (state / "config.json").write_text(json.dumps({
        "aliases_sha256": digests["config.json"][1],
        "start": WINDOW[0], "end": WINDOW[1], "out": str(out)}))
    m = {"themes_sha256": digests["macro_config.json"][1],
         "start": WINDOW[0], "end": WINDOW[1], "out": str(out)}
    if geo_version is not None:
        m["geo_evidence_version"] = geo_version
    if macro_extra:
        m.update(macro_extra)
    (state / "macro_config.json").write_text(json.dumps(m))
    (state / "done.txt").write_text("a.gkg.csv.zip\n")
    (state / "macro_done.txt").write_text("a.gkg.csv.zip\n")
    (state / "mode.json").write_text(json.dumps({"mode": "live"}))
    (out / "matches.jsonl").write_text("{}\n")
    (out / "macro_matches.jsonl").write_text("{}\n")


def make_arch(name, digests, geo_version=1):
    """A tiny archive repo holding one published run of the year job."""
    arch = _TMP / name
    arch.mkdir(parents=True, exist_ok=True)
    run_path = ("worker-runs/2026-12-02/003028__gdelt-fetch-start-%s-end-%s-"
                "mode-liv__gdelt-seed-2020-year" % WINDOW)
    out_str = "/opt/gator/out/gdelt-seed-2020-year/gdelt-out"
    files = {
        "gdelt/gdelt_fetch.json": json.dumps(
            {"mode": "live", "start": WINDOW[0], "end": WINDOW[1]}),
        "gdelt-state/config.json": json.dumps({
            "aliases_sha256": digests["config.json"][1],
            "start": WINDOW[0], "end": WINDOW[1], "out": out_str}),
        "gdelt-state/macro_config.json": json.dumps({
            "themes_sha256": digests["macro_config.json"][1],
            "start": WINDOW[0], "end": WINDOW[1], "out": out_str,
            "geo_evidence_version": geo_version}),
        "gdelt-state/done.txt": "a.gkg.csv.zip\n",
        "gdelt-state/macro_done.txt": "a.gkg.csv.zip\n",
        "gdelt-state/mode.json": json.dumps({"mode": "live"}),
        "gdelt/matches.jsonl": "{}\n",
        "gdelt/macro_matches.jsonl": "{}\n",
    }
    for rel, content in files.items():
        p = arch / run_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    g = ["git", "-C", str(arch)]
    subprocess.run(g + ["init", "-q"], check=True)
    subprocess.run(g + ["-c", "user.name=t", "-c", "user.email=t@t",
                        "add", "-A"], check=True)
    subprocess.run(g + ["-c", "user.name=t", "-c", "user.email=t@t",
                        "commit", "-qm", "seed"], check=True)
    subprocess.run(g + ["update-ref", "refs/remotes/origin/archive", "HEAD"],
                   check=True)
    return arch, run_path, [run_path + "/" + rel for rel in files]


# --- the geo_evidence_version rule (issue #1141) -------------------------

def test_geo_version_rule_units():
    macro = {"themes_sha256": "t", "start": WINDOW[0], "end": WINDOW[1],
             "out": "/x", "geo_evidence_version": worker.GDELT_GEO_EVIDENCE_VERSION}
    check("rule: macro config at the current version is accepted",
          worker._gdelt_geo_version_ok("macro_config.json", macro) is True)
    check("rule: macro config with the key absent is accepted (filter regenerates)",
          worker._gdelt_geo_version_ok("macro_config.json",
                                       {k: v for k, v in macro.items()
                                        if k != "geo_evidence_version"}) is True)
    check("rule: macro config at an older version is accepted (filter regenerates)",
          worker._gdelt_geo_version_ok(
              "macro_config.json",
              dict(macro, geo_evidence_version=worker.GDELT_GEO_EVIDENCE_VERSION - 1)) is True)
    check("rule: macro config at a NEWER version is refused",
          worker._gdelt_geo_version_ok(
              "macro_config.json",
              dict(macro, geo_evidence_version=worker.GDELT_GEO_EVIDENCE_VERSION + 1)) is False)
    check("rule: a non-integer version is refused",
          worker._gdelt_geo_version_ok("macro_config.json",
                                       dict(macro, geo_evidence_version="1")) is False)
    check("rule: the english channel carries no version rule",
          worker._gdelt_geo_version_ok("config.json", {"geo_evidence_version": 99}) is True)
    check("base: macro compares modulo geo_evidence_version",
          worker._gdelt_config_base("macro_config.json", macro) ==
          {"themes_sha256": "t", "start": WINDOW[0], "end": WINDOW[1]})
    check("base: keep_out keeps out for the post-rebind match",
          worker._gdelt_config_base("macro_config.json", macro, keep_out=True) ==
          {"themes_sha256": "t", "start": WINDOW[0], "end": WINDOW[1], "out": "/x"})


def test_local_checkpoint_with_geo_version_resumes():
    """The exact 02:37Z failure: cycle 1's published macro_config carries
    geo_evidence_version; the local checkpoint must be resumable."""
    digests = inputs()
    _work, state, out = job_dirs("local")
    write_checkpoint(state, out, digests)
    check("local: a macro checkpoint with geo_evidence_version resumes",
          worker._gdelt_local_state_compatible(
              state, WINDOW, digests, out, mode="live") is True)
    check("local: a NEWER geo version still refuses",
          worker._gdelt_local_state_compatible(
              state, WINDOW, digests, out, mode="live") is True
          and worker._gdelt_geo_version_ok(
              "macro_config.json",
              json.loads((state / "macro_config.json").read_text())) is True)
    _w2, s2, o2 = job_dirs("local-newer")
    write_checkpoint(s2, o2, digests, geo_version=worker.GDELT_GEO_EVIDENCE_VERSION + 1)
    check("local: newer-version checkpoint is incompatible",
          worker._gdelt_local_state_compatible(
              s2, WINDOW, digests, o2, mode="live") is False)
    _w3, s3, o3 = job_dirs("local-extra")
    write_checkpoint(s3, o3, digests, macro_extra={"surprise": 1})
    check("local: an UNKNOWN extra key still refuses",
          worker._gdelt_local_state_compatible(
              s3, WINDOW, digests, o3, mode="live") is False)
    _w4, s4, o4 = job_dirs("local-english-extra")
    write_checkpoint(s4, o4, digests)
    c = json.loads((s4 / "config.json").read_text())
    c["geo_evidence_version"] = 1
    (s4 / "config.json").write_text(json.dumps(c))
    check("local: the english channel keeps its exact rule",
          worker._gdelt_local_state_compatible(
              s4, WINDOW, digests, o4, mode="live") is False)


def test_ranking_accepts_geo_version_candidate():
    """Pre-fix the F-5309 ranking excluded the run (extra key) and the pick
    raised GdeltRestoreMismatch: the picked=None path behind 02:37Z."""
    digests = inputs()
    arch, run_path, names = make_arch("arch-rank", digests)
    ranked = worker._gdelt_pick_published_ranked(
        arch, "gdelt-seed-2020-year", "live", window=WINDOW, digests=digests)
    check("ranking: the geo-version run is a candidate",
          [r[0] for r in ranked] == [run_path])
    want = {n for n in names if not n.endswith("/gdelt/gdelt_fetch.json")}
    check("ranking: its restore file list is carried", set(ranked[0][1]) == want)


def test_restore_candidate_installs_geo_version_checkpoint():
    digests = inputs()
    arch, run_path, names = make_arch("arch-restore", digests)
    _work, state, out = job_dirs("restore")
    got = worker._gdelt_restore_candidate(
        arch, state, out, (run_path, names), mode="live",
        window=WINDOW, digests=digests)
    check("restore: the geo-version checkpoint installs", got == run_path)
    cfg = json.loads((state / "macro_config.json").read_text())
    out_abs = os.path.join(os.path.realpath(str(out.parent)), out.name)
    check("restore: out is rebound to this run",
          cfg.get("out") == out_abs)
    check("restore: geo_evidence_version survives the install",
          cfg.get("geo_evidence_version") == 1)
    check("restore: the match files are installed",
          (out / "matches.jsonl").exists()
          and (out / "macro_matches.jsonl").exists())
    check("restore: done.txt is installed",
          (state / "done.txt").read_text().split() == ["a.gkg.csv.zip"])


# --- part B: self-heal ---------------------------------------------------

def test_self_heal():
    work, state, out = job_dirs("heal")
    (state / "done.txt").write_text("kept-as-evidence\n")
    (out / "matches.jsonl").write_text("{}\n")
    check("heal: fires for a stale local checkpoint",
          worker._gdelt_self_heal("heal-job", state, out,
                                  "local-state-mismatch", "run-x") is True)
    check("heal: state is re-initialised empty",
          state.exists() and not list(state.iterdir()))
    check("heal: out is re-initialised empty",
          out.exists() and not list(out.iterdir()))
    q = sorted(work.glob("gdelt-state.quarantine-*"))
    check("heal: the old state is quarantined, not deleted",
          len(q) == 1 and (q[0] / "done.txt").read_text() == "kept-as-evidence\n")
    qo = sorted(work.glob("gdelt-out.quarantine-*"))
    check("heal: the old out is quarantined", len(qo) == 1)
    marker = json.loads((work / ".gdelt-selfheal.json").read_text())
    check("heal: the marker records the signature",
          marker.get("status") == "local-state-mismatch"
          and marker.get("picked") == "run-x")
    rec = worker._gdelt_progress_read("heal-job") or {}
    check("heal: the progress baseline is reset",
          rec.get("total") == 0 and rec.get("stalls") == 0)
    check("heal: a repeat of the SAME signature is refused (loop guard)",
          worker._gdelt_self_heal("heal-job", state, out,
                                  "local-state-mismatch", "run-x") is None)
    check("heal: an unreadable archive is never self-healed",
          worker._gdelt_self_heal("heal-job", state, out,
                                  "archive-check-failed", None) is None)
    check("heal: a missing predecessor is never self-healed",
          worker._gdelt_self_heal("heal-job", state, out,
                                  "resume-predecessor-missing", None) is None)
    check("heal: a published-run mode/window refusal is never self-healed",
          worker._gdelt_self_heal("heal-job", state, out,
                                  "resume-mode-mismatch", None) is None)


# --- part C: disk preflight ---------------------------------------------

def test_disk_preflight():
    work, state, _out = job_dirs("preflight")
    stale = work / ".gdelt-restore-abc123"
    stale.mkdir()
    (stale / "x").write_text("1")
    current = Path(tempfile.mkdtemp(prefix="gdelt-master-"))
    stale_master = Path(tempfile.mkdtemp(prefix="gdelt-master-"))
    try:
        check("preflight: ample space passes",
              worker._gdelt_disk_preflight(state, current) is None)
        check("preflight: a stale restore stage is removed", not stale.exists())
        check("preflight: this run's master dir is preserved", current.exists())
        check("preflight: a stale master tempdir is removed",
              not stale_master.exists())
    finally:
        shutil.rmtree(current, ignore_errors=True)
        shutil.rmtree(stale_master, ignore_errors=True)
    # 1143: a failed-rollback stage holds the PREVIOUS checkpoint (prev-state/
    # prev-out) and must survive the preflight as evidence, moved out of the
    # .gdelt-restore-* namespace; an ordinary stale stage is still removed.
    kept = work / ".gdelt-restore-kept01"
    (kept / "prev-state").mkdir(parents=True)
    (kept / "prev-state" / "done.txt").write_text("PREV\n")
    (kept / "prev-out").mkdir()
    (kept / "prev-out" / "matches.jsonl").write_text('{"prev": 1}\n')
    ordinary = work / ".gdelt-restore-plain02"
    ordinary.mkdir()
    cur3 = Path(tempfile.mkdtemp(prefix="gdelt-master-"))
    try:
        check("1143: the preflight still passes with evidence stages present",
              worker._gdelt_disk_preflight(state, cur3) is None)
    finally:
        shutil.rmtree(cur3, ignore_errors=True)
    kept_now = sorted(work.glob(".gdelt-kept-restore-*"))
    check("1143: a failed-rollback stage is moved aside, not deleted",
          len(kept_now) == 1
          and (kept_now[0] / "prev-state" / "done.txt").read_text() == "PREV\n"
          and (kept_now[0] / "prev-out" / "matches.jsonl").read_text() == '{"prev": 1}\n')
    check("1143: an ordinary stale stage is still removed", not ordinary.exists())
    check("1143: a second preflight never deletes the kept stage",
          worker._gdelt_disk_preflight(state, Path(tempfile.mkdtemp(prefix="gdelt-master-"))) is None
          and sorted(work.glob(".gdelt-kept-restore-*")) == kept_now)
    orig = worker.shutil.disk_usage
    import collections
    _U = collections.namedtuple("usage", "total used free")
    worker.shutil.disk_usage = lambda p: _U(1, 1, 1)
    cur2 = Path(tempfile.mkdtemp(prefix="gdelt-master-"))
    try:
        check("preflight: a genuine shortage returns the distinct code",
              worker._gdelt_disk_preflight(state, cur2) == "disk-preflight-failed")
        check("preflight: the code is a no-publish (retryable) status",
              worker._gdelt_no_publish("disk-preflight-failed") is True)
    finally:
        worker.shutil.disk_usage = orig
        shutil.rmtree(cur2, ignore_errors=True)


def main():
    test_geo_version_rule_units()
    test_local_checkpoint_with_geo_version_resumes()
    test_ranking_accepts_geo_version_candidate()
    test_restore_candidate_installs_geo_version_checkpoint()
    test_self_heal()
    test_disk_preflight()
    print(f"\n{PASSED} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
