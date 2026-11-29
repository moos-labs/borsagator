#!/usr/bin/env python3
"""Tests for scripts/score_hybrid_park_har_91plus.py (INS-IMPROVE-183). Stdlib only,
fixed synthetic rows."""
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_hybrid_park_har_91plus as H  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def row(h="day", har=0.02, v2=0.02, real=1.0, mult=1.0, t="AAA", a="2025-08-15"):
    return {"ticker": t, "as_of": a, "horizon": h, "real": real, "mult": mult,
            "v2_sigma": v2, "sigma_har": har, "naive_half": 3.0}


def test_1002a_bounds_and_repairs():
    import contextlib
    import io
    import json
    import tempfile
    d = tempfile.mkdtemp()
    caps = {}
    for root, cell in (("a", 91), ("z", 103)):
        pth = os.path.join(d, root + "-cell%d" % cell, "2025-08-15", "AAA")
        os.makedirs(os.path.join(pth, "digest"))
        for f in ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json")):
            open(os.path.join(pth, f), "w").write("{}")
        caps[cell] = pth
    seen = {}
    note = H.S.R.RebuildNote("%s: realised window rebuilt to 21 sessions from price.csv" % caps[91])
    removed = "%s: no usable pre-cutoff OHLC history" % caps[91]
    class Stop(Exception):
        pass
    def fake_eval(*a, **k):
        raise Stop()
    def fake_build(cs, refs):
        seen["caps"] = list(cs)
        return [], [note, removed]
    saved = (H.L.build_rows, H.S.evaluate)
    out = os.path.join(d, "o.json")
    buf = io.StringIO()
    try:
        H.L.build_rows = fake_build
        H.S.evaluate = fake_eval
        try:
            with contextlib.redirect_stdout(buf):
                H.main(["--captures", d, "--json", out])
        except Stop:
            pass
    finally:
        H.L.build_rows, H.S.evaluate = saved
    text = buf.getvalue()
    check("1002a: the cell91 capture survives although a cell103 rerun sorts later", seen.get("caps") == [caps[91]], str(seen))
    check("1002a: a rebuilt window is a repair, not an exclusion", "repaired: " + str(note) in text
          and "excluded: " + str(note) not in text, text[-600:])
    check("1002a: a removed capture is still an exclusion and the count excludes the repair",
          "excluded: " + removed in text and "exclusions=1" in text, text[-600:])
    check("1002a: repairs are counted apart", "REPAIRS (rows still scored, listed separately from exclusions): 1" in text)


def main():
    want = {("AAA", "2025-08-15", h) for h in ("day", "week", "month")}
    sess = {"day": 1, "week": 5, "month": 21}
    # k is frozen v2's per horizon
    for h in sess:
        p, d = H.hybrid_pairs([row(h, har=0.02, v2=0.02)], want)
        exp = H.ens_mod.V2_BAND_K[h] * 0.02 * math.sqrt(sess[h]) * 100
        check("k frozen v2 half %s" % h, len(p) == 1 and abs(p[0]["half_har"] - exp) < 1e-9, str(p))
        check("equal sigma gives equal half %s" % h, abs(p[0]["half_har"] - p[0]["half_v2"]) < 1e-12)
    # HAR sigma drives the arm, v2_sigma drives v2 column
    p, d = H.hybrid_pairs([row("day", har=0.04, v2=0.02)], want)
    check("arm half uses sigma_har", abs(p[0]["half_har"] - 2 * p[0]["half_v2"]) < 1e-9)
    # risk multiplier applied to both
    p, d = H.hybrid_pairs([row("day", har=0.02, v2=0.02, mult=1.5)], want)
    check("mult applied", abs(p[0]["half_har"] - 1.15 * 0.02 * 1.5 * 100) < 1e-9)
    # coverage flags: half = 2.3 pp
    p, d = H.hybrid_pairs([row("day", real=2.2), row("day", real=2.5, t="AAA", a="2025-08-15"), row("day", real=-2.2)], want)
    check("coverage inside/outside", [x["in_ch"] for x in p] == [True, False, True], str(p))
    # exclusions listed
    p, d = H.hybrid_pairs([row(har=None)], want)
    check("missing sigma_har listed", p == [] and len(d) == 1 and "log-HAR" in d[0], str(d))
    p, d = H.hybrid_pairs([row(v2=0)], want)
    check("zero v2_sigma listed", p == [] and "v2_sigma" in d[0])
    p, d = H.hybrid_pairs([row(t="ZZZ")], want)
    check("row outside set listed", p == [] and "outside" in d[0])
    # refusals
    check("refuses other reps", H.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", H.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", H.main(["--captures", "x", "--max-cell", "103"]) == 2)
    test_1002a_bounds_and_repairs()
    print("test_score_hybrid_park_har_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
