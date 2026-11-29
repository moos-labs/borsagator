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
    # 1005i i-1: a non-boolean isLast fails the ticker; Boolean false keeps paging, true completes
    for bad in ("false", "true", 0, 1, None, [], {}):
        def get_bad(url, bad=bad):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            return {"data": {"content": [item(1, "01-Jan-2023 09:00")], "totalElements": 9, "isLast": bad}}
        try:
            H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get_bad, sleep=lambda s_: None)
            raised = False
        except OSError:
            raised = True
        check("1005i i-1: isLast=%r is refused (OSError, no completion)" % (bad,), raised)
    rows, m = run([[item(1, "01-Jan-2023 09:00")], [item(2, "01-Jan-2023 08:00")]])
    check("1005i i-1: Boolean false pages on, Boolean true completes", m["pages_read"] == 2 and m["stopped"] == "isLast" and sorted(rows) == ["1", "2"], str(m))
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


def test_1005r_review_r2_year_counts_undated_row():
    rows = [{"id": "99"}, {"id": "1", "date": "15-Jun-2023 10:00"}, {"id": "2", "date": None},
            {"id": "3", "date": "x"}, {"id": "4", "date": "01-Jan-2022 09:00"}]
    try:
        yc = H.year_counts(rows)
    except KeyError as e:
        yc = "KeyError %s" % e
    check("1005r-review r-2: rows without a date, with a null or an unparseable date add no year count, no KeyError",
          yc == {2022: 1, 2023: 1}, str(yc))


def test_1005n_n1_store_non_ascii_digit_ids():
    """1005n n-1: ids that pass str.isdigit() but not int() (superscript, circled digits) do not
    raise out of store(); ASCII-digit ids still sort numerically, the others sort last (as 0)."""
    d = tempfile.mkdtemp()
    since = dt.datetime(2022, 1, 1)
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 4,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    ids = ["5", "\u00b2", "12", "\u2460"]
    rows = {i: H.to_row(dict(item(5, "01-Jan-2023 09:00"), id=i)) for i in ids}
    try:
        o, st = H.store(d, "POUL", rows, meta, since)
        got = [r["id"] for r in o]
    except ValueError as e:
        got = "ValueError %s" % e
    check("1005n n-1: store does not raise and sorts ASCII ids first, descending",
          isinstance(got, list) and got[:2] == ["12", "5"] and set(got[2:]) == {"\u00b2", "\u2460"}, str(got))
    check("1005n n-1: _id_sort_key", H._id_sort_key("007") == 7 and H._id_sort_key("\u00b2") == 0
          and H._id_sort_key("x") == 0)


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


def test_1005a_harvest():
    import contextlib
    import io
    # 2: an ordering failure must not stop as complete
    pages = [[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00"), item(7, "02-Jan-2022 09:00")],
             [item(6, "09-Mar-2023 09:00")]]
    rows, m = run(pages)
    check("1005a-2: an ordering failure with an old item does not stop at that page",
          m["order_ok"] is False and m["stopped"] != "reached before --since" and m["pages_read"] == 2, str(m))
    check("1005a-2: the later page's newer item is kept", "6" in rows and "7" in rows and "8" not in rows, str(sorted(rows)))
    _, m = run([[item(9, "10-Mar-2023 09:00"), item(8, "31-Dec-2021 09:00")], [item(6, "09-Mar-2023 09:00")]])
    check("1005a-2: in-order data still stops at the first old item", m["stopped"] == "reached before --since" and m["pages_read"] == 1, str(m))
    # 3: a kill between the data write and the state write must refetch
    d = tempfile.mkdtemp()
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 3,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    H.store(d, "POUL", {"1": H.to_row(item(1, "15-Jun-2022 09:00")), "2": H.to_row(item(2, "01-Jan-2023 00:00"))},
            meta, dt.datetime(2022, 1, 1))
    state = os.path.join(d, "_state", "POUL.json")
    check("1005a-3: a completed store wrote its state", os.path.exists(state))
    arch = os.path.join(d, "POUL.jsonl")
    state_text = open(state).read()
    arch_text = open(arch).read()
    o_get = H.http_get
    o_w = H.write_atomic
    def interrupted(fail_at):
        """store() with the fail_at-th POUL.json write (1 = store-pending, 2 = final state) failing."""
        n = [0]
        def killed(path, text):
            if path.endswith("POUL.json"):
                n[0] += 1
                if n[0] == fail_at:
                    raise OSError("killed on state write %d" % fail_at)
            return o_w(path, text)
        H.write_atomic = killed
        try:
            try:
                H.store(d, "POUL", {"3": H.to_row(item(3, "05-Jan-2023 09:00"))}, meta, dt.datetime(2023, 1, 1))
            except OSError:
                pass
        finally:
            H.write_atomic = o_w
        return n[0]
    def rerun():
        H.http_get = fake([[item(3, "05-Jan-2023 09:00"), item(2, "01-Jan-2023 00:00"), item(1, "15-Jun-2022 09:00")]])
        try:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01"])
        finally:
            H.http_get = o_get
        return buf.getvalue()
    # 1005v v-5 (a): failure BEFORE the store-pending write: nothing changed, the unchanged old marker stays
    reached = interrupted(1)
    check("1005v v-5: the failure hit the first state write (store-pending)", reached == 1)
    check("1005v v-5: failing before store-pending leaves the old marker and the archive unchanged",
          os.path.exists(state) and open(state).read() == state_text and open(arch).read() == arch_text)
    # (b): store-pending and the archive written, the FINAL state write fails
    reached = interrupted(2)
    check("1005v v-5: the failure hit the second state write (the final state)", reached == 2)
    st_after = json.load(open(state))
    check("1005v v-5: after the archive replacement the retained state is store-pending with the narrowed since",
          st_after.get("stopped") == "store-pending" and st_after.get("since") == "2023-01-01", str(st_after))
    check("1005v v-5: the archive was replaced (the 2022 row is gone)", open(arch).read() != arch_text and "15-Jun-2022" not in open(arch).read())
    out_b = rerun()
    check("1005a-3 / 1005v v-5: the next run with the old --since refetches, not skips", "skipped" not in out_b, out_b)
    # 4: an OSError for one ticker exits nonzero; full success is still 0
    d = tempfile.mkdtemp()
    def boom(url):
        raise OSError("down")
    H.http_get = boom
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get
    check("1005a-4: a ticker that fails with OSError makes the run exit nonzero and is listed",
          rc != 0 and "INCOMPLETE" in buf.getvalue() and "POUL" in buf.getvalue(), buf.getvalue())
    d = tempfile.mkdtemp()
    H.http_get = fake([[item(3, "05-Jan-2023 09:00")]])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get
    check("1005a-4: full success still exits 0", rc == 0, str(rc))


def test_1005d_f6_table_in_fresh_out():
    import io, contextlib
    out = os.path.join(tempfile.mkdtemp(), "fresh", "ann")      # does not exist yet
    tbl = os.path.join(out, "table.tsv")
    o_get = H.http_get
    H.http_get = lambda u, **k: {"data": {"companies": {"items": []}}}     # no CASE id for any ticker
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc = H.main(["--tickers", "NOPE", "--out", out, "--pause", "0", "--table", tbl])
    finally:
        H.http_get = o_get
    check("1005d F6: a ticker with no CASE id and a fresh --out still writes the reason-only table",
          os.path.exists(tbl) and "NOPE" in open(tbl).read(), "rc=%r" % rc)


def test_1005e():
    import contextlib
    import io
    import http.client
    import urllib.request
    # e-1: redirect targets must be https
    h = H._HttpsOnlyRedirect()
    rq = urllib.request.Request("https://english.mubasher.info/x")
    try:
        h.redirect_request(rq, io.BytesIO(b""), 302, "Found", {}, "http://evil.example/x"); refused = False
    except H.Fatal:
        refused = True
    check("1005e e-1: a redirect to http is refused", refused)
    try:
        h.redirect_request(rq, io.BytesIO(b""), 302, "Found", {}, "HTTP://evil.example/x"); refused2 = False
    except H.Fatal:
        refused2 = True
    check("1005e e-1: the scheme check is case-insensitive", refused2)
    ok = h.redirect_request(rq, io.BytesIO(b""), 302, "Found", {}, "https://english.mubasher.info/y")
    check("1005e e-1: a redirect to https is followed", ok is not None and ok.full_url == "https://english.mubasher.info/y")
    check("1005e e-1: http_get uses the https-only opener",
          any(isinstance(x, H._HttpsOnlyRedirect) for x in H._opener.handlers))
    # e-2: IncompleteRead is retried like other transient read failures
    class _R:
        def __init__(self, raw): self.raw = raw
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return self.raw
    calls = []
    class _O:
        def open(self, req, timeout=30):
            calls.append(1)
            if len(calls) < 3:
                raise http.client.IncompleteRead(b"par", 10)
            return _R(b'{"data": {}}')
    o_op = H._opener
    H._opener = _O()
    try:
        got = H.http_get("https://english.mubasher.info/x", sleep=lambda s: None)
    finally:
        H._opener = o_op
    check("1005e e-2: two IncompleteReads are retried and the third attempt succeeds", got == {"data": {}} and len(calls) == 3, str((got, calls)))
    class _O2:
        def open(self, req, timeout=30):
            raise http.client.IncompleteRead(b"", 5)
    H._opener = _O2()
    try:
        try:
            H.http_get("https://english.mubasher.info/x", sleep=lambda s: None); err = None
        except OSError as e:
            err = e
    finally:
        H._opener = o_op
    check("1005e e-2: a persistent IncompleteRead ends as OSError (the ticker-failure path)", err is not None)
    # e-3: malformed pages fail the ticker with no completion state; a valid empty page is accepted
    for label, payload in (("data null", {"data": None}), ("empty object", {}), ("content null", {"data": {"content": None}}),
                           ("content not a list", {"data": {"content": {}}})):
        def get(url, _p=payload):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            return _p
        try:
            H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get, sleep=lambda s: None); e3 = None
        except OSError as e:
            e3 = e
        check("1005e e-3: a %s page is a failure, not an empty page" % label, e3 is not None)
        d = tempfile.mkdtemp()
        o_get = H.http_get; H.http_get = get
        try:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.http_get = o_get
        check("1005e e-3: %s: run exits nonzero, no completion state, no archive" % label,
              rc != 0 and not os.path.exists(os.path.join(d, "_state", "POUL.json"))
              and "INCOMPLETE" in buf.getvalue(), str((rc, buf.getvalue(), os.listdir(d))))
    rows, m = run([[]])
    check("1005e e-3: a valid content: [] stays an accepted empty page", rows == {} and m["stopped"] == "empty page", str(m))


def test_1005f_f1():
    import contextlib, io
    good = {"id": "9", "title": "t", "date": "10-Jun-2023 09:00"}
    def mk(items_for):
        seq = []
        def get(url):
            if "/search/global" in url:
                seq.append("POUL" if "POUL" in url else "TMGH")
                return {"data": {"companies": {"items": [{"id": 62, "symbol": seq[-1], "market": "CASE"}]}}}
            return {"data": {"content": items_for(seq[-1]), "totalElements": 1, "isLast": True}}
        return get
    for label, bad in (("null", None), ("a string", "x"), ("a list", [])):
        get = mk(lambda _s, _b=bad: [_b])
        try:
            H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get, sleep=lambda s: None); err = None
        except OSError as e:
            err = e
        check("1005f f-1: a %s item in content is an OSError, not an AttributeError" % label, err is not None)
    d = tempfile.mkdtemp()
    o_get = H.http_get
    H.http_get = mk(lambda s: [None] if s == "POUL" else [good])
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL,TMGH", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get
    check("1005f f-1: the batch continues past the malformed ticker (OSError path: exit 4, POUL is also INCOMPLETE)",
          rc == 4 and "INCOMPLETE tickers (1): POUL" in buf.getvalue(), str((rc, buf.getvalue())))
    check("1005f f-1: the next ticker was stored", os.path.exists(os.path.join(d, "TMGH.jsonl")), str(os.listdir(d)))


def test_1005g_types_and_search_structure():
    # g-1: a wrong-typed field is a malformed response (OSError); missing or null keeps its default
    for bad in ({"id": "1", "headline": 42}, {"id": "1", "description": ["x"]},
                {"id": "1", "date": 20230101}, {"id": "1", "dateTime": {}}, {"id": {"a": 1}}):
        try:
            H.to_row(bad); raised = False
        except OSError:
            raised = True
        check("1005g g-1: malformed field raises OSError: %s" % bad, raised)
    r = H.to_row({"id": "1", "headline": None, "date": None})
    check("1005g g-1: missing or null fields keep their defaults",
          r["headline"] == "" and r["date"] == "" and H.to_row({"id": 5})["id"] == "5")
    # g-2: lookup_cid validates the search response before selecting matches
    def sr(items=None, raw=None):
        return lambda url: raw if raw is not None else {"data": {"companies": {"items": items}}}
    for label, raw in (("items a dict", {"data": {"companies": {"items": {"a": 1}}}}),
                       ("items a string", {"data": {"companies": {"items": "x"}}}),
                       ("companies a list", {"data": {"companies": []}}),
                       ("data a string", {"data": "x"}),
                       ("an entry that is not an object", {"data": {"companies": {"items": ["x"]}}})):
        try:
            H.lookup_cid("POUL", H.BASE, sr(raw=raw)); raised = False
        except OSError:
            raised = True
        check("1005g g-2: malformed search response (%s) raises OSError" % label, raised)
    check("1005g g-2: a valid empty items list is an accepted no-match",
          H.lookup_cid("POUL", H.BASE, sr(items=[])) is None)
    for label, raw in (("an empty object", {}), ("data null", {"data": None}), ("companies null", {"data": {"companies": None}}),
                       ("items null", {"data": {"companies": {"items": None}}}), ("data missing", {"x": 1}),
                       ("companies missing", {"data": {}}), ("items missing", {"data": {"companies": {}}}),
                       ("top level not an object", [])):
        try:
            H.lookup_cid("POUL", H.BASE, sr(raw=raw)); raised = False
        except OSError:
            raised = True
        check("1005h g-2: a missing or null level (%s) raises OSError, not a no-match" % label, raised)
    # main(): a ticker with a missing level is incomplete (exit 3), not omitted with exit 0
    import contextlib, io
    o_get = H.http_get
    H.http_get = lambda url, **k: {}
    d = tempfile.mkdtemp()
    try:
        with contextlib.redirect_stdout(io.StringIO()) as _b:
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--force"])
    finally:
        H.http_get = o_get
    check("1005h g-2: main returns 4 with the ticker INCOMPLETE for a {} search response (OSError path)", rc == 4 and "INCOMPLETE tickers (1): POUL" in _b.getvalue(), "%s %s" % (rc, _b.getvalue()))
    for label, bad_id in (("missing", "<absent>"), ("null", None), ("bool", True), ("zero", 0), ("negative", -3),
                          ("a float", 6.5), ("a list", [62]), ("an empty string", ""), ("a non-digit string", "6x"),
                          ("a non-ASCII digit", "\u00b2")):
        ent = {"symbol": "POUL", "market": "CASE"}
        if bad_id != "<absent>":
            ent["id"] = bad_id
        try:
            H.lookup_cid("POUL", H.BASE, sr(items=[ent])); raised = False
        except OSError:
            raised = True
        check("1005j j-1: a selected entry with %s id raises OSError" % label, raised)
    check("1005j j-1: valid ids are returned unchanged (int and digit string)",
          H.lookup_cid("POUL", H.BASE, sr(items=[{"id": 62, "symbol": "POUL", "market": "CASE"}])) == 62
          and H.lookup_cid("POUL", H.BASE, sr(items=[{"id": "62", "symbol": "POUL", "market": "CASE"}])) == "62")
    check("1005j j-1: an invalid id on a NON-matching entry is ignored",
          H.lookup_cid("POUL", H.BASE, sr(items=[{"symbol": "ZZZ", "market": "CASE"}, {"id": 62, "symbol": "POUL", "market": "CASE"}])) == 62)
    # main(): the bad ticker is incomplete, the batch continues, and the table is written
    import contextlib, io
    def _get(url, **k):
        if "/search/global" in url:
            if "AAA" in url:
                return {"data": {"companies": {"items": [{"symbol": "AAA", "market": "CASE"}]}}}
            return {"data": {"companies": {"items": [{"id": 12, "symbol": "BBB", "market": "CASE"}]}}}
        return {"data": {"content": [item(1, "01-Mar-2023 09:00")], "totalElements": 1, "isLast": True}}
    o_get = H.http_get
    H.http_get = _get
    d = tempfile.mkdtemp()
    tbl = os.path.join(d, "t.tsv")
    try:
        with contextlib.redirect_stdout(io.StringIO()) as _b:
            rc = H.main(["--tickers", "AAA,BBB", "--out", d, "--pause", "0", "--force", "--table", tbl])
    finally:
        H.http_get = o_get
    check("1005j j-1: main continues after the bad id: exit 4 (OSError path), AAA incomplete, BBB stored, table written",
          rc == 4 and "INCOMPLETE tickers (1): AAA" in _b.getvalue() and os.path.exists(os.path.join(d, "BBB.jsonl"))
          and os.path.exists(tbl), "%s %s" % (rc, _b.getvalue()))
    check("1005g g-2: a valid CASE match is still selected",
          H.lookup_cid("POUL", H.BASE, sr(items=[{"id": 62, "symbol": H.ALIASES.get("POUL", "POUL"), "market": "CASE"}])) == 62)


def test_1005s_store_failure_continues():
    import contextlib, io
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "POUL.jsonl"))            # unreadable as a file: open() raises IsADirectoryError (OSError)
    os.makedirs(os.path.join(d, "_state"))
    sp = os.path.join(d, "_state", "POUL.json")
    open(sp, "w").write(json.dumps({"since": "2020-01-01", "stopped": "isLast"}))   # old marker, different --since
    tbl = os.path.join(d, "table.tsv")
    o_get = H.http_get
    seen = []
    def get(url):
        seen.append(url)
        return fake([[item(1, "10-Jun-2023 09:00")]])(url)
    H.http_get = get
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01", "--table", tbl])
    finally:
        H.http_get = o_get
    out = buf.getvalue()
    check("1005s s-1: a store failure does not raise out of main, the ticker is listed incomplete, rc 3",
          rc == 3 and "INCOMPLETE tickers (1): POUL" in out and "store failed" in out, "rc=%r %s" % (rc, out[-300:]))
    check("1005s s-1: --table is still written after the failed ticker", os.path.exists(tbl) and "POUL" in open(tbl).read())
    check("1005s s-1: a read failure happens before anything is written, the old marker still describes the untouched data",
          os.path.exists(sp))
    # a failure DURING the data write: the marker was removed first, so the re-run retries
    d3 = tempfile.mkdtemp()
    os.makedirs(os.path.join(d3, "_state"))
    sp3 = os.path.join(d3, "_state", "POUL.json")
    open(sp3, "w").write(json.dumps({"since": "2020-01-01", "stopped": "isLast"}))
    o_w = H.write_atomic
    def boom(path, text):
        raise OSError("disk full")
    H.write_atomic = boom
    H.http_get = fake([[item(1, "10-Jun-2023 09:00")]])
    buf3 = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf3):
            rc3 = H.main(["--tickers", "POUL", "--out", d3, "--pause", "0", "--since", "2022-01-01"])
    finally:
        H.write_atomic = o_w
        H.http_get = o_get
    check("1005s s-1 / 1005v v-5: a write failure marks the ticker incomplete (rc 3, storage-only) and, failing before store-pending, the unchanged old marker stays",
          rc3 == 3 and "store failed" in buf3.getvalue() and json.load(open(sp3)) == {"since": "2020-01-01", "stopped": "isLast"}, "rc=%r %s" % (rc3, buf3.getvalue()[-200:]))
    # a later ticker still runs: two tickers, the first fails to store, the second is stored
    d2 = tempfile.mkdtemp()
    os.makedirs(os.path.join(d2, "POUL.jsonl"))
    H.http_get = fake([[item(1, "10-Jun-2023 09:00")]], search_items=[{"id": 62, "symbol": "POUL", "market": "CASE"},
                                                                       {"id": 63, "symbol": "ABCD", "market": "CASE"}])
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc2 = H.main(["--tickers", "POUL,ABCD", "--out", d2, "--pause", "0", "--since", "2022-01-01"])
    finally:
        H.http_get = o_get
    out2 = buf.getvalue()
    check("1005s s-1: the batch reports both tickers (POUL failed, later ticker processed)",
          rc2 == 3 and "ABCD:" in out2 and "POUL: store failed" in out2, out2[-500:])


def test_1005p_findings():
    import contextlib, io
    # p-1: closing block tags are text boundaries; inline tags stay joined
    t, _ = H.html_to_text("<div>Net profit</div>EGP 100")
    check("1005p p-1: a closing div separates 'Net profit' and 'EGP 100'", t == "Net profit\nEGP 100", repr(t))
    t, _ = H.html_to_text("<p>one</p>two<ul><li>x</li>y</ul><table><tr><td>a</td></tr>b</table>")
    check("1005p p-1: closing p, li and tr separate the text", t.split("\n") == ["one", "two", "x", "y", "a", "b"], repr(t))
    t, _ = H.html_to_text("pro<b>fit</b> and <span>a</span><i>b</i>")
    check("1005p p-1: inline tags stay joined", t == "profit and ab", repr(t))
    # p-2: a completed state without its archive is refetched, never read as zero counts
    d = tempfile.mkdtemp()
    args = ["--tickers", "POUL", "--out", d, "--pause", "0", "--since", "2022-01-01"]
    o_get = H.http_get
    try:
        calls = []
        H.http_get = fake([[item(1, "10-Jun-2023 09:00")]], calls=calls)
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(args)
        first = len(calls)
        calls[:] = []
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(args)
        both = len(calls)
        os.remove(os.path.join(d, "POUL.jsonl"))
        r = H.count_row(d, "POUL")
        calls[:] = []
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(args)
        refetched = len(calls)
        exists_again = os.path.isfile(os.path.join(d, "POUL.jsonl"))
    finally:
        H.http_get = o_get
    check("1005p p-2: state and archive both present -> skipped (no HTTP calls)", first > 0 and both == 0, str((first, both)))
    check("1005p p-2: the table row for a state without its archive carries a reason and no counts",
          r.get("rows_since_2022") is None and "archive missing" in r["stop_reason"], str(r))
    check("1005p p-2: archive missing -> the ticker is refetched and the archive is back", refetched > 0 and exists_again, str((refetched, exists_again)))


def test_1005t_t2_count_table_unreadable_archive():
    import contextlib, io
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "_state"))
    for sym in ("POUL", "GOOD"):
        open(os.path.join(d, "_state", sym + ".json"), "w").write(json.dumps({"since": "2022-01-01", "stopped": "isLast", "cid": 7, "pages_read": 1}))
        open(os.path.join(d, sym + ".jsonl"), "w").write(json.dumps({"id": 1, "date": "10-Jun-2023 09:00"}) + "\n")
    real = H.load_existing
    def flaky(path):
        if os.path.basename(path) == "POUL.jsonl":
            raise PermissionError(13, "Permission denied", path)
        return real(path)
    H.load_existing = flaky
    try:
        r = H.count_row(d, "POUL")
        g = H.count_row(d, "GOOD")
        tbl = os.path.join(d, "table.tsv")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            H.write_table(d, ["POUL", "GOOD"], tbl)
        text = open(tbl).read() if os.path.exists(tbl) else ""
    finally:
        H.load_existing = real
    check("1005t t-2: an unreadable archive gives a reason-only row with blank counts, no raise",
          "archive unreadable" in r["stop_reason"] and r.get("rows_since_2022") is None and r.get("n_2023") is None, str(r))
    check("1005t t-2: a readable archive keeps its counts", g.get("rows_since_2022") == 1 and g.get("n_2023") == 1, str(g))
    check("1005t t-2: the table is written with both tickers (the failed one carries its reason)",
          "POUL" in text and "GOOD" in text and "archive unreadable" in text, text)
    # end to end: --force reaches store() (read failure, caught as s-1) and the requested --table is still written
    d2 = tempfile.mkdtemp()
    os.makedirs(os.path.join(d2, "_state"))
    open(os.path.join(d2, "_state", "POUL.json"), "w").write(json.dumps({"since": "2022-01-01", "stopped": "isLast", "cid": 7}))
    open(os.path.join(d2, "POUL.jsonl"), "w").write(json.dumps({"id": 1, "date": "10-Jun-2023 09:00"}) + "\n")
    tbl2 = os.path.join(d2, "t.tsv")
    o_get = H.http_get
    H.http_get = fake([[item(1, "10-Jun-2023 09:00")]])
    H.load_existing = flaky
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "POUL", "--out", d2, "--pause", "0", "--since", "2022-01-01", "--force", "--table", tbl2])
    except OSError as e:
        rc, buf = "raised %r" % e, io.StringIO()
    finally:
        H.http_get = o_get
        H.load_existing = real
    check("1005t t-2: --force with an unreadable archive and --table: no raise, rc 3, table written with the reason",
          rc == 3 and os.path.exists(tbl2) and "archive unreadable" in open(tbl2).read(), "rc=%r %s" % (rc, buf.getvalue()[-200:]))


def test_1005u_invalid_state_is_per_ticker():
    """1005u u-1: a completion state that is not an object, or cannot be read, is a per-ticker failure."""
    import contextlib, io
    good = json.dumps({"since": "2022-01-01", "stopped": "isLast", "cid": 7, "pages_read": 1})
    def mk(kind):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "_state"))
        open(os.path.join(d, "GOOD.jsonl"), "w").write(json.dumps({"id": 1, "date": "10-Jun-2023 09:00"}) + "\n")
        open(os.path.join(d, "_state", "GOOD.json"), "w").write(good)
        sp = os.path.join(d, "_state", "POUL.json")
        if kind == "list":
            open(sp, "w").write("[]")
        elif kind == "dir":
            os.makedirs(sp)                       # open() raises IsADirectoryError (an OSError)
        elif kind == "corrupt":
            open(sp, "w").write("{")
        open(os.path.join(d, "POUL.jsonl"), "w").write("")
        return d
    for kind, word in (("list", "not a JSON object"), ("dir", "unreadable"), ("corrupt", "invalid")):
        d = mk(kind)
        r = H.count_row(d, "POUL")
        check("1005u u-1: count_row with a %s state gives a reason-only row, blank counts, no raise" % kind,
              word in r["stop_reason"] and r.get("rows_since_2022") is None and r.get("n_2023") is None, str(r))
        check("1005u u-1: a valid state keeps its counts", H.count_row(d, "GOOD").get("rows_since_2022") == 1)
        seen = []
        o_get = H.http_get
        def get(url, seen=seen):
            seen.append(url)
            return fake([[item(1, "10-Jun-2023 09:00")]])(url)
        H.http_get = get
        tbl = os.path.join(d, "table.tsv")
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = H.main(["--tickers", "POUL,GOOD", "--out", d, "--pause", "0", "--since", "2022-01-01", "--table", tbl])
        except Exception as e:                     # must not escape main
            rc, buf = "raised %s" % type(e).__name__, io.StringIO()
        finally:
            H.http_get = o_get
        out = buf.getvalue()
        check("1005u u-1: main (%s state) does not raise, the bad ticker is treated as no marker, GOOD is skipped, the table is written" % kind,
              isinstance(rc, int) and "GOOD: skipped" in out and "treated as no completion marker" in out and os.path.exists(tbl)
              and "GOOD" in open(tbl).read(), "rc=%r %s" % (rc, out[-300:]))
        check("1005u u-1: the bad ticker was fetched again (a request was made) and GOOD was not", len(seen) > 0 and all("GOOD" not in u for u in seen), str(seen[:2]))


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
    _guard(test_1005u_invalid_state_is_per_ticker)
    _guard(test_1005t_t2_count_table_unreadable_archive)
    _guard(test_1005p_findings)
    _guard(test_1005g_types_and_search_structure)
    _guard(test_1005e)
    _guard(test_1005f_f1)
    _guard(test_1005d_f6_table_in_fresh_out)
    _guard(test_1005n_n1_store_non_ascii_digit_ids)
    _guard(test_1005r_review_r2_year_counts_undated_row)
    _guard(test_1005a_harvest)
    _guard(test_1005s_store_failure_continues)
    left = [d for d in _MADE if os.path.exists(d)]
    check("986i-2: no temporary directory is left after the suite", not left, str(left[:3]))
    print("test_harvest_mubasher_announcements: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
