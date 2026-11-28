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


def main():
    test_parse_and_text()
    test_harvest()
    test_store()
    test_table()
    test_http_guard()
    print("test_harvest_mubasher_announcements: %d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
