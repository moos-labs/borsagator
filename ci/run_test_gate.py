#!/usr/bin/env python3
"""CI test gate runner (DOOMSDAY option 2, 2026-11-30).

Runs the fixed green list in ci/test_gate_files.txt by direct execution
(the repo's own convention: `python3 <file>` from the repo root, as in
mil-build-tests.yml), sharded by line index:

    python3 ci/run_test_gate.py <shard> <shards>

Exits 1 if any file in the shard fails or times out. Files not yet
green live in ci/test_gate_quarantine.txt with their reasons; a file
joins this list only when it passes on main.
"""
import os
import subprocess
import sys

LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "test_gate_files.txt")
TIMEOUT = 600


def main():
    shard = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    of = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    with open(LIST, encoding="utf-8") as f:
        files = [ln.strip() for ln in f if ln.strip()]
    mine = [p for i, p in enumerate(files) if i % of == shard]
    failed = []
    for path in mine:
        try:
            r = subprocess.run([sys.executable, path], timeout=TIMEOUT,
                               capture_output=True, text=True)
            ok = r.returncode == 0
        except subprocess.TimeoutExpired:
            r, ok = None, False
        print(("PASS " if ok else "FAIL ") + path, flush=True)
        if not ok:
            failed.append(path)
            # Surface the failing file as a check-run annotation so a
            # gate failure is diagnosable from the API alone, without
            # downloading job logs.
            print(f"::error file={path}::test-gate shard {shard} failure",
                  flush=True)
            if r is not None:
                tail = (r.stdout + r.stderr).strip().splitlines()[-5:]
                for ln in tail:
                    print("    " + ln, flush=True)
    print(f"shard {shard}/{of}: {len(mine) - len(failed)}/{len(mine)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
