#!/usr/bin/env python3
"""Tests for ci/gated_exemptions.py (the per-PR exemption of the gated-file guard). Run from the repo root."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gated_exemptions as GE  # noqa: E402

N = {"p": 0}


def check(name, ok):
    assert ok, name
    N["p"] += 1
    print("pass: " + name)


BLOB = "8cc67c365cf45f2629aaeb420b52e9fd91b00edf"
REC = {"file": "worker/worker.py", "pr": 1107, "review": "round 18 CLEAN", "blob": BLOB}
CI = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/1107/merge"}
W = {"worker/worker.py"}


def blob_of(path):
    return BLOB if path == "worker/worker.py" else "other"


def left(files=W, env=CI, recs=(REC,), blob=blob_of):
    return GE.uncovered(files, env, list(recs), blob)


# exempted PR passes
check("the named PR in a CI pull_request run, matching content: covered", left() == [])
check("no gated file in the diff: nothing to cover", left(files=set()) == [])
# a different PR fails: per PR, not per file forever
check("a different PR number is not covered", left(env=dict(CI, GITHUB_REF="refs/pull/1108/merge")) == ["worker/worker.py"])
check("a PR number that merely starts with the exempt one is not covered",
      left(env=dict(CI, GITHUB_REF="refs/pull/11070/merge")) == ["worker/worker.py"])
# local / no CI env fails closed
check("local run (empty environment) fails closed", left(env={}) == ["worker/worker.py"])
check("only GITHUB_REF set (no CI markers) fails closed", left(env={"GITHUB_REF": "refs/pull/1107/merge"}) == ["worker/worker.py"])
check("GITHUB_ACTIONS not 'true' fails closed", left(env=dict(CI, GITHUB_ACTIONS="1")) == ["worker/worker.py"])
check("a push event fails closed", left(env=dict(CI, GITHUB_EVENT_NAME="push")) == ["worker/worker.py"])
for ref in ("refs/heads/main", "refs/pull/1107/head", "refs/pull/1107/merge/x", "refs/pull//merge", "pull/1107/merge", ""):
    check("ref %r fails closed" % ref, left(env=dict(CI, GITHUB_REF=ref)) == ["worker/worker.py"])
# the record must match the file, the content and be well formed
check("changed content (different blob) voids the record", left(blob=lambda p: "ffff") == ["worker/worker.py"])
check("an unreadable blob (None) fails closed", left(blob=lambda p: None) == ["worker/worker.py"])
check("a record for another file does not cover worker.py", left(recs=[dict(REC, file="scripts/ledger.py")]) == ["worker/worker.py"])
check("a string pr in the record does not match", left(recs=[dict(REC, pr="1107")]) == ["worker/worker.py"])
check("a bool pr in the record does not match", left(recs=[dict(REC, pr=True)], env=dict(CI, GITHUB_REF="refs/pull/1/merge")) == ["worker/worker.py"])
check("an empty review field does not cover", left(recs=[dict(REC, review="  ")]) == ["worker/worker.py"])
check("a missing blob field does not cover", left(recs=[{k: v for k, v in REC.items() if k != "blob"}]) == ["worker/worker.py"])
check("no records at all: not covered", left(recs=[]) == ["worker/worker.py"])
two = {"worker/worker.py", "scripts/ledger.py"}
check("one covered and one uncovered gated file: the uncovered one is reported", left(files=two) == ["scripts/ledger.py"])
# loader fails closed
with tempfile.TemporaryDirectory() as d:
    os.makedirs(os.path.join(d, "ci"))
    check("a missing record file is an empty set", GE.load_records(d) == [])
    for bad in ("not json", "[]", '{"exemptions": 5}', '{"exemptions": "x"}', ""):
        open(os.path.join(d, "ci", "gated_exemptions.json"), "w").write(bad)
        check("a malformed record file (%r) is an empty set" % bad[:12], GE.load_records(d) == [])
    open(os.path.join(d, "ci", "gated_exemptions.json"), "w").write(json.dumps({"exemptions": [REC, 3, "x"]}))
    check("non-object entries are dropped, objects kept", GE.load_records(d) == [REC])
# the committed record file
recs = GE.load_records(ROOT)
check("the committed ci/gated_exemptions.json parses and every record has the four fields",
      recs and all(set(r) == {"file", "pr", "review", "blob"} and isinstance(r["pr"], int) for r in recs))
print("%d passed, 0 failed" % N["p"])
