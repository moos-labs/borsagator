#!/usr/bin/env python3
"""Offline tests for harvest_mubasher_announcements (fixed synthetic pages)."""
import datetime as dt
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harvest_mubasher_announcements as H  # noqa: E402

PASSED = FAILED = 0

# 986i-2: every temporary directory a test makes is recorded and removed when
# that test ends, also when it fails (see _guard and main).
_MADE = []
_real_mkdtemp = tempfile.mkdtemp


def _tracked_mkdtemp(*a, **k):
    d = _real_mkdtemp(*a, **k)
    _MADE.append(d)
    return d


tempfile.mkdtemp = _tracked_mkdtemp


def _guard(fn):
    import shutil
    n = len(_MADE)
    try:
        fn()
    finally:
        for d in _MADE[n:]:
            shutil.rmtree(d, ignore_errors=True)


def test_986i_tempdirs_removed_even_on_failure():
    made = []

    def boom():
        made.append(tempfile.mkdtemp())
        open(os.path.join(made[0], "x.jsonl"), "w").write("{}")
        raise RuntimeError("fails")
    try:
        _guard(boom)
    except RuntimeError:
        pass
    check("986i-2: a failing test's temporary directory is removed", made and not os.path.exists(made[0]), str(made))


def check(name, cond, detail=""):
    global PASSED, FAILED
    if cond:
        PASSED += 1
    else:
        FAILED += 1
        print("FAIL:", name, detail)


def item(i, date, desc="<div>A<br>B <a href='http://x/a.pdf'>f</a></div>"):
    return {"id": str(i), "headline": " h%d " % i, "date": date, "description": desc}


def fake(pages, search_items=None, calls=None):
    def get(url):
        if calls is not None:
            calls.append(url)
        if "/search/global" in url:
            return {"data": {"companies": {"items": search_items if search_items is not None else
                    [{"id": 7, "symbol": "ZZZ", "market": "OTHER"},
                     {"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
        p = int(url.rsplit("page=", 1)[1])
        content = pages[p] if p < len(pages) else []
        return {"data": {"content": content, "totalElements": 99,
                         "isLast": p >= len(pages) - 1}}
    return get


def run(pages, since=dt.datetime(2022, 1, 1), **kw):
    return H.harvest_ticker("POUL", H.BASE, since, fake(pages, **kw),
                            sleep=lambda s: None)


def test_parse_and_text():
    check("parse_date ok", H.parse_date("05-Feb-2023 14:31") == dt.datetime(2023, 2, 5, 14, 31))
    check("parse_date bad", H.parse_date("2023-02-05") is None and H.parse_date(None) is None)
    t, links = H.html_to_text("<div>A<br>B   c <a href='http://x/a.pdf'>f</a>\n\n<p>D</p></div>")
    check("text lines", t == "A\nB c f\nD", repr(t))
    check("hrefs collected once", links == ["http://x/a.pdf"], str(links))
    check("row without id dropped", H.to_row({"headline": "x"}) is None)
    r = H.to_row(item(5, "01-Jan-2022 09:00"))
    check("row schema", sorted(r) == ["attachments", "date", "headline", "id", "text"]
          and r["id"] == "5" and r["headline"] == "h5", str(r))
    check("dateTime fallback", H.to_row({"id": 1, "dateTime": "01-Jan-2022 09:00"})["date"] == "01-Jan-2022 09:00")


def test_harvest():
    pages = [[item(9, "10-Mar-2023 09:00"), item(8, "09-Mar-2023 09:00"), item(8, "09-Mar-2023 09:00")],
             [item(7, "02-Jan-2022 09:00"), item(6, "31-Dec-2021 23:59")],
             [item(5, "01-Jan-2020 09:00")]]
    rows, m = run(pages)
    check("keeps >= since, drops older", sorted(rows) == ["7", "8", "9"], str(sorted(rows)))
    check("stops after the first page holding an older item (page 2 not read)",
          m["pages_read"] == 2 and m["stopped"] == "reached before --since", str(m))
    check("dedup by id within the page", len(rows) == 3)
    check("order_ok on newest-first pages", m["order_ok"] is True)
    # boundary: exactly at since is kept
    rows, _ = run([[item(1, "01-Jan-2022 00:00")]])
    check("item exactly at since kept", list(rows) == ["1"])
    # isLast and empty
    rows, m = run([[item(1, "01-Jan-2023 09:00")]])
    check("isLast stops", m["stopped"] == "isLast" and m["pages_read"] == 1)
    rows, m = run([[]])
    check("empty page stops", m["stopped"] == "empty page" and rows == {})
    # order violation reported
    _, m = run([[item(9, "10-Mar-2022 09:00")], [item(8, "11-Mar-2022 09:00")]])
    check("page newer than the previous page flags order_ok False", m["order_ok"] is False)
    # undated counted, not stored
    rows, m = run([[item(1, "garbage"), item(2, "01-Jan-2023 09:00")]])
    check("undated counted and not stored", m["undated"] == 1 and list(rows) == ["2"])
    # company lookup
    calls = []
    run([[item(1, "01-Jan-2023 09:00")]], calls=calls)
    check("uses the CASE id and size=100 paging",
          any("/companyProfiles/62/announcements?size=100&page=0" in c for c in calls), str(calls))
    rows, m = run([[]], search_items=[{"id": 7, "symbol": "POUL", "market": "OTHER"}])
    check("no CASE match: no id, nothing fetched", m["cid"] is None and rows == {} and m["pages_read"] == 0)
    calls = []
    H.harvest_ticker("FAITA", H.BASE, dt.datetime(2022, 1, 1),
                     fake([[]], search_items=[{"id": 3, "symbol": "FAIT", "market": "CASE"}], calls=calls),
                     sleep=lambda s: None)
    check("FAITA looked up as FAIT", "query=FAIT" in calls[0], calls[0])


def test_store():
    d = tempfile.mkdtemp()
    since = dt.datetime(2022, 1, 1)
    r1 = {"1": H.to_row(item(1, "01-Jan-2023 09:00")), "3": H.to_row(item(3, "03-Jan-2023 09:00"))}
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 2,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    o, st = H.store(d, "POUL", r1, meta, since)
    check("sorted by id desc", [r["id"] for r in o] == ["3", "1"])
    r2 = {"2": H.to_row(item(2, "02-Jan-2023 09:00")), "3": H.to_row(item(3, "03-Jan-2023 09:00"))}
    o, st = H.store(d, "POUL", r2, meta, since)
    check("re-run merges by id, no duplicates", [r["id"] for r in o] == ["3", "2", "1"] and st["rows"] == 3)
    lines = open(os.path.join(d, "POUL.jsonl"), encoding="utf-8").read().splitlines()
    check("one json object per line", len(lines) == 3 and all(json.loads(l)["id"] for l in lines))
    check("no temp file left", not [f for f in os.listdir(d) if f.endswith(".tmp")]
          and not [f for f in os.listdir(os.path.join(d, "_state")) if f.endswith(".tmp")])
    check("state records since", json.load(open(os.path.join(d, "_state", "POUL.json")))["since"] == "2022-01-01")
    open(os.path.join(d, "POUL.jsonl"), "a").write("not json\n")
    check("corrupt line skipped on load", set(H.load_existing(os.path.join(d, "POUL.jsonl"))) == {"1", "2", "3"})
    check("year counts", H.year_counts(o) == {2023: 3})


def test_table():
    d = tempfile.mkdtemp()
    since = dt.datetime(2022, 1, 1)
    rows = {"1": H.to_row(item(1, "01-Jan-2022 09:00")), "2": H.to_row(item(2, "02-Jan-2023 09:00")),
            "3": H.to_row(item(3, "03-Jan-2023 09:00")), "4": H.to_row(item(4, "03-Jan-2024 09:00"))}
    meta = {"symbol": "FAITA", "cid": 306, "pages_read": 3, "total_elements": 928,
            "order_ok": True, "stopped": "reached before --since", "undated": 0}
    H.store(d, "FAITA", rows, meta, since)
    r = H.count_row(d, "FAITA")
    check("table row counts by year", (r["rows_since_2022"], r["n_2022"], r["n_2023"]) == (4, 1, 2), str(r))
    check("table row carries cid, api total, alias lookup symbol",
          r["cid"] == 306 and r["api_total"] == 928 and r["lookup_symbol"] == "FAIT" and r["pages_read"] == 3)
    miss = H.count_row(d, "NOPE")
    check("unstored ticker has a reason and no counts (never zero)",
          "not stored" in miss["stop_reason"] and miss.get("rows_since_2022") is None)
    out = os.path.join(d, "t.tsv")
    import io, contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        H.write_table(d, ["FAITA", "NOPE"], out)
    lines = open(out).read().splitlines()
    check("tsv header and rows", lines[0].split("\t") == H.TABLE_COLS and len(lines) == 3
          and lines[1].split("\t")[0] == "FAITA" and lines[2].split("\t")[2] == "")


def test_http_guard():
    try:
        H.http_get("http://english.mubasher.info/x")
        ok = False
    except H.Fatal:
        ok = True
    check("plain http refused before any request", ok)


def test_981_fixes():
    import contextlib
    import io
    # F1: adjacent stamps inside one page
    _, m = run([[item(9, "09-Mar-2023 09:00"), item(8, "10-Mar-2023 09:00")]])
    check("981 F1: ascending pair inside one page flags order_ok False", m["order_ok"] is False)
    _, m = run([[item(9, "10-Mar-2023 09:00"), item(8, "10-Mar-2023 09:00"), item(7, "09-Mar-2023 09:00")]])
    check("981 F1: equal and descending stamps stay order_ok True", m["order_ok"] is True)
    # F2: max_pages is incomplete, no completion state, re-run fetches it
    pages = [[item(9 - i, "1%d-Mar-2023 09:00" % (5 - i))] for i in range(4)]
    rows, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), fake(pages),
                               sleep=lambda s: None, max_pages=2)
    check("981 F2: reaching max_pages is stopped='max_pages' (incomplete)",
          m["stopped"] == "max_pages" and m["pages_read"] == 2, str(m))
    d = tempfile.mkdtemp()
    o_get, o_hv = H.http_get, H.harvest_ticker
    H.http_get = fake(pages)
    H.harvest_ticker = lambda *a, **k: o_hv(*a, max_pages=2, **k)
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc1 = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        state = os.path.join(d, "_state", "POUL.json")
        check("981 F2: max_pages run fails visibly, writes no completion state",
              rc1 == 3 and not os.path.exists(state) and "INCOMPLETE" in buf.getvalue(), buf.getvalue())
        H.harvest_ticker = o_hv
        with contextlib.redirect_stdout(io.StringIO()):
            rc2 = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        check("981 F2: the next run does not skip the ticker and completes it",
              rc2 == 0 and os.path.exists(state) and json.load(open(state))["stopped"] == "isLast")
        # a legacy incomplete state (stopped max_pages, same since) is not skipped
        st = json.load(open(state)); st["stopped"] = "max_pages"; json.dump(st, open(state, "w"))
        with contextlib.redirect_stdout(io.StringIO()) as buf3:
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        check("981 F2: a max_pages state is never treated as done", "skipped" not in buf3.getvalue(), buf3.getvalue())
    finally:
        H.http_get, H.harvest_ticker = o_get, o_hv
    # F3: since bound applies to merged rows before writing
    d = tempfile.mkdtemp()
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 3,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    H.store(d, "POUL", {"1": H.to_row(item(1, "15-Jun-2022 09:00")),
                        "2": H.to_row(item(2, "01-Jan-2023 00:00"))}, meta, dt.datetime(2022, 1, 1))
    o, _ = H.store(d, "POUL", {"3": H.to_row(item(3, "05-Jan-2023 09:00"))}, meta, dt.datetime(2023, 1, 1))
    check("981 F3: pre-since rows dropped, the row exactly on since stays",
          [r["id"] for r in o] == ["3", "2"], str([r["id"] for r in o]))
    on_disk = [json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8")]
    check("981 F3: the file on disk matches", on_disk == ["3", "2"], str(on_disk))
    # F4: rows_since_2022 counts only rows dated on/after 2022-01-01
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    rows = [H.to_row(item(1, "31-Dec-2021 23:59")), H.to_row(item(2, "01-Jan-2022 00:00")),
            H.to_row(item(3, "03-Jan-2023 09:00")), H.to_row(item(4, "garbage"))]
    open(os.path.join(d, "POUL.jsonl"), "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
    json.dump({"cid": 62, "total_elements": 4, "pages_read": 1, "order_ok": True, "undated": 1,
               "stopped": "isLast", "since": "2021-01-01"}, open(os.path.join(d, "_state", "POUL.json"), "w"))
    r = H.count_row(d, "POUL")
    check("981 F4: rows_since_2022 counts only rows on/after 2022-01-01",
          r["rows_since_2022"] == 2 and r["n_2022"] == 1 and r["n_2023"] == 1, str(r))


def test_986b_f2_out_created_first():
    import contextlib
    import io
    base = tempfile.mkdtemp()
    out = os.path.join(base, "new", "ann2")
    tab = os.path.join(base, "t.tsv")
    def down(url):
        raise OSError("down")
    o_get = H.http_get
    H.http_get = down
    try:
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = H.main(["--tickers", "POUL", "--out", out, "--pause", "0", "--since", "2023-01-01", "--table", tab])
        except Exception as e:   # the old code fails here when the directory does not exist
            rc = repr(e)
    finally:
        H.http_get = o_get
    check("986b F2: --out exists before any ticker is processed (nothing stored, a failed ticker)",
          os.path.isdir(out) and rc == 4, str((rc, os.path.isdir(out))))
    check("986b F2: the --table file is written even with nothing stored", os.path.exists(tab))


def test_986a_fixes():
    import contextlib
    import io
    since = dt.datetime(2023, 1, 1)
    # G2: after an ordering violation an old item does not end paging
    pages = [[item(8, "05-Mar-2023 09:00"), item(9, "10-Mar-2023 09:00"), item(6, "01-Jan-2020 09:00")],
             [item(7, "20-Mar-2023 09:00")]]
    rows, m = run(pages, since=since)
    check("986a G2: order_ok False, so an old item does not stop paging", m["order_ok"] is False
          and m["pages_read"] == 2 and m["stopped"] == "isLast", str(m))
    check("986a G2: the eligible item on the next page is fetched", "7" in rows and "8" in rows and "6" not in rows, str(sorted(rows)))
    pages = [[item(9, "10-Mar-2023 09:00"), item(8, "05-Mar-2023 09:00"), item(6, "01-Jan-2020 09:00")],
             [item(7, "20-Mar-2023 09:00")]]
    rows, m = run(pages, since=since)
    check("986a G2: verified newest-first pages keep the date-based early stop",
          m["order_ok"] is True and m["pages_read"] == 1 and m["stopped"] == "reached before --since", str(m))
    # G2 through main: a failed ordering assumption writes no early-stop completion state
    d = tempfile.mkdtemp()
    o_get = H.http_get
    pages = [[item(8, "05-Mar-2023 09:00"), item(9, "10-Mar-2023 09:00"), item(6, "01-Jan-2020 09:00")],
             [item(7, "20-Mar-2023 09:00")]]
    H.http_get = fake(pages)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2023-01-01"])
    finally:
        H.http_get = o_get
    st = json.load(open(os.path.join(d, "_state", "POUL.json")))
    ids = [json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8")]
    check("986a G2: main stores the item from page 2 and the state records the full read",
          rc == 0 and "7" in ids and st["stopped"] == "isLast" and st["order_ok"] is False, str((rc, ids, st)))

    # G3 / 986j J1: every interruption point leaves a consistent pair
    import disclosure_counts as DCX
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 3,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    full = {"1": H.to_row(item(1, "15-Jun-2022 09:00")), "2": H.to_row(item(2, "01-Jan-2023 00:00")),
            "4": H.to_row(item(4, "20-Mar-2023 09:00"))}
    new3 = {"3": H.to_row(item(3, "05-Jan-2023 09:00"))}

    def crash_run(setup_since, state_exists, since_new, crash_at):
        """Seed a store (since setup_since; state removed when state_exists is
        False), then store() with since_new, raising before the crash_at-th
        write_atomic. Returns (reader_start, jsonl ids, old ids, crashed)."""
        d = tempfile.mkdtemp()
        H.store(d, "POUL", dict(full), meta, setup_since)
        sp = os.path.join(d, "_state", "POUL.json")
        if not state_exists:
            os.unlink(sp)
        old_ids = {json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8")}
        old_rows = {r["id"]: r for r in (json.loads(l) for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8"))}
        calls = []
        o_wa = H.write_atomic
        def wa(path, text):
            calls.append(os.path.basename(path))
            if len(calls) == crash_at:
                raise OSError("simulated crash")
            return o_wa(path, text)
        H.write_atomic = wa
        crashed = False
        try:
            H.store(d, "POUL", dict(new3), meta, since_new)
        except OSError:
            crashed = True
        finally:
            H.write_atomic = o_wa
        start = DCX._stored_since(d, "POUL") or "2022-01-01"      # the reader's fallback
        ids = {json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8")}
        # invariant: every ORIGINAL row dated on/after the reader's start is still stored
        lost = [i for i, r in old_rows.items()
                if H.parse_date(r["date"]) >= dt.datetime.strptime(start, "%Y-%m-%d") and i not in ids]
        return start, ids, lost, crashed, d, calls

    jan23 = dt.datetime(2023, 1, 1)
    for label, setup, st_exists, new_since in (
            ("narrowing with an existing state", dt.datetime(2022, 1, 1), True, jan23),
            ("narrowing a never-narrowed harvest with no state (reader falls back to 2022-01-01)", dt.datetime(2022, 1, 1), False, jan23),
            ("widening", jan23, True, dt.datetime(2022, 1, 1)),
            ("same since", dt.datetime(2022, 1, 1), True, dt.datetime(2022, 1, 1))):
        for k in (1, 2, 3, 4):
            start, ids, lost, crashed, d, calls = crash_run(setup, st_exists, new_since, k)
            check("986j J1: %s, interrupted before write %d: no original row at or after the reader's start is lost%s"
                  % (label, k, "" if crashed else " (no interruption: completed)"), lost == [], str((start, sorted(ids), lost, calls)))
    # the narrowing order itself: state first (pending), then JSONL, then the final state
    start, ids, lost, crashed, d, calls = crash_run(dt.datetime(2022, 1, 1), True, jan23, 99)
    check("986j J1: narrowing writes pending state, JSONL, final state in that order", calls == ["POUL.json", "POUL.jsonl", "POUL.json"], str(calls))
    st_final = json.load(open(os.path.join(d, "_state", "POUL.json")))
    check("986j J1: the final state is the complete one for the new since", st_final["since"] == "2023-01-01" and st_final["stopped"] == "isLast", str(st_final))
    check("986j J1: widening writes the JSONL first, then the state",
          crash_run(jan23, True, dt.datetime(2022, 1, 1), 99)[5] == ["POUL.jsonl", "POUL.json"])
    check("986j J1: an equal since writes the JSONL first (no pending state needed)",
          crash_run(dt.datetime(2022, 1, 1), True, dt.datetime(2022, 1, 1), 99)[5] == ["POUL.jsonl", "POUL.json"])
    check("986j J1: a no-state store at the default start (2022-01-01) is not a narrowing: JSONL first",
          crash_run(dt.datetime(2022, 1, 1), False, dt.datetime(2022, 1, 1), 99)[5] == ["POUL.jsonl", "POUL.json"])
    # a crash after the pending state: narrowed start, old JSONL kept, and a rerun with the same since refetches
    start, ids, lost, crashed, d, calls = crash_run(dt.datetime(2022, 1, 1), True, jan23, 2)
    check("986j J1: after the pending-state crash the reader starts at the new since and the old rows are all still stored",
          crashed and start == "2023-01-01" and ids == {"1", "2", "4"}, str((start, ids)))
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        H.http_get = fake([[item(4, "20-Mar-2023 09:00"), item(3, "05-Jan-2023 09:00"), item(2, "01-Jan-2023 00:00")]])
        try:
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2023-01-01"])
        finally:
            H.http_get = o_get
    st_after = json.load(open(os.path.join(d, "_state", "POUL.json")))
    check("986j J1: a pending state is not treated as done: the rerun fetches and completes",
          "skipped" not in buf.getvalue() and rc == 0 and st_after["stopped"] == "isLast"
          and "3" in {json.loads(l)["id"] for l in open(os.path.join(d, "POUL.jsonl"), encoding="utf-8")}, buf.getvalue())
    # a first narrowed store with nothing stored: pending state first, so a crash never leaves a narrowed JSONL with no state
    d = tempfile.mkdtemp()
    o_wa = H.write_atomic
    seq = []
    def wa2(path, text):
        seq.append(os.path.basename(path))
        if len(seq) == 3:
            raise OSError("crash before the final state")
        return o_wa(path, text)
    H.write_atomic = wa2
    try:
        try:
            H.store(d, "POUL", dict(full), meta, jan23)
        except OSError:
            pass
    finally:
        H.write_atomic = o_wa
    check("986j J1: a first narrowed store crashed before its final state still has a state naming the new start",
          DCX._stored_since(d, "POUL") == "2023-01-01" and os.path.exists(os.path.join(d, "POUL.jsonl")), str(seq))
    # 986i behaviour kept: a plain missing state on a never-narrowed harvest reads as the DATA_START fallback
    d = tempfile.mkdtemp()
    H.store(d, "POUL", dict(full), meta, dt.datetime(2022, 1, 1))
    os.unlink(os.path.join(d, "_state", "POUL.json"))
    check("986i kept: no state on a full harvest leaves the reader with no start (fallback applies)", DCX._stored_since(d, "POUL") is None)
    # a first store with no earlier state still works
    d3 = tempfile.mkdtemp()
    H.store(d3, "POUL", {"1": H.to_row(item(1, "15-Jun-2022 09:00"))}, meta, dt.datetime(2022, 1, 1))
    check("986a G3: a first store writes its state", os.path.exists(os.path.join(d3, "_state", "POUL.json")))

    # G4: a requested ticker whose requests fail gives a nonzero status
    good = fake([[item(9, "10-Mar-2023 09:00")]])
    def flaky(url):
        if "FAIL" in url:
            raise OSError("down")
        return good(url)
    d = tempfile.mkdtemp()
    H.http_get = flaky
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "FAIL,POUL", "--out", d, "--pause", "0", "--since", "2023-01-01"])
        out = buf.getvalue()
        check("986a G4: one failed ticker among two: nonzero status, listed",
              rc == 4 and "FAILED tickers (1): FAIL" in out, str((rc, out)))
        check("986a G4: the completed ticker's file and state are preserved",
              os.path.exists(os.path.join(d, "_state", "POUL.json")) and os.path.exists(os.path.join(d, "POUL.jsonl")))
        check("986a G4: the failed ticker has no state", not os.path.exists(os.path.join(d, "_state", "FAIL.json")))
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc_all = H.main(["--tickers", "FAIL", "--out", tempfile.mkdtemp(), "--pause", "0"])
        check("986a G4: every requested ticker failing is nonzero too", rc_all == 4)
        H.http_get = good
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc_ok = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2023-01-01"])
        check("986a G4: a clean re-run (resume) returns 0", rc_ok == 0 and "skipped" in buf.getvalue(), buf.getvalue())
    finally:
        H.http_get = o_get


def test_986f_b_c():
    import contextlib
    import http.client
    import io
    import urllib.error
    # B: a truncated body (IncompleteRead) is retried, then leaves through OSError
    class Resp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            raise http.client.IncompleteRead(b"{", 10)
    o_open, o_opener = H.urllib.request.urlopen, None
    tries = []
    def urlopen(req, timeout=30):
        tries.append(1)
        return Resp()
    H.urllib.request.urlopen = urlopen
    try:
        sl = []
        err = None
        try:
            H.http_get("https://x/y", sleep=sl.append)
        except OSError as e:
            err = e
        except Exception as e:
            err = e
        check("986f B: IncompleteRead is retried 3 times and ends as OSError (not an escaping HTTPException)",
              isinstance(err, OSError) and len(tries) == 3 and sl == [2, 4, 8], str((type(err), len(tries), sl)))
        # main records the failed ticker and continues (exit 3), no crash
        o_get = H.http_get
        H.http_get = lambda u: o_get(u, sleep=lambda s: None)
        d = tempfile.mkdtemp()
        buf = io.StringIO()
        rc = None
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        except Exception as e:
            rc = "crash %r" % (e,)
        finally:
            H.http_get = o_get
        check("986f B: a truncated read fails its ticker through main (exit 4, listed), not a crash",
              rc == 4 and "FAILED tickers (1): POUL" in buf.getvalue(), str((rc, buf.getvalue()[-200:])))
    finally:
        H.urllib.request.urlopen = o_open
    # C: one pause between EVERY pair of consecutive requests, across lookups, pages and tickers
    events = []
    items = [{"id": 62, "symbol": "POUL", "market": "CASE"}, {"id": 63, "symbol": "ZZZ", "market": "CASE"}]
    g = fake([[item(1, "01-Mar-2023 09:00")], [item(2, "02-Feb-2023 09:00")]], search_items=items)
    def rec(url, **kw):
        events.append(("get", url.rsplit("/", 1)[-1][:30]))
        return g(url)
    o_get, o_sleep = H.http_get, H.time.sleep
    H.http_get = rec
    H.time.sleep = lambda x: events.append(("sleep", x))
    try:
        d = tempfile.mkdtemp()
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "POUL,ZZZ", "--out", d, "--pause", "0.25"])
    finally:
        H.http_get, H.time.sleep = o_get, o_sleep
    kinds = [e[0] for e in events]
    gets = kinds.count("get")
    check("986f C: the run made lookup+2 pages for each of two tickers", rc == 0 and gets == 6, str((rc, events)))
    check("986f C: every request except the first is preceded by exactly one pause (lookup to page, page to page, ticker to ticker)",
          kinds[0] == "get" and all(kinds[i] != kinds[i + 1] for i in range(len(kinds) - 1)) and kinds.count("sleep") == gets - 1
          and kinds[-1] == "get", str(events))
    check("986f C: the pause is the --pause value", all(e[1] == 0.25 for e in events if e[0] == "sleep"), str(events))
    # harvest_ticker alone: no page-level delay on top of the throttle
    ev2 = []
    H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1),
                     lambda u, **k: (ev2.append("get"), fake([[item(1, "01-Mar-2023 09:00")], [item(2, "02-Feb-2023 09:00")]])(u))[1],
                     sleep=lambda x: ev2.append("sleep"), pause=0.5)
    check("986f C: one delay per request gap, none duplicated at page level (3 requests, 2 pauses)",
          ev2 == ["get", "sleep", "get", "sleep", "get"], str(ev2))


def test_986h_findings():
    import io
    import urllib.error
    import re
    def run_with(code):
        n, sl = [], []
        def urlopen(req, timeout=30):
            n.append(1)
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b""))
        o = H.urllib.request.urlopen
        H.urllib.request.urlopen = urlopen
        err = None
        try:
            H.http_get("https://x/y", sleep=sl.append)
        except Exception as e:
            err = e
        finally:
            H.urllib.request.urlopen = o
        return err, len(n), sl
    for code in (400, 422, 410, 499):
        err, n, sl = run_with(code)
        check("986h H3: HTTP %d is tried once, no sleep, leaves as OSError" % code,
              isinstance(err, OSError) and not isinstance(err, H.Fatal) and n == 1 and sl == [], str((err, n, sl)))
    for code in (401, 403, 404):
        err, n, sl = run_with(code)
        check("986h H3: HTTP %d is still Fatal, one attempt" % code,
              isinstance(err, H.Fatal) and n == 1 and sl == [], str((err, n, sl)))
    for code in (500, 503, 408, 429):
        err, n, sl = run_with(code)
        check("986h H3: HTTP %d (5xx, 408, 429 are retryable: my choice) retries 3 times" % code,
              isinstance(err, OSError) and n == 3 and sl == [2, 4, 8], str((err, n, sl)))
    # main: a 400 for one ticker is recorded as failed (exit 3) and the run continues
    # H2: README full-history command carries an explicit earlier --since and a separate --out
    here = os.path.dirname(os.path.abspath(__file__))
    txt = open(os.path.join(here, "..", "docs", "disclosure_harvest", "README.md"), encoding="utf-8").read()
    m = re.search(r"harvest_mubasher_announcements\.py --tickers POUL --since (\S+) --out (\S+) --force", txt)
    check("986h H2: README shows a full-history POUL command with an explicit early --since and a separate --out",
          bool(m) and m.group(1) < "2022-01-01" and "ann2" not in m.group(2), str(m and m.groups()))
    check("986h H2: README no longer says a pull with no --since read 813 rows",
          "full pull of POUL with no" not in txt, "")


def main():
    _guard(test_parse_and_text)
    _guard(test_harvest)
    _guard(test_store)
    _guard(test_table)
    _guard(test_http_guard)
    _guard(test_981_fixes)
    _guard(test_986a_fixes)
    _guard(test_986b_f2_out_created_first)
    _guard(test_986f_b_c)
    _guard(test_986h_findings)
    _guard(test_986i_tempdirs_removed_even_on_failure)
    left = [d for d in _MADE if os.path.exists(d)]
    check("986i-2: no temporary directory is left after the suite", not left, str(left[:3]))
    print("test_harvest_mubasher_announcements: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
