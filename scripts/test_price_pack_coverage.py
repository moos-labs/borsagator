#!/usr/bin/env python3
import os
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import price_pack_coverage as P  # noqa: E402

PASS = FAIL = 0


def check(name, ok):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL", name)


def rows(dates, vol="5"):
    return [{"date": d, "high": "2", "low": "1", "close": "1.5",
             "volume": vol if d != "2025-08-14" else "0", "adjclose": "1.5"}
            for d in dates]


def test_window():
    import datetime as dt
    d0 = dt.date(2025, 8, 1)
    ds = [(d0 + dt.timedelta(days=i)).isoformat() for i in range(60)
          if (d0 + dt.timedelta(days=i)).weekday() not in (4, 5)]
    s = P.window_stats(rows(ds), "2025-08-15")
    check("no bar on a Friday cutoff", s["bar_on_cutoff"] is False)
    check("last bar on or before is Thursday", s["last_on_or_before"] == "2025-08-14")
    check("sessions on or before", s["sessions_on_or_before"] == 10)
    check("sessions after", s["sessions_after"] == len(ds) - 10)
    check("21st bar after", s["bar_21_after"] == ds[10 + 20])
    check("zero-volume bar counted once", s["window_zero_volume"] == 1)
    check("max gap is the weekend", s["max_gap_days"] == 3)
    check("short store gives no 21st bar", P.window_stats(rows(ds[:12]), "2025-08-15")["bar_21_after"] is None)
    check("bar on cutoff when present", P.window_stats(rows(["2025-08-14", "2025-08-15"]), "2025-08-15")["bar_on_cutoff"] is True)

    s2 = P.window_stats(rows(["2025-08-14", "2025-08-15", "2025-08-17"]), "2025-08-15")
    check("a bar on the cutoff counts as on or before", s2["sessions_on_or_before"] == 2 and s2["last_on_or_before"] == "2025-08-15")
    edge = rows(["2025-04-17", "2025-04-16", "2025-09-29", "2025-09-30"])
    s3 = P.window_stats(sorted(edge, key=lambda r: r["date"]), "2025-08-15")
    check("window is exactly cutoff-120d to cutoff+45d inclusive", s3["window_bars"] == 2)


def test_report_missing_file():
    with tempfile.TemporaryDirectory() as d:
        t = P.report(d)
    check("missing files are listed", t.count("file missing") == 6)


def main():
    test_window()
    test_report_missing_file()
    print("test_price_pack_coverage: %d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
