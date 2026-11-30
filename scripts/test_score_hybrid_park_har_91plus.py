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
    def fake_build(cs, refs):
        seen["caps"] = list(cs)
        return [], [note, removed]
    saved = H.L.build_rows
    out = os.path.join(d, "o.json")
    buf = io.StringIO()
    try:
        H.L.build_rows = fake_build
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--captures", d, "--json", out])   # evaluation runs to completion and writes the JSON
    finally:
        H.L.build_rows = saved
    text = buf.getvalue()
    js = json.load(open(out))
    check("1002a: main completes and writes the JSON", rc == 0, str(rc))
    check("1002a JSON: the repair is in 'repairs' and not in 'excluded'",
          js["repairs"] == [str(note)] and str(note) not in " ".join(js["excluded"]), str(js["repairs"]))
    check("1002a JSON: the removed capture is in 'excluded' (once) and the repair is not counted",
          js["excluded"] == ["excluded: " + removed], str(js["excluded"]))
    check("1002a: the cell91 capture survives although a cell103 rerun sorts later", seen.get("caps") == [caps[91]], str(seen))
    check("1002a: a rebuilt window is a repair, not an exclusion", "repaired: " + str(note) in text
          and "excluded: " + str(note) not in text, text[-600:])
    check("1002a: a removed capture is still an exclusion and the count excludes the repair",
          "excluded: " + removed in text and "exclusions=1" in text, text[-600:])
    check("1002a: repairs are counted apart", "REPAIRS (rows still scored, listed separately from exclusions): 1" in text)


def test_1001a_one_har_exclusion_per_row():
    import contextlib
    import io
    cap = "/r/cell91/2025-08-15/AAA"
    want = {("AAA", "2025-08-15", "day"), ("AAA", "2025-08-15", "week")}
    har_none = dict(row("day", har=None), sigma_har=None)
    har_none[H.L.KEY] = None
    ok_week = dict(row("week"))
    ok_week[H.L.KEY] = 0.02
    other_gap = cap + ": no usable pre-cutoff OHLC history"
    saved = H.L.build_rows
    H.L.build_rows = lambda caps, refs: ([har_none, ok_week], [other_gap, H.har_gap_text(caps[0], "day")])
    try:
        rows, gaps = H.build_all([cap], want)
        p, d = H.hybrid_pairs(rows, want)
    finally:
        H.L.build_rows = saved
    ex = ["excluded: %s" % g for g in gaps] + d
    har = [e for e in ex if "log-HAR under" in e]
    check("1001a: the missing-HAR row is excluded once, not twice", len(har) == 1 and len(p) == 1, str(ex))
    check("1001a: the kept line names the row", bool(har) and "AAA 2025-08-15 day" in har[0], str(har[:1]))
    check("1001a: an unrelated gap is kept", "excluded: " + other_gap in ex, str(ex))
    # a HAR row that hybrid_pairs excludes for another reason keeps its HAR gap (reported once)
    out_row = dict(har_none, ticker="ZZZ")
    H.L.build_rows = lambda caps, refs: ([out_row], [H.har_gap_text(caps[0], "day")])
    try:
        rows, gaps = H.build_all([cap], want)
        p, d = H.hybrid_pairs(rows, want)
    finally:
        H.L.build_rows = saved
    ex = ["excluded: %s" % g for g in gaps] + d
    check("1001a: outside-set row keeps one HAR gap and its outside line", sum("log-HAR under" in e for e in ex) == 1
          and sum("outside the 179 row set" in e for e in ex) == 1, str(ex))
    # a HAR row excluded for a zero v2 sigma keeps its HAR gap too (reported once)
    z = dict(har_none, v2_sigma=0)
    H.L.build_rows = lambda caps, refs: ([z], [H.har_gap_text(caps[0], "day")])
    try:
        rows, gaps = H.build_all([cap], want)
        p, d = H.hybrid_pairs(rows, want)
    finally:
        H.L.build_rows = saved
    ex = ["excluded: %s" % g for g in gaps] + d
    check("1001a: zero-v2 row keeps one HAR gap and its v2 line", sum("log-HAR under" in e for e in ex) == 1
          and sum("v2_sigma" in e for e in ex) == 1, str(ex))
    # two captures, same horizon: each capture's own gap is matched
    cap2 = "/r/cell92/2025-08-15/BBB"
    r2 = dict(har_none, ticker="BBB")
    H.L.build_rows = lambda caps, refs: (([har_none] if caps[0] == cap else [r2]), [H.har_gap_text(caps[0], "day")])
    want2 = want | {("BBB", "2025-08-15", "day")}
    try:
        rows, gaps = H.build_all([cap, cap2], want2)
        p, d = H.hybrid_pairs(rows, want2)
    finally:
        H.L.build_rows = saved
    ex = ["excluded: %s" % g for g in gaps] + d
    check("1001a: two captures give two HAR exclusions in total", sum("log-HAR under" in e for e in ex) == 2, str(ex))


def test_1004f_incomplete_captures_listed():
    """f-2: find_captures rejects (an in-range capture without manifest.json) are listed in the EXCLUSIONS
    report and counted; an out-of-range one is not."""
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp()
    def mkcap(root, cell, ticker, files):
        pth = os.path.join(d, root + "-cell%d" % cell, "2025-08-15", ticker)
        os.makedirs(os.path.join(pth, "digest"))
        for f in files:
            open(os.path.join(pth, f), "w").write("{}")
        return pth
    full = ("manifest.json", "realised.json", os.path.join("digest", "ensemble.json"))
    good = mkcap("a", 91, "AAA", full)
    bad = mkcap("a", 92, "BBB", ("realised.json", os.path.join("digest", "ensemble.json")))
    far = mkcap("z", 103, "CCC", ("realised.json", os.path.join("digest", "ensemble.json")))
    seen = {}
    class Stop(Exception):
        pass
    def fake_eval(*a, **k):
        raise Stop()
    def fake_build(cs, refs):
        seen["caps"] = list(cs)
        return [], []
    saved = (H.L.build_rows, H.S.evaluate)
    H.L.build_rows, H.S.evaluate = fake_build, fake_eval
    buf = io.StringIO()
    try:
        try:
            with contextlib.redirect_stdout(buf):
                H.main(["--captures", d])
        except Stop:
            pass
    finally:
        H.L.build_rows, H.S.evaluate = saved
    text = buf.getvalue()
    check("1004f f-2: the incomplete capture stays out of the build, the complete one is built", seen.get("caps") == [good], str(seen))
    check("1004f f-2: the incomplete capture is an exclusion naming its path and the missing file, counted, out-of-range not listed",
          "excluded: incomplete capture %s: missing manifest.json" % bad in text and "exclusions=1" in text and far not in text, text[-700:])


def main():
    test_1004f_incomplete_captures_listed()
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
    test_1001a_one_har_exclusion_per_row()
    print("test_score_hybrid_park_har_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
