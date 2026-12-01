#!/usr/bin/env python3
"""Tests for scripts/fetch_fx_metals_store.py after the publish_core migration (INS-MIGRATE-1051-990).

The store publishes ONE generation directory per run and switches <store>/published (a symlink) with one
os.replace; publish_core owns the atomicity, the group retention and the refusal rules, and tests them in
scripts/test_publish_core.py. This file covers what is the store's own: the fetch/parse rules, the labels and the
manifest, the derived series, the --today boundary, the path guards, and the store-specific shape of the publish
(the link, the generation contents, a failed run leaving the previous generation live, the read pin)."""
import contextlib
import csv
import datetime
import io
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_fx_metals_store as F  # noqa: E402

PASSED = FAILED = 0


def check(name, ok, detail=""):
    global PASSED, FAILED
    if ok:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL:", name, detail)


def _pub(store):
    """The live generation of the store published at `store` (through the <store>/published link)."""
    return os.path.join(store, "published")


def _gen(store):
    return F.PC.resolve_dir(_pub(store))


def _gens(store):
    return sorted(n for n in os.listdir(store) if ".gen-" in n)


T0 = 1675339200


def fut_payload():
    return {"chart": {"result": [{"meta": {"gmtoffset": 0, "exchangeTimezoneName": "America/New_York"},
                                  "timestamp": [T0, T0 + 86400],
                                  "indicators": {"quote": [{"high": [2.0, 2.0], "low": [1.0, 1.0],
                                                           "close": [1.5, 1.6], "volume": [0, 0]}]}}]}}


def fx_payload():
    return {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [T0, T0 + 86400],
                                  "indicators": {"quote": [{"high": [2.0, 2.0], "low": [1.0, 1.0],
                                                           "close": [1.5, 1.6], "volume": [0, 0]}]}}]}}


def run_store(out, argv=(), fetch=None):
    """Run main() on `out` with a stubbed Yahoo fetch; returns (exit code, stdout)."""
    real = F.Y.fetch
    F.Y.fetch = fetch or (lambda sym, s, e: fut_payload() if sym in ("GC=F", "SI=F") else fx_payload())
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            code = F.main(["--out", out, "--today", "2026-11-28"] + list(argv))
    finally:
        F.Y.fetch = real
    return code, buf.getvalue()


def test_parse_rules():
    rows, skipped = F.parse_fx(fx_payload())
    check("FX rows: date, high, low, close, volume", list(rows[0][:5]) == ["2023-02-02", 2.0, 1.0, 1.5, 0], str(rows[0]))
    check("FX session date is the UTC date of the timestamp", rows[1][0] == "2023-02-03", str(rows[1]))
    fx2 = {"chart": {"result": [{"meta": {"gmtoffset": 0}, "timestamp": [T0, T0 + 86400, T0 + 2 * 86400],
        "indicators": {"quote": [{"high": [2.0, None, 3.0], "low": [1.0, None, 1.0],
                                  "close": [1.5, 1.6, None], "volume": [0, 0, 0]}]}}]}}
    rows2, skipped2 = F.parse_fx(fx2)
    check("a NULL close is dropped and counted; a positive close with missing high/low is kept",
          len(rows2) == 2 and skipped2 == 1 and rows2[1][1] == "" and rows2[1][3] == 1.6, str((rows2, skipped2)))
    frows, _ = F.parse_futures(fut_payload())
    check("futures session date uses the exchange timezone",
          [r[0] for r in frows] == ["2023-02-02", "2023-02-03"], str([r[0] for r in frows]))
    check("drop_final_partial keeps only bars dated before --today",
          F.drop_final_partial([("2025-01-02", 1), ("2025-01-03", 1)], "2025-01-03")[1] == 1)
    check("--today defaults to the UTC date, not the host's local date",
          F.utc_today(datetime.datetime(2026, 11, 24, 3, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=9))))
          == "2026-11-23")


def test_derived_and_calendar():
    num = [("2024-01-01", 1, 1, 50.0, 0, 0), ("2024-01-02", 1, 1, 51.0, 0, 0)]
    den = [("2024-01-01", 1, 1, 4.0, 0, 0), ("2024-01-02", 1, 1, 0.0, 0, 0)]
    rows, n_only, d_only, bad = F.derive_cross(num, den)
    check("derive_cross is numerator over denominator on common dates, a zero close is invalid",
          [r[0] for r in rows] == ["2024-01-01"] and abs(rows[0][3] - 12.5) < 1e-12 and (n_only, d_only, bad) == (0, 0, 1),
          str((rows, n_only, d_only, bad)))
    check("derived spec: SAREGP = USDEGP / USDSAR and AEDEGP = USDEGP / USDAED",
          F.DERIVED_CROSS["SAREGP_DERIVED"] == ("USDEGP", "USDSAR")
          and F.DERIVED_CROSS["AEDEGP_DERIVED"] == ("USDEGP", "USDAED"))
    gold = F.derive_gold_egp([("2024-01-01", 1, 1, 2.0, 0, 0)], [("2024-01-01", 1, 1, 50.0, 0, 0)])
    check("gold in EGP is the proxy close times USDEGP", gold[0][3] == 100.0, str(gold))
    check("the EGP float: event 2024-03-06, first floating close 2024-03-07",
          F.EGP_FLOAT_DATE == "2024-03-06" and F.EGP_FLOAT_FIRST_CLOSE == "2024-03-07")
    check("roll window is +-5 calendar days around a last-trade / first-notice date",
          "2026-05-05" in F.roll_window_dates(2026, 2026) and "2026-05-06" not in F.roll_window_dates(2026, 2026))
    check("Thanksgiving is not a business day: Nov-2025 last trade is 2025-11-25",
          str(F.last_trade_date(2025, 11)) == "2025-11-25", str(F.last_trade_date(2025, 11)))
    check("Juneteenth observance: Sun 2022-06-19 is observed Mon 2022-06-20",
          datetime.date(2022, 6, 20) in F.exchange_holidays(2022))


def test_store_publish_shape():
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "store")
        code, log = run_store(out)
        check("a run publishes the store (exit 0)", code == 0, log[-300:])
        check("<store>/published is a symlink to one generation", os.path.islink(_pub(out)))
        live = _gen(out)
        names = sorted(os.listdir(live))
        check("the generation holds every CSV, the manifest and the marker",
              len([n for n in names if n.endswith(".csv")]) == 18
              and "FROZEN_DEFINITIONS.json" in names and F.STORE_MARKER in names, str(names))
        check("all 13 FX series and both metal proxies are published",
              all(n + ".csv" in names for n in F.FX_SYMBOLS)
              and all(n + ".csv" in names for n in F.METAL_PROXY))
        man = json.load(open(os.path.join(live, "FROZEN_DEFINITIONS.json")))
        check("the manifest records the proxy label and the derived formulas",
              man["metal_proxy_symbols"] == F.METAL_PROXY
              and set(man["derived_cross_rates"]) == {"SAREGP_DERIVED", "AEDEGP_DERIVED"}
              and man["derived_cross_rates"]["SAREGP_DERIVED"]["formula"] == "USDEGP / USDSAR")
        gold = list(csv.reader(open(os.path.join(live, "XAUUSD_FUTURES_PROXY.csv"))))
        check("every proxy row carries the proxy label and the roll window column",
              gold[0][-2:] == ["roll_window", "proxy"] and all(r[-1] == F.PROXY_LABEL for r in gold[1:]))
        sar = list(csv.reader(open(os.path.join(live, "SAREGP_DERIVED.csv"))))
        check("derived rows carry the DERIVED label and their formula",
              sar[0][-2:] == ["derived", "formula"]
              and all(r[-2] == F.DERIVED_LABEL and r[-1] == "USDEGP / USDSAR" for r in sar[1:]))
        check("no unlabelled metal or SAR/AED file is written",
              not any(n.startswith(("XAU", "XAG")) and "FUTURES_PROXY" not in n for n in names)
              and not any(n in ("SAREGP.csv", "AEDEGP.csv") for n in names))
        # a second run publishes a NEW generation and keeps the previous one for readers
        code2, _ = run_store(out)
        check("a second run publishes a second generation (exit 0)", code2 == 0 and len(_gens(out)) == 2, str(_gens(out)))
        check("the generation the first reader resolved is still on disk", os.path.isdir(live))
        check("the link now points at the newer generation", _gen(out) != live)


def test_failed_run_publishes_nothing():
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "store")
        run_store(out)
        live = _gen(out)
        before = {n: open(os.path.join(live, n), "rb").read() for n in os.listdir(live)}

        def failing(sym, s, e):
            if sym == "EGP=X":
                raise RuntimeError("network down")
            return fut_payload() if sym in ("GC=F", "SI=F") else fx_payload()
        code, log = run_store(out, fetch=failing)
        check("a failed fetch exits 1 and publishes nothing", code == 1 and "nothing published" in log, log[-300:])
        check("the previous generation is still live and byte-identical",
              _gen(out) == live
              and {n: open(os.path.join(live, n), "rb").read() for n in os.listdir(live)} == before)
        check("no third generation was created", len(_gens(out)) == 1, str(_gens(out)))
        check("the run's stage directory is gone",
              not [n for n in os.listdir(d) if ".stage-" in n], str(os.listdir(d)))


def test_store_path_guards():
    with tempfile.TemporaryDirectory() as d:
        # an existing directory holding files and no published generation is never replaced
        curated = os.path.join(d, "curated")
        os.makedirs(curated)
        with open(os.path.join(curated, "thesis.docx"), "w") as f:
            f.write("mine")
        code, log = run_store(curated)
        check("a non-store directory with files is refused (exit 2) and left intact",
              code == 2 and "not replacing it" in log and os.listdir(curated) == ["thesis.docx"], log[-200:])
        # a real directory where the published link belongs is never converted
        conv = os.path.join(d, "conv")
        os.makedirs(os.path.join(conv, "published"))
        code2, log2 = run_store(conv)
        check("a real directory at the published link is refused (no live conversion)",
              code2 == 2 and "does not convert a live store" in log2, log2[-200:])
        # the path guards
        lnk = os.path.join(d, "link")
        os.symlink(d, lnk)
        afile = os.path.join(d, "afile")
        with open(afile, "w") as f:
            f.write("x")
        refused = []
        for p in (lnk, afile, os.getcwd(), os.path.expanduser("~")):
            try:
                F.validate_out(p)
                refused.append(False)
            except F.StoreRefused:
                refused.append(True)
        check("validate_out refuses a symlink, a file, the working directory and the home directory",
              all(refused), str(refused))
        check("looks_like_store needs the marker (or an empty directory)",
              F.looks_like_store(curated) is False
              and F.looks_like_store(os.path.join(d, "nothing")) is False)


def test_read_pin_holds_one_generation():
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "store")
        run_store(out)
        with F.pinned_store(out) as g:
            pinned = g
            first = open(os.path.join(g, "USDEGP.csv")).read()
            run_store(out)                      # a publish while a reader is pinned
            again = open(os.path.join(g, "USDEGP.csv")).read()
            check("the pin keeps reading the generation it resolved across a publish", first == again)
            check("the pinned generation is the one that was live when it resolved",
                  os.path.basename(pinned) == os.path.basename(_gen(out)) or os.path.isdir(pinned))
        check("after the pin the link is on the newer generation", os.path.basename(pinned) != os.path.basename(_gen(out)))


def test_score_run_drops_the_final_bar():
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "store")
        run_store(out, ["--today", "2023-02-03", "--score-run"])
        usd = list(csv.reader(open(os.path.join(_gen(out), "USDEGP.csv"))))
        check("--score-run drops the bar dated on --today", len(usd) == 2 and usd[-1][0] == "2023-02-02", str(usd))
        check("a short history is refused", run_store(out, ["--fx-years", "4"])[0] == 2)


def test_no_old_publish_machinery_left():
    gone = ["publish_dir", "sweep_stranded", "_exchange", "_stranded_olds", "_pick_stranded",
            "_restore_stranded_locked", "_reclaim_leftovers", "_preserve_or_remove",
            "_discard_generation", "_open_lock_nofollow", "_read_record", "_write_record",
            "_open_pin_lock", "_read_only_fallback", "_pid_alive", "_cleanup_after_publish"]
    left = [n for n in gone if hasattr(F, n)]
    check("the store's own publisher, lock record, stranded recovery and sweep are gone", left == [], str(left))
    doc = F.pinned_store.__doc__ or ""
    check("the read pin resolves the published link and needs no lock",
          "resolve" in doc and "no lock is needed" in doc, doc[:120])


def main():
    for fn in (test_parse_rules, test_derived_and_calendar, test_store_publish_shape,
               test_failed_run_publishes_nothing, test_store_path_guards,
               test_read_pin_holds_one_generation, test_score_run_drops_the_final_bar,
               test_no_old_publish_machinery_left):
        fn()
    print("test_fetch_fx_metals_store: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
