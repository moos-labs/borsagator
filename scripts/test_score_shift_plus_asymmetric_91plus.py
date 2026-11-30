#!/usr/bin/env python3
"""Tests for scripts/score_shift_plus_asymmetric_91plus.py (INS-IMPROVE-188). Stdlib only."""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score_shift_plus_asymmetric_91plus as M  # noqa: E402

N = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    N["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL", name, detail)


def main():
    hp = [{"above": True, "below": False}, {"above": False, "below": False},
          {"above": False, "below": True}, {"above": False, "below": False}]
    check("upper-edge coverage = 1 - share above (1 of 4 above)", abs(M.side_coverage(hp, "above") - 0.75) < 1e-12)
    check("lower-edge coverage = 1 - share below (1 of 4 below)", abs(M.side_coverage(hp, "below") - 0.75) < 1e-12)
    hp2 = [{"above": True, "below": False}, {"above": True, "below": False}, {"above": False, "below": False}]
    check("the two sides are independent", abs(M.side_coverage(hp2, "above") - 1 / 3) < 1e-12
          and M.side_coverage(hp2, "below") == 1.0)
    check("no rows gives None", M.side_coverage([], "above") is None)
    check("reuses the 187 constants", (M.SH.LAMBDA, M.SH.CAP, M.SH.LOOKBACK) == (0.25, 0.25, 20))
    check("refuses other reps", M.main(["--captures", "x", "--reps", "10"]) == 2)
    check("refuses other seed", M.main(["--captures", "x", "--seed", "1"]) == 2)
    check("refuses cell outside 91-102", M.main(["--captures", "x", "--max-cell", "103"]) == 2)
    check("refuses cell below 91", M.main(["--captures", "x", "--min-cell", "90"]) == 2)
    # 1005a-13: an accepted selection with no matching rows prints the report and writes JSON
    import contextlib
    import io
    import json
    import tempfile
    saved = (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
             M.SH.shifted_centres, M.HA.hybrid_pairs)
    M.HA.load_centres = lambda: {}
    M.SH.A.find_captures = lambda roots, lo, hi=None: []
    M.SH.AS.build = lambda caps: ([], [], {})
    M.SH.build_mom = lambda caps, no_base=None, rows=None: {}
    M.SH.shifted_centres = lambda *a, **k: ({}, None)
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], [])
    try:
        with tempfile.TemporaryDirectory() as d:
            jp = os.path.join(d, "o.json")
            buf = io.StringIO()
            err = None
            try:
                with contextlib.redirect_stdout(buf):
                    rc = M.main(["--captures", "x", "--json", jp])
            except Exception as e:
                rc, err = None, e
            check("1005a-13: an empty selection returns 0 without raising", rc == 0 and err is None, str(err))
            check("1005a-13: the report prints n/a for the empty horizon", "n/a" in buf.getvalue(), buf.getvalue()[-300:])
            check("1005a-13: the JSON is written", err is None and os.path.exists(jp) and "results" in json.load(open(jp)))
    finally:
        (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
         M.SH.shifted_centres, M.HA.hybrid_pairs) = saved
    # 1005i i-3/i-4/i-6: repairs are reported apart from exclusions; target keys that reach neither
    # pairs nor a dropped line are listed. Fixed synthetic gaps; the real 179-row target file.
    saved = (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
             M.SH.shifted_centres, M.HA.hybrid_pairs)
    M.HA.load_centres = lambda: {}
    M.SH.A.find_captures = lambda roots, lo, hi=None: []
    M.SH.AS.build = lambda caps: ([], [M.SH.AS.R.RebuildNote("x: realised window rebuilt (n)"), "y: no price file"], {})
    M.SH.build_mom = lambda caps, no_base=None, rows=None: {}
    M.SH.shifted_centres = lambda *a, **k: ({}, None)
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], ["excluded row z: missing or zero v2_sigma"])
    try:
        with tempfile.TemporaryDirectory() as d:
            jp = os.path.join(d, "o.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = M.main(["--captures", "x", "--json", jp])
            out, js = buf.getvalue(), json.load(open(jp))
            check("1005i i-3/4: the repair is not an exclusion (printed apart, counted apart)",
                  rc == 0 and "exclusions=2" in out and "repaired: x: realised window rebuilt (n)" in out
                  and "excluded: x: realised window rebuilt" not in out and "excluded: y: no price file" in out, out[:600])
            check("1005i i-4: the JSON carries repairs apart from excluded",
                  js["repairs"] == ["x: realised window rebuilt (n)"]
                  and "excluded: y: no price file" in js["excluded"] and not any("rebuilt" in e for e in js["excluded"]))
            check("1005x F1 (shift_plus_asymmetric): the output carries a STALE INPUT line and the JSON stale_centres",
                  "STALE INPUT: the q50 centres" in out and isinstance(js.get("stale_centres"), str) and "STALE" in js["stale_centres"], out[:300])
            _o_note = M.HA.HQ.centres_stale_note
            M.HA.HQ.centres_stale_note = lambda *a, **k: None
            try:
                buf2 = io.StringIO()
                jp2 = os.path.join(d, "o2.json")
                with contextlib.redirect_stdout(buf2):
                    M.main(["--captures", "x", "--json", jp2])
                js2 = json.load(open(jp2))
            finally:
                M.HA.HQ.centres_stale_note = _o_note
            check("1005x F1 (shift_plus_asymmetric): with current centres stale_centres is present as null and no STALE line prints",
                  "stale_centres" in js2 and js2["stale_centres"] is None and "STALE INPUT" not in buf2.getvalue(), str(js2.get("stale_centres")))
            nt = len({(r["ticker"], r["as_of"], r["horizon"]) for r in json.load(open(M.HA.ROWS_JSON))["rows"]})
            check("1005i i-6: every target key with no scored pair is printed and serialised (all %d, none scored)" % nt,
                  nt > 0 and out.count("not scored from the 179 set:") == nt and len(js["not_scored"]) == nt, str(len(js["not_scored"])))
    finally:
        (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
         M.SH.shifted_centres, M.HA.hybrid_pairs) = saved
    # 1005k k-4: the capture without a base_date leaves the scored rows and is listed once.
    saved = (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
             M.SH.shifted_centres, M.HA.hybrid_pairs)
    _rows = [{"cell": 91, "ticker": t, "as_of": "2025-08-15", "horizon": "day"} for t in ("AAA", "BBB")]
    _seen = []
    M.HA.load_centres = lambda: {}
    M.SH.A.find_captures = lambda roots, lo, hi=None: []
    M.SH.AS.build = lambda caps: (_rows, [], {})
    M.SH.build_mom = lambda caps, no_base=None, rows=None: (no_base.append(((91, "2025-08-15", "AAA"), "/r/cell91/2025-08-15/AAA")), {})[1]
    M.SH.shifted_centres = lambda *a, **k: ({}, None)
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: (_seen.append([r["ticker"] for r in rows]) or [], [])
    try:
        _b = io.StringIO()
        with contextlib.redirect_stdout(_b):
            M.main(["--captures", "x"])
    finally:
        (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.build_mom,
         M.SH.shifted_centres, M.HA.hybrid_pairs) = saved
    check("1005k k-4 (shift_plus_asymmetric): no row of the capture without base_date is scored", _seen == [["BBB"]], str(_seen))
    check("1005k k-4 (shift_plus_asymmetric): the capture is listed as one exclusion",
          "exclusions=1" in _b.getvalue() and "excluded: /r/cell91/2025-08-15/AAA: ensemble has no base_date" in _b.getvalue(), _b.getvalue()[:500])
    # 1004m: main passes the AS.build rows to build_mom, so a capture build_rows rejected is not read for OHLC.
    saved = (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.shifted_centres, M.HA.hybrid_pairs,
             M.SH.bs.load_json, M.SH.R.read_ohlc)
    _caps = ["/r/a-cell91/2025-08-15/AAA", "/r/b-cell92/2025-08-15/BBB"]
    _reads = []
    M.HA.load_centres = lambda: {}
    M.SH.A.find_captures = lambda roots, lo, hi=None: list(_caps)
    M.SH.AS.build = lambda caps: ([{"cell": 92, "as_of": "2025-08-15", "ticker": "BBB", "horizon": "day"}], [], {})
    M.SH.bs.load_json = lambda path: {"base_date": "2025-08-15"}
    M.SH.R.read_ohlc = lambda cap, base: (_reads.append(os.path.basename(cap)), [(10.0, 12.0, 8.0, 12.0)] * 20)[1]
    M.SH.shifted_centres = lambda *a, **k: ({}, None)
    M.HA.hybrid_pairs = lambda rows, want, c1, sig: ([], [])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            M.main(["--captures", "x"])
    finally:
        (M.HA.load_centres, M.SH.A.find_captures, M.SH.AS.build, M.SH.shifted_centres, M.HA.hybrid_pairs,
         M.SH.bs.load_json, M.SH.R.read_ohlc) = saved
    check("1004m: only the capture that produced a row is read for OHLC", _reads == ["BBB"], str(_reads))
    print("test_score_shift_plus_asymmetric_91plus: %d passed, %d failed" % (N["pass"], N["fail"]))
    return 1 if N["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
