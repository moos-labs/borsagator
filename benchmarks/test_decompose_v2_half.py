#!/usr/bin/env python3
import math, os, statistics, sys
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decompose_v2_half as D
P = F = 0
def check(n, c, d=""):
    global P, F
    if c: P += 1
    else: F += 1; print("FAIL:", n, d)
def row(lo, hi): return {"ticker": "T", "as_of": "2026-11-25", "range_low_pct": lo, "range_high_pct": hi}
def ens(**k):
    e = {"risk": {"level": "none"}, "horizons": {"day": {"expected_move_pct": 0.0}}}; e.update(k); return e
def test_991l_overflowing_json_integers():
    huge = 10 ** 400
    try:
        c, why = D.classify(row(-1.0, 1.0), ens(sigma_daily=huge))
    except Exception as exc:
        c, why = "RAISED", repr(exc)
    check("991l F1: oversized sigma is excluded without raising", c is None and "sigma" in (why or ""), str((c, why)))
    try:
        c, why = D.classify(row(-1.0, huge), ens(sigma_daily=0.02))
    except Exception as exc:
        c, why = "RAISED", repr(exc)
    check("991l F1: oversized band endpoint is excluded without raising", c is None and "band" in (why or ""), str((c, why)))
    e = ens(sigma_daily=0.02)
    e["horizons"]["day"]["expected_move_pct"] = huge
    try:
        c, why = D.classify(row(-1.0, 1.0), e)
    except Exception as exc:
        c, why = "RAISED", repr(exc)
    check("991l F1: oversized expected move is normalized to None", isinstance(c, dict) and c["expected_move_pct"] is None, str((c, why)))
    ordinary = D.classify(row(-2, 2), ens(sigma_daily=2))[0]
    check("991l F1: ordinary integer and float inputs still classify", ordinary is not None and ordinary["published_half"] == 2.0)


def test_991m_huge_endpoint_pair_does_not_escape():
    big = 2 ** 1023
    for lo, hi in ((-big, big), (big, big), (-big, -big + 1)):
        try:
            c, why = D.classify(row(lo, hi), ens(sigma_daily=0.02))
        except Exception as exc:
            c, why = "RAISED", repr(exc)
        check("991m F1: endpoints %d..%d classify without raising" % (lo.bit_length(), hi.bit_length()),
              c != "RAISED", str((c, why)))
    c, why = D.classify(row(-big, big), ens(sigma_daily=0.02))
    check("991m F1: +/-2**1023 endpoints are excluded with a reason", c is None and "non-finite" in (why or ""), str((c, why)))
    check("991m F1: ordinary pair still classifies", D.classify(row(-1, 3), ens(sigma_daily=0.02))[0] is not None)
    # the whole path: a ledger row with the two huge endpoints must not escape main()
    import json as _j, tempfile, io, contextlib
    with tempfile.TemporaryDirectory() as base:
        arch = os.path.join(base, "arch"); os.makedirs(os.path.join(arch, "ok"))
        _j.dump({"sigma_daily": 0.02}, open(os.path.join(arch, "ok", "ensemble.json"), "w"))
        lp = os.path.join(base, "l.json")
        _j.dump({"forecasts_detail": [{"ticker": "BIG", "as_of": "2026-11-25", "horizon": "day", "status": "matured",
                                       "sessions": 1, "sweep": "ok", "range_low_pct": -big, "range_high_pct": big}]}, open(lp, "w"))
        out = os.path.join(base, "o.json")
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = D.main(["--ledger", lp, "--archive", arch, "--json", out])
        except Exception as exc:
            rc = "RAISED " + repr(exc)
        check("991m F1: main() survives a ledger row with +/-2**1023 endpoints", not isinstance(rc, str), str(rc))


def test_991o_non_object_sweep_metadata():
    """991o F1: a risk, horizons, horizons.day or band_calibration that is not an object gives defaults, never AttributeError."""
    for bad in ("unknown", ["x"], 3, True):
        for nm, e in (("risk", ens(sigma_daily=0.02, risk=bad)),
                      ("horizons", ens(sigma_daily=0.02, horizons=bad)),
                      ("horizons.day", ens(sigma_daily=0.02, horizons={"day": bad})),
                      ("band_calibration", ens(sigma_daily=0.02, horizons={"day": {"band_calibration": bad}})),
                      ("risk.level", ens(sigma_daily=0.02, risk={"level": [bad]}))):
            try:
                c, why = D.classify(row(-1.0, 1.0), e)
            except Exception as x:
                check("991o F1: %s=%r classifies without raising" % (nm, bad), False, repr(x))
                continue
            check("991o F1: %s=%r keeps the row" % (nm, bad), c is not None, str(why))
            if nm in ("risk", "risk.level"):
                check("991o F1: %s=%r gives multiplier 1.0 and no level (as the replay loader)" % (nm, bad), c["mult"] == 1.0 and c["level"] is None, str(c))
            if nm == "band_calibration":
                check("991o F1: band_calibration=%r is absent" % (bad,), c["band_cal"] == "absent", str(c))
    c, _ = D.classify(row(-1.0, 1.0), ens(sigma_daily=0.02, risk={"level": "shock"}, horizons={"day": {"band_calibration": {"applied": True}}}))
    check("991o F1: well-formed metadata is unchanged", c["mult"] == D.ens_mod.RISK_MULT["shock"] and c["band_cal"] == "applied", str(c))


def test_991p_formula_tag_validated():
    """991p Minor 1: a formula that is not text is treated as absent (era none); summarise never sees an unhashable era."""
    for bad in (["v2-594"], {"a": 1}, 3, True, 1.5):
        c, why = D.classify(row(-1.0, 1.0), ens(sigma_daily=0.02, formula=bad))
        assert c is not None and c["era"] == "none", (bad, c, why)
        out = D.summarise([c])
        assert list(out) == ["none|sigma_daily|absent"], out
    c, _ = D.classify(row(-1.0, 1.0), ens(sigma_daily=0.02, formula="v2-594"))
    assert c["era"] == "v2-594", c
    check("991p Minor 1: non-text formula gives era none and summarises", True)


def test_991s_identity_and_ticker_match():
    """991s F1: a row missing ticker or as_of is excluded without raising and the rows after it still score.
    991s F2: a sweep whose ensemble declares another ticker is excluded before classify."""
    import json as _js, tempfile as _tf, io as _io, contextlib as _cl
    with _tf.TemporaryDirectory() as base:
        arch = os.path.join(base, "arch")
        for sw, body in (("ok", {"sigma_daily": 0.02}), ("other", {"sigma_daily": 0.02, "ticker": "BBB"})):
            os.makedirs(os.path.join(arch, sw))
            _js.dump(body, open(os.path.join(arch, sw, "ensemble.json"), "w"))
        good = {"ticker": "AAA", "as_of": "2026-11-25", "horizon": "day", "status": "matured",
                "sessions": 1, "sweep": "ok", "range_low_pct": -1.0, "range_high_pct": 1.0}
        no_tk = dict(good); del no_tk["ticker"]
        no_as = dict(good); del no_as["as_of"]
        wrong = dict(good, sweep="other")
        lp = os.path.join(base, "l.json")
        _js.dump({"forecasts_detail": [no_tk, no_as, wrong, good]}, open(lp, "w"))
        out = os.path.join(base, "o.json")
        buf = _io.StringIO()
        with _cl.redirect_stdout(buf):
            rc = D.main(["--ledger", lp, "--archive", arch, "--json", out])
        pj = _js.load(open(out))
    check("991s F1: a row missing ticker or as_of is excluded and the later row still scores",
          rc == 0 and [r["ticker"] for r in pj["rows"]] == ["AAA"] and len(pj["excluded"]) == 3,
          str((pj, buf.getvalue())))
    check("991s F1: every exclusion carries the validated (ticker, as_of) pair, None where unusable",
          all(len(e) == 3 for e in pj["excluded"]) and any(e[0] is None for e in pj["excluded"])
          and any(e[1] is None for e in pj["excluded"]), str(pj["excluded"]))
    check("991s F2: an ensemble declaring another ticker is excluded before classify",
          any(e[0] == "AAA" and "ensemble ticker" in e[2] and e[2].endswith("other") for e in pj["excluded"]),
          str(pj["excluded"]))


def test_991t_truncated_ensemble_json():
    """991t F1: an unparseable ensemble.json is excluded for its row and the later rows still score."""
    import json as _js, tempfile as _tf, io as _io, contextlib as _cl
    with _tf.TemporaryDirectory() as base:
        arch = os.path.join(base, "arch")
        os.makedirs(os.path.join(arch, "bad")); os.makedirs(os.path.join(arch, "ok"))
        open(os.path.join(arch, "bad", "ensemble.json"), "w").write('{"sigma_daily": 0.0')
        open(os.path.join(arch, "ok", "ensemble.json"), "w").write(_js.dumps({"sigma_daily": 0.02}))
        good = {"ticker": "AAA", "as_of": "2026-11-25", "horizon": "day", "status": "matured",
                "sessions": 1, "sweep": "ok", "range_low_pct": -1.0, "range_high_pct": 1.0}
        lp = os.path.join(base, "l.json")
        _js.dump({"forecasts_detail": [dict(good, ticker="BAD", sweep="bad"), good]}, open(lp, "w"))
        out = os.path.join(base, "o.json")
        buf = _io.StringIO()
        try:
            with _cl.redirect_stdout(buf):
                rc = D.main(["--ledger", lp, "--archive", arch, "--json", out])
            pj = _js.load(open(out))
        except Exception as exc:
            rc, pj = repr(exc), {"rows": [], "excluded": []}
    check("991t F1: a truncated ensemble.json is excluded with a reason and the later row scores",
          rc == 0 and [r["ticker"] for r in pj["rows"]] == ["AAA"]
          and [e[0] for e in pj["excluded"]] == ["BAD"] and "ensemble.json" in pj["excluded"][0][2], str((rc, pj)))


def test_991r_null_entry_and_container():
    import json, tempfile
    # 991u B13: TemporaryDirectory, not a leaked mkdtemp
    with tempfile.TemporaryDirectory() as d:
        lp = os.path.join(d, "l.json")
        json.dump({"forecasts_detail": [None, 5, ["x"]]}, open(lp, "w"))
        try:
            rc = D.main(["--ledger", lp, "--archive", d])
        except Exception as exc:
            rc = "RAISED " + repr(exc)
        check("991r F4: non-object ledger entries are skipped, no crash", rc == 0, str(rc))
        for bad in ({}, False):
            json.dump({"forecasts_detail": bad}, open(lp, "w"))
            try:
                D.main(["--ledger", lp, "--archive", d])
                check("991r F3: malformed forecasts_detail refused", False)
            except SystemExit as e:
                check("991r F3: malformed forecasts_detail refused", e.code not in (0, None), str(e.code))
def main():
    test_991s_identity_and_ticker_match()
    test_991t_truncated_ensemble_json()
    test_991r_null_entry_and_container()
    test_991p_formula_tag_validated()
    test_991o_non_object_sweep_metadata()
    test_991l_overflowing_json_integers()
    test_991m_huge_endpoint_pair_does_not_escape()
    K = D.K
    c, _ = D.classify(row(-2.0, 2.0), ens(sigma60_daily=0.02, sigma_daily=0.5, formula="v2-594"))
    check("recomputed uses sigma60 first", abs(c["recomputed_half"] - K * 0.02 * 100) < 1e-9, str(c))
    check("ratio published/recomputed", abs(c["ratio"] - 2.0 / (K * 2.0)) < 1e-9)
    c, _ = D.classify(row(-2.0, 2.0), ens(sigma_daily=0.02))
    check("falls back to sigma_daily, era none, band_cal absent", c["sigma_key"] == "sigma_daily" and c["era"] == "none" and c["band_cal"] == "absent")
    c, _ = D.classify(row(-1.0, 3.0), ens(sigma_daily=0.02, risk={"level": "shock"}))
    check("level multiplier applied", abs(c["recomputed_half"] - K * 0.02 * 1.5 * 100) < 1e-9 and c["mult"] == 1.5)
    check("centre from the asymmetric band", abs(c["centre"] - 1.0) < 1e-9 and abs(c["published_half"] - 2.0) < 1e-9)
    e = ens(sigma_daily=0.02); e["horizons"]["day"]["expected_move_pct"] = 1.0
    c, _ = D.classify(row(-1.0, 3.0), e)
    check("centre equals expected move flag", c["centre_is_expected_move"] is True)
    e["horizons"]["day"]["expected_move_pct"] = 1.5
    c, _ = D.classify(row(-1.0, 3.0), e)
    check("centre differs from expected move flag", c["centre_is_expected_move"] is False)
    e["horizons"]["day"]["band_calibration"] = {"applied": False}
    check("unapplied recorded", D.classify(row(-1, 3), e)[0]["band_cal"] == "unapplied")
    e["horizons"]["day"]["band_calibration"] = {"applied": True, "k": 1.2}
    check("applied recorded", D.classify(row(-1, 3), e)[0]["band_cal"] == "applied")
    c, why = D.classify(row(-1, 1), {"risk": {}})
    check("no sigma excluded with reason", c is None and "sigma" in why)
    rs = [D.classify(row(-2, 2), ens(sigma_daily=0.02))[0], D.classify(row(-3, 3), ens(sigma_daily=0.02))[0]]
    s = D.summarise(rs)["none|sigma_daily|absent"]
    check("summary min/median/max", s["rows"] == 2 and s["ratio_min"] < s["ratio_median"] < s["ratio_max"])
    nan = float("nan")
    c, why = D.classify(row(-1, 1), ens(sigma_daily=nan))
    check("991a: NaN sigma_daily excluded with a reason", c is None and "non-finite sigma" in why, str((c, why)))
    c, why = D.classify(row(-1, 1), ens(sigma60_daily=float("inf"), sigma_daily=0.02))
    check("991a: infinite sigma60 excluded (not silently replaced)", c is None and "non-finite" in why, str((c, why)))
    c, why = D.classify(row(-1, nan), ens(sigma_daily=0.02))
    check("991a: NaN band excluded", c is None and "non-finite published band" in why, str((c, why)))
    import json as _j
    r1 = D.classify(row(-2, 2), ens(sigma_daily=0.02, risk={"level": None}))[0]
    s = D.summarise([r1])["none|sigma_daily|absent"]
    check("991a: level None counted once, not zero", s["levels"] == {"None": 1}, str(s["levels"]))
    r2 = D.classify(row(-2, 2), ens(sigma_daily=0.02, risk={"level": "shock"}))[0]
    s = D.summarise([r1, r2])["none|sigma_daily|absent"]
    check("991a: string levels keep their counts beside None", s["levels"] == {"None": 1, "shock": 1}, str(s["levels"]))
    _j.dumps(D.summarise([r1]), allow_nan=False)
    # 991k F1: a boolean sigma is unusable, like the endpoint check
    for b in (True, False):
        c, why = D.classify(row(-1, 1), ens(sigma60_daily=b))
        check("991k F1: sigma60_daily %r is rejected on the unusable-sigma path" % (b,), c is None and ("sigma" in why), str((c, why)))
    c, why = D.classify(row(-1, 1), ens(sigma_daily=True))
    check("991k F1: sigma_daily True rejected, not treated as 1.0", c is None and "sigma" in why, str((c, why)))
    # 991k F5: ledger sweeps outside the archive are excluded
    import json as _j2, tempfile, io, contextlib
    with tempfile.TemporaryDirectory() as base:
        arch = os.path.join(base, "arch"); os.makedirs(os.path.join(arch, "ok")); os.makedirs(os.path.join(base, "esc"))
        for dd in (os.path.join(arch, "ok"), os.path.join(base, "esc")):
            _j2.dump({"sigma_daily": 0.02}, open(os.path.join(dd, "ensemble.json"), "w"))
        os.symlink(os.path.join(base, "esc"), os.path.join(arch, "lnk"))
        def lr(tk, sw):
            return {"ticker": tk, "as_of": "2026-11-25", "horizon": "day", "status": "matured", "sessions": 1, "sweep": sw,
                    "range_low_pct": -2.0, "range_high_pct": 2.0}
        bads = ["../esc", os.path.join(base, "esc"), ".", "lnk", 7]
        lp = os.path.join(base, "l.json")
        _j2.dump({"forecasts_detail": [lr("OK", "ok")] + [lr("B%d" % i, b) for i, b in enumerate(bads)]}, open(lp, "w"))
        out = os.path.join(base, "o.json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = D.main(["--ledger", lp, "--archive", arch, "--json", out])
        pj = _j2.load(open(out))
        check("991k F5: one in-archive row scored, every escaping sweep excluded with the reason",
              rc == 0 and len(pj["rows"]) == 1 and pj["rows"][0]["ticker"] == "OK" and len(pj["excluded"]) == len(bads)
              and all("not inside the archive" in e[2] for e in pj["excluded"]), buf.getvalue())

        # F3: a sweep ensemble.json that parses to a non-object (list, number, string, null) is excluded with the reason
        arch3 = os.path.join(base, "arch3"); os.makedirs(arch3)
        vals = {"lst": [1, 2], "num": 5, "txt": "x", "nul": None}
        for k, v in vals.items():
            os.makedirs(os.path.join(arch3, k)); _j2.dump(v, open(os.path.join(arch3, k, "ensemble.json"), "w"))
        os.makedirs(os.path.join(arch3, "good")); _j2.dump({"sigma_daily": 0.02}, open(os.path.join(arch3, "good", "ensemble.json"), "w"))
        lp3 = os.path.join(base, "l3.json"); out3 = os.path.join(base, "o3.json")
        _j2.dump({"forecasts_detail": [lr("G", "good")] + [lr("N" + k, k) for k in vals]}, open(lp3, "w"))
        buf3 = io.StringIO()
        with contextlib.redirect_stdout(buf3):
            rc3 = D.main(["--ledger", lp3, "--archive", arch3, "--json", out3])
        pj3 = _j2.load(open(out3))
        check("991 F3: a non-object sweep ensemble.json is excluded with 'sweep ensemble.json is not an object: <sweep>'; the good row is scored",
              rc3 == 0 and len(pj3["rows"]) == 1 and sorted(e[2] for e in pj3["excluded"]) == sorted("sweep ensemble.json is not an object: %s" % k for k in vals), buf3.getvalue())

    for bad in (nan, float("inf"), "x", True):
        e = ens(sigma_daily=0.02); e["horizons"]["day"]["expected_move_pct"] = bad
        c, _ = D.classify(row(-1.0, 3.0), e)
        check("991b: expected_move_pct %r becomes None, row kept, centre flag False" % (bad,), c is not None and c["expected_move_pct"] is None and c["centre_is_expected_move"] is False, str(c))
        _j.dumps(c, allow_nan=False)
    e = ens(sigma_daily=0.02); e["horizons"]["day"]["expected_move_pct"] = 1.0
    check("991b: a finite expected move is preserved", D.classify(row(-1.0, 3.0), e)[0]["expected_move_pct"] == 1.0)
    # 991c c-4: a derived ratio that overflows excludes the row with a reason; ordinary rows are unchanged
    c, why = D.classify(row(-1.0, 1.0), ens(sigma_daily=1e-320))
    check("991c c-4: sigma 1e-320 (finite, passes the sigma guard) with bounds [-1, 1] and level none is excluded", c is None and "non-finite derived" in (why or ""), str((c, why)))
    c, why = D.classify(row(-1e308, 1e308), ens(sigma_daily=0.02))
    check("991c c-4: a band whose width overflows is excluded too", c is None and "non-finite derived" in (why or ""), str((c, why)))
    c, why = D.classify(row(1e308, 1.5e308), ens(sigma_daily=0.02))
    check("991c c-4: a centre whose sum overflows is excluded (width stays finite)", c is None and "non-finite derived" in (why or ""), str((c, why)))
    c, why = D.classify(row(-1.0, 1.0), ens(sigma_daily=1e307))
    check("991c c-4: an overflowing recomputed half (ratio 0 would look finite) is excluded", c is None and "non-finite derived" in (why or ""), str((c, why)))
    c, why = D.classify(row(-1.0, 1.0), ens(sigma_daily=0.02))
    check("991c c-4: an ordinary row keeps its finite ratio", c is not None and abs(c["ratio"] - 1.0 / (D.K * 0.02 * 100.0)) < 1e-12 and _j.dumps(c, allow_nan=False))
    # 991d d-1: a non-positive sigma is excluded; a positive finite one is unchanged
    for nm, sg in (("negative", -0.02), ("negative sigma60 wins over a good sigma_daily", None)):
        e = ens(sigma_daily=0.02) if sg is None else ens(sigma_daily=sg)
        if sg is None:
            e["sigma60_daily"] = -0.02
        c, why = D.classify(row(-1.0, 1.0), e)
        check("991d d-1: %s sigma is excluded with a reason" % nm, c is None and "non-positive sigma" in (why or ""), str((c, why)))
    c, why = D.classify(row(-1.0, 1.0), ens(sigma_daily=0.02))
    check("991d d-1: a positive finite sigma gives a positive recomputed half", c is not None and c["recomputed_half"] > 0 and c["ratio"] > 0, str((c, why)))
    # 991d d-2: null, missing, text and bool endpoints are row exclusions, not exceptions
    bad = [("null low", {"ticker": "T", "as_of": "d", "range_low_pct": None, "range_high_pct": 1.0}),
           ("null high", {"ticker": "T", "as_of": "d", "range_low_pct": -1.0, "range_high_pct": None}),
           ("missing low", {"ticker": "T", "as_of": "d", "range_high_pct": 1.0}),
           ("missing high", {"ticker": "T", "as_of": "d", "range_low_pct": -1.0}),
           ("text", row("x", 1.0)), ("bool", row(True, 1.0))]
    for nm, r_ in bad:
        try:
            c, why = D.classify(r_, ens(sigma_daily=0.02))
        except Exception as x:
            c, why = "RAISED", repr(x)
        check("991d d-2: %s endpoint is excluded with a reason, no exception" % nm, c is None and "published band endpoint" in (why or ""), str((c, why)))
    c, why = D.classify(row(-1, 1), ens(sigma_daily=0.02))
    check("991d d-2: integer endpoints still classify", c is not None, str(why))
    # 991e (pin the chain, 994k j-1 pattern): zero and -0.0 are falsy, so they leave at the "no sigma" line
    # BEFORE the <= 0 line; only a nonzero non-positive sigma reaches "non-positive". Both sigma keys.
    for nm, e in (("0.0 sigma_daily", ens(sigma_daily=0.0)), ("-0.0 sigma_daily", ens(sigma_daily=-0.0)),
                  ("0 sigma60 and 0 sigma_daily", ens(sigma60_daily=0, sigma_daily=0)),
                  ("-0.0 sigma60 and 0.0 sigma_daily", ens(sigma60_daily=-0.0, sigma_daily=0.0))):
        c, why = D.classify(row(-1.0, 1.0), e)
        check("991e: %s leaves at the no-sigma line" % nm, c is None and why == "no sigma in sweep ensemble.json", str((c, why)))
    for nm, e in (("-0.01 sigma_daily", ens(sigma_daily=-0.01)), ("-1e-300 sigma_daily", ens(sigma_daily=-1e-300))):
        c, why = D.classify(row(-1.0, 1.0), e)
        check("991e: %s reaches the non-positive line, not the no-sigma line" % nm, c is None and why == "non-positive sigma in sweep ensemble.json", str((c, why)))
    # 991g g-1: the group median must not overflow, and the JSON must be strict
    import io, json as _js, contextlib, tempfile
    near = [D.classify(row(-1, 1), ens(sigma_daily=8e-311))[0] for _ in range(2)]
    check("991g g-1: setup, both near-max ratios are finite (the row guard passes them)",
          all(math.isfinite(r["ratio"]) and r["ratio"] > 1e308 for r in near), str([r["ratio"] for r in near]))
    check("991g g-1: statistics.median on this pair is infinite (the defect being pinned)",
          math.isinf(statistics.median([r["ratio"] for r in near])))
    sg = D.summarise(near)["none|sigma_daily|absent"]
    check("991g g-1: two near-max rows give a finite ratio_median equal to the ratio",
          math.isfinite(sg["ratio_median"]) and sg["ratio_median"] == near[0]["ratio"], str(sg))
    check("991g g-1: the summary serialises strictly (no Infinity or NaN)", bool(_js.dumps(D.summarise(near), allow_nan=False)))
    check("991g g-1: median unchanged for ordinary data: odd count middle value, even count mean of the middle pair",
          D._median([3.0, 1.0, 2.0]) == 2.0 and D._median([4.0, 1.0, 2.0, 3.0]) == 2.5 and D._median([5.0]) == 5.0
          and D._median([1.0, 2.0]) == 1.5 and D._median([-3.0, 3.0]) == 0.0)
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "sw"))
        _js.dump(ens(sigma_daily=8e-311), open(os.path.join(d, "sw", "ensemble.json"), "w"))
        _js.dump({"forecasts_detail": [dict(row(-1, 1), horizon="day", status="matured", sessions=1, sweep="sw", ticker="T%d" % i) for i in range(2)]},
                 open(os.path.join(d, "ledger.json"), "w"))
        out = os.path.join(d, "o.json")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = D.main(["--ledger", os.path.join(d, "ledger.json"), "--archive", d, "--json", out])
        def no_const(c):
            raise ValueError(c)
        txt = open(out).read()
        try:
            data = _js.loads(txt, parse_constant=no_const)
        except ValueError as e:
            data = None
        check("991g g-1: main writes strict JSON (Infinity/NaN literals absent) with a finite median",
              rc == 0 and data is not None and "Infinity" not in txt and "NaN" not in txt
              and math.isfinite(data["groups"]["none|sigma_daily|absent"]["ratio_median"]), txt[:300])
        # a non-finite value reaching the writer refuses the whole file instead of writing Infinity
        o2 = D.classify
        def bad(r, e, late=False):
            c, w = o2(r, e, late=late)
            c["ratio"] = float("inf")
            return c, w
        D.classify = bad
        out2 = os.path.join(d, "o2.json")
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                D.main(["--ledger", os.path.join(d, "ledger.json"), "--archive", d, "--json", out2])
            raised = False
        except (ValueError, OverflowError):
            raised = True
        finally:
            D.classify = o2
        check("991g g-1: an infinite value at the writer raises and no file is left behind", raised and not os.path.exists(out2))
    # 991c F1: an inverted band (hi < lo) is excluded before the half-width is computed; ordered bands stay valid
    c, why = D.classify(row(2.0, -2.0), ens(sigma_daily=0.02))
    check("991c F1: lo=2, hi=-2 is excluded with an inverted-band reason", c is None and "inverted" in (why or ""), str((c, why)))
    for lo_, hi_ in ((-1.0, 3.0), (1.0, 1.0), (-3.0, -1.0)):
        c, why = D.classify(row(lo_, hi_), ens(sigma_daily=0.02))
        check("991c F1: ordered band [%s, %s] stays valid" % (lo_, hi_), c is not None and c["published_half"] >= 0 and c["ratio"] >= 0, str((c, why)))
    inv = [D.classify(row(2.0, -2.0), ens(sigma_daily=0.02))[0], D.classify(row(-2.0, 2.0), ens(sigma_daily=0.02))[0]]
    check("991c F1: summarise never sees the inverted band (only the ordered row is counted)", len([x for x in inv if x]) == 1)
    # 991c F2: a row with no sweep is excluded before any ensemble path is built, even if <archive>/ensemble.json exists
    import json as _j3, tempfile as _tf, io as _io, contextlib as _cl
    with _tf.TemporaryDirectory() as t2:
        _j3.dump({"sigma_daily": 0.02}, open(os.path.join(t2, "ensemble.json"), "w"))
        os.makedirs(os.path.join(t2, "ok")); _j3.dump({"sigma_daily": 0.02}, open(os.path.join(t2, "ok", "ensemble.json"), "w"))
        def lr2(tk, sw): return {"ticker": tk, "as_of": "2026-11-25", "horizon": "day", "status": "matured", "sessions": 1, "sweep": sw, "range_low_pct": -2.0, "range_high_pct": 2.0}
        lp2 = os.path.join(t2, "l.json"); o2_ = os.path.join(t2, "o.json")
        _j3.dump({"forecasts_detail": [lr2("OK", "ok"), lr2("EMPTY", ""), lr2("NONE", None), lr2("MISSING", None)]}, open(lp2, "w"))
        with _cl.redirect_stdout(_io.StringIO()):
            rc2 = D.main(["--ledger", lp2, "--archive", t2, "--json", o2_])
        pj2 = _j3.load(open(o2_))
        check("991c F2: empty or missing sweep rows are excluded (not scored from <archive>/ensemble.json); the valid sweep is unchanged",
              rc2 == 0 and [r["ticker"] for r in pj2["rows"]] == ["OK"] and sorted(e[0] for e in pj2["excluded"]) == ["EMPTY", "MISSING", "NONE"]
              and all("no sweep" in e[2] for e in pj2["excluded"]), str(pj2["excluded"]))
    # 991c F4: a symlinked ensemble.json beneath an accepted sweep must not redirect the read outside the archive
    with _tf.TemporaryDirectory() as t3:
        arch4 = os.path.join(t3, "arch"); os.makedirs(os.path.join(arch4, "sw")); os.makedirs(os.path.join(t3, "outside"))
        _j3.dump({"sigma_daily": 0.02}, open(os.path.join(t3, "outside", "ensemble.json"), "w"))
        os.symlink(os.path.join(t3, "outside", "ensemble.json"), os.path.join(arch4, "sw", "ensemble.json"))
        os.makedirs(os.path.join(arch4, "good")); _j3.dump({"sigma_daily": 0.02}, open(os.path.join(arch4, "good", "ensemble.json"), "w"))
        lp4 = os.path.join(t3, "l.json"); o4 = os.path.join(t3, "o.json")
        _j3.dump({"forecasts_detail": [lr2("G", "good"), lr2("LNK", "sw")]}, open(lp4, "w"))
        with _cl.redirect_stdout(_io.StringIO()):
            rc4 = D.main(["--ledger", lp4, "--archive", arch4, "--json", o4])
        pj4 = _j3.load(open(o4))
        check("991c F4: a symlinked ensemble.json pointing outside the archive is excluded; the regular file is scored",
              rc4 == 0 and [r["ticker"] for r in pj4["rows"]] == ["G"] and [e[0] for e in pj4["excluded"]] == ["LNK"]
              and "not inside the archive" in pj4["excluded"][0][2], str(pj4))
    # 991u B4: a day row whose sessions is not 1 is excluded, as load_ledger_rows does
    import json as _j4, tempfile as _tf4, io as _io4, contextlib as _cl4
    with _tf4.TemporaryDirectory() as t4:
        os.makedirs(os.path.join(t4, "ok"))
        _j4.dump({"sigma_daily": 0.02}, open(os.path.join(t4, "ok", "ensemble.json"), "w"))
        def lr4(tk, **kw):
            r_ = {"ticker": tk, "as_of": "2026-11-25", "horizon": "day", "status": "matured", "sweep": "ok",
                  "range_low_pct": -2.0, "range_high_pct": 2.0}
            r_.update(kw); return r_
        lp4 = os.path.join(t4, "l.json"); o4_ = os.path.join(t4, "o.json")
        _j4.dump({"forecasts_detail": [lr4("ONE", sessions=1), lr4("THREE", sessions=3), lr4("MISS")]}, open(lp4, "w"))
        with _cl4.redirect_stdout(_io4.StringIO()):
            rc4 = D.main(["--ledger", lp4, "--archive", t4, "--json", o4_])
        pj4 = _j4.load(open(o4_))
        check("991u B4: only the sessions == 1 row is scored; missing and non-one sessions are excluded with the reason",
              rc4 == 0 and [r["ticker"] for r in pj4["rows"]] == ["ONE"]
              and sorted(e[0] for e in pj4["excluded"]) == ["MISS", "THREE"]
              and all("not 1" in e[2] for e in pj4["excluded"]), str(pj4))
    # 991u B5: a present zero sigma60_daily no longer falls back to sigma_daily
    c, why = D.classify(row(-1.0, 1.0), ens(sigma60_daily=0.0, sigma_daily=0.02))
    check("991u B5: a present zero sigma60_daily excludes the row, no sigma_daily fallback",
          c is None and "sigma" in (why or ""), str((c, why)))
    c, why = D.classify(row(-1.0, 1.0), ens(sigma60_daily=None, sigma_daily=0.02))
    check("991u B5: a null sigma60_daily still falls back to sigma_daily",
          c is not None and c["sigma_key"] == "sigma_daily", str((c, why)))
    # 991u B6: a late-cutoff sweep takes the neutral level (multiplier 1.0), as load_ledger_rows does
    c, _ = D.classify(row(-1.0, 3.0), ens(sigma_daily=0.02, risk={"level": "shock"}), late=True)
    check("991u B6: a late-cutoff row takes the neutral multiplier and records the flag",
          c["mult"] == 1.0 and c["late_cutoff"] is True, str(c))
    c, _ = D.classify(row(-1.0, 3.0), ens(sigma_daily=0.02, risk={"level": "shock"}))
    check("991u B6: an on-time row keeps the sweep level and carries no flag",
          c["mult"] == 1.5 and "late_cutoff" not in c, str(c))
    with _tf4.TemporaryDirectory() as t5:
        os.makedirs(os.path.join(t5, "late")); os.makedirs(os.path.join(t5, "ontime"))
        _j4.dump({"sigma_daily": 0.02, "base_date": "2026-11-26", "risk": {"level": "shock"}},
                 open(os.path.join(t5, "late", "ensemble.json"), "w"))
        _j4.dump({"sigma_daily": 0.02, "base_date": "2026-11-25", "risk": {"level": "shock"}},
                 open(os.path.join(t5, "ontime", "ensemble.json"), "w"))
        lp5 = os.path.join(t5, "l.json"); o5 = os.path.join(t5, "o.json")
        _j4.dump({"forecasts_detail": [lr4("LATE", sessions=1, sweep="late"), lr4("ONTIME", sessions=1, sweep="ontime")]}, open(lp5, "w"))
        with _cl4.redirect_stdout(_io4.StringIO()):
            rc5 = D.main(["--ledger", lp5, "--archive", t5, "--json", o5])
        pj5 = _j4.load(open(o5))
        got = {r["ticker"]: r["mult"] for r in pj5["rows"]}
        check("991u B6: main applies the late-cutoff rule from the sweep's base_date",
              rc5 == 0 and got == {"LATE": 1.0, "ONTIME": 1.5}
              and any(r.get("late_cutoff") is True for r in pj5["rows"] if r["ticker"] == "LATE"), str(pj5))
    # 991u B10: a missing --archive is refused before the ledger is read
    try:
        D.main(["--ledger", "missing-ledger.json", "--archive", "missing-archive-dir"])
        refused = False
    except SystemExit as e:
        refused = e.code not in (0, None)
    check("991u B10: a missing --archive is refused up front", refused)
    print("test_decompose_v2_half: %d passed, %d failed" % (P, F)); return 1 if F else 0
if __name__ == "__main__": sys.exit(main())
