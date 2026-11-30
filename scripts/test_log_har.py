#!/usr/bin/env python3
"""Tests for benchmarks/replay_log_har.py (INS-IMPROVE-006 C).
Standalone, stdlib only.
"""
import importlib.util
import json
import math
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


sys.path.insert(0, os.path.join(ROOT, "benchmarks"))
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location(
    "lhar", os.path.join(ROOT, "benchmarks", "replay_log_har.py"))
H = importlib.util.module_from_spec(spec)
sys.modules["lhar"] = H
spec.loader.exec_module(H)


def bars(n, hl=0.02, wobble=0.0):
    out = []
    for i in range(n):
        w = 1.0 + wobble * math.sin(i)
        h = 10.0 * (1 + hl * w / 2)
        l = 10.0 * (1 - hl * w / 2)
        out.append((10.0, h, l, 10.0))
    return out


def test_constants():
    check("pinned v2", H.ens_mod.V2_BAND_K == {
        "day": 1.15, "week": 1.28, "month": 1.20})
    check("spec", (H.LAGS, H.FLOOR_FRAC, H.MIN_OBS)
          == ((1, 5, 22), 0.05, 120))
    check("clean cell start", H.CLEAN_MIN_CELL == 91)


def test_rv():
    b = [(10.0, 10.5, 9.5, 10.0)] * 5
    rv = H.rv_series(b, "park")
    want = math.log(10.5 / 9.5) ** 2 / (4 * math.log(2))
    check("parkinson rv", abs(rv[0] - want) < 1e-12)
    g = H.rv_series(b, "gk")
    want_g = 0.5 * math.log(10.5 / 9.5) ** 2
    check("gk rv with c == o", abs(g[0] - want_g) < 1e-12)
    z = H.rv_series([(10, 10, 10, 10)] + [(10, 10.5, 9.5, 10)] * 9)
    check("zero range floored, positive", z[0] > 0)


def test_solve():
    x = H._solve([[2.0, 0.0], [0.0, 4.0]], [2.0, 8.0])
    check("solve", abs(x[0] - 1.0) < 1e-12 and abs(x[1] - 2.0) < 1e-12)
    check("singular is None", H._solve([[1.0, 1.0], [1.0, 1.0]],
                                       [1.0, 1.0]) is None)


def test_forecast():
    H.RV["mode"] = "park"
    s = H.har_daily_sigma(bars(260, 0.02, 0.3), 5)
    want = math.sqrt(math.log(1.01 / 0.99) ** 2 / (4 * math.log(2)))
    check("near the constant-range sigma", s is not None
          and 0.6 * want < s < 1.6 * want, (s, want))
    check("under MIN_OBS is None", H.har_daily_sigma(bars(60), 5) is None)


def test_score_rows():
    r = {"ticker": "A", "as_of": "d", "horizon": "week", "real": 1.0,
         "naive_half": 5.0, "mult": 1.0, "v2_sigma": 0.02,
         "sigma_har": 0.03}
    fz = {"k": {"day": 1.2, "week": 1.4, "month": 1.2}}
    p = H.score_rows([r], fz)[0]
    check("scored", p["in_ch"] and p["is_ch"] > 0)
    r2 = dict(r, sigma_har=None)
    check("no sigma excluded", H.score_rows([r2], fz) == [])


def test_frozen_file():
    path = os.path.join(ROOT, "benchmarks", "frozen_log_har_r6.json")
    if os.path.exists(path):
        fz = json.load(open(path))["frozen"]
        check("frozen k keys", set(fz["k"]) == set(H.HORIZONS))
        check("fit cells <= 47", fz["fit_cells"][1] <= 47, fz["fit_cells"])


def test_refusal():
    rc = H.main(["score", "--frozen", "x", "--captures", "/nonexistent",
                 "--min-cell", "73"])
    check("refuses seen cells", rc == 2)


def test_unnumbered_and_json():
    import contextlib
    import io
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        cap = os.path.join(d, "2025-11-14", "TST")
        os.makedirs(os.path.join(cap, "digest"))
        for fn in ("manifest.json", "realised.json"):
            open(os.path.join(cap, fn), "w").write("{}")
        open(os.path.join(cap, "digest", "ensemble.json"), "w").write("{}")
        out = os.path.join(d, "o.json")
        frozen = os.path.join(ROOT, "benchmarks", "frozen_log_har_r6.json")
        buf = io.StringIO()
        # build_rows is stubbed so any capture that reaches it yields a
        # scorable row; the "{}" fixture files alone would build no row
        # and the test could not tell whether the filter ran.
        def fake_rows(caps, allc):
            return [{"ticker": "TST", "as_of": "2025-11-14",
                     "horizon": h, "real": 1.0, "naive_half": 5.0,
                     "mult": 1.0, "v2_sigma": 0.02, H.KEY: 0.03}
                    for c in caps for h in ("day", "week", "month")], []
        real_build = H.build_rows
        H.build_rows = fake_rows
        check("unnumbered capture is findable by find_captures",
              H.A.find_captures([d], 48) != [])
        with contextlib.redirect_stdout(buf):
            rc = H.main(["score", "--frozen", frozen, "--captures", d,
                         "--min-cell", "48", "--descriptive",
                         "--reps", "50", "--json", out])
        data = json.load(open(out))
        check("descriptive run exits 0", rc == 0)
        check("unnumbered capture dropped from scoring",
              all(data["results"][h]["n"] == 0 for h in ("day", "week", "month")))
        check("descriptive json carries no verdict",
              "verdict" not in data and data["descriptive"] is True)
        with contextlib.redirect_stdout(buf):
            H.main(["score", "--frozen", frozen, "--captures", d,
                    "--reps", "50", "--json", out])
        check("clean json carries a verdict",
              "verdict" in json.load(open(out)))
        H.build_rows = real_build


def test_1004d_build_rows_guards():
    import shutil
    import tempfile
    real = H.R.build_rows
    try:
        with tempfile.TemporaryDirectory() as d:
            def mk(name, ens_text):
                cap = os.path.join(d, name)
                os.makedirs(os.path.join(cap, "digest"))
                open(os.path.join(cap, "digest", "ensemble.json"), "w").write(ens_text)
                return cap
            row = {"ticker": "TST", "as_of": "2025-11-14", "horizon": "day", "real": 1.0,
                   "naive_half": 5.0, "mult": 1.0, "v2_sigma": 0.02, "sig": {"s60": 0.02}}
            # d-1 (a): rows exist but ensemble.json is a non-object: no abort, row kept with no HAR sigma and a reason
            cap_a = mk("a", "[{}]")
            H.R.build_rows = lambda caps, refs: ([dict(row, sig=dict(row["sig"]))], [])
            try:
                rows, gaps = H.build_rows([cap_a], [cap_a])
                err = None
            except Exception as e:
                rows, gaps, err = None, None, repr(e)
            check("1004d d-1: non-object ensemble.json with rows does not abort", err is None, str(err))
            check("1004d d-1: the row is kept with HAR sigma None and a 'log-HAR under' reason",
                  err is None and len(rows) == 1 and rows[0][H.KEY] is None
                  and any("log-HAR under" in g for g in gaps), str((rows, gaps)))
            # the guard must not fall back to "every bar": with 400 usable bars a look-ahead HAR would get a sigma
            import datetime
            ind = os.path.join(cap_a, "collected", "pandas-ta")
            os.makedirs(ind)
            with open(os.path.join(ind, "indicators.csv"), "w") as f:
                f.write("Date,Open,High,Low,Close\n")
                for i, b in enumerate(bars(400, wobble=0.6)):
                    f.write("%s,%s,%s,%s,%s\n" % ((datetime.date(2023, 1, 1) + datetime.timedelta(days=i)).isoformat(), *b))
            rows2, _ = H.build_rows([cap_a], [cap_a])
            check("1004d d-1: a non-object ensemble.json never falls back to all bars (HAR sigma stays None)", rows2[0][H.KEY] is None, str(rows2))
            cap_c = mk("withbase", json.dumps({"base_date": "2024-02-01"}))
            shutil.copytree(os.path.join(cap_a, "collected"), os.path.join(cap_c, "collected"))
            rows3, _ = H.build_rows([cap_c], [cap_c])
            check("1004d d-1 control: the same bars with a dict ensemble.json and a base_date do give a HAR sigma",
                  rows3[0][H.KEY] is not None and rows3[0][H.KEY] > 0, str(rows3))
            for txt in ("[{}]", "null", "7", "\"x\""):
                cap = mk("b" + str(abs(hash(txt))), txt)
                H.R.build_rows = lambda caps, refs: ([dict(row)], [])
                try:
                    H.build_rows([cap], [cap])
                    ok = True
                except Exception as e:
                    ok = False
                check("1004d d-1: ensemble.json %s does not abort" % txt, ok)
            # d-1 (b): a no-rows capture is skipped before ensemble.json is read, so even a missing/garbled file cannot abort
            cap_b = os.path.join(d, "c")
            os.makedirs(cap_b)
            reads = []
            real_load = H.bs.load_json
            H.bs.load_json = lambda p: reads.append(p) or real_load(p)
            H.R.build_rows = lambda caps, refs: ([], ["%s: rejected" % caps[0]])
            rows, gaps = H.build_rows([cap_b], [cap_b])
            H.bs.load_json = real_load
            check("1004d d-1: a no-rows capture is excluded with its reason and ensemble.json is not reloaded",
                  rows == [] and gaps == ["%s: rejected" % cap_b] and reads == [], str((rows, gaps, reads)))
            # a normal capture still gets its HAR sigma path (dict ensemble)
            cap_ok = mk("ok", "{}")
            H.R.build_rows = lambda caps, refs: ([dict(row)], [])
            rows, gaps = H.build_rows([cap_ok], [cap_ok])
            check("1004d d-1: a dict ensemble.json still reaches the HAR step", len(rows) == 1 and rows[0][H.KEY] is None
                  and any("log-HAR under" in g for g in gaps))
            # 1004e e-1: a dict ensemble without a usable base_date reads no bars (400 usable bars would
            # otherwise give a HAR fit on post-cutoff history) and says why
            for tag, ens_obj in (("no base_date", {}), ("null base_date", {"base_date": None}),
                                 ("unreadable base_date", {"base_date": "garbage"}),
                                 ("compact base_date", {"base_date": "20240201"}),
                                 ("empty base_date", {"base_date": ""})):
                cap_e = mk("e" + str(abs(hash(tag))), json.dumps(ens_obj))
                shutil.copytree(os.path.join(cap_a, "collected"), os.path.join(cap_e, "collected"))
                H.R.build_rows = lambda caps, refs: ([dict(row, sig=dict(row["sig"]))], [])
                rows_e, gaps_e = H.build_rows([cap_e], [cap_e])
                check("1004e e-1: %s: no HAR fit on unrestricted history, HAR sigma None" % tag,
                      len(rows_e) == 1 and rows_e[0][H.KEY] is None, str(rows_e))
                check("1004e e-1: %s: the exclusion names the capture and the missing base_date" % tag,
                      any(cap_e in g and "no usable base_date" in g for g in gaps_e), str(gaps_e))
            # 1004i: compact-date handling follows the canonical parser exactly. Some Python
            # versions accept this spelling and normalize it; others reject it. Either way, HAR
            # must use only the parser's cutoff, never the raw text or unrestricted history.
            compact = {"base_date": "20240201"}
            canonical_compact = H.R.cutoff_date(compact)
            cap_compact = mk("compact", json.dumps(compact))
            shutil.copytree(os.path.join(cap_a, "collected"), os.path.join(cap_compact, "collected"))
            H.R.build_rows = lambda caps, refs: ([dict(row, sig=dict(row["sig"]))], [])
            rows_compact, gaps_compact = H.build_rows([cap_compact], [cap_compact])
            if canonical_compact is None:
                check("1004i: rejected compact base_date reads no unrestricted history",
                      len(rows_compact) == 1 and rows_compact[0][H.KEY] is None
                      and any(cap_compact in g and "no usable base_date" in g for g in gaps_compact),
                      str((rows_compact, gaps_compact)))
            else:
                check("1004i: accepted compact base_date uses shared normalized cutoff",
                      len(rows_compact) == 1 and rows_compact[0][H.KEY] is not None
                      and rows_compact[0][H.KEY] > 0
                      and not any("no usable base_date" in g for g in gaps_compact),
                      str((rows_compact, gaps_compact)))
            cap_t = mk("withtime", json.dumps({"base_date": "2024-02-01T00:00:00"}))
            shutil.copytree(os.path.join(cap_a, "collected"), os.path.join(cap_t, "collected"))
            H.R.build_rows = lambda caps, refs: ([dict(row, sig=dict(row["sig"]))], [])
            rows_t, gaps_t = H.build_rows([cap_t], [cap_t])
            check("1004e e-1: a valid dated base_date (with a time suffix) keeps its HAR fit and has no base_date gap",
                  rows_t[0][H.KEY] is not None and not any("no usable base_date" in g for g in gaps_t), str((rows_t, gaps_t)))
    finally:
        H.R.build_rows = real


def test_1005m_m1_rejected_capture_not_enriched():
    """1005m m-1: a capture R.build_rows rejected (its ensemble.json is a list) is not
    reloaded; the valid sibling still gets its row."""
    saved = (H.R.build_rows, H.bs.load_json, H.R.read_ohlc)
    def fake_build(caps, refs):
        if caps[0].endswith("BAD"):
            return [], ["%s: scoring failed: x" % caps[0]]
        return [{"horizon": "day", "sig": {"s60": 0.01}}], []
    H.R.build_rows = fake_build
    H.bs.load_json = lambda path: [1] if "BAD" in path else {"base_date": "2025-08-15"}
    H.R.read_ohlc = lambda cap, base: bars(200, wobble=0.3)
    try:
        rows, gaps = H.build_rows(["/r/c/BAD", "/r/c/GOOD"], ["/r/c/BAD", "/r/c/GOOD"])
    finally:
        H.R.build_rows, H.bs.load_json, H.R.read_ohlc = saved
    check("1005m m-1: the valid capture keeps its row, the rejected one adds none", len(rows) == 1, str(rows))
    check("1005m m-1: the rejection is recorded once", sum("BAD" in g for g in gaps) == 1, str(gaps))


def test_1005n_n2_valid_base_date_cuts_the_read():
    """1005n n-2 (kept part): a valid base_date keeps the row and cuts the OHLC read at that date. The
    missing/empty base_date and list cases of the main test are NOT kept: 1004d/1004e decided them the other
    way (a dict ensemble without a usable base_date keeps the row with a None HAR sigma and reads no bars)."""
    saved = (H.R.build_rows, H.bs.load_json, H.R.read_ohlc)
    seen = []
    H.R.build_rows = lambda caps, refs: ([{"horizon": "day", "sig": {"s60": 0.01}}], [])
    H.R.read_ohlc = lambda cap, base: seen.append(base) or bars(200, wobble=0.3)
    try:
        H.bs.load_json = lambda path: {"base_date": "2025-08-15"}
        rows, gaps = H.build_rows(["/r/c/AAA"], ["/r/c/AAA"])
        check("1005n n-2: a valid base_date keeps the row and cuts the read", len(rows) == 1 and seen[-1] == "2025-08-15")
    finally:
        H.R.build_rows, H.bs.load_json, H.R.read_ohlc = saved


def main():
    test_1004d_build_rows_guards()
    for fn in (test_constants, test_rv, test_solve, test_forecast,
               test_score_rows, test_frozen_file, test_refusal,
               test_unnumbered_and_json,
               test_1005m_m1_rejected_capture_not_enriched,
               test_1005n_n2_valid_base_date_cuts_the_read):
        fn()
    print("test_log_har: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
