# Invariants + review stop-rule

Adopted 2026-11-30 under the DOOMSDAY synthesis (options 1+2), by
Muhammad's decision. This page is the scope every review is read
against: findings that contradict it are out of scope, not defects.

## Threat model

Borsagator is single-user research tooling. It runs on Muhammad's own
machines (the Muse VM, the OCI worker) under his own accounts. There
is NO adversarial local attacker in scope: no hostile symlink planter,
no malicious ACL manipulator, no untrusted local user. Defences
written for that threat model are out of scope and must not be
re-added finding by finding.

What IS in scope: crashes and partial failures (power loss, kill, OOM,
full disk), concurrent runs of our own jobs, corrupt or partial
inputs, and silent data loss. The invariants below are written for
those.

## Publication invariants

1. **Atomicity is one rename.** A publish writes a temp file in the
   same directory, fsyncs it, then performs exactly one os.replace
   onto the target. A reader sees the old file or the new file, never
   a partial one. Multi-file artefacts publish file by file under
   this rule; there is no multi-file transaction and none is
   required.
2. **Validation happens before the rename.** A failed validation
   aborts the publish and keeps the old file. A degraded artefact is
   never published silently.
3. **Mode policy.** A published file keeps the mode of the file it
   replaces, or 0644 when new. No publish may widen readership beyond
   that. ACL preservation beyond the mode is out of scope under the
   threat model above.
4. **Fail-closed vs fail-open, per artefact.** Scoring, ledger and
   capture artefacts fail CLOSED: on any error, abort and keep the
   old state. Diagnostics, digests and notifications fail OPEN:
   best-effort, logged, never blocking the run. Every publisher
   states its class; "swallow the exception" is not a class.
5. **Cleanup.** A failed publish removes its own temp file. Temp
   files are uniquely named per attempt; a stale temp from a crashed
   attempt is inert and may be removed by any later run.

## Review stop-rule

1. Reviewers run ONCE per PR, when the author declares the head
   ready. The head is then pinned.
2. The merge bar is 0 open Major findings on the pinned head. Minor
   findings go to an issue list; they do not start a new fix round.
3. A new head restarts review only when it changes behaviour.
   Test-only, comment-only and formatting pushes do not.
4. Reviewers advise; they are never the merge gate. The merge
   decision is Moos's (or Muhammad's). The mechanical gates are the
   CI test gate and the close-gate.
5. Findings that contradict the threat model above are closed as out
   of scope, citing this page — not fixed.
