#!/usr/bin/env python3
"""Offline tests for harvest_mubasher_announcements (fixed synthetic pages)."""
import datetime as dt
import atexit
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import urllib.parse

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harvest_mubasher_announcements as H  # noqa: E402

PASSED = FAILED = 0
_TEMP_DIRS = []
def tempdir():
    d = tempfile.TemporaryDirectory()
    _TEMP_DIRS.append(d)
    return d.name
def _cleanup_tempdirs():
    for d in reversed(_TEMP_DIRS):
        d.cleanup()
atexit.register(_cleanup_tempdirs)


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
        return {"data": {"content": content, "totalElements": sum(len(c) for c in pages),   # 1006y F2: a consistent feed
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
    def _get0(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
        return {"data": {"content": [], "totalElements": 0, "isLast": True}}
    rows, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), _get0, sleep=lambda s: None)
    check("empty page stops", m["stopped"] == "empty page" and rows == {})
    def _get99(url):    # 1006u F4: totalElements=99 is not met by 0 items, so isLast alone no longer verifies
        if "/search/global" in url:
            return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
        return {"data": {"content": [], "totalElements": 99, "isLast": True}}
    rows, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), _get99, sleep=lambda s: None)
    check("empty page contradicting totalElements is unverified", m["stopped"] == H.UNVERIFIED_EMPTY and rows == {}, str(m))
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
    # 1006o o-16: the exact query value, so a dropped alias (query=FAITA) cannot pass the check
    _q = urllib.parse.parse_qs(urllib.parse.urlsplit(calls[0]).query).get("query")
    check("FAITA looked up as FAIT", _q == ["FAIT"], calls[0])


def test_1006j_acquired_from_precedes_first_request():
    seen = []
    base_get = fake([[item(1, "03-Jan-2023 09:00")]])
    def get(url, *a, **k):
        if not seen:
            seen.append(dt.datetime.now(dt.timezone.utc))
        return base_get(url, *a, **k)
    rows, meta = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get, sleep=lambda s: None)
    acq = dt.datetime.fromisoformat(meta["acquired_from"])
    check("1006j j-2: acquired_from is taken before the first request", acq.tzinfo is not None and acq <= seen[0], str((acq, seen)))
    d = tempdir()
    o, st = H.store(d, "POUL", rows, meta, dt.datetime(2022, 1, 1))
    stored = json.load(open(os.path.join(d, "_state", "POUL.json")))
    check("1006j j-2: the state keeps acquired_from and finished_at separately, acquired_from not later",
          stored["acquired_from"] == meta["acquired_from"] and "finished_at" in stored
          and dt.datetime.fromisoformat(stored["acquired_from"]) <= dt.datetime.fromisoformat(stored["finished_at"]), str(stored))


def test_store():
    d = tempdir()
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
    d = tempdir()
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
    d = tempdir()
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
    d = tempdir()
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
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    rows = [H.to_row(item(1, "31-Dec-2021 23:59")), H.to_row(item(2, "01-Jan-2022 00:00")),
            H.to_row(item(3, "03-Jan-2023 09:00")), H.to_row(item(4, "garbage"))]
    open(os.path.join(d, "POUL.jsonl"), "w", encoding="utf-8").write("".join(json.dumps(r) + "\n" for r in rows))
    json.dump({"cid": 62, "total_elements": 4, "pages_read": 1, "order_ok": True, "undated": 1,
               "stopped": "isLast", "since": "2021-01-01"}, open(os.path.join(d, "_state", "POUL.json"), "w"))
    r = H.count_row(d, "POUL")
    check("981 F4: rows_since_2022 counts only rows on/after 2022-01-01",
          r["rows_since_2022"] == 2 and r["n_2022"] == 1 and r["n_2023"] == 1, str(r))


def test_1006a_f1_f2():
    import io, contextlib
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 2,
            "order_ok": True, "stopped": "isLast", "undated": 0}
    # F1: an interrupted narrower run leaves no state that could skip the ticker
    d = tempdir()
    rows = {"1": H.to_row(item(1, "01-Jan-2022 09:00")), "2": H.to_row(item(2, "01-Jan-2023 09:00"))}
    H.store(d, "POUL", rows, meta, dt.datetime(2022, 1, 1))
    sp = os.path.join(d, "_state", "POUL.json")
    check("1006a F1: the --since 2022 state is stored", json.load(open(sp))["since"] == "2022-01-01")
    o_wa = H.write_atomic
    def boom(path, text):
        if path.endswith("POUL.jsonl"):
            raise OSError("interrupted")
        return o_wa(path, text)
    H.write_atomic = boom
    try:
        try:
            H.store(d, "POUL", {"3": H.to_row(item(3, "02-Jan-2023 09:00"))}, meta, dt.datetime(2023, 1, 1)); raised = False
        except OSError:
            raised = True
    finally:
        H.write_atomic = o_wa
    check("1006a F1: the interrupted narrowing run raised", raised)
    check("1006a F1: no completion state survives the interruption", (not os.path.exists(sp) or json.load(open(sp)).get("stopped") == "store-pending"))   # 1006p A1: store-pending, never a completion state
    # 1006k M-minor: the interruption leaves a recoverable in-progress marker, and the stateless
    # JSONL does not read as measured zero counts
    mp = os.path.join(d, "_state", "POUL.inprogress")
    check("1006k M-minor: an interrupted publication leaves the in-progress marker", os.path.exists(mp))
    import disclosure_counts as _DC
    _cnt = _DC.load_counts(d)
    _rows = [{"ticker": "POUL.CA", "as_of": "2023-01-02"}]
    _n = _DC.annotate_rows(_rows, _cnt)
    check("1006k M-minor: the mid-publication ticker is unmeasured: no counts entry, row not annotated (never zero)",
          "POUL.CA" not in _cnt and _n == 0 and "news_count" not in _rows[0], str((_cnt, _rows)))
    d2 = tempdir()
    H.store(d2, "POUL", rows, meta, dt.datetime(2022, 1, 1))
    check("1006k M-minor: a completed store leaves no marker and the ticker is measured",
          not os.path.exists(os.path.join(d2, "_state", "POUL.inprogress")) and "POUL.CA" in _DC.load_counts(d2))
    calls = []
    o_ht, o_get = H.harvest_ticker, H.http_get
    H.harvest_ticker = lambda sym, *a_, **k_: calls.append(sym) or ([], {"cid": None})
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d, "--since", "2022-01-01", "--pause", "0"])
    finally:
        H.harvest_ticker, H.http_get = o_ht, o_get
    check("1006a F1: the next run with the old --since refetches the ticker", calls == ["POUL"], str(calls))
    # 1006l F2: a state AND an unfinished-publication marker (stop after the new state, before the
    # marker was removed) is refetched; a completed publication without a marker is still skipped
    d3 = tempdir()
    H.store(d3, "POUL", rows, meta, dt.datetime(2022, 1, 1))
    mp3 = os.path.join(d3, "_state", "POUL.inprogress")
    sp3 = os.path.join(d3, "_state", "POUL.json")
    calls = []
    H.harvest_ticker = lambda sym, *a_, **k_: calls.append(sym) or ([], {"cid": None})
    try:
        with contextlib.redirect_stdout(io.StringIO()) as _b0:
            H.main(["--tickers", "POUL", "--out", d3, "--since", "2022-01-01", "--pause", "0"])
        skipped_clean = calls == [] and "skipped" in _b0.getvalue()
        open(mp3, "w").write("{}")
        check("1006l F2 premise: the state exists and the marker blocks counts", "POUL.CA" not in _DC.load_counts(d3), "")
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d3, "--since", "2022-01-01", "--pause", "0"])
    finally:
        H.harvest_ticker = o_ht
    check("1006l F2: a completed publication without a marker is still skipped", skipped_clean)
    check("1006l F2: a state plus an unfinished-publication marker is refetched, not skipped", calls == ["POUL"], str(calls))
    # the real refetch clears the marker and the counts become available
    o_get2 = H.http_get
    H.http_get = fake([[item(9, "10-Mar-2023 09:00")]])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rc3 = H.main(["--tickers", "POUL", "--out", d3, "--since", "2022-01-01", "--pause", "0"])
    finally:
        H.http_get = o_get2
    check("1006l F2: the refetch succeeds, clears the marker and the ticker is measured again",
          rc3 == 0 and not os.path.exists(mp3) and "POUL.CA" in _DC.load_counts(d3), str((rc3, os.path.exists(mp3))))
    # F2: an all-fail run exits non-zero and lists the tickers
    def fail(sym, *a_, **k_):
        raise OSError("network down")
    H.harvest_ticker = fail
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = H.main(["--tickers", "AAA,BBB", "--out", tempdir(), "--pause", "0"])
    finally:
        H.harvest_ticker = o_ht
    check("1006a F2: an all-fail run returns 3 and lists both tickers",
          rc == 3 and "INCOMPLETE tickers (2): AAA, BBB" in buf.getvalue(), "%r %s" % (rc, buf.getvalue()))


def test_1006b_redirect_and_unordered_stop():
    import urllib.request
    # 1006b-1: a non-https redirect target is refused with Fatal, an https one is followed
    h = H._HttpsOnlyRedirect()
    req = urllib.request.Request("https://x.example/a")
    try:
        h.redirect_request(req, None, 302, "Found", {}, "http://evil.example/a"); bad = False
    except H.Fatal:
        bad = True
    check("1006b-1: a redirect to a non-https URL is refused (Fatal)", bad)
    ok = h.redirect_request(req, None, 302, "Found", {}, "https://y.example/a")
    check("1006b-1: an https redirect target is followed", ok is not None and ok.full_url == "https://y.example/a")
    check("1006b-1: http_get opens through the https-only opener",
          any(isinstance(x, H._HttpsOnlyRedirect) for x in H._opener.handlers))
    # 1006b-2: an old item on an UNORDERED page must not stop paging; ordered feeds still stop early
    pages = [[item(2, "01-Jan-2021 09:00"), item(1, "01-Jan-2023 09:00")],
             [item(3, "01-Jun-2023 09:00")]]
    rows, meta = run(pages)
    check("1006b-2: unordered pages (older item, then a newer page) are all read to isLast and the later in-range row is kept",
          meta["order_ok"] is False and meta["pages_read"] == 2 and meta["stopped"] == "isLast"
          and "3" in rows and "1" in rows, str(meta))
    rows2, meta2 = run([[item(1, "01-Jan-2023 09:00"), item(2, "01-Jan-2021 09:00")],
                        [item(3, "01-Jan-2020 09:00")]])
    check("1006b-2: an ordered feed still stops at the first older item",
          meta2["order_ok"] is True and meta2["pages_read"] == 1
          and meta2["stopped"] == "reached before --since", str(meta2))


def test_1006d_d5_pause_between_all_requests():
    import contextlib, io, tempfile
    events = []
    def get(url):
        events.append("GET " + ("lookup" if "/search/global" in url else "page" + url.rsplit("page=", 1)[1]))
        return fake([[item(2, "10-Mar-2023 09:00")], [item(1, "09-Mar-2023 09:00")]])(url)
    pacer = H.Pacer(get, sleep=lambda s: events.append("SLEEP %s" % s), pause=0.25)
    # ticker 1 (lookup, page 0, page 1) then ticker 2 (lookup, page 0, page 1) through ONE pacer
    for _ in range(2):
        H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), pacer, sleep=lambda s: events.append("WRONG"), pause=9)
    want = ["GET lookup", "SLEEP 0.25", "GET page0", "SLEEP 0.25", "GET page1",
            "SLEEP 0.25", "GET lookup", "SLEEP 0.25", "GET page0", "SLEEP 0.25", "GET page1"]
    check("d-5: a pause precedes every request after the first (lookup, first page, later pages, next ticker's lookup)",
          events == want, str(events))
    # a standalone harvest_ticker still paces its own requests
    ev2 = []
    H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), fake([[item(2, "10-Mar-2023 09:00")], [item(1, "09-Mar-2023 09:00")]]),
                     sleep=lambda s: ev2.append(s), pause=0.4)
    check("d-5: standalone: lookup, page 0, page 1 are separated by 2 pauses of the given length", ev2 == [0.4, 0.4], str(ev2))
    # main builds one shared pacer with --pause
    seen = []
    class _P(H.Pacer):
        def __init__(self, get, sleep=None, pause=0.5):
            seen.append(pause)
            super().__init__(get, sleep=lambda s: None, pause=pause)
    o_p, o_get = H.Pacer, H.http_get
    H.Pacer, H.http_get = _P, fake([[item(1, "10-Mar-2023 09:00")]])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", tempdir(), "--pause", "3"])
    finally:
        H.Pacer, H.http_get = o_p, o_get
    check("d-5: main creates the pacer with --pause", seen[:1] == [3.0], str(seen))


def test_1006f_f7_incomplete_read():
    import http.client
    class Resp:
        def __init__(self, body, boom):
            self.body, self.boom = body, boom
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self):
            if self.boom:
                raise http.client.IncompleteRead(b"{", 10)
            return self.body
    class Op:
        def __init__(self, seq):
            self.seq, self.n = list(seq), 0
        def open(self, req, timeout=None):
            self.n += 1
            return Resp(b'{"ok": 1}', self.seq.pop(0))
    saved, naps = H._opener, []
    try:
        H._opener = Op([True, False])
        got = H.http_get("https://x.example/a", sleep=naps.append)
        check("f-7: one truncated body is retried and the next good body returned", got == {"ok": 1} and H._opener.n == 2 and naps == [2], str((got, naps)))
        H._opener = Op([True, True, True])
        naps2 = []
        try:
            H.http_get("https://x.example/a", sleep=naps2.append); raised = None
        except OSError as e:
            raised = e
        check("f-7: three truncated bodies end in OSError (giving up), 3 attempts, not an uncaught IncompleteRead",
              isinstance(raised, OSError) and "giving up" in str(raised) and H._opener.n == 3, repr(raised))
    finally:
        H._opener = saved


def test_1006n_g5_unverified_empty_page():
    import contextlib
    import io

    def getter(first, second):
        def get(url):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            p = int(url.rsplit("page=", 1)[1])
            return {"data": (first, second)[min(p, 1)]}
        return get

    def hv(first, second):
        return H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), getter(first, second), sleep=lambda s: None)
    one = {"content": [item(1, "01-Jan-2023 09:00")], "totalElements": 5, "isLast": False}
    cases = (
        ("A: no content key on the second page", one, {}, H.UNVERIFIED_EMPTY),
        ("B: empty list, totalElements 5 but only 1 item read, not isLast", one,
         {"content": [], "totalElements": 5, "isLast": False}, H.UNVERIFIED_EMPTY),
        ("C: content null with isLast true", one, {"content": None, "isLast": True}, H.UNVERIFIED_EMPTY),
        ("D: empty list, totalElements 1 met by the 1 item read", dict(one, totalElements=1),
         {"content": [], "totalElements": 1, "isLast": False}, "empty page"),
        ("E: empty list with isLast true and no totalElements", {"content": [item(1, "01-Jan-2023 09:00")]},
         {"content": [], "isLast": True}, "empty page"),
        ("F: first page empty, totalElements 0", {"content": [], "totalElements": 0}, {}, "empty page"),
        ("G: first page empty, totalElements missing, not isLast", {"content": []}, {}, H.UNVERIFIED_EMPTY),
        ("I: isLast is the string 'false' (truthy, not true)", one, {"content": [], "isLast": "false"}, H.UNVERIFIED_EMPTY),
        ("H: totalElements is a bool, not a count", {"content": [], "totalElements": False}, {}, H.UNVERIFIED_EMPTY))
    for name, a, b, want in cases:
        _, m = hv(a, b)
        check("1006n G5 %s -> stopped %r" % (name, want), m["stopped"] == want, str(m["stopped"]))
    # main(): an unverified stop is incomplete: exit 3, nothing stored, no state; a stored unverified state is not skipped
    d = tempdir()
    o_get, o_hv = H.http_get, H.harvest_ticker
    H.harvest_ticker = lambda sym, base, since, get, **k: ({}, {"symbol": sym, "cid": 62, "pages_read": 2, "total_elements": 5,
                                                              "order_ok": True, "stopped": H.UNVERIFIED_EMPTY, "undated": 0})
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        check("1006n G5: main treats an unverified empty page as incomplete (exit 3, no state, no JSONL)",
              rc == 3 and not os.path.exists(os.path.join(d, "_state", "POUL.json")) and not os.path.exists(os.path.join(d, "POUL.jsonl"))
              and "INCOMPLETE" in buf.getvalue() and H.UNVERIFIED_EMPTY in buf.getvalue(), buf.getvalue())
        os.makedirs(os.path.join(d, "_state"), exist_ok=True)
        json.dump({"since": "2022-01-01", "stopped": H.UNVERIFIED_EMPTY}, open(os.path.join(d, "_state", "POUL.json"), "w"))
        # 1006p B3: a valid archive sits beside the state, so the ONLY reason not to skip is the stop reason
        open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps(H.to_row(item(1, "01-Jan-2023 09:00"))) + "\n")
        called = []
        H.harvest_ticker = lambda sym, base, since, get, **k: called.append(sym) or ({}, {"symbol": sym, "cid": 62, "pages_read": 2, "total_elements": 5,
                                                              "order_ok": True, "stopped": H.UNVERIFIED_EMPTY, "undated": 0})
        with contextlib.redirect_stdout(io.StringIO()) as buf2:
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        check("1006n G5: a stored state that stopped on an unverified empty page is never skipped", "skipped" not in buf2.getvalue(), buf2.getvalue())
        check("1006p B3: the harvest stub is called (archive present, so the stop reason alone decided)", called == ["POUL"], str(called))
    finally:
        H.http_get, H.harvest_ticker = o_get, o_hv


def test_1006n_g6_claim_and_per_run_temp():
    import contextlib
    import io
    d = tempdir()
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 1, "order_ok": True, "stopped": "isLast", "undated": 0}
    rows = {"1": H.to_row(item(1, "15-Jun-2022 09:00"))}
    os.makedirs(os.path.join(d, "_state"))
    fd = H._claim(d, "POUL")
    try:
        try:
            H.store(d, "POUL", rows, meta, dt.datetime(2022, 1, 1)); busy = False
        except H.StoreBusy:
            busy = True
        check("1006n G6: a second writer of the same ticker is refused while the claim is held", busy)
        check("1006n G6: the refused writer touched nothing (no JSONL, no state, no marker)",
              not os.path.exists(os.path.join(d, "POUL.jsonl")) and not os.path.exists(os.path.join(d, "_state", "POUL.json"))
              and not os.path.exists(os.path.join(d, "_state", "POUL.inprogress")), str(os.listdir(os.path.join(d, "_state"))))
        H.store(d, "AAAA", rows, dict(meta, symbol="AAAA"), dt.datetime(2022, 1, 1))
        check("1006n G6: the claim is per ticker (another ticker is stored)", os.path.exists(os.path.join(d, "AAAA.jsonl")))
        # main(): the busy ticker is reported incomplete, exit 3, others unaffected
        o_hv = H.harvest_ticker
        H.harvest_ticker = lambda sym, base, since, get, **k: (rows, dict(meta, symbol=sym))
        try:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.harvest_ticker = o_hv
        check("1006n G6: main reports a busy ticker as incomplete (exit 3) and stores nothing for it",
              rc == 3 and "another writer holds the claim" in buf.getvalue() and not os.path.exists(os.path.join(d, "POUL.jsonl")), buf.getvalue())
    finally:
        os.close(fd)
    H.store(d, "POUL", rows, meta, dt.datetime(2022, 1, 1))
    H.store(d, "POUL", rows, meta, dt.datetime(2022, 1, 1))
    check("1006n G6: once released, the same ticker stores again (twice in a row)", os.path.exists(os.path.join(d, "POUL.jsonl")))
    # per-run temp names: two writes of the same path never share a temp file, and none is the old shared name
    seen = []
    real_replace = H.os.replace
    H.os.replace = lambda a, b: (seen.append(a), real_replace(a, b))[1]
    try:
        H.write_atomic(os.path.join(d, "x.txt"), "1")
        H.write_atomic(os.path.join(d, "x.txt"), "2")
    finally:
        H.os.replace = real_replace
    check("1006n G6: temp paths are per run and distinct, never the shared '<path>.tmp'",
          len(seen) == 2 and seen[0] != seen[1] and all(t != os.path.join(d, "x.txt.tmp") for t in seen)
          and all(("%d" % os.getpid()) in os.path.basename(t) for t in seen), str(seen))
    check("1006n G6: no temp file is left behind", not [n for n in os.listdir(d) if n.endswith(".tmp")] and
          not [n for n in os.listdir(os.path.join(d, "_state")) if n.endswith(".tmp")])


def test_1006o_fixes():
    # o-4: an error body from the company lookup is a FAILED search, not "no CASE match"
    def bad_get(url):
        return {"error": "rate limited"}
    try:
        H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), bad_get, sleep=lambda s: None)
        check("1006o o-4: an error body fails the lookup", False)
    except OSError:
        check("1006o o-4: an error body fails the lookup", True)
    rows, m = run([[]], search_items=[{"id": 7, "symbol": "POUL", "market": "OTHER"}])
    check("1006o o-4: a valid search with no CASE match is not a failure",
          m["cid"] is None and rows == {})

    # o-5: a non-boolean isLast is never read as the end of the list
    def str_last(pages):
        def get(url):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            pg = int(url.rsplit("page=", 1)[1])
            return {"data": {"content": pages[min(pg, len(pages) - 1)], "totalElements": 99,
                             "isLast": "false"}}
        return get
    rows, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1),
                               str_last([[item(1, "01-Jan-2023 09:00")]]), sleep=lambda s: None)
    check("1006o o-5: isLast 'false' is not completion",
          m["stopped"] == H.UNVERIFIED_EMPTY and m["pages_read"] == 1, str(m))

    # o-6: a failed write leaves no temp file behind
    d = tempdir()
    try:
        H.write_atomic(os.path.join(d, "x.jsonl"), 12345)     # f.write(int) -> TypeError
        check("1006o o-6: a failed write raises", False)
    except TypeError:
        pass
    left = [f for f in os.listdir(d) if f.endswith(".tmp")]
    check("1006o o-6: a failed write removes its temp file", left == [], str(left))

    # o-7 / o-10: unmeasured mid-publication, unavailable without the archive
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps({"cid": 62, "since": "2022-01-01"}))
    with open(os.path.join(d, "POUL.jsonl"), "w") as f:
        f.write(json.dumps(item(1, "01-Jan-2023 09:00")) + "\n")
    r = H.count_row(d, "POUL")
    check("1006o o-7: a completed publication counts", r.get("rows_since_2022") == 1, str(r))
    H.write_atomic(os.path.join(d, "_state", "POUL.inprogress"), "{}")
    r = H.count_row(d, "POUL")
    check("1006o o-7: a marker means unmeasured, not zero",
          "unmeasured" in str(r.get("stop_reason")) and "rows_since_2022" not in r, str(r))
    os.remove(os.path.join(d, "_state", "POUL.inprogress"))
    os.remove(os.path.join(d, "POUL.jsonl"))
    r = H.count_row(d, "POUL")
    check("1006o o-10: state without archive is unavailable, not zero",
          "unavailable" in str(r.get("stop_reason")) and "rows_since_2022" not in r, str(r))

    # o-8: .CA stripped only as a suffix
    check("1006o o-8: ABC.CAP is not ABC",
          H.strip_ca("ABC.CAP") == "ABC.CAP" and H.strip_ca("FAIT.CA") == "FAIT", H.strip_ca("ABC.CAP"))
    # o-9: path separators and dot-dot never become a path
    check("1006o o-9: unusable symbols refused",
          H.clean_symbol("../x") is None and H.clean_symbol("A/B") is None
          and H.clean_symbol("A\\B") is None and H.clean_symbol("") is None
          and H.clean_symbol(".hidden") is None and H.clean_symbol("POUL") == "POUL")

    # A2: a store failure on one ticker belongs to that ticker; the run continues
    def ok_get(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [
                {"id": 62, "symbol": "POUL", "market": "CASE"},
                {"id": 63, "symbol": "FAIT", "market": "CASE"}]}}}
        pg = int(url.rsplit("page=", 1)[1])
        return {"data": {"content": [item(1, "01-Jan-2023 09:00")] if pg == 0 else [],
                         "totalElements": 1, "isLast": pg == 0}}
    d = tempdir()
    orig_wa, orig_get = H.write_atomic, H.http_get

    def wa(path, text):
        if path.endswith("POUL.jsonl"):
            raise OSError("disk full")
        return orig_wa(path, text)

    H.write_atomic, H.http_get = wa, (lambda url, **k: ok_get(url))
    try:
        rc = H.main(["--tickers", "POUL,FAIT", "--out", d, "--pause", "0"])
    finally:
        H.write_atomic, H.http_get = orig_wa, orig_get
    check("1006o A2: a store failure on one ticker is incomplete, the run continues",
          rc == 3 and os.path.exists(os.path.join(d, "FAIT.jsonl")), "rc=%s" % rc)


def test_1006p_harvest():
    import contextlib
    import io
    # 1006p #1: a CASE hit without a usable id is a failed lookup (OSError), never a KeyError / silent None
    for bad in ({"symbol": "POUL", "market": "CASE"}, {"id": None, "symbol": "POUL", "market": "CASE"}):
        try:
            H.lookup_cid("POUL", H.BASE, fake([], search_items=[bad]))
            r = "returned"
        except OSError:
            r = "oserror"
        except Exception as e:
            r = type(e).__name__
        check("1006p #1: CASE hit %r -> OSError" % (bad,), r == "oserror", r)
    d = tempdir()
    o_get = H.http_get
    def g(url, **k):
        if "/search/global" in url:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["query"][0]
            if q == "POUL":
                return {"data": {"companies": {"items": [{"symbol": "POUL", "market": "CASE"}]}}}
            return {"data": {"companies": {"items": [{"id": 5, "symbol": q, "market": "CASE"}]}}}
        p_ = int(url.rsplit("page=", 1)[1])
        return {"data": {"content": [item(1, "01-Jan-2023 09:00")] if p_ == 0 else [], "totalElements": 1, "isLast": True}}
    H.http_get = g
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL,FAIT", "--out", d, "--pause", "0"])
    finally:
        H.http_get = o_get
    check("1006p #1: id-less hit marks the ticker incomplete (rc 3) and later tickers still run",
          rc == 3 and os.path.exists(os.path.join(d, "FAIT.jsonl")) and "INCOMPLETE tickers (1): POUL" in buf.getvalue(),
          "rc=%s %s" % (rc, buf.getvalue()))
    # 1006p #2: content [None] is an empty page, not a crash
    def pg(content, te=1, last=False):
        def get(url):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            return {"data": {"content": content, "totalElements": te, "isLast": last}}
        return get
    try:
        _, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), pg([None]), sleep=lambda s: None)
        r = m["stopped"]
    except Exception as e:
        r = type(e).__name__
    check("1006p #2: content [None] is an unverified empty page", r == H.UNVERIFIED_EMPTY, str(r))
    check("1006p #2: to_row(None) is None", H.to_row(None) is None)
    # 1006p #3: a negative totalElements never verifies an empty page
    _, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), pg([], te=-1), sleep=lambda s: None)
    check("1006p #3: totalElements -1 + empty page is unverified", m["stopped"] == H.UNVERIFIED_EMPTY, str(m["stopped"]))
    _, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), pg([], te=0), sleep=lambda s: None)
    check("1006p #3: totalElements 0 + empty page is still verified", m["stopped"] == "empty page", str(m["stopped"]))
    # 1006p #4 / A3: the resume read is a checked reader
    d = tempdir()
    sp = os.path.join(d, "s.json")
    st, why = H.read_state(sp)
    check("1006p #4: read_state of a missing file -> (None, reason), no raise", st is None and why, str((st, why)))
    open(sp, "w").write("[]")
    st, why = H.read_state(sp)
    check("1006p A3: read_state of a non-object -> (None, reason)", st is None and why, str((st, why)))
    open(sp, "w").write("{bad")
    check("1006p A3: read_state of invalid JSON -> (None, reason)", H.read_state(sp)[0] is None)
    open(sp, "w").write('{"since": "2022-01-01"}')
    check("1006p A3: read_state of an object -> (dict, None)", H.read_state(sp) == ({"since": "2022-01-01"}, None))
    for body, nm in (("[]", "non-object state"), (None, "state removed between exists-check and open")):
        d = tempdir()
        os.makedirs(os.path.join(d, "_state"))
        open(os.path.join(d, "POUL.jsonl"), "w").write("")
        spp = os.path.join(d, "_state", "POUL.json")
        open(spp, "w").write(body or "{}")
        calls = []
        o_ht, o_ex, o_rs = H.harvest_ticker, os.path.exists, H.read_state
        H.harvest_ticker = lambda sym, *a_, **k_: calls.append(sym) or ({}, {"cid": None})
        if body is None:
            real = H.read_state
            def rs(path):      # the file vanishes after the exists-check
                os.remove(path)
                return real(path)
            H.read_state = rs
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
            r = (rc, calls)
        except Exception as e:
            r = type(e).__name__
        finally:
            H.harvest_ticker, H.read_state = o_ht, o_rs
        check("1006p #4/A3: %s refetches, no exception" % nm, r == (0, ["POUL"]), str(r))
    # 1006p A2: superscript / circled digits do not raise in the id sort
    meta = {"symbol": "POUL", "cid": 62, "pages_read": 1, "total_elements": 2, "order_ok": True, "stopped": "isLast", "undated": 0}
    d = tempdir()
    rows = {"\u00b2": dict(H.to_row(item(1, "01-Jan-2023 09:00")), id="\u00b2"), "7": H.to_row(item(7, "01-Jan-2023 09:00"))}
    try:
        ordered, _ = H.store(d, "POUL", rows, meta, dt.datetime(2022, 1, 1))
        r = [x["id"] for x in ordered]
    except Exception as e:
        r = type(e).__name__
    check("1006p A2: a superscript-digit id sorts as 0, no ValueError", r == ["7", "\u00b2"], str(r))
    # 1006p B1: --table creates its parent directory
    d = tempdir()
    tp = os.path.join(d, "reports", "new", "counts.tsv")
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            H.write_table(d, ["POUL"], tp)
            r = os.path.exists(tp)
        except Exception as e:
            r = type(e).__name__
    check("1006p B1: write_table creates the parent directory", r is True, str(r))
    # 1006p A1: a base-written store-pending state is never skipped; a stop mid-publication leaves a
    # store-pending state (base reads it as unfinished), not a stateless archive
    d = tempdir()
    H.store(d, "POUL", {"1": H.to_row(item(1, "01-Jan-2023 09:00"))}, meta, dt.datetime(2022, 1, 1))
    spp = os.path.join(d, "_state", "POUL.json")
    st = json.load(open(spp))
    st["stopped"] = "store-pending"
    json.dump(st, open(spp, "w"))
    calls = []
    o_ht = H.harvest_ticker
    H.harvest_ticker = lambda sym, *a_, **k_: calls.append(sym) or ({}, {"cid": None})
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d, "--since", "2022-01-01", "--pause", "0"])
    finally:
        H.harvest_ticker = o_ht
    check("1006p A1: a base store-pending state is refetched on upgrade", calls == ["POUL"], str(calls))
    d = tempdir()
    H.store(d, "POUL", {"1": H.to_row(item(1, "01-Jan-2023 09:00"))}, meta, dt.datetime(2022, 1, 1))
    o_wa = H.write_atomic
    def boom(path, text):
        if path.endswith("POUL.jsonl"):
            raise OSError("interrupted")
        return o_wa(path, text)
    H.write_atomic = boom
    try:
        try:
            H.store(d, "POUL", {}, meta, dt.datetime(2023, 1, 1))
        except OSError:
            pass
    finally:
        H.write_atomic = o_wa
    spp = os.path.join(d, "_state", "POUL.json")
    check("1006p A1: an interrupted publication leaves a store-pending state (base reads unfinished, not stateless)",
          os.path.exists(spp) and json.load(open(spp)).get("stopped") == "store-pending",
          str(os.path.exists(spp)))


def test_1006q_findings():
    # F4 block boundaries preserve separation between adjacent paragraphs.
    t, _ = H.html_to_text("<p>First</p>Second")
    check("1006q F4: closing block tag separates adjacent paragraph text", t == "First\nSecond", repr(t))
    # A1 validates ids and page response structure as per-ticker errors.
    for bad in (True, 0, "", "１２"):
        try:
            H.lookup_cid("POUL", H.BASE, fake([], search_items=[{"id": bad, "symbol": "POUL", "market": "CASE"}]))
            ok = False
        except OSError:
            ok = True
        check("1006q A1: invalid company id rejected (%r)" % (bad,), ok)
    try:
        H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), lambda url: ({"data": {"companies": {"items": [{"id": 9, "symbol": "POUL", "market": "CASE"}]}}} if "/search/global" in url else []), sleep=lambda _: None)
        ok = False
    except OSError:
        ok = True
    check("1006q A1: malformed page response raises per-ticker OSError", ok)
    # F5 stale run cannot replace a row published from a newer acquisition.
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"), exist_ok=True)
        H.write_atomic(os.path.join(d, "POUL.jsonl"), json.dumps(H.to_row(item(1, "01-Jan-2023 09:00", "new"))) + "\n")
        H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps({"acquired_from": "2026-11-02T00:00:00+00:00", "since": "2022-01-01"}))
        old = {"1": H.to_row(item(1, "01-Jan-2023 09:00", "old"))}
        _, st = H._store_claimed(d, "POUL", old, {"acquired_from": "2026-11-01T00:00:00+00:00", "stopped": "isLast"}, dt.datetime(2022, 1, 1))
        got = H.load_existing(os.path.join(d, "POUL.jsonl"))["1"]
        check("1006q F5: stale acquisition does not replace newer row", got["text"] == "new" and st["acquired_from"] == "2026-11-02T00:00:00+00:00", str((got, st)))
    # F6 a non-object state produces a reason-only table row.
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        open(os.path.join(d, "_state", "POUL.json"), "w").write("[]")
        open(os.path.join(d, "POUL.jsonl"), "w").write("")
        row = H.count_row(d, "POUL")
        check("1006q F6: non-object state yields reason-only row", row.get("stop_reason") == "unavailable (state is not an object)" and "n_2022" not in row, str(row))
    # A2 widened archive bytes are written after publication marker and before pending state.
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps({"since": "2023-01-01", "acquired_from": "2026-01-01T00:00:00+00:00"}))
        seen = []
        original = H.write_atomic
        def record(path, text):
            seen.append(os.path.basename(path))
            return original(path, text)
        H.write_atomic = record
        try:
            H._store_claimed(d, "POUL", {}, {"acquired_from": "2026-02-01T00:00:00+00:00", "stopped": "isLast"}, dt.datetime(2022, 1, 1))
        finally:
            H.write_atomic = original
        # 1006u F7 supersedes the 1006q A2 order: the pending state is written BEFORE the widened archive.
        check("1006u F7: marker precedes pending state, which precedes the widened archive",
              seen.index("POUL.inprogress") < seen.index("POUL.json") < seen.index("POUL.jsonl"), str(seen))


def test_1006x_a1_reader_range_match():
    """1006x A1: reader-side mitigation. A completed-looking state whose `since` is later than a dated
    archive row (new metadata beside the previous archive, as a reader that predates store-pending sees
    it) is refused: the ticker is unmeasured. A matching pair is still read."""
    import disclosure_counts as _DC
    for since, rows_date, expect in (("2023-01-01", "10-Jun-2022 10:00", False), ("2022-01-01", "10-Jun-2022 10:00", True)):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "_state"))
            open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps({"id": "1", "date": rows_date}) + "\n")
            json.dump({"symbol": "POUL", "since": since, "stopped": "isLast", "acquired_from": "2026-11-02T00:00:00+00:00"},
                      open(os.path.join(d, "_state", "POUL.json"), "w"))
            got = "POUL.CA" in _DC.load_counts(d)
            check("1006x A1: since %s vs row %s -> measured=%s" % (since, rows_date, expect), got == expect, str(got))


def test_1006w_a1_publication_order():
    """1006w A1: the pending state stays BEFORE the archive replace. Reordering would let a crash between
    the two leave a new archive beside the OLD completed state (a narrowed or widened range the state no
    longer describes), which a pre-marker reader or a resume skip would trust. So at the instant the
    archive is replaced, the state on disk must already be non-completion, and a crash there must leave
    no completion state, for both the widened and the plain branch."""
    for prior_since, new_since in (("2023-01-01", dt.datetime(2022, 1, 1)), ("2022-01-01", dt.datetime(2022, 1, 1))):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "_state"))
            sp = os.path.join(d, "_state", "POUL.json")
            open(os.path.join(d, "POUL.jsonl"), "w").write("")
            json.dump({"symbol": "POUL", "since": prior_since, "stopped": "isLast", "acquired_from": "2026-11-01T00:00:00+00:00"}, open(sp, "w"))
            at_archive = []
            orig = H.write_atomic
            def crash(path, text):
                if path.endswith("POUL.jsonl"):
                    at_archive.append(json.load(open(sp)).get("stopped"))
                    raise OSError("crash at archive replace")
                return orig(path, text)
            H.write_atomic = crash
            try:
                try:
                    H.store(d, "POUL", {}, {"symbol": "POUL", "cid": 1, "pages_read": 1, "total_elements": 0, "order_ok": True,
                                            "stopped": "isLast", "undated": 0, "acquired_from": "2026-11-02T00:00:00+00:00"}, new_since)
                except OSError:
                    pass
            finally:
                H.write_atomic = orig
            check("1006w A1: state is store-pending when the archive is replaced (%s)" % prior_since,
                  at_archive == ["store-pending"], str(at_archive))
            check("1006w A1: a crash at the archive step leaves no completion state (%s)" % prior_since,
                  json.load(open(sp)).get("stopped") == "store-pending"
                  and os.path.exists(os.path.join(d, "_state", "POUL.inprogress")))


def test_1006r_findings():
    # 4735943520: numeric headline never raises
    r = H.to_row({"id": 5, "headline": 12345, "description": 7, "date": "01-Jan-2023 09:00"})
    check("1006r 4735943520: numeric headline/description coerced, no AttributeError", r is not None and r["headline"] == "12345" and r["text"] == "", str(r))
    # 4735943524: [null] search result is a failed lookup
    try:
        H.lookup_cid("POUL", H.BASE, lambda url: {"data": {"companies": {"items": [None]}}})
        ok = False
    except OSError:
        ok = True
    check("1006r 4735943524: [null]-only search result raises OSError (failed lookup)", ok)
    # 4735943530: [null] terminal page is not a verified empty page
    def get_null(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [{"id": 9, "symbol": "POUL", "market": "CASE"}]}}}
        return {"data": {"content": [None], "isLast": True, "totalElements": 0}}
    rows, meta = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get_null, sleep=lambda _: None)
    check("1006r 4735943530: [null] terminal page stops as unverified empty", meta["stopped"] == H.UNVERIFIED_EMPTY, str(meta))
    # 4735943532: stale run with later stored since is unmeasured, not success
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps({"acquired_from": "2026-11-02T00:00:00+00:00", "since": "2023-01-01", "stopped": "isLast"}))
        H.write_atomic(os.path.join(d, "POUL.jsonl"), json.dumps(H.to_row(item(1, "01-Jan-2023 09:00", "kept"))) + "\n")   # 1006y F3: the newer archive exists
        try:
            H._store_claimed(d, "POUL", {}, {"acquired_from": "2026-11-01T00:00:00+00:00", "stopped": "isLast"}, dt.datetime(2022, 1, 1))
            ok = False
        except H.StaleCoverage:
            ok = True
        check("1006r 4735943532: stale run with narrower stored coverage raises StaleCoverage", ok)
    # 4735943537: never finalise from another run's pending state
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        sp = os.path.join(d, "_state", "POUL.json")
        H.write_atomic(sp, json.dumps({"acquired_from": "2026-11-02T00:00:00+00:00", "since": "2022-01-01", "stopped": "store-pending"}))
        try:
            H._store_claimed(d, "POUL", {}, {"acquired_from": "2026-11-01T00:00:00+00:00", "stopped": "isLast"}, dt.datetime(2022, 1, 1))
            ok = False
        except H.StaleCoverage:
            ok = True
        check("1006r 4735943537: stale run refuses a pending old state, which stays pending",
              ok and json.load(open(sp))["stopped"] == "store-pending" and not os.path.exists(os.path.join(d, "_state", "POUL.inprogress")))
    # 4735943553: count_row excludes store-pending
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        json.dump({"since": "2022-01-01", "stopped": "store-pending"}, open(os.path.join(d, "_state", "POUL.json"), "w"))
        open(os.path.join(d, "POUL.jsonl"), "w").write("")
        row = H.count_row(d, "POUL")
        check("1006r 4735943553: store-pending state yields a reason-only row", "n_2022" not in row and "store-pending" in row.get("stop_reason", ""), str(row))
    # 4735943543: archive vanishing at read time is unavailable, not zero
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        json.dump({"since": "2022-01-01", "stopped": "isLast"}, open(os.path.join(d, "_state", "POUL.json"), "w"))
        jp = os.path.join(d, "POUL.jsonl")
        open(jp, "w").write("")
        real = os.path.exists
        calls = {"n": 0}
        def vanishing(path):
            r = real(path)
            if path == jp:
                calls["n"] += 1
                if calls["n"] == 1:
                    os.remove(jp)       # the archive disappears right after the single existence check
                    return True
            return r
        os.path.exists = vanishing
        try:
            row = H.count_row(d, "POUL")
        finally:
            os.path.exists = real
        check("1006r 4735943543: archive vanishing after the check reports unavailable, not zero", "n_2022" not in row and row.get("stop_reason", "").startswith("unavailable"), str(row))
    # 4735943559: a marker appearing during read_state means no skip
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        sp = os.path.join(d, "_state", "POUL.json")
        json.dump({"since": "2022-01-01", "stopped": "isLast"}, open(sp, "w"))
        open(os.path.join(d, "POUL.jsonl"), "w").write("")
        marker = os.path.join(d, "_state", "POUL.inprogress")
        orig = H.read_state
        def racing(path):
            open(marker, "w").write("{}")
            return orig(path)
        H.read_state = racing
        fetched = []
        o_h = H.harvest_ticker
        H.harvest_ticker = lambda *a, **k: fetched.append(1) or ({}, {"cid": None, "symbol": "POUL", "stopped": "no CASE company id", "pages_read": 0})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.read_state, H.harvest_ticker = orig, o_h
        check("1006r 4735943559: marker rechecked after read_state, ticker is refetched", fetched == [1], str(fetched))


def test_1006s_findings():
    # F4: year_counts tolerates a retained record with no date key
    check("1006s F4: year_counts skips a dateless record instead of raising KeyError",
          H.year_counts([{"id": "1"}, {"id": "2", "date": "10-Mar-2023 09:00"}]) == {2023: 1})
    # F4 end to end: store keeps an id-bearing dateless row; count_row must not crash
    with tempfile.TemporaryDirectory() as d:
        H.store(d, "POUL", {"2": {"id": "2", "date": "10-Mar-2023 09:00", "headline": "h", "text": ""}},
                {"symbol": "POUL", "cid": 1, "pages_read": 1, "total_elements": 2, "order_ok": True,
                 "stopped": "isLast", "undated": 0, "acquired_from": "2026-11-01T00:00:00+00:00"}, dt.datetime(2022, 1, 1))
        with open(os.path.join(d, "POUL.jsonl"), "a") as f:
            f.write(json.dumps({"id": "9"}) + "\n")
        try:
            row = H.count_row(d, "POUL")
            ok = row.get("n_2023") == 1
        except KeyError:
            ok = False
        check("1006s F4: count_row counts a store with a dateless record", ok)
    # F3 + N1: the stale run's pending state keeps the stored acquired_from
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        sp = os.path.join(d, "_state", "POUL.json")
        H.write_atomic(sp, json.dumps({"acquired_from": "2026-11-02T00:00:00+00:00", "since": "2022-01-01", "stopped": "isLast"}))
        H.write_atomic(os.path.join(d, "POUL.jsonl"), json.dumps(H.to_row(item(1, "01-Jan-2023 09:00", "kept"))) + "\n")   # 1006y F3: the newer archive exists
        states = []
        orig = H.write_atomic
        def spy(path, text):
            if path == sp:
                states.append(json.loads(text))
            return orig(path, text)
        H.write_atomic = spy
        try:
            H._store_claimed(d, "POUL", {}, {"symbol": "POUL", "acquired_from": "2026-11-01T00:00:00+00:00", "stopped": "isLast"}, dt.datetime(2022, 1, 1))
        finally:
            H.write_atomic = orig
        pend = [x for x in states if x.get("stopped") == "store-pending"]
        check("1006s F3/N1: exactly one pending state is written", len(pend) == 1, str(states))
        check("1006s F3: the stale run's pending state carries the stored acquired_from",
              pend and pend[0]["acquired_from"] == "2026-11-02T00:00:00+00:00", str(pend))
        check("1006s F3: the final state keeps the stored acquired_from",
              json.load(open(sp))["acquired_from"] == "2026-11-02T00:00:00+00:00")
    # A2: the marker is cleared before the final state is written
    with tempfile.TemporaryDirectory() as d:
        sp = os.path.join(d, "_state", "POUL.json")
        marker = os.path.join(d, "_state", "POUL.inprogress")
        os.makedirs(os.path.join(d, "_state"))
        seen = []
        orig = H.write_atomic
        def spy2(path, text):
            if path == sp and json.loads(text).get("stopped") != "store-pending":
                seen.append(os.path.exists(marker))
            return orig(path, text)
        H.write_atomic = spy2
        try:
            H.store(d, "POUL", {}, {"symbol": "POUL", "cid": 1, "pages_read": 1, "total_elements": 0, "order_ok": True,
                                    "stopped": "isLast", "undated": 0, "acquired_from": "2026-11-01T00:00:00+00:00"}, dt.datetime(2022, 1, 1))
        finally:
            H.write_atomic = orig
        check("1006s A2: the marker is already gone when the final state is written", seen == [False], str(seen))
    # A1: a mixed page (object + non-object) with a terminal signal is not accepted
    def get_mixed(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [{"id": 9, "symbol": "POUL", "market": "CASE"}]}}}
        return {"data": {"content": [item(1, "10-Mar-2023 09:00"), None], "isLast": True, "totalElements": 2}}
    rows, meta = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get_mixed, sleep=lambda _: None)
    check("1006s A1: a mixed page stops as unverified, not isLast", meta["stopped"] == H.UNVERIFIED_EMPTY, str(meta))
    with tempfile.TemporaryDirectory() as d:
        o_get = H.http_get
        H.http_get = get_mixed
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rc = H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.http_get = o_get
        check("1006s A1: a mixed page publishes no completion state (nothing to skip on rerun)",
              rc == 3 and not os.path.exists(os.path.join(d, "_state", "POUL.json")), "rc=%s" % rc)
    # F5: a publication that completes after the first state read is not skipped on a stale read
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        sp = os.path.join(d, "_state", "POUL.json")
        json.dump({"since": "2022-01-01", "stopped": "isLast", "cid": 1}, open(sp, "w"))
        open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps({"id": "1", "date": "10-Mar-2022 09:00"}) + "\n")
        orig = H.read_state
        def racing(path):
            st = orig(path)
            # a newer 2023-since publication completes right after this read
            json.dump({"since": "2023-01-01", "stopped": "isLast", "cid": 1}, open(path, "w"))
            open(os.path.join(d, "POUL.jsonl"), "w").write("")
            return st
        H.read_state = racing
        fetched = []
        o_h = H.harvest_ticker
        H.harvest_ticker = lambda *a, **k: fetched.append(1) or ({}, {"cid": None, "symbol": "POUL", "stopped": "no CASE company id", "pages_read": 0})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.read_state, H.harvest_ticker = orig, o_h
        check("1006s F5: state changed after the first read: the ticker is refetched, not skipped", fetched == [1], str(fetched))
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        sp = os.path.join(d, "_state", "POUL.json")
        json.dump({"since": "2023-01-01", "stopped": "isLast", "cid": 1}, open(sp, "w"))
        open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps({"id": "1", "date": "10-Mar-2022 09:00"}) + "\n")
        fetched = []
        o_h = H.harvest_ticker
        H.harvest_ticker = lambda *a, **k: fetched.append(1) or ({}, {"cid": None, "symbol": "POUL", "stopped": "no CASE company id", "pages_read": 0})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                H.main(["--tickers", "POUL", "--since", "2023-01-01", "--out", d, "--pause", "0"])
        finally:
            H.harvest_ticker = o_h
        check("1006s F5: an archive holding rows before the state's since is refetched", fetched == [1], str(fetched))
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "_state"))
        json.dump({"since": "2022-01-01", "stopped": "isLast", "cid": 1}, open(os.path.join(d, "_state", "POUL.json"), "w"))
        open(os.path.join(d, "POUL.jsonl"), "w").write(json.dumps({"id": "1", "date": "10-Mar-2022 09:00"}) + "\n")
        fetched = []
        o_h = H.harvest_ticker
        H.harvest_ticker = lambda *a, **k: fetched.append(1) or ({}, {"cid": None, "symbol": "POUL", "stopped": "no CASE company id", "pages_read": 0})
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.harvest_ticker = o_h
        check("1006s F5: a consistent completed publication is still skipped", fetched == [], str(fetched))
    # F8: main shares ONE pacer across tickers
    seen = []
    class _P(H.Pacer):
        def __init__(self, get, sleep=None, pause=0.5):
            seen.append(pause)
            super().__init__(get, sleep=lambda s: None, pause=pause)
    o_p, o_get = H.Pacer, H.http_get
    H.Pacer, H.http_get = _P, fake([[item(1, "10-Mar-2023 09:00")]],
                                   search_items=[{"id": 62, "symbol": "POUL", "market": "CASE"},
                                                 {"id": 63, "symbol": "ABCD", "market": "CASE"}])
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL,ABCD", "--out", tempdir(), "--pause", "3"])
    finally:
        H.Pacer, H.http_get = o_p, o_get
    check("1006s F8: a two-ticker main run builds exactly one pacer (shared), with --pause", seen == [3.0], str(seen))


def test_1006t_findings():
    def run(content):
        def get(url):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 9, "symbol": "POUL", "market": "CASE"}]}}}
            return {"data": {"content": content, "isLast": True, "totalElements": len(content)}}
        run.last = None
        try:
            run.last = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get, sleep=lambda _: None)
        except OSError as e:
            return str(e)
        return None
    ok = {"headline": "h", "date": "10-Mar-2023 09:00"}
    # F2: compound/bool/float ids fail the ticker instead of collapsing
    for label, bad in (("list [1]", [1]), ("dict", {"a": 1}), ("bool", True), ("float", 1.5)):
        check("1006t F2: id %s fails the ticker" % label, run([dict(ok, id=bad)]) is not None)
    check("1006t F2: [1] and '[1]' together fail, never one collapsed record",
          run([dict(ok, id=[1]), dict(ok, id="[1]")]) is not None)
    # 1006u F11: positive controls assert the returned rows, so a harvester returning zero rows fails them
    check("1006t F2: int and string ids are still accepted",
          run([dict(ok, id=1), dict(ok, id="2")]) is None and run.last is not None
          and sorted(run.last[0]) == ["1", "2"] and run.last[1]["stopped"] == "isLast", str(run.last))
    # F3: wrong-type date fails instead of dropping the item under an isLast completion
    for label, bad in (("int", 20230310), ("list", ["10-Mar-2023 09:00"]), ("dict", {})):
        check("1006t F3: date %s fails the ticker" % label, run([dict(ok, id=1, date=bad)]) is not None)
    check("1006t F3: wrong-type dateTime fails too", run([{"id": 1, "dateTime": 5}]) is not None)
    check("1006t F3: a string date still passes",
          run([dict(ok, id=1)]) is None and run.last is not None and sorted(run.last[0]) == ["1"]
          and run.last[0]["1"]["date"] == "10-Mar-2023 09:00", str(run.last))
    _zero = lambda *a, **k: ({}, {"stopped": "isLast"})
    _o = H.harvest_ticker
    H.harvest_ticker = _zero
    try:
        _z_ok = run([dict(ok, id=1)]) is None and run.last is not None and sorted(run.last[0]) == ["1"]
    finally:
        H.harvest_ticker = _o
    check("1006u F11: a harvester returning zero rows FAILS the positive control", _z_ok is False)
    # F5: one shared INCOMPLETE_STOPS definition
    import disclosure_counts as _DC
    check("1006t F5: both modules reference the same tuple", H.INCOMPLETE_STOPS is _DC.INCOMPLETE_STOPS
          and H.UNVERIFIED_EMPTY is _DC.UNVERIFIED_EMPTY)
    check("1006t F5: the tuple holds the three incomplete stops",
          set(_DC.INCOMPLETE_STOPS) == {"max_pages", "unverified empty page", "store-pending"})


def test_1006u_findings():
    def getter(pages_data, total=None):
        def get(url):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            p = int(url.rsplit("page=", 1)[1])
            return pages_data[p] if p < len(pages_data) else {"data": {"content": [], "isLast": True, "totalElements": total}}
        return get
    since = dt.datetime(2022, 1, 1)
    # F4: empty terminal page, isLast True, but items_read 1 < totalElements 5
    g = getter([{"data": {"content": [item(1, "01-Jan-2023 09:00")], "isLast": False, "totalElements": 5}},
                {"data": {"content": [], "isLast": True, "totalElements": 5}}])
    rows, m = H.harvest_ticker("POUL", H.BASE, since, g, sleep=lambda s: None)
    check("1006u F4: empty terminal page with items_read < totalElements is NOT verified", m["stopped"] == H.UNVERIFIED_EMPTY, str(m))
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    out = io.StringIO()
    o_ht = H.harvest_ticker
    H.harvest_ticker = lambda *a, **k: (rows, m)
    try:
        with contextlib.redirect_stdout(out):
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
    finally:
        H.harvest_ticker = o_ht
    check("1006u F4: no complete publish for it (no archive)", not os.path.exists(os.path.join(d, "POUL.jsonl")), out.getvalue()[-200:])
    g = getter([{"data": {"content": [item(1, "01-Jan-2023 09:00")], "isLast": False, "totalElements": 1}},
                {"data": {"content": [], "isLast": True, "totalElements": 1}}])
    rows2, m2 = H.harvest_ticker("POUL", H.BASE, since, g, sleep=lambda s: None)
    check("1006u F4: control: items_read == totalElements still verifies", m2["stopped"] == "empty page" and list(rows2) == ["1"], str(m2))
    # F5: ID-less page-0 item + totalElements=1
    g = getter([{"data": {"content": [{"headline": "no id", "date": "01-Jan-2023 09:00"}], "isLast": False, "totalElements": 1}},
                {"data": {"content": [], "isLast": True, "totalElements": 1}}])
    rows, m = H.harvest_ticker("POUL", H.BASE, since, g, sleep=lambda s: None)
    check("1006u F5: an ID-less item does not count toward completion (NOT verified)", m["stopped"] == H.UNVERIFIED_EMPTY and rows == {}, str(m))
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    o_ht = H.harvest_ticker
    H.harvest_ticker = lambda *a, **k: (rows, m)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
    finally:
        H.harvest_ticker = o_ht
    check("1006u F5: no empty completed archive is published", not os.path.exists(os.path.join(d, "POUL.jsonl")))
    # F6: slow run A (lookup first) fetches a revised row AFTER fast run B published
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    def get_a(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
        p = int(url.rsplit("page=", 1)[1])
        if p == 0:
            # run B starts later, fetches the OLD text, and publishes while A is still in flight
            rb, mb = H.harvest_ticker("POUL", H.BASE, since, fake([[item(1, "01-Jan-2023 09:00", "old")]]), sleep=lambda s: None)
            H.store(d, "POUL", rb, mb, since)
            time.sleep(0.01)
            return {"data": {"content": [item(1, "01-Jan-2023 09:00", "revised")], "isLast": True, "totalElements": 1}}
        return {"data": {"content": [], "isLast": True, "totalElements": 1}}
    ra, ma = H.harvest_ticker("POUL", H.BASE, since, get_a, sleep=lambda s: None)
    _, st = H.store(d, "POUL", ra, ma, since)
    got = H.load_existing(os.path.join(d, "POUL.jsonl"))["1"]
    check("1006u F6: the revised row fetched after the fast run published wins", "revised" in got["text"], str(got))
    # control: a row fetched BEFORE the stored publication finished does not overwrite it
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    H.write_atomic(os.path.join(d, "POUL.jsonl"), json.dumps(H.to_row(item(1, "01-Jan-2023 09:00", "new"))) + "\n")
    H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps({"acquired_from": "2026-11-02T00:00:00+00:00",
                   "finished_at": "2026-11-02T00:05:00+00:00", "since": "2022-01-01", "stopped": "isLast"}))
    fr = H.FetchedRows({"1": H.to_row(item(1, "01-Jan-2023 09:00", "older"))})
    fr.fetched_at["1"] = dt.datetime(2026, 11, 2, 0, 1, tzinfo=dt.timezone.utc)
    H._store_claimed(d, "POUL", fr, {"acquired_from": "2026-11-01T00:00:00+00:00", "stopped": "isLast"}, since)
    check("1006u F6: control: a row fetched before the stored publication does not replace it",
          "new" in H.load_existing(os.path.join(d, "POUL.jsonl"))["1"]["text"])
    # F7: a failed pending write must not leave new wider rows beside the old state
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    old_body = json.dumps(H.to_row(item(1, "01-Jan-2023 09:00", "keep"))) + "\n"
    H.write_atomic(os.path.join(d, "POUL.jsonl"), old_body)
    old_state = json.dumps({"since": "2023-01-01", "acquired_from": "2026-01-01T00:00:00+00:00", "stopped": "isLast"})
    sp = os.path.join(d, "_state", "POUL.json")
    H.write_atomic(sp, old_state)
    orig = H.write_atomic
    def failing(path, text):
        if os.path.basename(path) == "POUL.json":
            raise OSError("disk full")
        return orig(path, text)
    H.write_atomic = failing
    try:
        try:
            H._store_claimed(d, "POUL", {"2": H.to_row(item(2, "01-Jun-2022 09:00", "wider"))},
                             {"acquired_from": "2026-02-01T00:00:00+00:00", "stopped": "isLast"}, dt.datetime(2022, 1, 1))
            raised = False
        except OSError:
            raised = True
    finally:
        H.write_atomic = orig
    check("1006u F7: a failed pending write leaves the old archive and the old state (no wider rows)",
          raised and open(os.path.join(d, "POUL.jsonl")).read() == old_body and open(sp).read() == old_state)
    # F7: the pending state carries the PRIOR since
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    H.write_atomic(os.path.join(d, "_state", "POUL.json"), old_state)
    texts = []
    def rec2(path, text):
        if os.path.basename(path) == "POUL.json":
            texts.append(text)
        return orig(path, text)
    H.write_atomic = rec2
    try:
        H._store_claimed(d, "POUL", {}, {"acquired_from": "2026-02-01T00:00:00+00:00", "stopped": "isLast"}, dt.datetime(2022, 1, 1))
    finally:
        H.write_atomic = orig
    check("1006u F7: the pending state keeps the prior since; the final state has the widened since",
          json.loads(texts[0])["since"] == "2023-01-01" and json.loads(texts[0])["stopped"] == "store-pending"
          and json.loads(texts[-1])["since"] == "2022-01-01", str(texts))


def test_1006v_f3_total_elements_null_keeps_last_usable():
    """1006v F3: a later page whose totalElements is null must not erase the earlier usable total."""
    def get(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
        p = int(url.rsplit("page=", 1)[1])
        if p == 0:
            return {"data": {"content": [item(1, "01-Jan-2023 09:00")], "totalElements": 99, "isLast": False}}
        return {"data": {"content": [], "totalElements": None, "isLast": True}}
    rows, m = H.harvest_ticker("POUL", H.BASE, dt.datetime(2022, 1, 1), get, sleep=lambda s: None)
    check("1006v F3: null totalElements keeps 99 and the contradicted empty page is unverified",
          m["total_elements"] == 99 and m["stopped"] == H.UNVERIFIED_EMPTY, str(m))


def test_1006y_findings():
    since = dt.datetime(2022, 1, 1)
    def getter(total, last=True):
        def get(url):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            return {"data": {"content": [item(1, "01-Jan-2023 09:00")], "isLast": last, "totalElements": total}}
        return get
    _, m = H.harvest_ticker("POUL", H.BASE, since, getter(5), sleep=lambda s: None)
    check("1006y F2: a terminal page short of totalElements is unverified", m["stopped"] == H.UNVERIFIED_EMPTY, str(m))
    _, m = H.harvest_ticker("POUL", H.BASE, since, getter(1), sleep=lambda s: None)
    check("1006y F2: control: items read == totalElements stops at isLast", m["stopped"] == "isLast", str(m))
    # F3: the newer run's archive is missing: its cutoff is not preserved
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps(
        {"acquired_from": "2026-11-02T00:00:00+00:00", "finished_at": "2026-11-02T00:05:00+00:00",
         "since": "2021-01-01", "stopped": "isLast"}))
    _, st = H._store_claimed(d, "POUL", {"1": H.to_row(item(1, "01-Jan-2023 09:00"))},
                             {"acquired_from": "2026-11-01T00:00:00+00:00", "stopped": "isLast"}, since)
    check("1006y F3: missing newer archive: the published since is this run's, not the newer state's",
          st["since"] == "2022-01-01" and st.get("acquired_from") == "2026-11-01T00:00:00+00:00", str(st))
    # F4: count_row refuses a row its stored cutoff contradicts
    for sn, ok in (("2022-01-01", True), ("2023-06-01", False)):
        d = tempdir()
        os.makedirs(os.path.join(d, "_state"))
        H.write_atomic(os.path.join(d, "POUL.jsonl"), json.dumps(H.to_row(item(1, "05-Jan-2023 09:00"))) + "\n")
        H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps({"since": sn, "stopped": "isLast", "cid": 62}))
        r = H.count_row(d, "POUL")
        check("1006y F4: since %s -> %s" % (sn, "counted" if ok else "refused"),
              (r.get("rows_since_2022") == 1) if ok else (r.get("rows_since_2022") is None and "since" in str(r.get("stop_reason"))), str(r))
    # 1006z F6: since 2022-06-01 was refused by the since rule (a stored since after 2022-01-01) before the
    # row-date check was reached, so the test proved nothing about the range match. Use a since that
    # supports these counts and a record dated before it.
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    H.write_atomic(os.path.join(d, "POUL.jsonl"), json.dumps(H.to_row(item(1, "05-Dec-2021 09:00"))) + "\n")
    H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps({"since": "2022-01-01", "stopped": "isLast"}))
    r = H.count_row(d, "POUL")
    check("1006y F4: an archive row before the stored since is refused",
          r.get("rows_since_2022") is None
          and r.get("stop_reason") == "unavailable (archive holds rows before the stored since)", str(r))


def test_1006z_findings():
    since = dt.datetime(2022, 1, 1)
    orig_get = H.http_get
    # F2: a repeated id must not count twice toward totalElements
    def dup_get(repeat):
        def get(url):
            if "/search/global" in url:
                return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
            pg = int(url.rsplit("page=", 1)[1])
            if pg == 0:
                return {"data": {"content": [item(1, "03-Jan-2023 09:00"), item(2, "02-Jan-2023 09:00")],
                                 "totalElements": 3, "isLast": False}}
            return {"data": {"content": ([item(1, "03-Jan-2023 09:00")] if repeat
                                         else [item(3, "01-Jan-2023 09:00")]),
                             "totalElements": 3, "isLast": True}}
        return get
    _, m = H.harvest_ticker("POUL", H.BASE, since, dup_get(True), sleep=lambda s: None)
    check("1006z F2: a repeated id does not make the list look complete",
          m["stopped"] == H.UNVERIFIED_EMPTY, str(m))
    rows, m = H.harvest_ticker("POUL", H.BASE, since, dup_get(False), sleep=lambda s: None)
    check("1006z F2: control: three distinct ids reach totalElements and stop at isLast",
          m["stopped"] == "isLast" and sorted(rows) == ["1", "2", "3"], str(m))

    # F3: a lone surrogate in a headline fails this ticker, not the whole run
    bad = item(1, "03-Jan-2023 09:00")
    bad["headline"] = "POUL \ud800 reports"

    def sur_get(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [
                {"id": 62, "symbol": "POUL", "market": "CASE"},
                {"id": 63, "symbol": "FAIT", "market": "CASE"}]}}}
        pg = int(url.rsplit("page=", 1)[1])
        content = [bad] if "/companyProfiles/62/" in url else [item(1, "03-Jan-2023 09:00")]
        return {"data": {"content": content if pg == 0 else [], "totalElements": 1, "isLast": pg == 0}}
    d = tempdir()
    H.http_get = lambda url, **k: sur_get(url)
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL,FAIT", "--out", d, "--pause", "0"])
    finally:
        H.http_get = orig_get
    out = buf.getvalue()
    check("1006z F3: the encoding failure is this ticker's, and the run continues",
          rc == 3 and "POUL: store failed" in out and "UTF-8" in out
          and os.path.exists(os.path.join(d, "FAIT.jsonl")), out)
    check("1006z F3: nothing was published for the failed ticker",
          not os.path.exists(os.path.join(d, "POUL.jsonl"))
          and not os.path.exists(os.path.join(d, "_state", "POUL.json")), out)

    # F4: stopped:null is not a completion, so the ticker is not skipped
    def one_get(url):
        if "/search/global" in url:
            return {"data": {"companies": {"items": [{"id": 62, "symbol": "POUL", "market": "CASE"}]}}}
        pg = int(url.rsplit("page=", 1)[1])
        return {"data": {"content": [item(1, "03-Jan-2023 09:00")] if pg == 0 else [],
                         "totalElements": 1, "isLast": pg == 0}}
    for stopped, want_skip in ((None, False), ("isLast", True)):
        d = tempdir()
        os.makedirs(os.path.join(d, "_state"))
        H.write_atomic(os.path.join(d, "POUL.jsonl"), json.dumps(H.to_row(item(1, "03-Jan-2023 09:00"))) + "\n")
        H.write_atomic(os.path.join(d, "_state", "POUL.json"), json.dumps(
            {"cid": 62, "since": "2022-01-01", "stopped": stopped, "rows": 1}))
        H.http_get = lambda url, **k: one_get(url)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                H.main(["--tickers", "POUL", "--out", d, "--pause", "0"])
        finally:
            H.http_get = orig_get
        check("1006z F4: stopped %r -> %s" % (stopped, "skipped" if want_skip else "refetched"),
              ("skipped (state exists" in buf.getvalue()) is want_skip, buf.getvalue())

    # U1: a recorded rows count the archive does not match refuses the resume, and says so
    d = tempdir()
    os.makedirs(os.path.join(d, "_state"))
    jp = os.path.join(d, "POUL.jsonl")
    sp = os.path.join(d, "_state", "POUL.json")
    H.write_atomic(jp, json.dumps(H.to_row(item(1, "03-Jan-2023 09:00"))) + "\n")
    st = {"cid": 62, "since": "2022-01-01", "stopped": "isLast", "rows": 2}
    H.write_atomic(sp, json.dumps(st))
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        ok_mismatch = H._resume_still_valid(d, "POUL", sp, st, since)
    check("1006z U1: a lost archive line refuses the resume and says so",
          ok_mismatch is False and "state records 2 rows, archive holds 1" in buf.getvalue(), buf.getvalue())
    st_ok = {"cid": 62, "since": "2022-01-01", "stopped": "isLast", "rows": 1}
    H.write_atomic(sp, json.dumps(st_ok))
    check("1006z U1: control: a matching rows count still skips",
          H._resume_still_valid(d, "POUL", sp, st_ok, since) is True)
    legacy = {"cid": 62, "since": "2022-01-01", "stopped": "isLast"}
    H.write_atomic(sp, json.dumps(legacy))
    check("1006z U1: a legacy state with no recorded count keeps the older path",
          H._resume_still_valid(d, "POUL", sp, legacy, since) is True)


def test_1006aa_f1_httpexception():
    import http.client

    class Op:
        """An opener that raises each BaseException in seq, else returns a Resp over the body."""
        def __init__(self, seq):
            self.seq, self.n = list(seq), 0

        def open(self, req, timeout=None):
            self.n += 1
            s = self.seq.pop(0)
            if isinstance(s, BaseException):
                raise s

            class Resp:
                def __enter__(self2):
                    return self2

                def __exit__(self2, *a):
                    return False

                def read(self2):
                    return s
            return Resp()

    # F1: a malformed status line (BadStatusLine: HTTPException, not OSError) is retried like a
    # network error and the fetch succeeds on the next attempt.
    saved, naps = H._opener, []
    try:
        H._opener = Op([http.client.BadStatusLine("bogus"), b'{"ok": 1}'])
        got = H.http_get("https://x.example/a", sleep=naps.append)
        check("1006aa F1: a BadStatusLine on the first attempt is retried and the fetch succeeds",
              got == {"ok": 1} and H._opener.n == 2 and naps == [2], (got, H._opener.n, naps))
        # F1: exhausting retries ends as an OSError, so main()'s per-ticker OSError catch records
        # the ticker instead of an uncaught BadStatusLine escaping and aborting the batch.
        H._opener = Op([http.client.BadStatusLine("bogus")] * 3)
        try:
            H.http_get("https://x.example/a", sleep=naps.append)
            raised = None
        except OSError as e:
            raised = e
        check("1006aa F1: three BadStatusLines end in OSError (giving up), not an uncaught BadStatusLine",
              isinstance(raised, OSError) and not isinstance(raised, http.client.HTTPException)
              and "giving up" in str(raised) and H._opener.n == 3, repr(raised))
    finally:
        H._opener = saved

    # F1 end to end: one ticker whose requests all hit BadStatusLine fails that ticker
    # (per-ticker OSError) and the batch continues with the next ticker.
    class MainOp:
        def __init__(self):
            self.n = 0

        def open(self, req, timeout=None):
            self.n += 1
            url = req.full_url
            if "POUL" in url:
                raise http.client.BadStatusLine("bogus")
            if "/search/global" in url:
                body = {"data": {"companies": {"items": [{"id": 63, "symbol": "FAIT", "market": "CASE"}]}}}
            else:
                pg = int(url.rsplit("page=", 1)[1])
                body = {"data": {"content": [item(1, "03-Jan-2023 09:00")] if pg == 0 else [],
                                 "totalElements": 1, "isLast": pg == 0}}

            class Resp:
                def __enter__(self2):
                    return self2

                def __exit__(self2, *a):
                    return False

                def read(self2):
                    return json.dumps(body).encode()
            return Resp()

    orig_get, saved_op = H.http_get, H._opener
    real_get = H.http_get

    def fast_get(url, **k):
        k.setdefault("sleep", lambda s: None)     # skip the retry backoff; keep the retry logic
        return real_get(url, **k)

    d = tempdir()
    H.http_get, H._opener = fast_get, MainOp()
    try:
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            rc = H.main(["--tickers", "POUL,FAIT", "--out", d, "--pause", "0"])
    finally:
        H.http_get, H._opener = orig_get, saved_op
    out = buf.getvalue()
    check("1006aa F1: persistent BadStatusLine fails only that ticker; the batch continues",
          rc == 3 and "POUL: failed" in out and "giving up" in out
          and os.path.exists(os.path.join(d, "FAIT.jsonl")), out)
    check("1006aa F1: nothing was published for the failed ticker",
          not os.path.exists(os.path.join(d, "POUL.jsonl"))
          and not os.path.exists(os.path.join(d, "_state", "POUL.json")), out)


def test_1006z_r2_harvest_ticker_docstring():
    # 1006z: the docstring sat after the `if`, so it was a bare string statement and __doc__ was None.
    doc = H.harvest_ticker.__doc__ or ""
    check("1006z r2: harvest_ticker keeps its docstring", "-> (rows by id, meta)" in doc, repr(doc[:60]))
    check("1006z r2: the docstring is the function's, not a stray statement",
          doc.strip().startswith("-> (rows by id, meta)"), repr(doc[:60]))


def main():
    test_1006aa_f1_httpexception()
    test_1006z_findings()
    test_1006y_findings()
    test_1006u_findings()
    test_1006t_findings()
    test_1006s_findings()
    test_1006w_a1_publication_order()
    test_1006x_a1_reader_range_match()
    test_1006r_findings()
    test_1006q_findings()
    test_1006p_harvest()
    test_1006o_fixes()
    test_1006n_g6_claim_and_per_run_temp()
    test_1006n_g5_unverified_empty_page()
    test_1006f_f7_incomplete_read()
    test_1006d_d5_pause_between_all_requests()
    test_1006b_redirect_and_unordered_stop()
    test_1006a_f1_f2()
    test_parse_and_text()
    test_harvest()
    test_store()
    test_1006j_acquired_from_precedes_first_request()
    test_table()
    test_http_guard()
    test_981_fixes()
    test_1006v_f3_total_elements_null_keeps_last_usable()
    test_1006z_r2_harvest_ticker_docstring()
    print("test_harvest_mubasher_announcements: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
