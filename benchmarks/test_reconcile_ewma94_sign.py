#!/usr/bin/env python3
"""Tests for benchmarks/reconcile_ewma94_sign.py (INS-IMPROVE-170). Fixed
synthetic inputs, stdlib only. __main__ guard deliberate."""
import importlib.util
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
C = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    C["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


spec = importlib.util.spec_from_file_location("rec", os.path.join(HERE, "reconcile_ewma94_sign.py"))
M = importlib.util.module_from_spec(spec)
sys.modules["rec"] = M
spec.loader.exec_module(M)
K = M.K


def row(t, d, real, mult=1.0, naive=2.0, h="day", se=0.01, s60=0.02, v2=0.02):
    return {"ticker": t, "as_of": d, "horizon": h, "real": real, "naive_half": naive,
            "mult": mult, "v2_sigma": v2, "sig": {"ewma94": se, "s60": s60}}


def test_variants():
    r = [row("A", "d1", 1.0, mult=1.5)]
    pm = M.variant_pairs(r, "row", True)[0]
    p1 = M.variant_pairs(r, "row", False)[0]
    half_m = K * 0.01 * 1.5 * 100
    half_1 = K * 0.01 * 100
    check("mult on widens challenger band", pm["in_ch"] is (1.0 <= half_m) and p1["in_ch"] is (1.0 <= half_1))
    big = M.variant_pairs([row("A", "d1", half_m - 0.01, mult=1.5)], "row", True)[0]
    off = M.variant_pairs([row("A", "d1", half_m - 0.01, mult=1.5)], "row", False)[0]
    check("mult flag changes coverage on a boundary row", big["in_ch"] is True and off["in_ch"] is False)
    nr = M.variant_pairs([row("A", "d1", 0.0, naive=5.0)], "row", True)[0]["is_naive"]
    ns = M.variant_pairs([row("A", "d1", 0.0, naive=5.0)], "s60", True)[0]["is_naive"]
    check("row naive uses the row half, s60 naive the 1.2816 formula", abs(nr - 10.0) < 1e-9 and abs(ns - 2 * 1.2816 * 0.02 * 100) < 1e-9, str((nr, ns)))
    check("non-day rows and rows without sigma dropped",
          M.variant_pairs([row("A", "d1", 1, h="week"), row("B", "d1", 1, se=None), row("C", "d1", 1, v2=None)], "row", True) == [])


def test_summary_and_keys():
    p = M.variant_pairs([row("A", "d1", 1.0), row("B", "d1", 1.0), row("C", "d2", 1.0)], "row", True)
    s = M.summary(p)
    check("counts rows clusters tickers", (s["rows"], s["clusters"], s["tickers"]) == (3, 2, 3), str(s))
    check("ticker key maps . to _", M.tkey("COMI.CA") == "COMI_CA" and M.tkey("NVDA") == "NVDA")
    check("empty summary has no skill", M.summary([])["rs_ch"] is None)


def test_guard():
    check("refuses cells above 90", M.main(["--captures", "x", "--history", "y", "--max-cell", "91"]) == 2)


def main():
    for t in (test_variants, test_summary_and_keys, test_guard):
        t()
    print("test_reconcile_ewma94_sign: %d passed, %d failed" % (C["pass"], C["fail"]))
    return 1 if C["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
