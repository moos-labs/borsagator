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


def test_1006i_i2_non_object_ensemble():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        def mk(name, text):
            cap = os.path.join(d, name)
            os.makedirs(os.path.join(cap, "digest"))
            open(os.path.join(cap, "digest", "ensemble.json"), "w").write(text)
            return cap
        bad = mk("BAD", "[1]")
        good = mk("GOOD", json.dumps({"base_date": "2025-11-14"}))
        o_rows, o_ohlc = H.R.build_rows, H.R.read_ohlc
        def fake_rows(caps, ref):
            return [{"ticker": os.path.basename(c), "as_of": "2025-11-14", "horizon": "day",
                     "real": 1.0, "naive_half": 5.0, "mult": 1.0, "v2_sigma": 0.02,
                     "sig": {"s60": 0.02}} for c in caps], []
        H.R.build_rows = fake_rows
        H.R.read_ohlc = lambda cap, base: bars(300, wobble=0.5)
        try:
            try:
                rows, gaps = H.build_rows([bad, good], [bad, good])
                raised = None
            except Exception as e:
                rows, gaps, raised = [], [], e
        finally:
            H.R.build_rows, H.R.read_ohlc = o_rows, o_ohlc
    check("i-2: a non-object ensemble does not raise out of the report", raised is None, repr(raised))
    check("i-2: the valid capture is still enriched and kept", [r["ticker"] for r in rows] == ["GOOD"] and rows[0][H.KEY] is not None, str(rows))
    check("i-2: the bad capture keeps an exclusion notice naming it",
          any(bad in g and "not an object" in g for g in gaps) and not any(good in g and "not an object" in g for g in gaps), str(gaps))


def test_1006q_invalid_base_date_excluded():
    old_build, old_read = H.R.build_rows, H.R.read_ohlc
    H.R.build_rows = lambda caps, refs: ([{"horizon":"day", "sig":{"s60":1.0}}], [])
    H.R.read_ohlc = lambda cap, base: (_ for _ in ()).throw(AssertionError("must reject before read"))
    try:
        rows, gaps = H.build_rows(["/capture"], ["/capture"])
    finally:
        H.R.build_rows, H.R.read_ohlc = old_build, old_read
    check("1006q F1: invalid base date excludes log-HAR enrichment", rows == [] and any("base_date" in g for g in gaps), str((rows, gaps)))
    old_build, old_read = H.R.build_rows, H.R.read_ohlc
    H.R.build_rows = lambda caps, refs: ([{"horizon":"day", "sig":{"s60":1.0}}], [])
    seen = []
    H.R.read_ohlc = lambda cap, base: seen.append(base) or bars(130)
    old_load = H.bs.load_json
    H.bs.load_json = lambda path: {"base_date": " 2025-08-15 "}
    try:
        H.build_rows(["/capture"], ["/capture"])
    finally:
        H.R.build_rows, H.R.read_ohlc, H.bs.load_json = old_build, old_read, old_load
    check("1006q F1: valid padded base date is canonicalized before OHLC load", seen == ["2025-08-15"], str(seen))


def main():
    for fn in (test_constants, test_rv, test_solve, test_forecast,
               test_score_rows, test_frozen_file, test_refusal,
               test_unnumbered_and_json, test_1006i_i2_non_object_ensemble, test_1006q_invalid_base_date_excluded):
        fn()
    print("test_log_har: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
