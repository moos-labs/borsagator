#!/usr/bin/env python3
import hashlib
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hash_fx_store as H  # noqa: E402

FAIL = 0


def check(name, cond, detail=""):
    global FAIL
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " " + str(detail)))
    FAIL += 0 if cond else 1


with tempfile.TemporaryDirectory() as d:
    body = b"date,high,low,close,volume,adjclose\n2026-01-02,1,1,1,0,1\n2026-01-05,1,1,1,0,1\n"
    open(os.path.join(d, "EURUSD.csv"), "wb").write(body)
    open(os.path.join(d, "FROZEN_DEFINITIONS.json"), "wb").write(b"{}")
    os.mkdir(os.path.join(d, "sub"))
    m = H.manifest(d)["files"]
    check("A2: manifest lists regular files only, sorted", list(m) == ["EURUSD.csv", "FROZEN_DEFINITIONS.json"], list(m))
    check("A2: sha256, size and CSV row count are recorded",
          m["EURUSD.csv"] == {"sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body), "rows": 2}, m)
print("test_hash_fx_store: %s" % ("FAILED" if FAIL else "ok"))
sys.exit(1 if FAIL else 0)
