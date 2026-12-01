#!/usr/bin/env python3
"""Tests for scripts/disclosure_counts.py and its ledger.py hook.
Standalone, stdlib only, fixture-backed (shape of the Mubasher harvest
JSONL: ann2/<TICKER>.jsonl, no ticker field).
"""
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import disclosure_counts as DC  # noqa: E402

CHECKS = {"pass": 0, "fail": 0}
_TMPS = []


def _tmp():
    """1006r 4735943582: every fixture directory is a TemporaryDirectory, cleaned up at the end of main()."""
    t = tempfile.TemporaryDirectory()
    _TMPS.append(t)
    return t.name


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


def rec(i, date, head="x (POUL.CA) Reports"):
    return {"id": str(i), "headline": head, "date": date, "text": "...",
            "attachments": []}


def test_parse_and_session_rule():
    t = DC.parse_stamp("12-Nov-2026 08:44")
    check("parse", t is not None and (t.year, t.month, t.day, t.hour,
                                      t.minute) == (2026, 11, 12, 8, 44))
    check("bad stamp is None", DC.parse_stamp("nonsense") is None
          and DC.parse_stamp(None) is None)
    # 2026-11-12 is a Thursday (trading day), 11-13 Friday, 11-15 Sunday
    check("before close, trading day: same day",
          DC.session_date("12-Nov-2026 08:44") == "2026-11-12")
    check("14:29 Thursday: same day",
          DC.session_date("12-Nov-2026 14:29") == "2026-11-12")
    check("exactly 14:30: next trading day (>= rule)",
          DC.session_date("12-Nov-2026 14:30") == "2026-11-15")
    check("ETEL boundary item, Monday 14:30: Tuesday",
          DC.session_date("06-Apr-2026 14:30") == "2026-04-07")
    check("14:31 Thursday: next trading day is Sunday",
          DC.session_date("12-Nov-2026 14:31") == "2026-11-15")
    check("Friday morning: Sunday",
          DC.session_date("13-Nov-2026 09:00") == "2026-11-15")
    check("Sunday after close: Monday",
          DC.session_date("15-Nov-2026 15:10") == "2026-11-16")
    check("unparseable: None", DC.session_date("") is None)


def test_load_and_dedup():
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "POUL.jsonl"), "w") as f:
            for r in (rec(1, "12-Nov-2026 08:44"),
                      rec(2, "12-Nov-2026 10:00"),
                      rec(2, "12-Nov-2026 10:00"),       # duplicate id
                      rec(3, "12-Nov-2026 15:00"),       # next session
                      rec(4, "bad date")):
                f.write(json.dumps(r) + "\n")
            f.write("not json\n")
        open(os.path.join(d, "EMPT.jsonl"), "w").write("")
        open(os.path.join(d, "readme.txt"), "w").write("x")
        c = DC.load_counts(d)
        check("file name maps to .CA ticker", "POUL.CA" in c)
        check("duplicate id counted once, bad lines skipped",
              c["POUL.CA"] == {"2026-11-12": 2, "2026-11-15": 1}, c)
        check("empty file is measured with no items", c["EMPT.CA"] == {})
        check("non-jsonl ignored", len(c) == 2)
        check("986i: no state file -> no stored start", c["POUL.CA"].start is None)
        os.makedirs(os.path.join(d, "_state"))
        json.dump({"since": "2025-01-01"}, open(os.path.join(d, "_state", "POUL.json"), "w"))
        open(os.path.join(d, "_state", "EMPT.json"), "w").write("not json")
        c = DC.load_counts(d)
        check("986i: the stored --since is carried as the ticker's start", c["POUL.CA"].start == "2025-01-01")
        check("986i: an unreadable state gives no start", c["EMPT.CA"].start is None)
        check("unset dir adds nothing", DC.load_counts(None) == {}
              and DC.load_counts("/nonexistent") == {})


def test_annotate_rows_additive():
    counts = {"POUL.CA": {"2026-11-12": 2}, "EMPT.CA": {}}
    rows = [{"ticker": "POUL.CA", "as_of": "2026-11-12", "horizon": "day"},
            {"ticker": "POUL.CA", "as_of": "2026-11-15", "horizon": "day"},
            {"ticker": "EMPT.CA", "as_of": "2026-11-12", "horizon": "day"},
            {"ticker": "NVDA", "as_of": "2026-11-12", "horizon": "day"}]
    before = [dict(r) for r in rows]
    n = DC.annotate_rows(rows, counts)
    check("three rows have a harvest file", n == 3, n)
    check("session with items", rows[0]["news_count"] == 2
          and rows[0]["has_disclosure"] is True)
    check("session without items is zero, not missing",
          rows[1]["news_count"] == 0 and rows[1]["has_disclosure"] is False)
    check("ticker with an empty file is measured zero",
          rows[2]["news_count"] == 0)
    check("ticker without a file carries no key",
          "news_count" not in rows[3] and "has_disclosure" not in rows[3])
    check("existing keys unchanged", all(
        {k: v for k, v in r.items() if k not in ("news_count",
                                                  "has_disclosure")} == b
        for r, b in zip(rows, before)))
    rows2 = [dict(r) for r in before]
    check("empty counts adds nothing",
          DC.annotate_rows(rows2, {}) == 0 and rows2 == before)


def test_ledger_hook_is_env_gated():
    src = open(os.path.join(HERE, "ledger.py"), encoding="utf-8").read()
    check("hook reads LEDGER_DISCLOSURE_DIR", 'LEDGER_DISCLOSURE_DIR' in src)
    i = src.index('disc_dir = os.environ.get("LEDGER_DISCLOSURE_DIR")')
    j = src.index("if disc_dir:", i)
    k = src.index("annotate_rows", j)
    check("annotation only inside the env check", i < j < k)
    check("hook sits before the ledger dict is built",
          k < src.index('"tool": "calibration-ledger"'))


def test_1006m_m1_m2():
    def mk(d, fname, stem="POUL"):
        os.makedirs(os.path.join(d, "_state"), exist_ok=True)
        with open(os.path.join(d, "_state", stem + ".json"), "w") as f:
            json.dump({"since": "2022-01-01"}, f)
        with open(os.path.join(d, fname), "w") as f:
            f.write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    # m-1: both spellings of the extension load; the state file is found by the original stem
    for fname in ("POUL.jsonl", "POUL.JSONL"):
        d = _tmp()
        mk(d, fname)
        per = DC.load_counts(d).get("POUL.CA")
        check("1006m m-1: %s loads with its state start" % fname,
              per is not None and sum(per.values()) == 1 and per.start == "2022-01-01", str(per))
    # m-1: _snapshot itself takes the discovered filename
    d = _tmp()
    mk(d, "POUL.JSONL")
    # 1006o o-15: on a case-insensitive filesystem "POUL.jsonl" resolves to "POUL.JSONL", so the
    # stem-only call legitimately finds the file. Detect the filesystem first instead of assuming.
    if not os.path.exists(os.path.join(d, "POUL.jsonl")):
        check("1006m m-1: _snapshot(dir, stem) alone cannot find the upper-case file", DC._snapshot(d, "POUL") is None)
    snap = DC._snapshot(d, "POUL", "POUL.JSONL")
    check("1006m m-1: _snapshot(dir, stem, filename) reads it", snap is not None and snap[0] == "2022-01-01" and len(snap[2]) == 1, str(snap))
    # m-2: a marker that appears DURING the first read (after load_counts' own pre-check) is never accepted
    orig = DC._read_state_raw
    for when in (1, 2):
        d = _tmp()
        mk(d, "POUL.jsonl")
        n = {"i": 0}
        def racing(directory, name, _w=when, _d=d, _n=n):
            _n["i"] += 1
            if _n["i"] == _w:
                open(os.path.join(_d, "_state", "POUL.inprogress"), "w").close()
            return orig(directory, name)
        DC._read_state_raw = racing
        try:
            out = DC.load_counts(d)
        finally:
            DC._read_state_raw = orig
        check("1006m m-2: a marker appearing at state read %d (unchanged bytes and file identity) leaves the ticker unmeasured" % when,
              "POUL.CA" not in out, str(out))
    # a marker already present when the snapshot starts (it began after load_counts' own check) is refused too
    d = _tmp()
    mk(d, "POUL.jsonl")
    open(os.path.join(d, "_state", "POUL.inprogress"), "w").close()
    check("1006m m-2: _snapshot itself refuses a pair while the marker is present", DC._snapshot(d, "POUL", "POUL.jsonl") is None)
    # control: no marker, same shape is measured
    d = _tmp()
    mk(d, "POUL.jsonl")
    check("1006m m-2 control: with no marker the pair is accepted", "POUL.CA" in DC.load_counts(d))


def test_1006n_g1_state_reread_after_final_marker_check():
    def publish(d, since, items):
        os.makedirs(os.path.join(d, "_state"), exist_ok=True)
        with open(os.path.join(d, "POUL.jsonl.tmp"), "w") as f:
            for r in items:
                f.write(json.dumps(r) + "\n")
        os.replace(os.path.join(d, "POUL.jsonl.tmp"), os.path.join(d, "POUL.jsonl"))
        with open(os.path.join(d, "_state", "POUL.json.tmp"), "w") as f:
            json.dump({"since": since}, f)
        os.replace(os.path.join(d, "_state", "POUL.json.tmp"), os.path.join(d, "_state", "POUL.json"))
    orig = DC._read_state_raw
    # a stateless pair (both reads empty, the legacy shape); a whole publication (JSONL replaced, state written,
    # marker already removed) completes right after the second read and the final marker check
    d = _tmp()
    with open(os.path.join(d, "POUL.jsonl"), "w") as f:
        f.write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    n = {"i": 0}
    orig_m = DC._marker_present
    def racing_m(directory, stem):
        res = orig_m(directory, stem)
        n["i"] += 1
        if n["i"] == 3:      # the second marker check inside _snapshot has just passed: a whole publication runs now
            publish(d, "2023-06-01", [rec(2, "11-Nov-2026 09:00"), rec(3, "12-Nov-2026 09:00")])
        return res
    DC._marker_present = racing_m
    try:
        out = DC.load_counts(d)
    finally:
        DC._marker_present = orig_m
    per = out.get("POUL.CA")
    check("1006n G1: a publication finishing after the second state read is caught by the third read, retried, and the pair is the new one",
          per is not None and per.start == "2023-06-01" and sum(per.values()) == 2 and n["i"] >= 6, str(per and (per.start, dict(per), n)))
    # a marker that appears at the third (post-check) read is refused: the ticker stays unmeasured
    d2 = _tmp()
    with open(os.path.join(d2, "POUL.jsonl"), "w") as f:
        f.write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    os.makedirs(os.path.join(d2, "_state"), exist_ok=True)
    m = {"i": 0}
    def racing3(directory, name):
        m["i"] += 1
        out = orig(directory, name)
        if m["i"] % 3 == 0:
            open(os.path.join(d2, "_state", "POUL.inprogress"), "w").close()
        return out
    DC._read_state_raw = racing3
    try:
        out2 = DC.load_counts(d2)
    finally:
        DC._read_state_raw = orig
    check("1006n G1: a marker appearing at the third state read leaves the ticker unmeasured", "POUL.CA" not in out2, str(out2))
    # control: a stable stateless pair is still measured with no stored bounds (986i)
    d3 = _tmp()
    with open(os.path.join(d3, "POUL.jsonl"), "w") as f:
        f.write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    o3 = DC.load_counts(d3).get("POUL.CA")
    check("1006n G1 control: a stable stateless pair is measured with start None and end None", o3 is not None and o3.start is None and o3.end is None, str(o3))


def test_1006q_store_pending_is_unmeasured():
    d = _tmp()
    os.makedirs(os.path.join(d, "_state"))
    with open(os.path.join(d, "POUL.jsonl"), "w") as f:
        f.write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    with open(os.path.join(d, "_state", "POUL.json"), "w") as f:
        json.dump({"since": "2022-01-01", "stopped": "store-pending"}, f)
    check("1006q F3: markerless store-pending state is unmeasured", "POUL.CA" not in DC.load_counts(d))
    with open(os.path.join(d, "_state", "POUL.json"), "w") as f:
        json.dump({"since": "2022-01-01", "stopped": "isLast"}, f)
    check("1006q F3: completed state remains measured", "POUL.CA" in DC.load_counts(d))


def test_986l_snapshot_pair():
    def write(d, since, items):
        os.makedirs(os.path.join(d, "_state"), exist_ok=True)
        sp = os.path.join(d, "_state", "POUL.json")
        with open(sp + ".tmp", "w") as f:
            json.dump({"since": since}, f)
        os.replace(sp + ".tmp", sp)
        jp = os.path.join(d, "POUL.jsonl")
        with open(jp + ".tmp", "w") as f:
            for r in items:
                f.write(json.dumps(r) + "\n")
        os.replace(jp + ".tmp", jp)
    d = _tmp()
    write(d, "2022-01-01", [rec(1, "10-Nov-2026 09:00")])
    orig = DC._read_state_raw
    calls = {"n": 0}
    def racing(directory, name):
        calls["n"] += 1
        if calls["n"] == 2:      # a store() publishes between the two reads
            write(d, "2023-06-01", [rec(2, "11-Nov-2026 09:00"), rec(3, "12-Nov-2026 09:00")])
        return orig(directory, name)
    DC._read_state_raw = racing
    try:
        out = DC.load_counts(d)
    finally:
        DC._read_state_raw = orig
    per = out.get("POUL.CA")
    check("986l: a publication between the reads is retried, start and rows come from the same side",
          per is not None and per.start == "2023-06-01" and sum(per.values()) == 2, str(per and (per.start, dict(per))))
    # a JSONL-only publication (state bytes unchanged) is detected by the file identity
    d4 = _tmp()
    write(d4, "2022-01-01", [rec(1, "10-Nov-2026 09:00")])
    k = {"n": 0}
    def jsonl_only(directory, name):
        k["n"] += 1
        if k["n"] == 2:
            jp = os.path.join(d4, "POUL.jsonl")
            with open(jp + ".tmp", "w") as f:
                f.write(json.dumps(rec(5, "11-Nov-2026 09:00")) + "\n" + json.dumps(rec(6, "12-Nov-2026 09:00")) + "\n")
            os.replace(jp + ".tmp", jp)
        return orig(directory, name)
    DC._read_state_raw = jsonl_only
    try:
        per = DC.load_counts(d4)["POUL.CA"]
    finally:
        DC._read_state_raw = orig
    check("986l: a JSONL replaced with the state bytes unchanged is retried (file identity)", sum(per.values()) == 2, str(dict(per)))
    # never stable: the ticker is skipped like an unreadable file
    n = {"i": 0}
    def flapping(directory, name):
        n["i"] += 1
        return b"a" if n["i"] % 2 else b"b"
    DC._read_state_raw = flapping
    try:
        out = DC.load_counts(d)
    finally:
        DC._read_state_raw = orig
    check("986l: a pair that never stabilises is skipped, not mixed", "POUL.CA" not in out, str(out))
    # plain behaviour: no state -> start None; read-only dir -> nothing created
    d2 = _tmp()
    with open(os.path.join(d2, "POUL.jsonl"), "w") as f:
        f.write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    per = DC.load_counts(d2)["POUL.CA"]
    check("986l: no state keeps start None and the plain counts", per.start is None and sum(per.values()) == 1)
    d3 = _tmp()
    write(d3, "2022-01-01", [rec(1, "10-Nov-2026 09:00")])
    before = sorted(os.listdir(d3)) + sorted(os.listdir(os.path.join(d3, "_state")))
    os.chmod(os.path.join(d3, "_state"), 0o555)
    os.chmod(d3, 0o555)
    try:
        per = DC.load_counts(d3)["POUL.CA"]
    finally:
        os.chmod(d3, 0o755)
        os.chmod(os.path.join(d3, "_state"), 0o755)
    after = sorted(os.listdir(d3)) + sorted(os.listdir(os.path.join(d3, "_state")))
    check("986l: a read-only harvest dir loads and no file or directory is created",
          per.start == "2022-01-01" and before == after, str((before, after)))


def test_986m_rows_before_start_unannotated():
    per = DC.TickerCounts({"2025-03-02": 2})
    per.start = "2025-03-01"
    rows = [{"ticker": "POUL.CA", "as_of": "2025-02-27"},
            {"ticker": "POUL.CA", "as_of": "2025-03-01"},
            {"ticker": "POUL.CA", "as_of": "2025-03-02"},
            {"ticker": "POUL.CA", "as_of": "2025-03-03"}]
    n = DC.annotate_rows(rows, {"POUL.CA": per})
    check("986m m-1: a row before per.start stays unannotated",
          "news_count" not in rows[0] and "has_disclosure" not in rows[0], str(rows[0]))
    # 1006g g-4 changed this test: start 2025-03-01 is a Saturday; the first trading day on or after it
    # (Sun 03-02) holds stamps from Thu 02-27 14:30 on, which the harvest dropped, so 03-02 is partial
    # and 03-03 is the first fully covered session (before: 03-01 and 03-02 annotated).
    check("986m m-1/g-4: the start date and the partial first session stay unannotated",
          all("news_count" not in r for r in rows[1:3]), str(rows[1:3]))
    check("986m m-1/g-4: the first fully covered session annotates (zero within coverage)",
          rows[3]["news_count"] == 0 and rows[3]["has_disclosure"] is False, str(rows[3]))
    check("986m m-1: the annotated count excludes the unmeasured rows", n == 1, n)
    per2 = DC.TickerCounts({"2025-03-02": 2})
    rows2 = [{"ticker": "POUL.CA", "as_of": "2020-01-01"}]
    DC.annotate_rows(rows2, {"POUL.CA": per2})
    check("986m m-1: no start available keeps the zero default",
          rows2[0]["news_count"] == 0, str(rows2[0]))


def test_1006g_g4_first_partial_session():
    check("g-4: start on a trading day: the next trading day is the first full session",
          DC.first_full_session("2025-03-03") == "2025-03-04")
    check("g-4: start on a Thursday: the next session is Sunday", DC.first_full_session("2025-03-06") == "2025-03-09")
    check("g-4: start on a Friday: Sunday is partial, Monday is the first full session",
          DC.first_full_session("2025-03-07") == "2025-03-10")
    check("g-4: an unparseable start has no bound", DC.first_full_session("x") is None and DC.first_full_session("") is None)
    # the dropped stamp 02-Mar-2025 15:00 belongs to the 03-03 session
    check("g-4 premise: 02-Mar-2025 15:00 is assigned to the 03-03 session", DC.session_date("02-Mar-2025 15:00") == "2025-03-03")
    per = DC.TickerCounts({"2025-03-03": 1, "2025-03-04": 1})
    per.start = "2025-03-03"
    rows = [{"ticker": "T.CA", "as_of": d} for d in ("2025-03-03", "2025-03-04", "2025-03-05")]
    n = DC.annotate_rows(rows, {"T.CA": per})
    check("g-4: with --since 2025-03-03 the 03-03 row is not annotated (a part of that session was never harvested)",
          "news_count" not in rows[0], str(rows[0]))
    check("g-4: 03-04 is annotated with its count, 03-05 gets the zero default",
          rows[1]["news_count"] == 1 and rows[2]["news_count"] == 0 and n == 2, str(rows[1:]))
    per2 = DC.TickerCounts({"2025-03-03": 1})
    per2.start = "not a date"
    r2 = [{"ticker": "T.CA", "as_of": "2025-03-03"}]
    DC.annotate_rows(r2, {"T.CA": per2})
    check("g-4: an unparseable stored start leaves the zero default (no crash)", r2[0].get("news_count") == 1, str(r2))


def test_1006i_i1_end_from_state():
    import datetime as _dt
    f = lambda s: DC._end_from(json.dumps({"finished_at": s}).encode())
    check("i-1: finished_at UTC 10:00 becomes Cairo-local 12:00 (UTC+2, conservative)", f("2026-11-10T10:00:00+00:00") == _dt.datetime(2026, 11, 10, 12, 0), str(f("2026-11-10T10:00:00+00:00")))
    check("i-1: a state without finished_at, a naive time or garbage has no end",
          DC._end_from(b"{}") is None and f("2026-11-10T10:00:00") is None and DC._end_from(b"nope") is None and DC._end_from(b"[1]") is None)
    both = lambda acq, fin: DC._end_from(json.dumps({"acquired_from": acq, "finished_at": fin}).encode())
    check("1006j j-2: acquired_from (10:00 UTC) is the coverage end even when finished_at is later",
          both("2026-11-10T10:00:00+00:00", "2026-11-10T10:03:00+00:00") == _dt.datetime(2026, 11, 10, 12, 0))
    check("1006j j-2: a present but unusable acquired_from gives NO end (never the later finished_at)",
          both("garbage", "2026-11-10T10:03:00+00:00") is None and both(None, "2026-11-10T10:03:00+00:00") is None
          and both("2026-11-10T10:00:00", "2026-11-10T10:03:00+00:00") is None)
    L = DC.last_full_session
    check("i-1: end on a Thursday after the close: that Thursday", L(_dt.datetime(2026, 11, 12, 15, 0)) == "2026-11-12")
    check("i-1: end on a Thursday before the close: the previous Wednesday", L(_dt.datetime(2026, 11, 12, 10, 0)) == "2026-11-11")
    check("i-1: end on a Saturday: the Thursday before", L(_dt.datetime(2026, 11, 14, 9, 0)) == "2026-11-12")
    check("i-1: end on a Sunday morning: the Thursday before", L(_dt.datetime(2026, 11, 15, 9, 0)) == "2026-11-12")
    check("i-1: end exactly at a Thursday close counts that session; a minute earlier does not",
          L(_dt.datetime(2026, 11, 12, 14, 30)) == "2026-11-12" and L(_dt.datetime(2026, 11, 12, 14, 29)) == "2026-11-11")
    check("i-1: no end, no bound", L(None) is None)
    d = _tmp()
    os.makedirs(os.path.join(d, "_state"))
    json.dump({"since": "2022-01-01", "finished_at": "2026-11-10T10:00:00+00:00"}, open(os.path.join(d, "_state", "POUL.json"), "w"))
    open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    per = DC.load_counts(d)["POUL.CA"]
    check("i-1: load_counts carries the coverage end and the start", per.end == _dt.datetime(2026, 11, 10, 12, 0) and per.start == "2022-01-01", str((per.end, per.start)))
    # 1006k i-1 (Moos): acquired_from, then finished_at, then the max item stamp as a last resort only
    def end_for(state, rows):
        dd = _tmp()
        os.makedirs(os.path.join(dd, "_state"))
        json.dump(state, open(os.path.join(dd, "_state", "POUL.json"), "w"))
        open(os.path.join(dd, "POUL.jsonl"), "w").write("".join(json.dumps(rec(i, st)) + "\n" for i, st in enumerate(rows, 1)))
        return DC.load_counts(dd)["POUL.CA"].end
    items = ["05-Nov-2026 09:00", "09-Nov-2026 11:15", "07-Nov-2026 10:00"]
    _legacy_end = end_for({"since": "2022-01-01"}, items)
    check("1006k i-1: a legacy state with neither acquired_from nor finished_at resolves its end from the max item stamp",
          _legacy_end == _dt.datetime(2026, 11, 9, 11, 15), str(_legacy_end))
    check("1006k i-1: finished_at is NOT overridden by the max item stamp",
          end_for({"since": "2022-01-01", "finished_at": "2026-11-10T10:00:00+00:00"}, items) == _dt.datetime(2026, 11, 10, 12, 0))
    check("1006k i-1: acquired_from is NOT overridden by the max item stamp",
          end_for({"since": "2022-01-01", "acquired_from": "2026-11-08T10:00:00+00:00", "finished_at": "2026-11-10T10:00:00+00:00"}, items) == _dt.datetime(2026, 11, 8, 12, 0))
    check("1006k i-1: a state whose key is present but unusable keeps NO end (never the item stamp)",
          end_for({"since": "2022-01-01", "finished_at": "garbage"}, items) is None and end_for({"since": "2022-01-01", "acquired_from": None}, items) is None)
    check("1006k i-1: no parseable item stamp and no key: no end",
          end_for({"since": "2022-01-01"}, ["garbage"]) is None)


def test_1006j_j1_rows_after_end_unannotated():
    import datetime as dt
    def mk(end):
        per = DC.TickerCounts({"2026-11-09": 3})
        per.end = end
        return per
    rows = [{"ticker": "POUL.CA", "as_of": d} for d in ("2026-11-09", "2026-11-10", "2026-11-11")]
    n = DC.annotate_rows(rows, {"POUL.CA": mk(dt.datetime(2026, 11, 10, 12, 0))})
    check("1006j j-1: harvest ended before the Nov 10 close: Nov 9 keeps its count",
          rows[0]["news_count"] == 3 and rows[0]["has_disclosure"] is True, str(rows[0]))
    check("1006j j-1: the session that had not closed and the later session stay unannotated (not a measured zero)",
          all("news_count" not in r and "has_disclosure" not in r for r in rows[1:]), str(rows[1:]))
    check("1006j j-1: only the measured row is counted", n == 1, n)
    rows2 = [{"ticker": "POUL.CA", "as_of": d} for d in ("2026-11-10", "2026-11-11")]
    n2 = DC.annotate_rows(rows2, {"POUL.CA": mk(dt.datetime(2026, 11, 10, 14, 30))})
    check("1006j j-1: end exactly at the close covers that session; the next stays unmeasured",
          rows2[0]["news_count"] == 0 and "news_count" not in rows2[1] and n2 == 1, str(rows2))
    rows3 = [{"ticker": "POUL.CA", "as_of": "2026-11-11"}]
    per3 = DC.TickerCounts({})
    DC.annotate_rows(rows3, {"POUL.CA": per3})
    check("1006j j-1: no end available keeps the fallback (zero within coverage)", rows3[0]["news_count"] == 0, str(rows3))
    rows4 = [{"ticker": "POUL.CA", "as_of": "2026-11-11"}]
    DC.annotate_rows(rows4, {"POUL.CA": {"2026-11-09": 1}})
    check("1006j j-1: a plain dict has no end and still annotates", rows4[0]["news_count"] == 0, str(rows4))


def test_1006s_f2_markerless_incomplete_stops_excluded():
    """1006s F2: a markerless max_pages / unverified-empty-page / store-pending state is not a measured
    ledger pair: the ticker is skipped (never annotated as a zero); a completed state still loads."""
    for stop, loaded in (("max_pages", False), ("unverified empty page", False),
                         ("store-pending", False), ("isLast", True)):
        d = _tmp()
        os.makedirs(os.path.join(d, "_state"))
        open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps(rec(1, "12-Nov-2026 10:00")) + "\n")
        json.dump({"since": "2022-01-01", "stopped": stop}, open(os.path.join(d, "_state", "POUL.json"), "w"))
        c = DC.load_counts(d)
        check("1006s F2: markerless state stopped=%r %s" % (stop, "loads" if loaded else "is excluded"),
              ("POUL.CA" in c) == loaded, str(c))
    rows = [{"ticker": "POUL.CA", "as_of": "2026-11-13"}]
    DC.annotate_rows(rows, DC.load_counts(d))   # d holds the isLast one; now an excluded one
    d2 = _tmp()
    os.makedirs(os.path.join(d2, "_state"))
    open(os.path.join(d2, "POUL.jsonl"), "w").write("")
    json.dump({"since": "2022-01-01", "stopped": "max_pages"}, open(os.path.join(d2, "_state", "POUL.json"), "w"))
    rows2 = [{"ticker": "POUL.CA", "as_of": "2026-11-13"}]
    DC.annotate_rows(rows2, DC.load_counts(d2))
    check("1006s F2: an excluded ticker gets no news_count of 0", rows2[0].get("news_count") is None, str(rows2))


def test_1006t_f1_managed_unknown_end_unannotated():
    """1006t F1: a managed state whose coverage end is present-but-null/unusable is UNKNOWN coverage:
    annotate_rows leaves its rows unannotated (no measured zero); the stateless legacy case stays unbounded."""
    import datetime as _dt
    def build(state):
        _t = tempfile.TemporaryDirectory()
        _TMPS.append(_t)
        dd = _t.name
        os.makedirs(os.path.join(dd, "_state"))
        rec = {"id": "1", "headline": "h", "date": "05-Nov-2026 09:00", "text": "", "attachments": []}
        open(os.path.join(dd, "POUL.jsonl"), "w").write(json.dumps(rec) + "\n")
        if state is not None:
            json.dump(state, open(os.path.join(dd, "_state", "POUL.json"), "w"))
        return DC.load_counts(dd)
    for label, st in (("acquired_from null", {"since": "2022-01-01", "acquired_from": None}),
                      ("finished_at garbage", {"since": "2022-01-01", "finished_at": "garbage"})):
        c = build(st)
        per = c["POUL.CA"]
        rows = [{"ticker": "POUL.CA", "as_of": d} for d in ("2026-11-05", "2026-11-12", "2026-11-20")]
        n = DC.annotate_rows(rows, c)
        check("1006t F1: %s: end is None and flagged unknown" % label, per.end is None and per.end_unknown is True, str(per.end))
        check("1006t F1: %s: no row is annotated (no measured zero after acquisition)" % label,
              n == 0 and all("news_count" not in r for r in rows), str(rows))
    c = build(None)
    rows = [{"ticker": "POUL.CA", "as_of": "2026-11-20"}]
    check("1006t F1: legacy stateless archive stays unbounded (still annotated)",
          c["POUL.CA"].end_unknown is False and DC.annotate_rows(rows, c) == 1 and rows[0]["news_count"] == 0, str(rows))
    c = build({"since": "2022-01-01", "acquired_from": "2026-11-10T10:00:00+00:00"})
    rows = [{"ticker": "POUL.CA", "as_of": "2026-11-05"}]
    check("1006t F1: a valid end still annotates", DC.annotate_rows(rows, c) == 1 and rows[0]["news_count"] == 1, str(rows))
    per = DC.TickerCounts({"2026-11-09": 3}); per.end_unknown = True
    rows = [{"ticker": "POUL.CA", "as_of": "2026-11-09"}]
    check("1006t F1: a TickerCounts flagged end_unknown annotates nothing", DC.annotate_rows(rows, {"POUL.CA": per}) == 0, str(rows))


def test_1006u_f1_f2_unreadable_and_empty_fallback():
    """1006u F1: a state file that EXISTS but cannot be read is unknown coverage (unmeasured sessions), not
    legacy stateless zeros. F2: a valid since with no end key and an empty JSONL (no stamp for the
    last-resort end) is unknown too."""
    def mk(state_kind, body):
        t = tempfile.TemporaryDirectory()
        _TMPS.append(t)
        dd = t.name
        os.makedirs(os.path.join(dd, "_state"))
        open(os.path.join(dd, "POUL.jsonl"), "w").write(body)
        sp = os.path.join(dd, "_state", "POUL.json")
        if state_kind == "unreadable":
            os.makedirs(sp)      # exists, but open() raises OSError (portable even as root)
        elif state_kind == "since_only":
            json.dump({"since": "2022-01-01"}, open(sp, "w"))
        return DC.load_counts(dd)
    one = json.dumps({"id": "1", "headline": "h", "date": "05-Nov-2026 09:00", "text": "", "attachments": []}) + "\n"
    c = mk("unreadable", one)
    rows = [{"ticker": "POUL.CA", "as_of": d} for d in ("2026-11-05", "2026-11-12")]
    check("1006u F1: unreadable state flags end_unknown", c["POUL.CA"].end_unknown is True, str(c))
    check("1006u F1: unreadable state gives unmeasured sessions, not zeros",
          DC.annotate_rows(rows, c) == 0 and all("news_count" not in r for r in rows), str(rows))
    c = mk("absent", one)
    check("1006u F1: an ABSENT state is still legacy stateless (not unknown)", c["POUL.CA"].end_unknown is False, str(c))
    c = mk("since_only", "")
    rows = [{"ticker": "POUL.CA", "as_of": "2026-11-12"}]
    check("1006u F2: valid since + empty JSONL flags end_unknown", c["POUL.CA"].end_unknown is True, str(c))
    check("1006u F2: and annotates nothing", DC.annotate_rows(rows, c) == 0 and "news_count" not in rows[0], str(rows))
    c = mk("since_only", one)
    check("1006u F2: since-only with a stamped row still falls back to the stamp end", c["POUL.CA"].end_unknown is False and c["POUL.CA"].end is not None, str(c))


def test_1006v_f1_f2_present_empty_and_invalid_since():
    """1006v F1: a present zero-byte state is unknown coverage, not the legacy stateless case.
    F2: a managed state whose `since` is present but invalid is unknown, not unbounded history."""
    def mk(state_text):
        t = tempfile.TemporaryDirectory()
        _TMPS.append(t)
        dd = t.name
        os.makedirs(os.path.join(dd, "_state"))
        one = json.dumps({"id": "1", "headline": "h", "date": "05-Nov-2026 09:00", "text": "", "attachments": []}) + "\n"
        open(os.path.join(dd, "POUL.jsonl"), "w").write(one)
        if state_text is not None:
            open(os.path.join(dd, "_state", "POUL.json"), "w").write(state_text)
        return DC.load_counts(dd)
    rows = [{"ticker": "POUL.CA", "as_of": d} for d in ("2026-11-05", "2026-11-12")]
    c = mk("")
    check("1006v F1: zero-byte state flags end_unknown", c["POUL.CA"].end_unknown is True, str(c))
    check("1006v F1: zero-byte state annotates nothing",
          DC.annotate_rows(rows, c) == 0 and all("news_count" not in r for r in rows), str(rows))
    c = mk(None)
    check("1006v F1: control: an absent state is still legacy stateless", c["POUL.CA"].end_unknown is False, str(c))
    bad = json.dumps({"since": "2023-13-01", "acquired_from": "2026-11-06T00:00:00+00:00"})
    rows = [{"ticker": "POUL.CA", "as_of": d} for d in ("2026-11-05", "2026-11-12")]
    c = mk(bad)
    check("1006v F2: invalid since + valid end flags unknown", c["POUL.CA"].end_unknown is True, str(c))
    check("1006v F2: and annotates nothing", DC.annotate_rows(rows, c) == 0 and all("news_count" not in r for r in rows), str(rows))
    good = json.dumps({"since": "2023-01-01", "acquired_from": "2026-11-06T00:00:00+00:00"})
    c = mk(good)
    check("1006v F2: control: valid since and end stay known", c["POUL.CA"].end_unknown is False, str(c))


def test_1006y_f1_arch1():
    check("1006y F1: a non-padded since is returned canonical", DC._since_from(b'{"since": "2026-1-5"}') == "2026-01-05")
    check("1006y F1: a padded since is unchanged", DC._since_from(b'{"since": "2026-01-05"}') == "2026-01-05")
    # the range match compares strings: 2026-1-5 must not read as later than 2026-01-20 ('1-5' > '01-')
    check("1006y F1: _rows_before agrees on a canonical since",
          DC._rows_before(['{"date": "10-Jan-2026 09:00"}'], "2026-01-05") is False
          and DC._rows_before(['{"date": "03-Jan-2026 09:00"}'], "2026-01-05") is True)
    for v, want in ((None, True), ("no CASE company id", True), ("max_pages", True), ("isLast", False),
                    ("empty page", False), ("reached before --since", False)):
        check("1006y ARCH-1: stop %r unfinished=%s" % (v, want), DC.stop_is_unfinished({"stopped": v}) is want)
    check("1006y ARCH-1: a legacy state without a stopped key is not judged", DC.stop_is_unfinished({"since": "2022-01-01"}) is False)
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        with open(os.path.join(d, "AAA.jsonl"), "w") as f:
            f.write('{"id": "1", "date": "05-Jan-2023 09:00"}\n')
        with open(os.path.join(d, "_state", "AAA.json"), "w") as f:
            json.dump({"since": "2022-01-01", "acquired_from": "2026-11-02T00:00:00+00:00", "stopped": "interrupted"}, f)
        check("1006y ARCH-1: an archive beside a state with an unknown stop reason is unmeasured",
              "AAA.CA" not in DC.load_counts(d))
        with open(os.path.join(d, "_state", "AAA.json"), "w") as f:
            json.dump({"since": "2022-01-01", "acquired_from": "2026-11-02T00:00:00+00:00", "stopped": "isLast"}, f)
        check("1006y ARCH-1: control: a completed stop is measured", "AAA.CA" in DC.load_counts(d))


def test_1006z_f1_end_overflow():
    # 1006z F1: an acquired_from near datetime.max overflows the +2h Cairo shift. That is no end, not an
    # exception escaping load_counts() and aborting every ticker.
    raw = json.dumps({"since": "2022-01-01", "acquired_from": "9999-12-31T23:00:00+00:00"}).encode()
    check("1006z F1: an end that overflows the Cairo shift has no end", DC._end_from(raw) is None)
    d = _tmp()
    os.makedirs(os.path.join(d, "_state"))
    with open(os.path.join(d, "_state", "POUL.json"), "wb") as f:
        f.write(raw)
    open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps(rec(1, "10-Nov-2026 09:00")) + "\n")
    per = DC.load_counts(d)["POUL.CA"]      # must not raise
    check("1006z F1: load_counts falls through to unknown coverage, not an exception",
          per.end is None and per.end_unknown is True, str((per.end, per.end_unknown)))
    rows = [{"ticker": "POUL.CA", "as_of": "2026-11-10"}]
    check("1006z F1: and the ticker's rows stay unannotated (never a measured zero)",
          DC.annotate_rows(rows, {"POUL.CA": per}) == 0 and "news_count" not in rows[0], str(rows))


def main():
    for fn in (test_parse_and_session_rule, test_load_and_dedup,
               test_annotate_rows_additive, test_ledger_hook_is_env_gated,
               test_1006m_m1_m2, test_1006n_g1_state_reread_after_final_marker_check, test_1006q_store_pending_is_unmeasured, test_986l_snapshot_pair, test_1006i_i1_end_from_state, test_986m_rows_before_start_unannotated,
               test_1006g_g4_first_partial_session, test_1006j_j1_rows_after_end_unannotated,
               test_1006s_f2_markerless_incomplete_stops_excluded, test_1006t_f1_managed_unknown_end_unannotated,
               test_1006u_f1_f2_unreadable_and_empty_fallback, test_1006v_f1_f2_present_empty_and_invalid_since,
               test_1006z_f1_end_overflow):
        fn()
    test_1006y_f1_arch1()
    for t in _TMPS:
        t.cleanup()
    print("test_disclosure_counts: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
