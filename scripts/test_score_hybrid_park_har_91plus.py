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
    print("test_score_hybrid_park_har_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


def test_1006c_c1_bounds_before_dedup():
    import tempfile, contextlib, io
    with tempfile.TemporaryDirectory() as root:
        def cap(run, cutoff, tk):
            dd = os.path.join(root, "2026-01-01", run, cutoff, tk)
            os.makedirs(os.path.join(dd, "digest"))
            for f in ("manifest.json", "realised.json"):
                open(os.path.join(dd, f), "w").write("{}")
            open(os.path.join(dd, "digest", "ensemble.json"), "w").write('{"base_date": "%s"}' % cutoff)   # 1006j j-3: a valid cutoff is now required
            return dd
        c91 = cap("a-cell91", "2025-08-15", "A")
        cap("z-cell103", "2025-08-15", "A")
        seen = []
        o = H.L.build_rows
        H.L.build_rows = lambda caps, c2: (seen.append(list(caps)) or ([], []))
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    H.main(["--captures", root])
                except Exception:
                    pass
        finally:
            H.L.build_rows = o
        ok = seen == [[c91]]
        print(("ok" if ok else "FAIL") + ": 1006c c-1: a later cell-103 rerun does not hide the cell-91 capture", "" if ok else seen)
        assert ok


def test_1006r_padded_base_date_kept():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        dd = os.path.join(root, "padded")
        os.makedirs(os.path.join(dd, "digest"))
        open(os.path.join(dd, "digest", "ensemble.json"), "w").write('{"base_date": " 2025-08-15 "}')
        pk, pex = H.valid_cutoff_caps([dd])
        check("1006r 4735943575: a whitespace-padded canonical base_date is kept", pk == [dd] and pex == [], str((pk, pex)))


def test_1006y_f6_cutoff_forms():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        def cap(name, base, cutoff):
            dd = os.path.join(root, name)
            os.makedirs(os.path.join(dd, "digest"))
            open(os.path.join(dd, "digest", "ensemble.json"), "w").write('{"base_date": "%s", "date": "%s"}' % (base, cutoff))
            return dd
        basic = cap("BASIC", "2025-08-20", "20250815")
        week = cap("WEEK", "2025-08-20", "2025-W33-5")
        ok_basic = cap("OKB", "2025-08-15", "20250815")
        ok_week = cap("OKW", "2025-08-15", "2025-W33-5")
        kept, ex = H.valid_cutoff_caps([basic, week, ok_basic, ok_week])
        check("1006y F6: a base_date after a basic-form or week-date cutoff is excluded", kept == [ok_basic, ok_week] and len(ex) == 2, str((kept, ex)))
        check("1006y F6: the exclusion names the normalised cutoff", all("2025-08-15" in e for e in ex), str(ex))
        longd = cap("LONG", "2025-08-20", "2025-08-150")      # 1006z F5: an 11-character date
        long_ok = cap("LONGB", "2025-08-15", "2025-08-150")
        kept, ex = H.valid_cutoff_caps([longd, long_ok])
        check("1006z F5: the late check reads the same ten characters scoring uses",
              kept == [long_ok] and len(ex) == 1, str((kept, ex)))
        check("1006y F6: _canon_date forms", H._canon_date("20250815") == "2025-08-15" and H._canon_date("2025-W33-5") == "2025-08-15"
              and H._canon_date("2025W335T00:00") == "2025-08-15" and H._canon_date("2025-227") == "2025-08-15" and H._canon_date("nope") is None)


def test_1006j_j3_cutoff_required():
    import tempfile, contextlib, io
    with tempfile.TemporaryDirectory() as root:
        def cap(name, body):
            dd = os.path.join(root, "2026-01-01", "a-cell91", "2025-08-15", name)
            os.makedirs(os.path.join(dd, "digest"))
            for f in ("manifest.json", "realised.json"):
                open(os.path.join(dd, f), "w").write("{}")
            if body is not None:
                open(os.path.join(dd, "digest", "ensemble.json"), "w").write(body)
            return dd
        good = cap("GOOD", '{"base_date": "2025-08-15"}')
        stamp = cap("STAMP", '{"base_date": "2025-08-15T00:00:00"}')
        empty = cap("EMPTY", '{"base_date": ""}')
        missing = cap("MISSING", "{}")
        bad = cap("BAD", '{"base_date": "2025-13-45"}')
        nonobj = cap("NONOBJ", "[1]")
        none = cap("NONE", None)
        compact = cap("COMPACT", '{"base_date": "20250815"}')   # not YYYY-MM-DD: the bar-date string comparison would break
        week = cap("WEEK", '{"base_date": "2025-W33-5"}')      # 1006k k-1: ISO week date, accepted by fromisoformat on 3.11+
        weekts = cap("WEEKTS", '{"base_date": "2025-W33-5T00:00:00"}')
        kept, ex = H.valid_cutoff_caps([good, stamp, empty, missing, bad, nonobj, none, compact, week, weekts])
        check("1006j j-3: only captures with a valid ISO cutoff are kept (a time suffix is allowed)", kept == [good, stamp], str(kept))
        check("1006j j-3: every other capture is listed with the reason, none silently dropped",
              len(ex) == 8 and all("no valid ensemble.base_date cutoff" in e for e in ex)
              and all(any(c in e for e in ex) for c in (empty, missing, bad, nonobj, none, compact, week, weekts)), str(ex))
        # 1006k k-1: this interpreter may predate 3.11, where fromisoformat rejects week dates on its own.
        # Simulate 3.11+ (ISO week dates parse) so the canonical round-trip is what rejects them.
        import datetime as _real_dt, types
        class _D311(_real_dt.date):
            @classmethod
            def fromisoformat(cls, v):
                if v == "2025-W33-5":
                    return cls(2025, 8, 15)
                return _real_dt.date.fromisoformat(v)
        o_dt = sys.modules["datetime"]
        shim = types.ModuleType("datetime"); shim.date = _D311       # valid_cutoff_caps imports datetime locally
        sys.modules["datetime"] = shim
        try:
            kept311, ex311 = H.valid_cutoff_caps([good, stamp, week, weekts])
        finally:
            sys.modules["datetime"] = o_dt
        check("1006k k-1: with 3.11+ week-date parsing a week-date cutoff is still rejected, a supported timestamp suffix kept",
              kept311 == [good, stamp] and len(ex311) == 2, str((kept311, ex311)))
        seen = []
        o = H.L.build_rows
        H.L.build_rows = lambda caps, c2: (seen.append(list(caps)) or ([], []))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                try:
                    H.main(["--captures", root])
                except Exception:
                    pass
        finally:
            H.L.build_rows = o
        out = buf.getvalue()
        check("1006j j-3: build_rows (and so HAR enrichment) never sees a capture without a cutoff", seen and all(c in (good, stamp) for c in seen[0]), str(seen))
        # 1006o caps_in: caps_in now forwards a rejects list, so the count also carries the
        # incomplete captures find_captures refused. The contract checked here is that the printed
        # count equals the number of "excluded: " lines and that the no-cutoff reasons are listed.
        _n = out.split("exclusions=")[1].split()[0] if "exclusions=" in out else ""
        _lines = [l for l in out.splitlines() if l.startswith("excluded")]
        check("1006j j-3: the exclusions appear in the printed report and are counted",
              "no valid ensemble.base_date" in out and "captures=9 " in out
              and _n.isdigit() and int(_n) == len(_lines), out[-600:])
        # 1006m m-5: base_date must not be later than the scoring cutoff ensemble.date
        later = cap("LATER", '{"base_date": "2025-08-18", "date": "2025-08-15"}')
        earlier = cap("EARLIER", '{"base_date": "2025-08-14", "date": "2025-08-15"}')
        equal = cap("EQUAL", '{"base_date": "2025-08-15", "date": "2025-08-15"}')
        stampd = cap("STAMPD", '{"base_date": "2025-08-15", "date": "2025-08-15T09:00:00"}')
        nodate = cap("NODATE", '{"base_date": "2025-08-18"}')
        k5, e5 = H.valid_cutoff_caps([later, earlier, equal, stampd, nodate])
        check("1006m m-5: a base_date after ensemble.date is excluded; earlier, equal, time-suffixed and no-date captures stay",
              k5 == [earlier, equal, stampd, nodate], str(k5))
        check("1006m m-5: the exclusion is listed with its own reason",
              len(e5) == 1 and later in e5[0] and "after the scoring cutoff" in e5[0] and "2025-08-18" in e5[0], str(e5))


def test_1006d_d3_repairs_apart():
    import contextlib, io, json, tempfile
    class _Stop(Exception):
        pass
    gaps = ["/r/cell91/2025-08-15/AAA: realised window rebuilt to 21 sessions from price.csv",
            "/r/cell91/2025-08-15/BBB: scoring failed: x"]
    saved = (H.AS.caps_in, H.L.build_rows)
    capdir = os.path.join(tempfile.mkdtemp(), "cell91", "2025-08-15", "AAA")   # 1006j j-3: a capture needs a real cutoff
    os.makedirs(os.path.join(capdir, "digest"))
    open(os.path.join(capdir, "digest", "ensemble.json"), "w").write('{"base_date": "2025-08-15"}')
    H.AS.caps_in = lambda roots, lo, hi, rejects=None: [capdir]   # 1006o caps_in: the rejects list is forwarded
    H.L.build_rows = lambda caps, c2: ([], gaps)
    res = {h: {"n": 0, "cutoffs": 0, "tickers": 0, "cov_qrf": None, "cov_qrf_ci_cutoff": [None, None],
               "rs_qrf": None, "rs_qrf_ci_cutoff": [None, None], "cov_v2": None, "rs_v2": None,
               "delta": None, "delta_ci_cutoff": [None, None]} for h in ("day", "week", "month")}
    so = H.S.evaluate
    H.S.evaluate = lambda pairs, reps, seed: res
    buf = io.StringIO()
    jp = os.path.join(tempfile.mkdtemp(), "o.json")
    try:
        with contextlib.redirect_stdout(buf):
            H.main(["--captures", "x", "--json", jp])
    finally:
        H.AS.caps_in, H.L.build_rows = saved
        H.S.evaluate = so
    out = buf.getvalue()
    art = json.load(open(jp))
    ok = ("exclusions=1" in out and "REPAIRS (rows still scored, listed separately from exclusions): 1" in out
          and "repaired: " + gaps[0] in out and "excluded: " + gaps[1] in out and "excluded: " + gaps[0] not in out
          and art.get("repairs") == [gaps[0]] and art.get("excluded") == ["excluded: " + gaps[1]])
    print(("ok" if ok else "FAIL") + ": 1006d d-3: a rebuilt window is a repair in text and JSON, not an exclusion", "" if ok else out[-700:])
    assert ok


def test_1006n_g3_cutoff_from_realised():
    import tempfile
    with tempfile.TemporaryDirectory() as root:
        def cap(name, ens, real):
            dd = os.path.join(root, "2026-01-01", "a-cell91", "2025-08-15", name)
            os.makedirs(os.path.join(dd, "digest"))
            open(os.path.join(dd, "manifest.json"), "w").write("{}")
            if real is not None:
                open(os.path.join(dd, "realised.json"), "w").write(real)
            open(os.path.join(dd, "digest", "ensemble.json"), "w").write(ens)
            return dd
        late = cap("LATE", '{"base_date": "2025-08-18"}', '{"cutoff": "2025-08-15"}')
        same = cap("SAME", '{"base_date": "2025-08-15"}', '{"cutoff": "2025-08-15T00:00:00"}')
        early = cap("EARLY", '{"base_date": "2025-08-14"}', '{"cutoff": "2025-08-15"}')
        nodate = cap("NODATE", '{"base_date": "2025-08-18"}', None)
        badcut = cap("BADCUT", '{"base_date": "2025-08-18"}', '{"cutoff": "soon"}')
        datewins = cap("DATEWINS", '{"base_date": "2025-08-18", "date": "2025-08-20"}', '{"cutoff": "2025-08-15"}')
        latedate = cap("LATEDATE", '{"base_date": "2025-08-18", "date": "2025-08-15"}', '{"cutoff": "2025-08-20"}')
        kept, ex = H.valid_cutoff_caps([late, same, early, nodate, badcut, datewins, latedate])
        check("1006n G3: with no ensemble.date, base_date after realised.cutoff is refused; equal or earlier is kept",
              late not in kept and same in kept and early in kept and any(late in x and "2025-08-15" in x and "refused" in x for x in ex), str((kept, ex)))
        check("1006n G3: ensemble.date takes precedence over realised.cutoff (as score_capture does), both directions",
              datewins in kept and latedate not in kept, str((kept, ex)))
        check("1006n G3: with no readable cutoff anywhere the capture is not refused here (scoring's checks decide)",
              nodate in kept and badcut in kept, str((kept, ex)))


if __name__ == "__main__":
    test_1001a_one_har_exclusion_per_row()
    test_1006n_g3_cutoff_from_realised()
    test_1006c_c1_bounds_before_dedup()
    test_1006d_d3_repairs_apart()
    test_1006r_padded_base_date_kept()
    test_1006j_j3_cutoff_required()
    test_1006y_f6_cutoff_forms()
    sys.exit(main())
