#!/usr/bin/env python3
"""Print a sha256 manifest of an FX/metals store directory (INS-FIX-990ad A2).

Pre-registration section 10 asks for the scoring store's file hashes so the conversion results can be
reproduced. Run this against the pinned store snapshot and commit the output next to the results:

    python3 scripts/hash_fx_store.py /path/to/store > evaluation/fx_store_hashes.json

Output: {"files": {"<name>": {"sha256": "...", "bytes": N, "rows": N}}} for every regular file in the
directory (top level only), sorted by name. `rows` is the CSV data-row count (lines minus the header).
"""
import hashlib
import json
import os
import sys


def manifest(path):
    files = {}
    for name in sorted(os.listdir(path)):
        p = os.path.join(path, name)
        if os.path.islink(p) or not os.path.isfile(p):
            continue
        with open(p, "rb") as f:
            data = f.read()
        rec = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        if name.endswith(".csv"):
            rec["rows"] = max(0, data.count(b"\n") - 1)
        files[name] = rec
    return {"files": files}


def main(argv):
    if len(argv) != 2 or not os.path.isdir(argv[1]):
        print("usage: hash_fx_store.py STORE_DIR")
        return 2
    print(json.dumps(manifest(argv[1]), indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
