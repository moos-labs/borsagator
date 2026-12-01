"""Per-PR exemptions for the gated-file guard in scripts/test_forward_rangeskill.py.

A gated file (worker/worker.py, ...) may appear in a PR's diff only through the gated review route. That route
has to be able to land in CI, where branch protection requires the test-gate check, so a record in
ci/gated_exemptions.json can cover ONE gated file for ONE PR at ONE reviewed content. Everything fails closed:

  * the PR number comes only from the CI environment of a pull_request run (GITHUB_ACTIONS=true,
    GITHUB_EVENT_NAME=pull_request, GITHUB_REF=refs/pull/<N>/merge). Locally, on push, or on any other ref
    shape there is no PR number and no exemption applies;
  * a record covers a file only when its "pr" equals that number (an int, not a string or bool), its "file" is
    that file, its "review" is non-empty, and its "blob" equals the git blob id of the file in the tree under
    test, so any later edit of the file, or a different content arriving through a merge, voids it;
  * a missing, unreadable or malformed record file is an empty record set.

A record is data in the PR that carries it, so this is NOT protection against the PR's own author: it makes the
exemption explicit, per-PR, per-content and visible in the diff for the reviewer. See the PR description.
"""
import json
import os
import re

EXEMPTIONS_PATH = "ci/gated_exemptions.json"
_REF = re.compile(r"refs/pull/([0-9]+)/merge")


def pr_number(env):
    """The PR number of a CI pull_request run, else None."""
    if env.get("GITHUB_ACTIONS") != "true" or env.get("GITHUB_EVENT_NAME") != "pull_request":
        return None
    m = _REF.fullmatch(env.get("GITHUB_REF", ""))
    return int(m.group(1)) if m else None


def load_records(root):
    """The list of record dicts, or [] when the file is absent, unreadable or not the expected shape."""
    try:
        with open(os.path.join(root, EXEMPTIONS_PATH), encoding="utf-8") as f:
            doc = json.load(f)
        recs = doc["exemptions"]
        return [r for r in recs if isinstance(r, dict)] if isinstance(recs, list) else []
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _covers(rec, path, pr, blob):
    p = rec.get("pr")
    return (isinstance(p, int) and not isinstance(p, bool) and p == pr
            and rec.get("file") == path
            and isinstance(rec.get("review"), str) and rec["review"].strip() != ""
            and isinstance(rec.get("blob"), str) and rec["blob"] != "" and rec["blob"] == blob)


def uncovered(gated_changed, env, records, blob_of):
    """The gated files in the diff that no record covers (sorted). Empty means the guard passes.
    blob_of(path) returns the git blob id of the file in the tree under test, or None."""
    pr = pr_number(env)
    out = []
    for path in sorted(gated_changed):
        blob = blob_of(path) if pr is not None else None
        if pr is None or blob is None or not any(_covers(r, path, pr, blob) for r in records):
            out.append(path)
    return out
